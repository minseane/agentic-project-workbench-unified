"""Safe read-only synchronization of live ADE CLI and MCP capability registries."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .host import MCP_TYPES, _validate_cli_table, _validate_mcp_table
from .layout import detect_layout, discover_repo_root
from .paths import atomic_replace_with_retry, json_bytes, read_json, safe_path
from .runtimes import _resolve_external_executable, _run_bounded_subprocess, _safe_runtime_environment
from .skills_sync import _confined_sync_lock

_VALID_MCP_TYPES = frozenset(MCP_TYPES - {"plugin_mcp"})
_CLAUDE_BOILERPLATE = (
    "checking mcp server health",
    "no mcp servers configured",
)
_CMD_UNSAFE_CHARS = frozenset('&|<>^%!"\r\n\0')
_ANSI_CSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

_PROBE_SPECS = (
    ("antigravity", "agy.exe", "agy", ("--version",), "agent_runtime"),
    ("claude-code", "claude.cmd", "claude", ("--version",), "agent_runtime"),
    ("codex", "codex.cmd", "codex", ("--version",), "agent_runtime"),
    ("opencode", "opencode.cmd", "opencode", ("--version",), "agent_runtime"),
    ("vscode", "code.cmd", "code", ("--version",), "agent_runtime"),
    ("system", "python", "python3", ("--version",), "system_base"),
    ("system", "node.exe", "node", ("--version",), "system_base"),
    ("system", "npm.cmd", "npm", ("--version",), "system_base"),
    ("system", "git", "git", ("--version",), "system_base"),
    ("system", "gh.exe", "gh", ("--version",), "system_base"),
    ("system", "openspec.cmd", "openspec", ("--version",), "system_base"),
    ("system", "docker", "docker", ("--version",), "system_base"),
    ("system", "pytest", "pytest", ("--version",), "system_base"),
    ("system", "cli-anything", "cli-anything", ("--version",), "system_base"),
)

_UTILITY_PROBE_SPECS = (
    ("utility", "nlm.exe", "nlm", ("--version",), "domain_utility"),
    ("utility", "pandoc.exe", "pandoc", ("--version",), "domain_utility"),
    ("utility", "rg.exe", "rg", ("--version",), "domain_utility"),
    ("utility", "uv.exe", "uv", ("--version",), "domain_utility"),
    ("utility", "ffmpeg.exe", "ffmpeg", ("-version",), "domain_utility"),
    ("utility", "yt-dlp.exe", "yt-dlp", ("--version",), "domain_utility"),
    ("utility", "graphify.exe", "graphify", ("--version",), "domain_utility"),
    ("utility", "ruff.exe", "ruff", ("--version",), "domain_utility"),
    ("utility", "ast-grep.exe", "ast-grep", ("--version",), "domain_utility"),
)


def cli_probe_specs(os_name=None, *, include_utilities=False):
    target_os = os_name or os.name
    specs = _PROBE_SPECS + (_UTILITY_PROBE_SPECS if include_utilities else ())
    return tuple(
        (host, exe_nt if target_os == "nt" else exe_posix, args, role)
        for host, exe_nt, exe_posix, args, role in specs
    )


def cli_probes(os_name=None):
    return tuple(
        (host, exe, args)
        for host, exe, args, _role in cli_probe_specs(os_name=os_name)
    )


def mcp_probes(os_name=None):
    target_os = os_name or os.name
    is_nt = target_os == "nt"
    return (
        ("antigravity", "agy.exe" if is_nt else "agy", ("mcp", "list"), "agy"),
        ("claude-code", "claude.cmd" if is_nt else "claude", ("mcp", "list"), "claude"),
        ("codex", "codex.cmd" if is_nt else "codex", ("mcp", "list", "--json"), "codex"),
    )


CLI_PROBES = cli_probes()


def _prepare_probe_command(resolved, args, *, os_name=None):
    target_os = os_name or os.name
    if target_os == "nt" and Path(resolved).suffix.lower() == ".cmd":
        sys_root = os.environ.get("SystemRoot") or r"C:\Windows"
        sys_cmd = Path(sys_root) / "System32" / "cmd.exe"
        comspec = str(sys_cmd) if sys_cmd.is_file() else "cmd.exe"
        for item in (comspec, resolved, *args):
            if not isinstance(item, str) or any(ch in _CMD_UNSAFE_CHARS for ch in item):
                raise ValueError("unsafe character in Windows .cmd probe argument")
        inner = subprocess.list2cmdline([resolved, *args])
        return f'"{comspec}" /d /s /c "{inner}"'
    return [resolved, *args]


def _run_probe(executable, args=(), *, timeout=15, workspace=None):
    ws = Path(workspace).resolve(strict=True) if workspace is not None else discover_repo_root(__file__)
    try:
        resolved = _resolve_external_executable(executable, workspace=ws)
        command = _prepare_probe_command(resolved, args)
        probe_env = _safe_runtime_environment()
        probe_env["NO_COLOR"] = "1"
        res = _run_bounded_subprocess(
            command,
            cwd=None,
            stdin=None,
            env=probe_env,
            timeout=timeout,
        )
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as exc:
        return None, "", str(exc)
    return res.returncode, res.stdout or "", res.stderr or ""


_SENSITIVE_QUERY_KEY_RE = re.compile(
    r"(?i)(?:secret|token|key|auth|pass|pwd|sig|credential|jwt|pat|sas|bearer|session)"
)


def _sanitize_mcp_url(raw_url):
    text = raw_url.strip()
    try:
        parsed = urlsplit(text)
        port = parsed.port
    except ValueError:
        raise ValueError("invalid MCP URL") from None
    if not parsed.scheme or not parsed.hostname:
        base = text.split("?", 1)[0].split("#", 1)[0]
        if "@" in base:
            slash_idx = base.find("/")
            at_idx = base.find("@")
            if slash_idx == -1 or at_idx < slash_idx:
                base = base[at_idx + 1:]
        return base
    host = parsed.hostname.casefold()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port is not None else host
    filtered_q = sorted(
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not _SENSITIVE_QUERY_KEY_RE.search(k)
    )
    query = urlencode(filtered_q)
    return urlunsplit((parsed.scheme.casefold(), netloc, parsed.path or "/", query, ""))


def _mcp_url_auth_fingerprint(raw_url):
    """Hash URL auth components (userinfo / sensitive query params) without ever persisting raw secrets."""
    text = raw_url.strip()
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    sensitive_q = sorted(
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if _SENSITIVE_QUERY_KEY_RE.search(k)
    )
    has_userinfo = parsed.username is not None or parsed.password is not None
    if not has_userinfo and not sensitive_q:
        return ""
    payload = json_bytes({
        "u": parsed.username or "",
        "p": parsed.password or "",
        "q": sensitive_q,
    })
    return hashlib.sha256(payload).hexdigest()


def _mcp_identity_hash(mcp_type, descriptor):
    payload = json_bytes({"type": mcp_type, "descriptor": descriptor})
    return hashlib.sha256(payload).hexdigest()


def parse_agy_mcp_list(stdout):
    entries = []
    saw_header = False
    for line_no, raw in enumerate(stdout.splitlines(), 1):
        line = _ANSI_CSI_RE.sub("", raw).strip()
        if not line:
            continue
        if not saw_header:
            header_parts = line.split()
            if len(header_parts) >= 3 and [p.upper() for p in header_parts[:3]] == ["NAME", "TYPE", "STATUS"]:
                saw_header = True
                continue
            raise ValueError(f"unrecognized agy mcp list header at line {line_no}")
        if set(line) <= {"-", " "}:
            continue
        parts = line.split(maxsplit=3)
        if len(parts) < 3:
            raise ValueError(f"unrecognized agy mcp list row at line {line_no}")
        name, mcp_type, status = parts[0], parts[1], parts[2]
        if mcp_type not in _VALID_MCP_TYPES or status.casefold() not in {"enabled", "disabled"}:
            rparts = line.rsplit(None, 2)
            if len(rparts) == 3 and rparts[1] in _VALID_MCP_TYPES and rparts[2].casefold() in {"enabled", "disabled"}:
                name, mcp_type, status = rparts[0], rparts[1], rparts[2]
            else:
                raise ValueError(f"invalid agy mcp list entry at line {line_no}")
        enabled = status.casefold() == "enabled"
        entries.append({
            "auth_kind": "gh_cli_dynamic" if name == "github" else None,
            "enabled": enabled,
            "evidence": None,
            "handshake": "DISABLED" if not enabled else "UNTESTED",
            "host": "antigravity",
            "identity_hash": None,
            "name": name,
            "source": "user_config",
            "type": mcp_type,
            "verified_at": None,
        })
    if not saw_header:
        raise ValueError("missing agy mcp list header")
    return entries


def parse_claude_mcp_list(stdout, *, observed_date=None):
    observed_date = observed_date or date.today().isoformat()
    entries = []
    saw_empty_notice = False
    non_boilerplate = 0
    for line_no, raw in enumerate(stdout.splitlines(), 1):
        line = _ANSI_CSI_RE.sub("", raw).strip()
        if not line:
            continue
        low = line.casefold()
        if any(low.startswith(prefix) for prefix in _CLAUDE_BOILERPLATE):
            if low.startswith("no mcp servers configured"):
                saw_empty_notice = True
            continue
        non_boilerplate += 1
        head_match = re.match(r"^([^\s:][^:\r\n]*?(?::[^\s:\r\n]+)*):\s+(.+)$", line)
        if not head_match:
            raise ValueError(f"unrecognized claude mcp list row at line {line_no}")
        name, rest = head_match.group(1).strip(), head_match.group(2)
        status_suffix_re = re.compile(
            r"^(?P<target>.+?)\s+-\s+(?P<status>(?:[✓✔√✗✘!⚠]\s*)?"
            r"(?:not\s+connected|connected|disconnected|failed(?:\s+to\s+connect)?|error|refused|timeout|offline|"
            r"needs\s+auth(?:entication)?|auth(?:entication)?\s+required|disabled|pending|"
            r"connecting|starting|initializing|unknown)"
            r"(?:\s*\([^)\n]*\))?)\s*$",
            re.IGNORECASE,
        )
        sm = status_suffix_re.match(rest)
        if sm:
            target, status_text = sm.group("target"), sm.group("status")
        else:
            raise ValueError(f"unrecognized claude mcp list row at line {line_no}")
        status_low = status_text.strip().casefold()
        disabled_status = bool(
            re.fullmatch(r"(?:[✗✘!⚠]\s*)?disabled(?:\s*\([^)]*\))?", status_low)
        )
        negated_status = bool(
            re.search(r"\bnot\s+connected\b|\bdisconnect|\bfail|\berror\b|\brefused\b|\btimeout\b|\boffline\b", status_low)
        )
        connected = (not disabled_status) and (not negated_status) and bool(
            re.fullmatch(r"(?:[✓✔√]\s*)?connected(?:\s*\([^)]*\))?", status_low)
        )
        marker_match = re.search(r"\((HTTP|SSE)(?:\s*[-,][^)]*)?\)", target + " " + status_text, flags=re.IGNORECASE)
        mcp_type = marker_match.group(1).lower() if marker_match else "stdio"
        clean_target = re.sub(r"\s*\((?:HTTP|SSE)\)\s*$", "", target.strip(), flags=re.IGNORECASE)
        if mcp_type != "stdio" or "://" in clean_target:
            descriptor = {"url": _sanitize_mcp_url(clean_target)}
            url_auth_fp = _mcp_url_auth_fingerprint(clean_target)
            if url_auth_fp:
                descriptor["url_auth_fp"] = url_auth_fp
        else:
            descriptor = {"target": clean_target}
        if disabled_status:
            enabled_flag = False
            handshake_val = "DISABLED"
            evidence_val = "claude mcp list reported Disabled"
            verified_at_val = None
        elif connected:
            enabled_flag = True
            handshake_val = "PROTOCOL_OK"
            evidence_val = "claude mcp list reported Connected"
            verified_at_val = observed_date
        else:
            enabled_flag = True
            handshake_val = "FAILED"
            evidence_val = "claude mcp list did not report Connected"
            verified_at_val = observed_date
        entries.append({
            "auth_kind": None,
            "enabled": enabled_flag,
            "evidence": evidence_val,
            "handshake": handshake_val,
            "host": "claude-code",
            "identity_hash": _mcp_identity_hash(mcp_type, descriptor),
            "name": name,
            "source": "user_config",
            "type": mcp_type,
            "verified_at": verified_at_val,
        })
    if non_boilerplate == 0 and not saw_empty_notice:
        raise ValueError("unrecognized claude mcp list output (no server rows or empty notice)")
    return entries


def parse_codex_mcp_list_json(stdout):
    from .paths import strict_json_loads
    payload = strict_json_loads(stdout)
    if not isinstance(payload, list):
        raise ValueError("expected JSON array from codex mcp list --json")
    entries = []
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ValueError(f"codex mcp entry[{idx}] must be a JSON object")
        name = item.get("name")
        enabled = item.get("enabled")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"codex mcp entry[{idx}] missing valid name")
        if type(enabled) is not bool:
            raise ValueError(f"codex mcp entry[{idx}] enabled must be boolean")
        transport = item.get("transport")
        if transport is None:
            transport = {}
        elif not isinstance(transport, dict):
            raise ValueError(f"codex mcp entry[{idx}] transport must be a JSON object")
        mcp_type = transport.get("type", "stdio")
        if not isinstance(mcp_type, str) or mcp_type not in _VALID_MCP_TYPES:
            raise ValueError(f"codex mcp entry[{idx}] invalid transport type")
        if transport.get("url"):
            raw_url = str(transport["url"])
            url_desc = {"url": _sanitize_mcp_url(raw_url)}
            url_auth_fp = _mcp_url_auth_fingerprint(raw_url)
            if url_auth_fp:
                url_desc["url_auth_fp"] = url_auth_fp
            for auth_key in ("bearer_token_env_var", "headers", "http_headers"):
                if auth_key in transport and transport[auth_key] is not None:
                    raw_auth = json.dumps(transport[auth_key], sort_keys=True, separators=(",", ":"))
                    url_desc[f"{auth_key}_sha256"] = hashlib.sha256(raw_auth.encode("utf-8")).hexdigest()
            id_hash = _mcp_identity_hash(mcp_type, url_desc)
        elif transport.get("command") is not None:
            raw_cmd = transport.get("command")
            if not isinstance(raw_cmd, str) or not raw_cmd.strip():
                raise ValueError(f"codex mcp entry[{idx}] transport.command must be a non-empty string")
            raw_args = transport.get("args")
            if raw_args is None:
                norm_args = []
            elif isinstance(raw_args, list) and all(isinstance(arg, str) for arg in raw_args):
                norm_args = list(raw_args)
            else:
                raise ValueError(f"codex mcp entry[{idx}] transport.args must be a list of strings")
            raw_cwd = transport.get("cwd")
            if raw_cwd is not None and not isinstance(raw_cwd, str):
                raise ValueError(f"codex mcp entry[{idx}] transport.cwd must be a string")
            env_obj = transport.get("env")
            env_hashes = None
            if env_obj is not None:
                if not isinstance(env_obj, dict):
                    raise ValueError(f"codex mcp entry[{idx}] transport.env must be a JSON object")
                env_hashes = {
                    str(k): hashlib.sha256(str(v).encode("utf-8")).hexdigest()
                    for k, v in sorted(env_obj.items(), key=lambda pair: str(pair[0]))
                }
            env_vars = transport.get("env_vars")
            if env_vars is not None and (not isinstance(env_vars, list) or not all(isinstance(v, str) for v in env_vars)):
                raise ValueError(f"codex mcp entry[{idx}] transport.env_vars must be a list of strings")
            descriptor = {
                "command": raw_cmd,
                "args": norm_args,
            }
            if raw_cwd is not None:
                descriptor["cwd"] = raw_cwd
            if env_hashes is not None:
                descriptor["env_hashes"] = env_hashes
            if env_vars is not None:
                descriptor["env_vars"] = sorted(env_vars)
            id_hash = _mcp_identity_hash(mcp_type, descriptor)
        else:
            id_hash = None
        entries.append({
            "auth_kind": item.get("auth_status"),
            "enabled": enabled,
            "evidence": None,
            "handshake": "DISABLED" if not enabled else "UNTESTED",
            "host": "codex",
            "identity_hash": id_hash,
            "name": name,
            "source": "user_config",
            "type": mcp_type,
            "verified_at": None,
        })
    return entries


def _merge_mcp_entries(existing_entries, probed_by_host):
    existing_map = {
        (row["host"].casefold(), row["name"].casefold()): row
        for row in existing_entries
    }
    merged = []
    # Preserve non-user_config entries (e.g., Antigravity plugin MCPs) and hosts not probed.
    for row in existing_entries:
        if row.get("source") == "plugin" or row["host"] not in probed_by_host:
            merged.append(dict(row))

    for host, entries in probed_by_host.items():
        for fresh in entries:
            key = (host.casefold(), fresh["name"].casefold())
            prior = existing_map.get(key)
            record = dict(fresh)
            if prior:
                prior_hash = prior.get("identity_hash")
                fresh_hash = record.get("identity_hash")
                identity_matched = prior_hash is not None and prior_hash == fresh_hash
                same_identity = (
                    identity_matched
                    and prior.get("type") == record.get("type")
                    and prior.get("source") == record.get("source")
                    and (
                        prior.get("auth_kind") == record.get("auth_kind")
                        or (prior.get("auth_kind") and record.get("auth_kind") is None)
                    )
                )
                if same_identity and prior.get("auth_kind") and not record.get("auth_kind"):
                    record["auth_kind"] = prior["auth_kind"]
                if not record["enabled"]:
                    record["handshake"] = "DISABLED"
                    record["verified_at"] = None
                    record["evidence"] = None
                elif same_identity and prior.get("handshake") in {"VERIFIED", "PROTOCOL_OK"} and record["handshake"] == "UNTESTED":
                    record["handshake"] = prior["handshake"]
                    record["verified_at"] = prior.get("verified_at")
                    record["evidence"] = prior.get("evidence")
                elif same_identity and prior.get("handshake") == "VERIFIED" and record["handshake"] == "PROTOCOL_OK":
                    # Never downgrade previously tool-verified proof to PROTOCOL_OK while enabled & unchanged.
                    record["handshake"] = "VERIFIED"
                    record["verified_at"] = prior.get("verified_at")
                    record["evidence"] = prior.get("evidence")
            merged.append(record)

    merged.sort(key=lambda row: (row["host"], row["source"], row["name"]))
    totals = {}
    for row in merged:
        bucket = totals.setdefault(row["host"], {"configured": 0, "enabled": 0, "disabled": 0})
        bucket["configured"] += 1
        bucket["enabled" if row["enabled"] else "disabled"] += 1
    return merged, totals


def _mcp_diff(old_entries, new_entries):
    old_map = {(r["host"], r["name"]): r for r in old_entries}
    new_map = {(r["host"], r["name"]): r for r in new_entries}
    added = [f"{h}:{n}" for (h, n) in sorted(set(new_map) - set(old_map))]
    removed = [f"{h}:{n}" for (h, n) in sorted(set(old_map) - set(new_map))]
    updated = [
        f"{h}:{n}"
        for (h, n) in sorted(set(old_map) & set(new_map))
        if old_map[(h, n)] != new_map[(h, n)]
    ]
    return {"added": added, "removed": removed, "updated": updated}


def _probe_clis(observed_date, *, runner=None, os_name=None, workspace=None, include_utilities=False):
    run = runner or (lambda exe, args, timeout=10: _run_probe(exe, args, timeout=timeout, workspace=workspace))
    entries = []
    for host, executable, args, role in cli_probe_specs(os_name=os_name, include_utilities=include_utilities):
        rc, stdout, stderr = run(executable, args, timeout=10)
        clean_out = _ANSI_CSI_RE.sub("", stdout or "").strip()
        clean_err = _ANSI_CSI_RE.sub("", stderr or "").strip()
        chosen = clean_out or clean_err
        if rc == 0 and chosen:
            version = chosen.splitlines()[0].strip()
            status = "OBSERVED"
        else:
            version = None
            status = "NOT_FOUND_OR_FAILED"
        entries.append({
            "evidence": f"Fresh local version probe via sync-capabilities on {observed_date}",
            "executable": executable,
            "host": host,
            "role": role,
            "version": version,
            "version_status": status,
        })
    return entries


def _read_registry_prefer_local(root, kind, *, target="local"):
    cfg_dir = detect_layout(root).config_dir
    if target == "local":
        local_rel = f"{cfg_dir}/{kind}_registry.local.json"
        if (Path(root) / local_rel).is_file():
            return read_json(root, local_rel)
    return read_json(root, f"{cfg_dir}/{kind}_registry.json")


def _atomic_write_bytes(target_path, payload):
    """Publish one file atomically via an exclusive temp file + fsync + os.replace."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        atomic_replace_with_retry(tmp_path, target, replace_fn=os.replace)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def sync_capabilities(root, *, dry_run=True, today=None, runner=None, target="local", os_name=None, include_utilities=False):
    if target not in {"local", "tracked"}:
        raise ValueError(f"unsupported sync target: {target!r}")
    observed_date = today or date.today().isoformat()
    run = runner or (lambda exe, args, timeout=15: _run_probe(exe, args, timeout=timeout, workspace=root))
    old_mcp = _read_registry_prefer_local(root, "mcp", target=target)
    old_cli = _read_registry_prefer_local(root, "cli", target=target)

    parsers = {
        "agy": parse_agy_mcp_list,
        "claude": lambda out: parse_claude_mcp_list(out, observed_date=observed_date),
        "codex": parse_codex_mcp_list_json,
    }
    probed_by_host = {}
    probe_warnings = []
    probed_cmds = []
    for host, exe, args, parser_key in mcp_probes(os_name=os_name):
        probed_cmds.append(f"{exe} {' '.join(args)}")
        rc, stdout, stderr = run(exe, args, timeout=15)
        if rc == 0 and stdout.strip():
            try:
                probed_by_host[host] = parsers[parser_key](stdout)
            except (ValueError, TypeError, json.JSONDecodeError):
                probe_warnings.append(f"{host}: parse error from `{exe} {' '.join(args)}` (INVALID_PROBE_OUTPUT)")
        else:
            probe_warnings.append(f"{host}: probe `{exe} {' '.join(args)}` failed (rc={rc})")

    merged_mcp, mcp_totals = _merge_mcp_entries(old_mcp["entries"], probed_by_host)
    new_mcp = {
        "entries": merged_mcp,
        "entry_coverage": "PARTIAL_OR_CACHED_SNAPSHOT" if probe_warnings else "COMPLETE_LIVE_SNAPSHOT",
        "inventory_evidence": (
            f"Synced via workbench_core sync-capabilities on {observed_date} "
            f"({', '.join(probed_cmds)}); "
            "existing tool-verified evidence preserved for unchanged enabled servers."
        ),
        "schema_version": 2,
        "totals": mcp_totals,
    }
    _validate_mcp_table(new_mcp)

    if runner is None:
        cli_entries = _probe_clis(
            observed_date, runner=None, os_name=os_name, workspace=root, include_utilities=include_utilities
        )
        cli_coverage = "COMPLETE_PROBED_SET"
        cli_evidence = f"Fresh local version probes via sync-capabilities on {observed_date}; no installs performed"
    elif os_name is not None or include_utilities:
        cli_entries = _probe_clis(
            observed_date, runner=run, os_name=os_name, workspace=root, include_utilities=include_utilities
        )
        cli_coverage = "COMPLETE_PROBED_SET"
        cli_evidence = f"Fresh local version probes via sync-capabilities on {observed_date}; no installs performed"
    else:
        cli_entries = list(old_cli["entries"])
        cli_coverage = old_cli.get("entry_coverage", "CACHED_UNPROBED_BASELINE")
        cli_evidence = old_cli.get("inventory_evidence", "Preserved cached CLI entries without re-probing")
    new_cli = {
        "entries": cli_entries,
        "entry_coverage": cli_coverage,
        "inventory_evidence": cli_evidence,
        "schema_version": 1,
    }
    _validate_cli_table(new_cli)

    cfg_dir = detect_layout(root).config_dir
    suffix = ".local.json" if target == "local" else ".json"
    mcp_rel = f"{cfg_dir}/mcp_registry{suffix}"
    cli_rel = f"{cfg_dir}/cli_registry{suffix}"

    if dry_run:
        return {
            "dry_run": True,
            "target": target,
            "written_paths": [],
            "mcp_changes": _mcp_diff(old_mcp["entries"], new_mcp["entries"]),
            "mcp_totals": mcp_totals,
            "cli_count": len(cli_entries),
            "cli_changed": old_cli["entries"] != cli_entries,
            "probe_warnings": probe_warnings,
        }

    root_path = Path(root).resolve(strict=True)
    safe_path(root_path, cfg_dir).mkdir(parents=True, exist_ok=True)
    lock_rel = f"{cfg_dir}/.sync-capabilities.lock"
    with _confined_sync_lock(root_path, lock_rel):
        locked_old_mcp = _read_registry_prefer_local(root_path, "mcp", target=target)
        locked_old_cli = _read_registry_prefer_local(root_path, "cli", target=target)
        merged_mcp, mcp_totals = _merge_mcp_entries(locked_old_mcp["entries"], probed_by_host)
        new_mcp = {
            "entries": merged_mcp,
            "entry_coverage": "PARTIAL_OR_CACHED_SNAPSHOT" if probe_warnings else "COMPLETE_LIVE_SNAPSHOT",
            "inventory_evidence": (
                f"Synced via workbench_core sync-capabilities on {observed_date} "
                f"({', '.join(probed_cmds)}); "
                "existing tool-verified evidence preserved for unchanged enabled servers."
            ),
            "schema_version": 2,
            "totals": mcp_totals,
        }
        _validate_mcp_table(new_mcp)
        if runner is not None and os_name is None and not include_utilities:
            cli_entries = list(locked_old_cli["entries"])
            new_cli = {
                "entries": cli_entries,
                "entry_coverage": locked_old_cli.get("entry_coverage", "CACHED_UNPROBED_BASELINE"),
                "inventory_evidence": locked_old_cli.get(
                    "inventory_evidence", "Preserved cached CLI entries without re-probing"
                ),
                "schema_version": 1,
            }
            _validate_cli_table(new_cli)
        mcp_payload = json_bytes(new_mcp)
        cli_payload = json_bytes(new_cli)
        _atomic_write_bytes(safe_path(root_path, mcp_rel), mcp_payload)
        _atomic_write_bytes(safe_path(root_path, cli_rel), cli_payload)
        return {
            "dry_run": False,
            "target": target,
            "written_paths": [mcp_rel, cli_rel],
            "mcp_changes": _mcp_diff(locked_old_mcp["entries"], new_mcp["entries"]),
            "mcp_totals": mcp_totals,
            "cli_count": len(cli_entries),
            "cli_changed": locked_old_cli["entries"] != cli_entries,
            "probe_warnings": probe_warnings,
        }

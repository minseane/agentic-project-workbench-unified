"""Bounded CLI adapters for already installed, natively authenticated runtimes."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
from urllib.parse import urlsplit

from .layout import detect_layout, discover_repo_root
from .models import Job
from .paths import is_junction, read_json, strict_json_loads, within
from .projects import confined

_ALLOWED_REASONING_EFFORTS = frozenset({"minimal", "low", "medium", "high", "xhigh"})
_CMD_UNSAFE_CHARS = frozenset('&|<>^%!"\r\n\0')


try:
    _IMPORT_TIME_CORE_ROOT = discover_repo_root(__file__)
except ValueError:
    _IMPORT_TIME_CORE_ROOT = None


def _default_core_root():
    return _IMPORT_TIME_CORE_ROOT if _IMPORT_TIME_CORE_ROOT is not None else discover_repo_root(__file__)

_QUOTA_ERROR_RE = re.compile(
    r"(?i)(?:rate[- ]?limit|quota|usage\s+limit|\b429\b|too\s+many\s+requests|"
    r"insufficient_quota|credit\s+balance|billing|subscription.*expir|limit\s+reached)"
)
_AUTH_ERROR_RE = re.compile(
    r"(?i)(?:unauthori[sz]ed|\b401\b|auth.*expir|not\s+logged\s+in|login\s+required|"
    r"re-authenticate|invalid.*token|session\s+expired|authentication\s+failed)"
)
_NOT_INSTALLED_RE = re.compile(
    r"(?i)(?:not\s+found\s+on\s+trusted\s+path|does\s+not\s+exist|is\s+not\s+recognized|"
    r"no\s+such\s+file|executable\s+not\s+found)"
)


def _is_windows():
    return os.name == "nt"


def _windows_system32_exe(exe_name):
    """Resolve a trusted Windows System32 executable path instead of trusting ambient PATH/COMSPEC."""
    if _is_windows():
        sys_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
        cand = Path(sys_root) / "System32" / exe_name
        try:
            if cand.is_file():
                return str(cand.resolve(strict=True))
        except OSError:
            pass
    return exe_name


def _prepare_execution_args(executable, args):
    """Wrap trusted Windows .cmd shims via trusted System32 cmd.exe /d /s /c with shell=False."""
    if _is_windows() and Path(executable).suffix.lower() == ".cmd":
        comspec = _windows_system32_exe("cmd.exe")
        for item in (comspec, executable, *args[1:]):
            if not isinstance(item, str) or any(ch in _CMD_UNSAFE_CHARS for ch in item):
                raise ValueError("unsafe character in Windows .cmd runtime argument")
        inner = subprocess.list2cmdline([executable, *args[1:]])
        return f'"{comspec}" /d /s /c "{inner}"'
    return args


def _normalize_forbidden_aliases(raw, *, source="runtime_profiles.json"):
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() and "\0" not in item for item in raw):
        raise ValueError(f"{source}: forbidden_opaque_aliases must be a list of non-empty strings")
    return tuple(item.strip() for item in raw)


def _normalize_model_effort_caps(raw, *, source="runtime_profiles.json"):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{source}: model_effort_caps must be a JSON object")
    caps = {}
    for pattern, allowed in raw.items():
        if not isinstance(pattern, str) or not pattern.strip() or "\0" in pattern:
            raise ValueError(f"{source}: model_effort_caps keys must be non-empty strings")
        if not isinstance(allowed, list) or not allowed or not all(
            isinstance(item, str) and item.strip() and "\0" not in item for item in allowed
        ):
            raise ValueError(f"{source}: model_effort_caps[{pattern!r}] must be a non-empty list of efforts")
        normalized_efforts = []
        for item in allowed:
            effort = item.strip().casefold()
            if effort not in _ALLOWED_REASONING_EFFORTS:
                raise ValueError(
                    f"{source}: model_effort_caps[{pattern!r}] contains invalid reasoning effort {item!r}"
                )
            if effort not in normalized_efforts:
                normalized_efforts.append(effort)
        caps[pattern.strip()] = tuple(normalized_efforts)
    return caps


def _validate_model_value(model, context="runtime profile", *, forbidden_aliases=()):
    if model is None:
        return None
    if not isinstance(model, str) or not model.strip() or "\0" in model:
        raise ValueError(f"{context}: invalid model value")
    aliases = {alias.strip().casefold() for alias in forbidden_aliases if isinstance(alias, str) and alias.strip()}
    if model.strip().casefold() in aliases:
        raise ValueError(f"{context}: forbidden opaque model alias")
    return model.strip()


def _validate_effort_for_model(model, effort, context="runtime profile", *, model_effort_caps=None):
    if effort is None:
        return None
    if not isinstance(effort, str) or not effort.strip() or "\0" in effort:
        raise ValueError(f"{context}: invalid reasoning effort value")
    normalized = effort.strip()
    lowered = normalized.casefold()
    if lowered not in _ALLOWED_REASONING_EFFORTS:
        raise ValueError(
            f"{context}: forbidden reasoning effort (expected minimal/low/medium/high/xhigh)"
        )
    if model and model_effort_caps:
        model_cf = model.casefold()
        for pattern, allowed in model_effort_caps.items():
            if pattern.casefold() in model_cf:
                allowed_cf = {item.strip().casefold() for item in allowed}
                if lowered not in allowed_cf:
                    raise ValueError(
                        f"{context}: model matching {pattern!r} prohibits effort {normalized!r} "
                        f"(allowed: {', '.join(allowed)})"
                    )
    return normalized


_KNOWN_RUNTIME_NAMES = frozenset({"codex", "claude-code", "antigravity", "opencode"})


def _validate_runtime_entry(rname, rcfg, *, source, forbidden_aliases=(), model_effort_caps=None):
    if not isinstance(rname, str) or not rname.strip() or not isinstance(rcfg, dict):
        raise ValueError(f"{source}: invalid runtime profile entry")
    safe_name = rname if rname in _KNOWN_RUNTIME_NAMES else "<custom>"
    ctx = f"{source}: runtimes.{safe_name}"
    for exe_key in ("executable_nt", "executable_posix"):
        if exe_key in rcfg and rcfg[exe_key] is not None:
            exe = rcfg[exe_key]
            if not isinstance(exe, str) or not exe.strip() or exe.startswith("-") or "\0" in exe:
                raise ValueError(f"{ctx}: invalid {exe_key}")
    if "timeout" in rcfg:
        t = rcfg["timeout"]
        if type(t) not in (int, float) or not 0 < t <= 600:
            raise ValueError(f"{ctx}: invalid timeout")
    model_val = None
    if "model" in rcfg:
        model_val = _validate_model_value(
            rcfg["model"], context=f"{ctx}.model", forbidden_aliases=forbidden_aliases
        )
        rcfg["model"] = model_val
    for effort_key in ("effort", "reasoning_effort"):
        if effort_key in rcfg and rcfg[effort_key] is not None:
            rcfg[effort_key] = _validate_effort_for_model(
                model_val,
                rcfg[effort_key],
                context=f"{ctx}.{effort_key}",
                model_effort_caps=model_effort_caps,
            )


def validate_runtime_profiles(data, *, source="runtime_profiles.json"):
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data.get("schema_version") != 1:
        raise ValueError(f"{source}: runtime_profiles schema_version must be 1")
    if "qa_fallback_order" in data:
        order = data["qa_fallback_order"]
        if not isinstance(order, list) or not all(isinstance(item, str) and item.strip() for item in order):
            raise ValueError(f"{source}: qa_fallback_order must be a list of non-empty strings")
    forbidden_aliases = _normalize_forbidden_aliases(data.get("forbidden_opaque_aliases"), source=source)
    model_effort_caps = _normalize_model_effort_caps(data.get("model_effort_caps"), source=source)
    runtimes = data.get("runtimes")
    if not isinstance(runtimes, dict) or not runtimes:
        raise ValueError(f"{source}: runtime_profiles must define a non-empty runtimes mapping")
    for rname, rcfg in runtimes.items():
        _validate_runtime_entry(
            rname,
            rcfg,
            source=source,
            forbidden_aliases=forbidden_aliases,
            model_effort_caps=model_effort_caps,
        )
    return data


def _read_profile_json(root_dir, rel_path, *, fallback=False):
    try:
        if fallback:
            target = Path(root_dir) / rel_path
            if target.is_symlink() or is_junction(target):
                raise ValueError("symlink or junction rejected")
            return strict_json_loads(target.read_text(encoding="utf-8-sig"))
        return read_json(root_dir, rel_path)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{rel_path}: invalid JSON") from exc
    except ValueError as exc:
        raise ValueError(f"{rel_path}: {exc}") from exc


def load_runtime_profiles(root=None, *, include_local=None):
    if include_local is None:
        include_local = os.environ.get("WORKBENCH_PORTABLE_CI") != "1"
    base_dir = Path(root) if root is not None else _default_core_root()
    cfg_dir = detect_layout(base_dir).config_dir
    profile_rel = f"{cfg_dir}/runtime_profiles.json"
    used_fallback = False
    if (base_dir / profile_rel).is_file():
        profile_root = base_dir
    else:
        profile_root = _default_core_root()
        profile_rel = f"{detect_layout(profile_root).config_dir}/runtime_profiles.json"
        used_fallback = True
    data = _read_profile_json(profile_root, profile_rel, fallback=used_fallback)
    validate_runtime_profiles(strict_json_loads(json.dumps(data)), source=profile_rel)
    runtimes = {name: dict(cfg) for name, cfg in data["runtimes"].items()}
    if include_local:
        local_candidates = []
        primary_local_rel = f"{Path(profile_rel).parent.as_posix()}/runtime_profiles.local.json"
        if (profile_root / primary_local_rel).is_file():
            local_candidates.append((profile_root, primary_local_rel, used_fallback))
        workspace_local_rel = f"{cfg_dir}/runtime_profiles.local.json"
        if (base_dir / workspace_local_rel).is_file():
            ws_norm = os.path.normcase(os.path.abspath(str(base_dir / workspace_local_rel)))
            if all(os.path.normcase(os.path.abspath(str(r / rel))) != ws_norm for r, rel, _ in local_candidates):
                local_candidates.append((base_dir, workspace_local_rel, False))
        for local_root, local_rel, is_fb in local_candidates:
            override = _read_profile_json(local_root, local_rel, fallback=is_fb)
            if not isinstance(override, dict):
                raise ValueError(f"{local_rel}: runtime_profiles override must be a JSON object")
            if "schema_version" in override and (
                type(override["schema_version"]) is not int or override["schema_version"] != 1
            ):
                raise ValueError(f"{local_rel}: runtime_profiles.local.json schema_version must be 1")
            if "qa_fallback_order" in override:
                order = override["qa_fallback_order"]
                if not isinstance(order, list) or not all(isinstance(item, str) and item.strip() for item in order):
                    raise ValueError(f"{local_rel}: qa_fallback_order must be a list of non-empty strings")
                data["qa_fallback_order"] = list(order)
            if "forbidden_opaque_aliases" in override:
                local_aliases = list(_normalize_forbidden_aliases(override["forbidden_opaque_aliases"], source=local_rel))
                if used_fallback or detect_layout(profile_root).mode == "core":
                    base_aliases = list(_normalize_forbidden_aliases(data.get("forbidden_opaque_aliases"), source=profile_rel))
                    merged_aliases = list(dict.fromkeys([*base_aliases, *local_aliases]))
                    data["forbidden_opaque_aliases"] = merged_aliases
                else:
                    data["forbidden_opaque_aliases"] = local_aliases
            if "model_effort_caps" in override:
                local_caps = _normalize_model_effort_caps(override["model_effort_caps"], source=local_rel)
                if used_fallback or detect_layout(profile_root).mode == "core":
                    base_caps = _normalize_model_effort_caps(data.get("model_effort_caps"), source=profile_rel)
                    merged_caps = {k: list(v) for k, v in base_caps.items()}
                    for pat, allowed_efforts in local_caps.items():
                        if pat in base_caps:
                            narrowed = [e for e in allowed_efforts if e in base_caps[pat]]
                            if not narrowed:
                                raise ValueError(
                                    f"{local_rel}: Core local override cannot empty model_effort_caps[{pat!r}]"
                                )
                            merged_caps[pat] = narrowed
                        else:
                            merged_caps[pat] = list(allowed_efforts)
                    data["model_effort_caps"] = merged_caps
                else:
                    data["model_effort_caps"] = {k: list(v) for k, v in local_caps.items()}
            effective_aliases = _normalize_forbidden_aliases(data.get("forbidden_opaque_aliases"), source=local_rel)
            effective_caps = _normalize_model_effort_caps(data.get("model_effort_caps"), source=local_rel)
            if "runtimes" in override:
                override_runtimes = override["runtimes"]
                if not isinstance(override_runtimes, dict):
                    raise ValueError(f"{local_rel}: 'runtimes' must be a JSON object")
                for rname, rcfg in override_runtimes.items():
                    if not isinstance(rname, str) or not rname.strip() or not isinstance(rcfg, dict):
                        raise ValueError(f"{local_rel}: invalid local runtime profile override")
                    merged_cfg = dict(runtimes.get(rname, {}))
                    merged_cfg.update(rcfg)
                    _validate_runtime_entry(
                        rname,
                        merged_cfg,
                        source=local_rel,
                        forbidden_aliases=effective_aliases,
                        model_effort_caps=effective_caps,
                    )
                    runtimes[rname] = merged_cfg
    data["runtimes"] = runtimes
    return validate_runtime_profiles(data, source=profile_rel)


_SAFE_ENV = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "HOME",
    "TEMP", "TMP", "TMPDIR", "OS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    "NUMBER_OF_PROCESSORS", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "PUBLIC", "ALLUSERSPROFILE", "SESSIONNAME", "USERNAME", "USERDOMAIN",
    "USERDNSDOMAIN", "LOGONSERVER", "COMPUTERNAME",
    "LANG", "TERM", "NO_COLOR", "CI", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "XDG_CACHE_HOME", "XDG_STATE_HOME", "CODEX_HOME", "ANTIGRAVITY_HOME",
    "GEMINI_CLI_HOME", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS", "CLAUDE_CONFIG_DIR",
    "PYTHONUTF8", "PYTHONIOENCODING",
    "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "VIRTUAL_ENV", "CONDA_PREFIX",
    "CARGO_HOME", "RUSTUP_HOME", "GOPATH", "GOROOT", "NVM_DIR", "FNM_DIR",
    "VOLTA_HOME", "PNPM_HOME", "BUN_INSTALL", "OPENCODE_CONFIG_DIR",
    "OPENCODE_HOME", "SSH_AUTH_SOCK",
})
_PROXY_ENV_KEYS = frozenset({"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY"})


def _is_credential_free_proxy(name, value):
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or any(ord(ch) < 32 for ch in text):
        return False
    if name.upper() == "NO_PROXY":
        return "@" not in text
    candidate = text if "://" in text else f"http://{text}"
    try:
        parsed = urlsplit(candidate)
        _ = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme.casefold() in {"http", "https", "socks4", "socks4a", "socks5", "socks5h"}
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and "@" not in (parsed.netloc or "")
        and not parsed.query
        and not parsed.fragment
        and parsed.path in {"", "/"}
    )


def _safe_runtime_environment():
    # Allow only known non-secret OS/configuration/toolchain paths plus credential-free proxy vars.
    env = {
        name: value for name, value in os.environ.items()
        if (
            name.upper() in _SAFE_ENV
            or name.upper().startswith("LC_")
            or (name.upper() in _PROXY_ENV_KEYS and _is_credential_free_proxy(name, value))
        )
    }
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    return env


@dataclass(frozen=True)
class RuntimeResult:
    returncode: int
    stdout: str = field(repr=False)
    stderr: str = field(repr=False)


def classify_runtime_failure(outcome):
    """Classify runtime execution failures for deterministic fallback routing."""
    if isinstance(outcome, TimeoutError):
        return "TIMEOUT"
    if isinstance(outcome, FileNotFoundError):
        return "NOT_INSTALLED"
    if isinstance(outcome, BaseException):
        text = str(outcome)
        rc = None
    elif isinstance(outcome, RuntimeResult):
        if outcome.returncode == 0:
            return "AVAILABLE"
        rc = outcome.returncode
        text = f"{outcome.stderr}\n{outcome.stdout}"
    else:
        rc = None
        text = str(outcome or "")

    if _NOT_INSTALLED_RE.search(text):
        return "NOT_INSTALLED"
    if _QUOTA_ERROR_RE.search(text):
        return "QUOTA_EXHAUSTED"
    if _AUTH_ERROR_RE.search(text):
        return "AUTH_EXPIRED"
    if rc == 0:
        return "AVAILABLE"
    return "EXECUTION_ERROR"


_SUBAGENT_CAPABLE_HOSTS = frozenset({
    "antigravity", "claude-code", "codex", "opencode", "vscode", "cursor",
})
_READ_ONLY_QA_RUNTIMES = frozenset({"codex", "claude-code"})


def resolve_qa_runtime(root=None, *, preferred_chain=("codex", "claude-code"),
                       unavailable=None, which_fn=None, os_name=None, include_local=None,
                       active_host=None, active_host_source=None):
    """Resolve the highest-priority read-only-capable external QA CLI or fall back cleanly."""
    if include_local is None:
        include_local = os.environ.get("WORKBENCH_PORTABLE_CI") != "1"
    target_os = os_name or os.name
    if which_fn is not None:
        finder = which_fn
    elif target_os == os.name:
        ws_root = Path(root).resolve(strict=True) if root is not None else _default_core_root()
        def finder(exe_name):
            try:
                return _resolve_external_executable(exe_name, workspace=ws_root)
            except (OSError, ValueError):
                return None
    else:
        finder = shutil.which
    profiles = load_runtime_profiles(root, include_local=include_local).get("runtimes", {})
    blocked = {k.casefold(): v for k, v in (unavailable or {}).items()}
    exe_key = "executable_nt" if target_os == "nt" else "executable_posix"

    known_host = (
        active_host.strip().casefold()
        if isinstance(active_host, str) and active_host.strip() and active_host_source != "LEGACY_FALLBACK_UNSPECIFIED"
        else None
    )
    ordered_chain = list(preferred_chain)
    if known_host is not None:
        different = [name for name in ordered_chain if name.casefold() != known_host]
        same = [name for name in ordered_chain if name.casefold() == known_host]
        ordered_chain = different + same

    attempted = []
    for name in ordered_chain:
        cfg = profiles.get(name, {})
        exe = cfg.get(exe_key) or name
        if name.casefold() not in _READ_ONLY_QA_RUNTIMES:
            attempted.append({
                "runtime": name,
                "executable": exe,
                "status": "UNSUPPORTED_READ_ONLY",
            })
            continue
        if name.casefold() in blocked:
            attempted.append({
                "runtime": name,
                "executable": exe,
                "status": blocked[name.casefold()],
            })
            continue
        resolved = finder(exe)
        if resolved:
            attempted.append({"runtime": name, "executable": resolved, "status": "AVAILABLE"})
            is_same_host = known_host is not None and name.casefold() == known_host
            return {
                "selected": name,
                "executable": resolved,
                "provenance": "SAME_HOST_CLI_CANDIDATE" if is_same_host else "EXTERNAL_CLI_CANDIDATE",
                "mode": "SAME_HOST_CLI" if is_same_host else "EXTERNAL_CLI",
                "evidence_status": "PLANNED_FROM_EXECUTABLE_PRESENCE",
                "active_host": known_host,
                "attempted": attempted,
            }
        attempted.append({"runtime": name, "executable": exe, "status": "NOT_INSTALLED"})

    if known_host is not None and known_host in _SUBAGENT_CAPABLE_HOSTS:
        return {
            "selected": f"{known_host}-blind-subagent",
            "executable": None,
            "provenance": "FRESH_CONTEXT_SAME_HOST",
            "mode": "BLIND_SUBAGENT_FALLBACK",
            "evidence_status": "PLANNED_FROM_EXECUTABLE_PRESENCE",
            "active_host": known_host,
            "attempted": attempted,
        }

    return {
        "selected": "manual-fresh-session-review",
        "executable": None,
        "provenance": "MANUAL_FRESH_CONTEXT_REQUIRED",
        "mode": "MANUAL_REVIEW_FALLBACK",
        "evidence_status": "PLANNED_FROM_EXECUTABLE_PRESENCE",
        "active_host": known_host,
        "attempted": attempted,
    }


_IO_REPARSE_TAG_APPEXECLINK = getattr(stat, "IO_REPARSE_TAG_APPEXECLINK", 0x8000001B)


def _is_windows_app_exec_stub(path, linfo):
    if not _is_windows():
        return False
    attrs = getattr(linfo, "st_file_attributes", 0)
    if not (attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return False
    if getattr(linfo, "st_reparse_tag", 0) == _IO_REPARSE_TAG_APPEXECLINK:
        return True
    return linfo.st_size == 0 and "windowsapps" in str(path).casefold()


def _resolve_external_executable(executable, *, workspace, raw_workspace=None):
    """Resolve an executable from trusted PATH or absolute path and keep it outside workspace."""
    workspace = Path(workspace)
    raw_ws = Path(os.path.normpath(str(raw_workspace or workspace)))
    requested = Path(executable)

    def _in_ws(p):
        norm = Path(os.path.normpath(str(p)))
        return any(norm == root or norm.is_relative_to(root) for root in (workspace, raw_ws))

    def _validate_candidate(candidate, *, allow_stub_skip=False):
        if _in_ws(candidate):
            raise ValueError("native runtime binary must be a regular file outside the workspace")
        try:
            linfo = candidate.lstat()
        except FileNotFoundError:
            raise ValueError("native runtime binary does not exist") from None
        if allow_stub_skip and _is_windows_app_exec_stub(candidate, linfo):
            return None
        try:
            resolved = candidate.resolve(strict=True)
        except (FileNotFoundError, OSError, RuntimeError):
            raise ValueError("native runtime binary does not exist") from None
        if not resolved.is_absolute() or _in_ws(resolved):
            raise ValueError("native runtime binary must be a regular file outside the workspace")
        try:
            rinfo = resolved.lstat()
        except OSError:
            raise ValueError("native runtime binary does not exist") from None
        if not stat.S_ISREG(rinfo.st_mode):
            raise ValueError("native runtime binary must be a regular file outside the workspace")
        if _is_windows():
            if _is_windows_app_exec_stub(resolved, rinfo):
                if allow_stub_skip:
                    return None
                raise ValueError("Windows Store app execution alias stub is not a runnable runtime binary")
            if resolved.suffix.lower() not in {".exe", ".cmd"}:
                raise ValueError("Windows runtime requires a native .exe or trusted .cmd")
        elif not os.access(resolved, os.X_OK):
            raise ValueError("POSIX runtime binary must be executable")
        return str(resolved)

    if requested.is_absolute():
        return _validate_candidate(requested, allow_stub_skip=False)

    if requested.name != executable:
        raise ValueError("runtime executable must be a name or an absolute binary path")
    last_error = None
    for entry in os.get_exec_path():
        directory = Path(entry)
        if not directory.is_absolute():
            continue
        found = shutil.which(str(directory / executable))
        if not found:
            continue
        cand = Path(found)
        if _in_ws(cand):
            raise ValueError("native runtime binary must be a regular file outside the workspace")
        try:
            validated = _validate_candidate(cand, allow_stub_skip=True)
        except ValueError as exc:
            if "outside the workspace" in str(exc):
                raise
            last_error = exc
            continue
        if validated is not None:
            return validated
        last_error = ValueError("Windows Store app execution alias stub skipped on PATH")
    if last_error is not None:
        raise last_error
    raise ValueError("native runtime binary was not found on trusted PATH entries")


def _terminate_process_tree(proc):
    # Always attempt group/tree termination even if direct parent already exited
    # while a grandchild still holds stdout/stderr pipes open.
    if os.name == "nt":
        try:
            subprocess.run(
                [_windows_system32_exe("taskkill.exe"), "/F", "/T", "/PID", str(proc.pid)],
                env=_safe_runtime_environment(),
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def _run_bounded_subprocess(exec_args, *, cwd, stdin, env, timeout, on_line=None, terminate_fn=None):
    """Run a subprocess with process-group isolation and non-blocking pipe cleanup on timeout."""
    killer = terminate_fn or _terminate_process_tree
    deadline = time.monotonic() + timeout
    popen_kwargs = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True
    stdin_arg = subprocess.PIPE if stdin is not None else subprocess.DEVNULL
    proc = subprocess.Popen(
        exec_args,
        cwd=cwd,
        shell=False,
        stdin=stdin_arg,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        **popen_kwargs,
    )
    out_chunks, err_chunks = [], []
    callback_errors = []

    def feed_stdin():
        try:
            if stdin:
                proc.stdin.write(stdin)
        except (BrokenPipeError, OSError):
            pass
        finally:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass

    def drain(stream_obj, channel, sink):
        try:
            for line in stream_obj:
                sink.append(line)
                if on_line is not None and not callback_errors:
                    try:
                        on_line(channel, line)
                    except BaseException as exc:
                        callback_errors.append(exc)
                        killer(proc)
                        break
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream_obj.close()
            except OSError:
                pass

    t_in = threading.Thread(target=feed_stdin, daemon=True) if stdin is not None else None
    t_out = threading.Thread(target=drain, args=(proc.stdout, "stdout", out_chunks), daemon=True)
    t_err = threading.Thread(target=drain, args=(proc.stderr, "stderr", err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    if t_in is not None:
        t_in.start()
    active_pairs = tuple(p for p in ((t_in, proc.stdin), (t_out, proc.stdout), (t_err, proc.stderr)) if p[0] is not None)
    try:
        proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        for thread, _ in active_pairs:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(exec_args, timeout)
            thread.join(timeout=remaining)
            if thread.is_alive():
                raise subprocess.TimeoutExpired(exec_args, timeout)
    except subprocess.TimeoutExpired:
        killer(proc)
        try:
            proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
        # Join before closing so we never block the main thread on CPython BufferedReader's
        # internal C lock when an orphaned Windows grandchild still holds the pipe open.
        for thread, stream_obj in active_pairs:
            thread.join(timeout=0.2)
            if not thread.is_alive() and stream_obj is not None:
                try:
                    stream_obj.close()
                except OSError:
                    pass
        raise TimeoutError("native runtime exceeded the configured timeout") from None
    if callback_errors:
        killer(proc)
        for thread, stream_obj in active_pairs:
            thread.join(timeout=0.2)
            if not thread.is_alive() and stream_obj is not None:
                try:
                    stream_obj.close()
                except OSError:
                    pass
        raise callback_errors[0]
    return RuntimeResult(proc.returncode, "".join(out_chunks), "".join(err_chunks))


class _RuntimeAdapter:
    profile_key = ""
    default_effort = "high"

    def __init__(self, workspace, *, executable=None, timeout=None, model=None, effort=None, profile_root=None):
        workspace = Path(workspace)
        if not workspace.is_absolute() or not workspace.is_dir():
            raise ValueError("expected an absolute approved workspace without symlinks or junctions")
        if _is_windows():
            if any(part.is_symlink() or is_junction(part) for part in (workspace, *workspace.parents)):
                raise ValueError("expected an absolute approved workspace without symlinks or junctions")
        else:
            # On POSIX, OS temp/home mounts (e.g., macOS /var -> /private/var) may traverse
            # an OS symlink above the workspace, while the workspace itself must not be a symlink.
            if workspace.is_symlink():
                raise ValueError("expected an absolute approved workspace without symlinks or junctions")
        self._raw_workspace = Path(os.path.normpath(str(workspace)))
        self.workspace = workspace.resolve(strict=True)
        profiles = load_runtime_profiles(profile_root or self.workspace)
        forbidden_aliases = profiles.get("forbidden_opaque_aliases", ())
        model_effort_caps = profiles.get("model_effort_caps", {})
        cfg = profiles.get("runtimes", {}).get(self.profile_key, {})
        default_exe = cfg.get("executable_nt" if _is_windows() else "executable_posix") or self.default_executable
        self.executable = os.fspath(executable) if executable is not None else default_exe
        if not self.executable or self.executable.startswith("-") or "\0" in self.executable:
            raise ValueError("invalid executable")
        resolved_timeout = cfg.get("timeout", 120) if timeout is None else timeout
        if type(resolved_timeout) not in (int, float) or not 0 < resolved_timeout <= 600:
            raise ValueError("runtime timeout must be greater than 0 and at most 600 seconds")
        self.timeout = resolved_timeout
        self.model = _validate_model_value(
            cfg.get("model") if model is None else model,
            context=self.profile_key or "adapter",
            forbidden_aliases=forbidden_aliases,
        )
        raw_effort = effort if effort is not None else cfg.get("effort") or cfg.get("reasoning_effort") or self.default_effort
        self.effort = _validate_effort_for_model(
            self.model,
            raw_effort,
            context=self.profile_key or "adapter",
            model_effort_caps=model_effort_caps,
        )

    def _is_path_inside_workspace(self, candidate):
        norm = Path(os.path.normpath(str(candidate)))
        roots = (self.workspace, self._raw_workspace)
        return any(norm == root or norm.is_relative_to(root) for root in roots)

    def _workspace_projects_dir(self):
        return detect_layout(self.workspace).projects_dir

    def _authorize(self, write, approved, *, contract=None, gate=None, workspace_rel=None):
        if type(write) is not bool or type(approved) is not bool:
            raise ValueError("runtime approval flags must be booleans")
        if contract is not None:
            if not isinstance(contract, Job) or not isinstance(workspace_rel, str):
                raise ValueError("runtime JOB scope requires a valid Job and workspace-relative path")
            if not contract.allows(workspace_rel, write=write, gate=gate if write else None):
                raise ValueError("runtime working scope is outside the JOB allowlist or approval gate")
        if write:
            if not approved or not isinstance(contract, Job) or not gate or not workspace_rel:
                raise ValueError("runtime writes require explicit approval, JOB scope and a gate")
            parts = workspace_rel.replace("\\", "/").split("/")
            projects_dir = self._workspace_projects_dir()
            if (contract.project.casefold() == "project-workbench" or len(parts) < 5
                    or parts[0].casefold() != projects_dir.casefold()
                    or parts[1].casefold() != contract.project.casefold()
                    or [part.casefold() for part in parts[2:4]] != ["work", "staging"]
                    or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", parts[4], re.I)):
                raise ValueError("runtime write workspace must be inside this JOB project's task-specific staging directory")

    def _working_directory(self, cwd):
        path = Path(cwd)
        if not path.is_absolute():
            raise ValueError("runtime cwd must be absolute")
        if path.is_symlink():
            raise ValueError("runtime cwd must not be a symlink")
        try:
            rel = path.relative_to(self.workspace)
        except ValueError:
            try:
                rel = Path(os.path.normpath(str(path))).relative_to(self._raw_workspace)
            except ValueError as exc:
                raise ValueError("runtime cwd is outside the approved workspace") from exc
        target = self.workspace if rel == Path(".") else confined(self.workspace, rel.as_posix())
        if not target.is_dir():
            raise ValueError("runtime cwd must be a directory")
        return target

    def _binary(self):
        return _resolve_external_executable(
            self.executable,
            workspace=self.workspace,
            raw_workspace=self._raw_workspace,
        )

    @staticmethod
    def _terminate_process_tree(proc):
        _terminate_process_tree(proc)

    def _run_streaming(self, exec_args, target, stdin, env, on_line):
        return _run_bounded_subprocess(
            exec_args,
            cwd=target,
            stdin=stdin,
            env=env,
            timeout=self.timeout,
            on_line=on_line,
            terminate_fn=self._terminate_process_tree,
        )

    def run(self, prompt, *, cwd, write=False, approved=False, contract=None, gate=None,
            workspace_rel=None, write_guard=None, stream=False, on_line=None):
        if not isinstance(contract, Job) or not isinstance(workspace_rel, str) or not workspace_rel:
            raise ValueError("every runtime invocation requires an explicit JOB and workspace scope")
        command = self.build_command(write=write, approved=approved, contract=contract,
                                     gate=gate, workspace_rel=workspace_rel)
        if not contract.allows(workspace_rel):
            raise ValueError("runtime read scope is outside the JOB allowlist")
        target = self._working_directory(cwd)
        if contract is not None:
            actual_rel = target.relative_to(self.workspace).as_posix()
            if not within(actual_rel, [workspace_rel]):
                raise ValueError("runtime cwd is outside the JOB-declared workspace scope")
            parts = workspace_rel.replace("\\", "/").split("/")
            projects_cf = self._workspace_projects_dir().casefold()
            if (parts[0].casefold() == projects_cf
                    and (len(parts) < 2 or contract.project.casefold() == "project-workbench"
                         or parts[1].casefold() != contract.project.casefold())):
                raise ValueError("runtime workspace branch does not match the JOB project")
            if not contract.allows(actual_rel, write=write, gate=gate if write else None):
                raise ValueError("runtime cwd is outside the JOB read/write allowlist")
        if not isinstance(prompt, str) or not prompt.strip() or "\0" in prompt:
            raise ValueError("expected a non-empty text prompt")
        command[0] = self._binary()
        args, stdin = self._prompt(command, prompt)
        exec_args = _prepare_execution_args(args[0], args)
        env = _safe_runtime_environment()

        def execute():
            callback = on_line if (stream or on_line is not None) else None
            return self._run_streaming(exec_args, target, stdin, env, callback)

        if write:
            from .orchestration import TaskStoreWriterGuard
            if not isinstance(write_guard, TaskStoreWriterGuard):
                raise ValueError("runtime writes require the exact TaskStore.writer() guard")
            parts = workspace_rel.replace("\\", "/").split("/")
            guard_store = write_guard.store
            if (guard_store.project_id.casefold() != contract.project.casefold()
                    or os.path.normcase(str(guard_store.factory.root)) != os.path.normcase(str(self.workspace))
                    or write_guard.work_id.casefold() != parts[4].casefold()):
                raise ValueError("TaskStore writer guard project, root or task does not match the runtime JOB scope")
            with write_guard as lease_paths:
                if contract.intent.strip().upper() in {"W3_BUILD", "BUILD_W3"}:
                    guard_store.factory.verify_plan_lock(guard_store.project_id)
                projects_cf = self._workspace_projects_dir().casefold()
                branch_scope = "/".join(parts[2:]) if parts[0].casefold() == projects_cf else workspace_rel
                if (not isinstance(lease_paths, (tuple, list)) or not lease_paths
                        or not all(within(path, [branch_scope]) for path in lease_paths)):
                    raise ValueError("every TaskStore writer lease path must stay inside the runtime workspace")
                return execute()
        if write_guard is not None:
            raise ValueError("read-only runtime calls must not carry a writer guard")
        return execute()


class CodexCLIAdapter(_RuntimeAdapter):
    profile_key = "codex"
    default_executable = "codex.cmd" if os.name == "nt" else "codex"

    def build_command(self, *, write=False, approved=False, contract=None, gate=None, workspace_rel=None):
        self._authorize(write, approved, contract=contract, gate=gate, workspace_rel=workspace_rel)
        model_args = ["--model", self.model] if self.model else []
        effort_args = ["-c", f"model_reasoning_effort={self.effort}"] if self.effort else []
        return [self.executable, "exec", "--skip-git-repo-check", "--sandbox",
                "workspace-write" if write else "read-only",
                *model_args, *effort_args, "-"]

    def _prompt(self, command, prompt):
        return command, prompt


class AntigravityCLIAdapter(_RuntimeAdapter):
    profile_key = "antigravity"
    default_executable = "agy.exe" if os.name == "nt" else "agy"

    def __init__(self, workspace, *, executable=None, timeout=None, model=None, effort=None, profile_root=None):
        super().__init__(
            workspace,
            executable=executable,
            timeout=timeout,
            model=model,
            effort=effort,
            profile_root=profile_root,
        )
        if _is_windows() and Path(self.executable).suffix.lower() in {".cmd", ".bat"}:
            raise ValueError(
                "AntigravityCLIAdapter requires a native .exe binary on Windows "
                "(multiline argv prompts cannot safely traverse .cmd/.bat wrappers)"
            )

    def _binary(self):
        resolved = super()._binary()
        if _is_windows() and Path(resolved).suffix.lower() in {".cmd", ".bat"}:
            raise ValueError(
                "AntigravityCLIAdapter requires a native .exe binary on Windows "
                "(multiline argv prompts cannot safely traverse .cmd/.bat wrappers)"
            )
        return resolved

    def build_command(self, *, write=False, approved=False, contract=None, gate=None, workspace_rel=None):
        self._authorize(write, approved, contract=contract, gate=gate, workspace_rel=workspace_rel)
        model_args = ["--model", self.model] if self.model else []
        effort_args = ["--effort", self.effort] if self.effort else []
        return [self.executable, "--sandbox", "--mode", "accept-edits" if write else "plan",
                *model_args, *effort_args, "--print"]

    def _prompt(self, command, prompt):
        # Keep the first argument non-option-like and avoid Windows CreateProcess
        # command-line limits; Codex receives its prompt through stdin instead.
        bounded = "Task request:\n" + prompt
        if len(bounded.encode("utf-16-le")) // 2 > 20_000:
            raise ValueError("Antigravity prompt exceeds the safe Windows command-line budget")
        return [*command, bounded], ""


class ClaudeCodeCLIAdapter(_RuntimeAdapter):
    """Bounded adapter for non-interactive Claude Code CLI (claude --print)."""

    profile_key = "claude-code"
    default_executable = "claude.cmd" if os.name == "nt" else "claude"
    default_effort = None

    def build_command(self, *, write=False, approved=False, contract=None, gate=None, workspace_rel=None):
        self._authorize(write, approved, contract=contract, gate=gate, workspace_rel=workspace_rel)
        model_args = ["--model", self.model] if self.model else []
        effort_args = ["--effort", self.effort] if self.effort else []
        return [
            self.executable, "--print", "--permission-mode",
            "acceptEdits" if write else "plan",
            "--no-session-persistence",
            *model_args, *effort_args,
        ]

    def _prompt(self, command, prompt):
        return command, prompt


class OpenCodeCLIAdapter(_RuntimeAdapter):
    """Bounded adapter for non-interactive OpenCode CLI (opencode run --archived)."""

    profile_key = "opencode"
    default_executable = "opencode.cmd" if os.name == "nt" else "opencode"
    default_effort = None

    def build_command(self, *, write=False, approved=False, contract=None, gate=None, workspace_rel=None):
        self._authorize(write, approved, contract=contract, gate=gate, workspace_rel=workspace_rel)
        if not write:
            raise ValueError(
                "OpenCodeCLIAdapter cannot enforce read-only sandbox via CLI flags; use codex or claude-code for read-only runs"
            )
        model_args = ["--model", self.model] if self.model else []
        return [self.executable, "run", "--archived", *model_args]

    def _prompt(self, command, prompt):
        return command, prompt

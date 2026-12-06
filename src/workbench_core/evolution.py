"""Opt-out Living Evolution Radar: zero-network status, dual watermarks, and bounded decision ledger."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from .layout import detect_layout
from .ledger import _lock
from .paths import (
    HEX,
    atomic_replace_with_retry,
    digest,
    is_junction,
    json_bytes,
    read_json,
    relative,
    safe_path,
    stable_read,
    strict_json_loads,
    within,
)

USER_PREFERENCES_NAME = "user_preferences.local.json"
EVOLUTION_STATE_NAME = "evolution_state.local.json"
MAX_FILE_DIFF_BYTES = 8192
MAX_WORKSPACE_DIFF_BYTES = 32768
MAX_LEDGER_LINES = 150
ROLLOVER_LINE_THRESHOLD = 130
ROLLOVER_CYCLE_AGE = 2
SIGNAL_FILES = (
    "_project/state.md",
    "_project/registers/lessons.md",
    "_project/registers/changes.md",
    "CHANGELOG.md",
)
OPTIONAL_METADATA_FILES = ("_project/pdp.json",)
VALID_DECISIONS = frozenset({"ADOPTED", "DEFERRED", "DECLINED"})
_NOISE_DIRS = frozenset({"qa", ".git", "node_modules", ".venv", "venv", "__pycache__"})
_PROJECTION_HEADER_RE = re.compile(
    r"^# GENERATED FROM DECISION_LEDGER\.json sha256=([0-9a-f]{64}) body_sha256=([0-9a-f]{64})\r?$"
)
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
_SECRET_REDACT_RE = re.compile(
    r"gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
)
_PEM_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_PEM_END_RE = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")
_HOME_REDACT_RE = re.compile(
    r"(?:[A-Za-z]:[/\\]Users[/\\][^/\\\s\"'`<>]+|/(?:Users|home)/[^/\s\"'`<>]+)"
)
EVOLUTION_LOCK_NAME = "evolution_radar.local.lock"


@contextmanager
def file_lock(lock_path):
    """Acquire an inter-process lock on a regular non-symlink lock file."""
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or is_junction(path):
        raise ValueError(f"unsafe evolution lock path: {path}")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, "a+b", buffering=0) as stream:
            fd = None
            with _lock(stream):
                yield stream
    finally:
        if fd is not None:
            os.close(fd)


def _validate_project_child_name(name):
    if not isinstance(name, str):
        raise ValueError(f"invalid workspace project name: {name!r}")
    clean = name.strip()
    if (
        not clean
        or clean in {".", ".."}
        or "/" in clean
        or "\\" in clean
        or ":" in clean
        or "\0" in clean
        or Path(clean).is_absolute()
        or Path(clean).name != clean
    ):
        raise ValueError(f"workspace project must be a direct child directory name: {name!r}")
    return clean


def _default_evolution_block():
    return {
        "enabled": True,
        "cadence_days": 30,
        "last_scan_at": None,
        "snooze_until": None,
    }


def _default_preferences():
    return {
        "schema_version": 1,
        "evolution_radar": _default_evolution_block(),
    }


def _parse_utc(value, *, label="timestamp"):
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
    else:
        raise ValueError(f"invalid ISO-8601 {label}: {value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso_utc(dt):
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_user_preferences_data(data):
    """Validate user_preferences.local.json payload; raise ValueError on corruption."""
    if not isinstance(data, dict):
        raise ValueError("user_preferences.local.json must be a JSON object")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("user_preferences.local.json schema_version must be 1")
    block = data.get("evolution_radar")
    if block is None:
        return {**data, "evolution_radar": _default_evolution_block()}
    if not isinstance(block, dict):
        raise ValueError("user_preferences.local.json evolution_radar must be an object")
    enabled = block.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError("evolution_radar.enabled must be a boolean")
    cadence = block.get("cadence_days", 30)
    if type(cadence) is not int or not (1 <= cadence <= 365):
        raise ValueError("evolution_radar.cadence_days must be an integer between 1 and 365")
    last_scan_at = block.get("last_scan_at")
    if last_scan_at is not None:
        _parse_utc(last_scan_at, label="last_scan_at")
    snooze_until = block.get("snooze_until")
    if snooze_until is not None:
        _parse_utc(snooze_until, label="snooze_until")
    return {
        **data,
        "evolution_radar": {
            "enabled": enabled,
            "cadence_days": cadence,
            "last_scan_at": last_scan_at,
            "snooze_until": snooze_until,
        },
    }


def validate_evolution_state_data(data):
    """Validate evolution_state.local.json payload; raise ValueError on corruption."""
    if not isinstance(data, dict):
        raise ValueError("evolution_state.local.json must be a JSON object")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("evolution_state.local.json schema_version must be 1")
    top_seq = data.get("watermark_seq")
    if top_seq is not None and (type(top_seq) is not int or top_seq < 0):
        raise ValueError("invalid evolution_state watermark_seq")
    workspaces = data.get("workspaces")
    if not isinstance(workspaces, dict):
        raise ValueError("evolution_state.local.json workspaces must be an object")
    for pid, entry in workspaces.items():
        if not isinstance(pid, str) or not pid or not isinstance(entry, dict):
            raise ValueError(f"invalid evolution_state workspace entry: {pid!r}")
        mode = entry.get("mode")
        if mode not in {"git", "non_git"}:
            raise ValueError(f"invalid evolution_state mode for {pid!r}: {mode!r}")
        if entry.get("last_git_head") is not None and not isinstance(entry["last_git_head"], str):
            raise ValueError(f"invalid last_git_head for {pid!r}")
        if entry.get("capsule_sha256") is not None and (
            not isinstance(entry["capsule_sha256"], str) or not HEX.fullmatch(entry["capsule_sha256"])
        ):
            raise ValueError(f"invalid capsule_sha256 for {pid!r}")
        files_map = entry.get("files")
        if files_map is not None and not isinstance(files_map, dict):
            raise ValueError(f"invalid files map for {pid!r}")
        wm_seq = entry.get("watermark_cycle_seq")
        if wm_seq is not None and (type(wm_seq) is not int or wm_seq < 0):
            raise ValueError(f"invalid watermark_cycle_seq for {pid!r}")
    return data


def _check_not_link(path):
    target = Path(path)
    try:
        info = target.lstat()
    except FileNotFoundError:
        return False
    if (
        target.is_symlink()
        or stat.S_ISLNK(info.st_mode)
        or is_junction(target)
        or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    ):
        raise ValueError(f"symlink or junction rejected: {target}")
    return True


def _atomic_write_bytes(root_path, rel_path, content_bytes):
    target = safe_path(root_path, rel_path)
    if target.exists() or target.is_symlink():
        _check_not_link(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Re-verify parent chain after mkdir to prevent symlink races.
    safe_path(root_path, rel_path)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o644)
        atomic_replace_with_retry(tmp_path, target, replace_fn=os.replace)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return target


def _truncate_utf8(text, max_bytes, marker="\n...[TRUNCATED]\n"):
    """Truncate text so its UTF-8 byte length is strictly <= max_bytes (marker included)."""
    if max_bytes <= 0:
        return "", bool(text)
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text, False
    marker_bytes = marker.encode("utf-8")
    if max_bytes <= len(marker_bytes):
        return marker_bytes[:max_bytes].decode("utf-8", errors="ignore"), True
    budget = max_bytes - len(marker_bytes)
    head = raw[:budget].decode("utf-8", errors="ignore")
    return head + marker, True


_BASE64_PEM_BODY_RE = re.compile(r"^[+\- ]?[A-Za-z0-9+/=]{16,}$")


def _scrub_snippet(text):
    """Redact raw secrets (including full or partial multi-line PEM blocks) or personal home paths."""
    redacted = False
    in_pem = False
    cleaned_lines = []
    for line in text.splitlines():
        if _PEM_BEGIN_RE.search(line):
            redacted = True
            cleaned_lines.append("[REDACTED_SECRET]")
            in_pem = not bool(_PEM_END_RE.search(line))
            continue
        if in_pem:
            redacted = True
            cleaned_lines.append("[REDACTED_SECRET]")
            if _PEM_END_RE.search(line):
                in_pem = False
            continue
        if _PEM_END_RE.search(line):
            # Tail of a PEM block whose BEGIN header lay before a diff/offset boundary:
            # retroactively redact contiguous base64 body lines immediately preceding END.
            idx = len(cleaned_lines) - 1
            while idx >= 0 and _BASE64_PEM_BODY_RE.fullmatch(cleaned_lines[idx].strip()):
                cleaned_lines[idx] = "[REDACTED_SECRET]"
                idx -= 1
            redacted = True
            cleaned_lines.append("[REDACTED_SECRET]")
            continue
        out = line
        if _SECRET_REDACT_RE.search(out):
            out = _SECRET_REDACT_RE.sub("[REDACTED_SECRET]", out)
            redacted = True
        if _HOME_REDACT_RE.search(out):
            out = _HOME_REDACT_RE.sub("[REDACTED_HOME_PATH]", out)
            redacted = True
        cleaned_lines.append(out)
    result = "\n".join(cleaned_lines)
    if text.endswith("\n") and result:
        result += "\n"
    return result, redacted


def _layout_config_dir(root_path, layout=None):
    resolved_layout = layout if layout is not None else detect_layout(root_path)
    cfg_dir = getattr(resolved_layout, "config_dir", None)
    if not isinstance(cfg_dir, str) or not cfg_dir:
        return "config" if getattr(resolved_layout, "mode", None) == "oss" else "03_CAPABILITY_ROUTING/config"
    return cfg_dir


def load_user_preferences(root, *, layout=None, portable=False):
    """Load and validate user_preferences.local.json without touching network or disk state."""
    if portable:
        return _default_preferences(), False
    root_path = Path(root)
    cfg_dir = _layout_config_dir(root_path, layout=layout)
    prefs_rel = f"{cfg_dir}/{USER_PREFERENCES_NAME}"
    candidate = root_path / prefs_rel
    try:
        candidate.lstat()
    except OSError:
        return _default_preferences(), False
    resolved_root = root_path.resolve(strict=True)
    data = read_json(resolved_root, prefs_rel)
    return validate_user_preferences_data(data), True


def evolution_status(root, *, layout=None, portable=False, now=None):
    """Compute read-only, zero-network Living Evolution Radar status (<10 ms)."""
    now_dt = _parse_utc(now, label="now") if now is not None else datetime.now(timezone.utc)
    prefs, has_local_file = load_user_preferences(root, layout=layout, portable=portable)
    cfg = prefs["evolution_radar"]
    enabled = cfg["enabled"]
    cadence_days = cfg["cadence_days"]
    last_scan_at = cfg["last_scan_at"]
    snooze_until = cfg["snooze_until"]

    days_since = None
    if last_scan_at is not None:
        last_dt = _parse_utc(last_scan_at, label="last_scan_at")
        days_since = max(0, int((now_dt - last_dt).total_seconds() // 86400))

    if not enabled:
        status = "DISABLED"
    elif snooze_until is not None and _parse_utc(snooze_until, label="snooze_until") > now_dt:
        status = "SNOOZED"
    elif last_scan_at is None:
        status = "DUE"
    else:
        last_dt = _parse_utc(last_scan_at, label="last_scan_at")
        status = "DUE" if (now_dt - last_dt).total_seconds() >= cadence_days * 86400 else "FRESH"

    resolved_layout = layout if layout is not None else detect_layout(root)
    cli_entry = "wb.py" if getattr(resolved_layout, "mode", None) == "oss" else "-m workbench_core"
    reminder = None
    session_prompt = None
    if status == "DUE":
        age_txt = "no prior scan recorded" if days_since is None else f"{days_since}d since last scan (cadence {cadence_days}d)"
        reminder = (
            f"Evolution Radar DUE ({age_txt}): open a separate Evolution session to run "
            f"`python -B {cli_entry} --json evolution-diff` or snooze with `evolution-toggle --snooze-days 14`."
        )
        session_prompt = (
            f"Start an isolated APWU Evolution Radar session: run `python -B {cli_entry} --json evolution-diff`, "
            "review workspace deltas against DECISION_LEDGER.md, and record approved decisions with `evolution-record`."
        )

    return {
        "status": status,
        "enabled": enabled,
        "cadence_days": cadence_days,
        "last_scan_at": last_scan_at,
        "snooze_until": snooze_until,
        "days_since_last_scan": days_since,
        "preferences_present": has_local_file,
        "network_calls": 0,
        "reminder": reminder,
        "session_prompt": session_prompt,
    }


def evolution_toggle(root, *, enabled=None, cadence_days=None, snooze_days=None, now=None):
    """Update git-ignored user_preferences.local.json atomically while preserving unrelated keys."""
    if enabled is None and cadence_days is None and snooze_days is None:
        raise ValueError("evolution-toggle requires at least one of --enable/--disable, --cadence-days, or --snooze-days")
    if enabled is not None and type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")
    if cadence_days is not None and (type(cadence_days) is not int or not (1 <= cadence_days <= 365)):
        raise ValueError("cadence_days must be an integer between 1 and 365")
    if snooze_days is not None and (type(snooze_days) is not int or not (0 <= snooze_days <= 365)):
        raise ValueError("snooze_days must be an integer between 0 and 365")

    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    prefs_rel = f"{layout.config_dir}/{USER_PREFERENCES_NAME}"
    lock_path = safe_path(root_path, f"{layout.config_dir}/{EVOLUTION_LOCK_NAME}")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    now_dt = _parse_utc(now, label="now") if now is not None else datetime.now(timezone.utc)

    with file_lock(lock_path):
        prefs, _ = load_user_preferences(root_path, layout=layout, portable=False)
        block = dict(prefs["evolution_radar"])

        if enabled is not None:
            block["enabled"] = enabled
        if cadence_days is not None:
            block["cadence_days"] = cadence_days
        if snooze_days is not None:
            block["snooze_until"] = None if snooze_days == 0 else _iso_utc(now_dt + timedelta(days=snooze_days))

        updated = {**prefs, "schema_version": 1, "evolution_radar": block}
        validate_user_preferences_data(updated)
        _atomic_write_bytes(root_path, prefs_rel, json_bytes(updated))
        return evolution_status(root_path, layout=layout, portable=False, now=now_dt)


def _load_protected_branches(root_path, layout):
    protected = set()
    for name in ("private_leak_rules.json", "private_leak_rules.local.json"):
        rel = f"{layout.config_dir}/{name}"
        candidate = root_path / rel
        if not candidate.exists() and not candidate.is_symlink():
            continue
        data = read_json(root_path, rel)
        if isinstance(data, dict) and isinstance(data.get("protected_branches"), list):
            for item in data["protected_branches"]:
                if isinstance(item, str) and item.strip():
                    protected.add(item.strip().casefold())
    return protected


def _load_registered_project_ids(root_path, layout):
    ids = set()
    for rel in (layout.branch_registry_path, layout.local_branch_registry_path):
        candidate = root_path / rel
        if not candidate.exists() and not candidate.is_symlink():
            continue
        try:
            data = read_json(root_path, rel)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("projects"), list):
            for entry in data["projects"]:
                if isinstance(entry, dict) and isinstance(entry.get("project_id"), str):
                    ids.add(entry["project_id"])
    return ids


def _load_evolution_state(root_path, layout):
    rel = f"{layout.config_dir}/{EVOLUTION_STATE_NAME}"
    candidate = root_path / rel
    if not candidate.exists() and not candidate.is_symlink():
        return {"schema_version": 1, "workspaces": {}}
    data = read_json(root_path, rel)
    return validate_evolution_state_data(data)


def _run_git(cwd, args, *, timeout=10):
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=cwd,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)


def _read_workspace_signal_meta(ws_dir):
    """Read SHA-256/size metadata for present signal and optional metadata files without following links."""
    files_meta = {}
    for rel in (*SIGNAL_FILES, *OPTIONAL_METADATA_FILES):
        target = ws_dir / rel
        try:
            target.lstat()
        except FileNotFoundError:
            continue
        # Reject symlinks/junctions anywhere inside workspace signal path.
        safe_path(ws_dir, rel)
        if not target.is_file():
            continue
        raw, sha = stable_read(ws_dir, rel)
        files_meta[rel] = {
            "sha256": sha,
            "byte_offset": len(raw),
            "line_count": len(raw.splitlines()),
            "tail_sha256": digest(raw[-min(len(raw), 512):]) if raw else digest(b""),
        }
    capsule_payload = [
        (rel, files_meta[rel]["byte_offset"], files_meta[rel]["sha256"])
        for rel in sorted(files_meta)
    ]
    capsule_sha = digest(json_bytes(capsule_payload))
    return files_meta, capsule_sha


def _git_error_result(mode_label, prev_entry, error_msg, *, last_sha=None, head_sha=None):
    return {
        "mode": mode_label,
        "status": "ERROR",
        "watermark_status": "GIT_ERROR",
        "error": error_msg,
        "last_git_head": last_sha,
        "current_git_head": head_sha,
        "commits": [],
        "total_diff_bytes": 0,
        "truncated": False,
        "files": [],
        "next_watermark": prev_entry if isinstance(prev_entry, dict) and prev_entry else None,
    }


def _extract_git_workspace(ws_dir, prev_entry, *, include_dirty=False):
    mode_label = "git+dirty" if include_dirty else "git"
    last_sha = prev_entry.get("last_git_head") if isinstance(prev_entry, dict) else None
    rc, head_out, err = _run_git(ws_dir, ["rev-parse", "--verify", "HEAD"])
    if rc != 0 or not head_out.strip():
        wt_rc, wt_out, _ = _run_git(ws_dir, ["rev-parse", "--is-inside-work-tree"])
        err_l = (err or "").lower()
        unborn = (
            rc != -1
            and wt_rc == 0
            and wt_out.strip().lower() == "true"
            and any(tok in err_l for tok in ("unknown revision", "needed a single revision", "not a valid object name"))
        )
        if unborn:
            return _extract_non_git_workspace(ws_dir, prev_entry)
        return _git_error_result(
            mode_label,
            prev_entry,
            (err or "").strip() or f"git rev-parse HEAD failed (rc={rc})",
            last_sha=last_sha,
        )
    head_sha = head_out.strip()
    files_meta, capsule_sha = _read_workspace_signal_meta(ws_dir)
    next_watermark = {
        "mode": "git",
        "last_git_head": head_sha,
        "capsule_sha256": capsule_sha,
        "files": files_meta,
    }

    if last_sha == head_sha and not include_dirty:
        return {
            "mode": mode_label,
            "status": "UNCHANGED",
            "watermark_status": "UP_TO_DATE",
            "last_git_head": last_sha,
            "current_git_head": head_sha,
            "commits": [],
            "total_diff_bytes": 0,
            "truncated": False,
            "files": [],
            "next_watermark": next_watermark,
        }

    ws_budget = MAX_WORKSPACE_DIFF_BYTES
    ws_truncated = False
    total_bytes = 0
    watermark_status = "ADVANCE_CLEAN"
    commits = []
    if last_sha is None:
        watermark_status = "INITIAL_BASELINE"
    elif last_sha != head_sha:
        anc_rc, _, anc_err = _run_git(ws_dir, ["merge-base", "--is-ancestor", last_sha, head_sha])
        if anc_rc == -1 or (anc_rc not in (0, 1, 128)):
            return _git_error_result(
                mode_label,
                prev_entry,
                (anc_err or "").strip() or f"git merge-base failed (rc={anc_rc})",
                last_sha=last_sha,
                head_sha=head_sha,
            )
        if anc_rc != 0:
            watermark_status = "WATERMARK_RESET_REBASED"
        else:
            log_rc, log_out, log_err = _run_git(
                ws_dir,
                ["log", "--oneline", "-n", "20", f"{last_sha}..{head_sha}", "--", *SIGNAL_FILES, *OPTIONAL_METADATA_FILES],
            )
            if log_rc != 0:
                return _git_error_result(
                    mode_label,
                    prev_entry,
                    (log_err or "").strip() or f"git log failed (rc={log_rc})",
                    last_sha=last_sha,
                    head_sha=head_sha,
                )
            if log_out.strip():
                commit_cap = min(4096, ws_budget)
                for line in log_out.splitlines():
                    raw_line = line.strip()
                    if not raw_line:
                        continue
                    scrubbed, _ = _scrub_snippet(raw_line)
                    bounded_c, c_trunc = _truncate_utf8(scrubbed, min(256, commit_cap), marker="...")
                    c_bytes = len(bounded_c.encode("utf-8"))
                    if c_bytes > commit_cap or c_bytes > ws_budget:
                        ws_truncated = True
                        break
                    commits.append(bounded_c)
                    commit_cap -= c_bytes
                    ws_budget -= c_bytes
                    total_bytes += c_bytes
                    if c_trunc:
                        ws_truncated = True

    file_entries = []

    for rel in SIGNAL_FILES:
        if ws_budget <= 0:
            ws_truncated = True
            break
        parts = []
        strategy = "GIT_DIFF"
        if watermark_status in {"INITIAL_BASELINE", "WATERMARK_RESET_REBASED"}:
            strategy = "HEAD_SNAPSHOT_BOUNDED"
            show_rc, show_out, show_err = _run_git(ws_dir, ["show", f"{head_sha}:{rel}"])
            if show_rc == 0:
                if show_out:
                    parts.append(show_out)
            else:
                se = (show_err or "").lower()
                missing_in_tree = show_rc != -1 and any(
                    tok in se for tok in ("does not exist in", "exists on disk, but not in", "path '")
                )
                if not missing_in_tree:
                    return _git_error_result(
                        mode_label,
                        prev_entry,
                        (show_err or "").strip() or f"git show {rel} failed (rc={show_rc})",
                        last_sha=last_sha,
                        head_sha=head_sha,
                    )
        elif last_sha != head_sha:
            diff_rc, diff_out, diff_err = _run_git(
                ws_dir, ["diff", "--unified=2", f"{last_sha}..{head_sha}", "--", rel]
            )
            if diff_rc != 0:
                return _git_error_result(
                    mode_label,
                    prev_entry,
                    (diff_err or "").strip() or f"git diff {rel} failed (rc={diff_rc})",
                    last_sha=last_sha,
                    head_sha=head_sha,
                )
            if diff_out:
                parts.append(diff_out)

        if include_dirty:
            wt_rc, wt_out, wt_err = _run_git(ws_dir, ["diff", "--unified=2", "HEAD", "--", rel])
            if wt_rc != 0:
                return _git_error_result(
                    mode_label,
                    prev_entry,
                    (wt_err or "").strip() or f"git diff HEAD {rel} failed (rc={wt_rc})",
                    last_sha=last_sha,
                    head_sha=head_sha,
                )
            if wt_out:
                parts.append(wt_out)
                strategy = f"{strategy}+DIRTY" if parts[:-1] else "DIRTY_WORKING_TREE"
            else:
                ls_rc, ls_out, ls_err = _run_git(ws_dir, ["ls-files", "--others", "--exclude-standard", "--", rel])
                if ls_rc != 0:
                    return _git_error_result(
                        mode_label,
                        prev_entry,
                        (ls_err or "").strip() or f"git ls-files {rel} failed (rc={ls_rc})",
                        last_sha=last_sha,
                        head_sha=head_sha,
                    )
                if ls_out.strip() and rel in files_meta:
                    raw, _ = stable_read(ws_dir, rel)
                    parts.append(raw.decode("utf-8", errors="replace"))
                    strategy = "UNTRACKED_WORKING_TREE"

        combined = "\n".join(p for p in parts if p)
        if not combined:
            continue
        cleaned, redacted = _scrub_snippet(combined)
        cap = min(MAX_FILE_DIFF_BYTES, ws_budget)
        bounded, file_trunc = _truncate_utf8(cleaned, cap)
        byte_len = len(bounded.encode("utf-8"))
        ws_budget -= byte_len
        total_bytes += byte_len
        if file_trunc:
            ws_truncated = True
        file_entries.append({
            "path": rel,
            "strategy": strategy,
            "bytes": byte_len,
            "truncated": file_trunc,
            "redacted": redacted,
            "diff": bounded,
        })

    if watermark_status == "INITIAL_BASELINE":
        status = "INITIAL_BASELINE"
    elif file_entries or watermark_status == "WATERMARK_RESET_REBASED":
        status = "CHANGED"
    else:
        status = "UNCHANGED"

    return {
        "mode": mode_label,
        "status": status,
        "watermark_status": watermark_status,
        "last_git_head": last_sha,
        "current_git_head": head_sha,
        "commits": commits,
        "total_diff_bytes": total_bytes,
        "truncated": ws_truncated,
        "files": file_entries,
        "next_watermark": next_watermark,
    }


def _extract_non_git_workspace(ws_dir, prev_entry):
    files_meta, capsule_sha = _read_workspace_signal_meta(ws_dir)
    prev_capsule = prev_entry.get("capsule_sha256") if isinstance(prev_entry, dict) else None
    prev_files = prev_entry.get("files", {}) if isinstance(prev_entry, dict) and isinstance(prev_entry.get("files"), dict) else {}
    next_watermark = {
        "mode": "non_git",
        "last_git_head": None,
        "capsule_sha256": capsule_sha,
        "files": files_meta,
    }

    if prev_capsule == capsule_sha:
        return {
            "mode": "non_git",
            "status": "UNCHANGED",
            "watermark_status": "UP_TO_DATE",
            "last_git_head": None,
            "current_git_head": None,
            "prev_capsule_sha256": prev_capsule,
            "commits": [],
            "total_diff_bytes": 0,
            "truncated": False,
            "files": [],
            "next_watermark": next_watermark,
        }

    ws_budget = MAX_WORKSPACE_DIFF_BYTES
    ws_truncated = False
    total_bytes = 0
    file_entries = []

    for rel in SIGNAL_FILES:
        if ws_budget <= 0:
            ws_truncated = True
            break
        if rel not in files_meta:
            if rel in prev_files:
                marker = "[SIGNAL_FILE_DELETED]"
                bounded, file_trunc = _truncate_utf8(marker, min(MAX_FILE_DIFF_BYTES, ws_budget))
                byte_len = len(bounded.encode("utf-8"))
                ws_budget -= byte_len
                total_bytes += byte_len
                if file_trunc:
                    ws_truncated = True
                file_entries.append({
                    "path": rel,
                    "strategy": "DELETED",
                    "bytes": byte_len,
                    "truncated": file_trunc,
                    "redacted": False,
                    "diff": bounded,
                })
            continue
        cur = files_meta[rel]
        old = prev_files.get(rel) if isinstance(prev_files.get(rel), dict) else None
        if old and old.get("sha256") == cur["sha256"]:
            continue
        raw, _ = stable_read(ws_dir, rel)
        old_offset = old.get("byte_offset") if old and type(old.get("byte_offset")) is int else None
        old_sha = old.get("sha256") if old else None
        if old is None:
            strategy = "INITIAL_BASELINE_BOUNDED"
            snippet = raw.decode("utf-8", errors="replace")
        elif old_offset is not None and 0 < old_offset < len(raw) and digest(raw[:old_offset]) == old_sha:
            strategy = "APPENDED_TAIL"
            snippet = raw[old_offset:].decode("utf-8", errors="replace")
        elif rel == "CHANGELOG.md" and old_offset is not None and len(raw) > old_offset:
            added_len = len(raw) - old_offset
            if digest(raw[added_len:]) == old_sha:
                strategy = "TOP_INSERTED_BOUNDED"
                snippet = raw[:added_len].decode("utf-8", errors="replace")
            else:
                strategy = "REWRITTEN_FULL_BOUNDED"
                snippet = raw.decode("utf-8", errors="replace")
        else:
            strategy = "REWRITTEN_FULL_BOUNDED"
            snippet = raw.decode("utf-8", errors="replace")

        cleaned, redacted = _scrub_snippet(snippet)
        cap = min(MAX_FILE_DIFF_BYTES, ws_budget)
        bounded, file_trunc = _truncate_utf8(cleaned, cap)
        byte_len = len(bounded.encode("utf-8"))
        ws_budget -= byte_len
        total_bytes += byte_len
        if file_trunc:
            ws_truncated = True
        file_entries.append({
            "path": rel,
            "strategy": strategy,
            "bytes": byte_len,
            "truncated": file_trunc,
            "redacted": redacted,
            "diff": bounded,
        })

    status = "INITIAL_BASELINE" if prev_capsule is None else ("CHANGED" if file_entries else "UNCHANGED")
    return {
        "mode": "non_git",
        "status": status,
        "watermark_status": "INITIAL_BASELINE" if prev_capsule is None else "CAPSULE_CHANGED",
        "last_git_head": None,
        "current_git_head": None,
        "prev_capsule_sha256": prev_capsule,
        "commits": [],
        "total_diff_bytes": total_bytes,
        "truncated": ws_truncated,
        "files": file_entries,
        "next_watermark": next_watermark,
    }


def _resolve_evo_dir_rel(layout, ledger_dir=None):
    if ledger_dir is None:
        return f"{layout.qa_runs_dir}/evolution_radar"
    return relative(ledger_dir).as_posix()


def load_decision_ledger(root, *, ledger_dir=None):
    """Load DECISION_LEDGER.json if present, else return an empty initialized ledger."""
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    evo_rel = _resolve_evo_dir_rel(layout, ledger_dir=ledger_dir)
    json_rel = f"{evo_rel}/DECISION_LEDGER.json"
    candidate = root_path / json_rel
    if not candidate.exists() and not candidate.is_symlink():
        return {"schema_version": 1, "cycle_seq": 0, "entries": [], "archived_adopted": [], "recorded_runs": {}}
    data = read_json(root_path, json_rel)
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data["schema_version"] != 1
        or type(data.get("cycle_seq")) is not int
        or not isinstance(data.get("entries"), list)
    ):
        raise ValueError(f"invalid DECISION_LEDGER.json at {json_rel}")
    archived = data.get("archived_adopted")
    if archived is not None and not isinstance(archived, list):
        raise ValueError(f"invalid archived_adopted list in {json_rel}")
    recorded_runs = data.get("recorded_runs")
    if recorded_runs is not None and not isinstance(recorded_runs, dict):
        raise ValueError(f"invalid recorded_runs map in {json_rel}")
    return {
        "schema_version": 1,
        "cycle_seq": data["cycle_seq"],
        "entries": data["entries"],
        "archived_adopted": archived or [],
        "recorded_runs": recorded_runs or {},
    }


def filter_declined_candidates(candidates, ledger_data):
    """Layer-1 deterministic DECLINED filter matching ONLY normalized canonical_slug or source_id."""
    declined_slugs = {}
    declined_sources = {}
    for entry in ledger_data.get("entries", []):
        if not isinstance(entry, dict) or entry.get("decision") != "DECLINED":
            continue
        c_slug = entry.get("canonical_slug")
        if isinstance(c_slug, str) and c_slug.strip():
            declined_slugs[c_slug.strip().casefold()] = entry
        s_id = entry.get("source_id")
        if isinstance(s_id, str) and s_id.strip():
            declined_sources[s_id.strip().casefold()] = entry

    active = []
    suppressed = []
    for cand in candidates:
        if not isinstance(cand, dict):
            raise ValueError("each candidate must be a JSON object")
        c_slug = str(cand.get("canonical_slug") or "").strip().casefold()
        s_id = str(cand.get("source_id") or "").strip().casefold()
        if cand.get("reconsider_triggered") is True:
            active.append({**cand, "re_evaluate_triggered": True})
            continue
        if c_slug and c_slug in declined_slugs:
            suppressed.append({
                "candidate": cand,
                "matched_on": "canonical_slug",
                "ledger_slug": declined_slugs[c_slug]["canonical_slug"],
                "reason": declined_slugs[c_slug].get("reason", ""),
                "reconsider_only_if": declined_slugs[c_slug].get("reconsider_only_if", ""),
            })
        elif s_id and s_id in declined_sources:
            suppressed.append({
                "candidate": cand,
                "matched_on": "source_id",
                "ledger_slug": declined_sources[s_id]["canonical_slug"],
                "reason": declined_sources[s_id].get("reason", ""),
                "reconsider_only_if": declined_sources[s_id].get("reconsider_only_if", ""),
            })
        else:
            active.append(cand)
    return {"active": active, "suppressed": suppressed}


def evolution_diff(root, *, projects=None, include_dirty=False, ledger_dir=None):
    """Read-only dual-watermark delta scan across project workspaces (0 network, 0 state writes)."""
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    protected = _load_protected_branches(root_path, layout)
    registered = _load_registered_project_ids(root_path, layout)
    state = _load_evolution_state(root_path, layout)
    prev_workspaces = state.get("workspaces", {})

    requested = None
    if projects:
        requested = [_validate_project_child_name(p) for p in projects]

    projects_root = root_path / layout.projects_dir
    scanned = {}
    skipped = []

    if projects_root.is_dir() and not projects_root.is_symlink() and not is_junction(projects_root):
        if requested is not None:
            names = requested
        else:
            names = sorted(child.name for child in projects_root.iterdir())
        for raw_name in names:
            name = _validate_project_child_name(raw_name)
            if name in _NOISE_DIRS or name.startswith((".", "_")):
                if requested is not None:
                    raise ValueError(f"workspace project name is reserved or hidden: {name!r}")
                continue
            ws_dir = projects_root / name
            if ws_dir.parent != projects_root:
                raise ValueError(f"workspace escapes projects directory: {name!r}")
            real_name = ws_dir.name
            if real_name.casefold() in protected:
                skipped.append({"name": real_name, "reason": "PROTECTED_BRANCH"})
                continue
            try:
                info = ws_dir.lstat()
            except FileNotFoundError:
                if requested is not None:
                    raise ValueError(f"workspace not found: {layout.projects_dir}/{name}")
                continue
            if (
                ws_dir.is_symlink()
                or stat.S_ISLNK(info.st_mode)
                or is_junction(ws_dir)
                or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            ):
                skipped.append({"name": name, "reason": "SYMLINK_SKIPPED"})
                continue
            if not stat.S_ISDIR(info.st_mode):
                continue
            is_apwu_ws = (name in registered) or (ws_dir / "PROJECT.json").is_file() or (ws_dir / "_project/state.md").is_file()
            if not is_apwu_ws and requested is None:
                skipped.append({"name": name, "reason": "UNREGISTERED_DIR"})
                continue
            prev_entry = prev_workspaces.get(name, {})
            if (ws_dir / ".git").exists():
                result = _extract_git_workspace(ws_dir, prev_entry, include_dirty=include_dirty)
            else:
                result = _extract_non_git_workspace(ws_dir, prev_entry)
            scanned[name] = result

    ledger = load_decision_ledger(root_path, ledger_dir=ledger_dir)
    declined_entries = [e for e in ledger["entries"] if e.get("decision") == "DECLINED"]

    return {
        "status": "PASS",
        "layout": layout.mode,
        "include_dirty": bool(include_dirty),
        "network_calls": 0,
        "state_mutated": False,
        "byte_caps": {
            "max_file_bytes": MAX_FILE_DIFF_BYTES,
            "max_workspace_bytes": MAX_WORKSPACE_DIFF_BYTES,
        },
        "workspaces_scanned": len(scanned),
        "workspaces_changed": sum(1 for row in scanned.values() if row["status"] != "UNCHANGED"),
        "workspaces": scanned,
        "pruned_skip_summary": {
            "skipped_count": len(skipped),
            "skipped_examples": skipped[:3],
        },
        "declined_filter_summary": {
            "active_declined_count": len(declined_entries),
            "declined_slugs": sorted(
                e["canonical_slug"] for e in declined_entries if isinstance(e.get("canonical_slug"), str)
            ),
            "declined_source_ids": sorted(
                e["source_id"] for e in declined_entries if isinstance(e.get("source_id"), str) and e["source_id"]
            ),
        },
    }


def _normalize_decision_entry(raw, *, cycle_seq, run_id, timestamp):
    if not isinstance(raw, dict):
        raise ValueError("each decision entry must be a JSON object")
    c_slug = str(raw.get("canonical_slug") or "").strip().lower()
    if not _SLUG_RE.fullmatch(c_slug):
        raise ValueError(f"invalid canonical_slug: {raw.get('canonical_slug')!r}")
    decision = str(raw.get("decision") or "").strip().upper()
    if decision not in VALID_DECISIONS:
        raise ValueError(f"invalid decision {decision!r}; expected one of {sorted(VALID_DECISIONS)}")
    reason = " ".join(str(raw.get("reason") or "").split())
    if not reason:
        raise ValueError(f"decision {c_slug!r} requires a non-empty reason")
    source_id = raw.get("source_id")
    if source_id is not None:
        source_id = str(source_id).strip() or None
    tags = raw.get("tags") or []
    if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
        raise ValueError(f"decision {c_slug!r} tags must be a list of strings")
    clean_tags = sorted({t.strip().lower() for t in tags if t.strip()})
    reconsider = raw.get("reconsider_only_if")
    if reconsider is not None:
        reconsider = " ".join(str(reconsider).split()) or None
    if decision == "DECLINED" and not reconsider:
        reconsider = "explicit maintainer re-evaluation with new evidence"
    targets = raw.get("target_projects") or []
    if not isinstance(targets, list) or any(not isinstance(t, str) for t in targets):
        raise ValueError(f"decision {c_slug!r} target_projects must be a list of strings")
    ref = raw.get("ref")
    if ref is not None:
        ref = " ".join(str(ref).split()) or None
    return {
        "canonical_slug": c_slug,
        "source_id": source_id,
        "decision": decision,
        "reason": reason,
        "tags": clean_tags,
        "reconsider_only_if": reconsider,
        "target_projects": sorted({t.strip() for t in targets if t.strip()}),
        "ref": ref,
        "cycle_seq": cycle_seq,
        "run_id": run_id,
        "updated_at": timestamp,
    }


def _md_cell(text, max_len=90):
    clean = " ".join(str(text or "-").replace("|", "/").split())
    if len(clean) > max_len:
        return clean[: max_len - 3].rstrip() + "..."
    return clean or "-"


def _render_ledger_body(declined, deferred, adopted, *, cycle_seq, archived_count, max_reason=80):
    lines = [
        "# Evolution Radar Active Decision Ledger",
        "",
        f"> Cycle sequence: `{cycle_seq}` | Active: `DECLINED={len(declined)}`, `DEFERRED={len(deferred)}`, `ADOPTED={len(adopted)}` | Archived `ADOPTED`: `{archived_count}`",
        "> Source of truth: `DECISION_LEDGER.json`. Edit JSON or use `evolution-record`; do not hand-edit this projection.",
        "",
        "## DECLINED / WONT_ADOPT (Priority 1 — Active Layer-1 Filter)",
        "| Slug | Source ID | Reason | Reconsider Only If |",
        "|---|---|---|---|",
    ]
    if declined:
        for row in declined:
            lines.append(
                f"| `{row['canonical_slug']}` | `{_md_cell(row.get('source_id') or '-', 32)}` "
                f"| {_md_cell(row.get('reason'), max_reason)} | {_md_cell(row.get('reconsider_only_if'), 60)} |"
            )
    else:
        lines.append("| _none_ | - | - | - |")

    lines.extend([
        "",
        "## DEFERRED (Priority 2)",
        "| Slug | Source ID | Reason | Reconsider When |",
        "|---|---|---|---|",
    ])
    if deferred:
        for row in deferred:
            lines.append(
                f"| `{row['canonical_slug']}` | `{_md_cell(row.get('source_id') or '-', 32)}` "
                f"| {_md_cell(row.get('reason'), max_reason)} | {_md_cell(row.get('reconsider_only_if'), 60)} |"
            )
    else:
        lines.append("| _none_ | - | - | - |")

    lines.extend([
        "",
        "## ADOPTED (Priority 3 — Auto-Rollover After 2 Cycles)",
        "| Slug | Cycle | Targets | Summary |",
        "|---|---|---|---|",
    ])
    if adopted:
        for row in adopted:
            targets = ", ".join(row.get("target_projects") or []) or "core"
            lines.append(
                f"| `{row['canonical_slug']}` | `{row.get('cycle_seq', 0)}` "
                f"| {_md_cell(targets, 32)} | {_md_cell(row.get('reason'), max_reason)} |"
            )
    else:
        lines.append("| _none_ | - | - | - |")

    return "\n".join(lines) + "\n"


def _project_ledger_markdown(ledger_data, ledger_sha):
    """Render DECISION_LEDGER.md guaranteed <= 150 lines, rolling over mature ADOPTED items."""
    cycle_seq = ledger_data["cycle_seq"]
    entries = list(ledger_data["entries"])
    archived = list(ledger_data.get("archived_adopted", []))

    declined = sorted((e for e in entries if e["decision"] == "DECLINED"), key=lambda e: (-e.get("cycle_seq", 0), e["canonical_slug"]))
    deferred = sorted((e for e in entries if e["decision"] == "DEFERRED"), key=lambda e: (-e.get("cycle_seq", 0), e["canonical_slug"]))
    adopted_all = sorted((e for e in entries if e["decision"] == "ADOPTED"), key=lambda e: (e.get("cycle_seq", 0), e["canonical_slug"]))

    newly_archived = []
    active_adopted = []
    for row in adopted_all:
        if cycle_seq - row.get("cycle_seq", 0) >= ROLLOVER_CYCLE_AGE:
            newly_archived.append(row)
        else:
            active_adopted.append(row)

    # Trim oldest active ADOPTED rows if projection exceeds ROLLOVER_LINE_THRESHOLD (130 lines).
    while True:
        body = _render_ledger_body(
            declined,
            deferred,
            active_adopted,
            cycle_seq=cycle_seq,
            archived_count=len(archived) + len(newly_archived),
        )
        total_lines = len(body.splitlines()) + 1  # +1 for GENERATED header
        if total_lines <= ROLLOVER_LINE_THRESHOLD or not active_adopted:
            break
        newly_archived.append(active_adopted.pop(0))

    # Hard ceiling guarantee: if DEFERRED/DECLINED alone exceed 150 lines, drop complete tail rows
    # (DEFERRED first, then oldest DECLINED) before rendering so tables are never sliced mid-row,
    # while keeping 100% of records active in DECISION_LEDGER.json.
    rendered_declined = list(declined)
    rendered_deferred = list(deferred)
    omitted_rows = 0
    while True:
        body = _render_ledger_body(
            rendered_declined,
            rendered_deferred,
            active_adopted,
            cycle_seq=cycle_seq,
            archived_count=len(archived) + len(newly_archived),
        )
        note_lines = 1 if omitted_rows else 0
        if len(body.splitlines()) + 1 + note_lines <= MAX_LEDGER_LINES:
            break
        if rendered_deferred:
            rendered_deferred.pop()
            omitted_rows += 1
        elif rendered_declined:
            rendered_declined.pop()
            omitted_rows += 1
        else:
            break
    if omitted_rows:
        body += (
            f"> ... ({omitted_rows} additional rows retained in `DECISION_LEDGER.json` "
            f"to preserve <= {MAX_LEDGER_LINES}L cap)\n"
        )

    body_sha = digest(body.encode("utf-8"))
    header = f"# GENERATED FROM DECISION_LEDGER.json sha256={ledger_sha} body_sha256={body_sha}\n"
    full_md = header + body
    return full_md, newly_archived


def _verify_existing_projection_guard(root_path, md_rel, *, force_projection=False):
    target = safe_path(root_path, md_rel)
    if not target.exists() and not target.is_symlink():
        return
    _check_not_link(target)
    if force_projection:
        return
    raw_bytes, _ = stable_read(root_path, md_rel)
    text = raw_bytes.decode("utf-8-sig")
    first_nl = text.find("\n")
    if first_nl < 0:
        raise ValueError(
            f"{md_rel} is missing its GENERATED header (manual edit detected); "
            "reconcile into DECISION_LEDGER.json or pass --force-projection"
        )
    header_line = text[:first_nl]
    body_text = text[first_nl + 1:]
    match = _PROJECTION_HEADER_RE.fullmatch(header_line)
    if not match:
        raise ValueError(
            f"{md_rel} header does not match GENERATED format (manual edit detected); "
            "reconcile into DECISION_LEDGER.json or pass --force-projection"
        )
    expected_body_sha = match.group(2)
    actual_body_sha = digest(body_text.encode("utf-8"))
    if actual_body_sha != expected_body_sha:
        raise ValueError(
            f"{md_rel} body was manually edited outside DECISION_LEDGER.json; "
            "reconcile edits into DECISION_LEDGER.json or pass --force-projection"
        )


def _render_adopted_archive_md(archived_rows):
    lines = [
        "# Adopted Evolution History Archive",
        "",
        "| Slug | Cycle | Run ID | Summary |",
        "|---|---|---|---|",
    ]
    for row in archived_rows:
        lines.append(
            f"| `{row['canonical_slug']}` | `{row.get('cycle_seq', 0)}` "
            f"| `{row.get('run_id', '-')}` | {_md_cell(row.get('reason'), 120)} |"
        )
    return "\n".join(lines) + "\n"


def _decisions_fingerprint(normalized_entries):
    canonical = [
        {
            "canonical_slug": item["canonical_slug"],
            "source_id": item["source_id"],
            "decision": item["decision"],
            "reason": item["reason"],
            "tags": item["tags"],
            "reconsider_only_if": item["reconsider_only_if"],
            "target_projects": item["target_projects"],
            "ref": item["ref"],
        }
        for item in sorted(normalized_entries, key=lambda r: (r["canonical_slug"], r["decision"]))
    ]
    return digest(json_bytes(canonical))


def _find_existing_run_snapshot(root_path, evo_rel, clean_run_id, expected_dec_sha, *, expected_cycle=None):
    runs_dir = safe_path(root_path, f"{evo_rel}/runs")
    if not runs_dir.is_dir() or runs_dir.is_symlink() or is_junction(runs_dir):
        return None
    snap_re = re.compile(rf"^\d{{4}}-\d{{2}}-\d{{2}}T\d{{6}}Z_{re.escape(clean_run_id)}\.md$")
    matches = sorted(
        child for child in runs_dir.iterdir()
        if snap_re.fullmatch(child.name) and not child.is_symlink() and not is_junction(child) and child.is_file()
    )
    if not matches:
        return None
    cand_rel = f"{evo_rel}/runs/{matches[-1].name}"
    raw_bytes, _ = stable_read(root_path, cand_rel)
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    if f"<!-- decisions_sha256={expected_dec_sha} -->" not in text:
        raise ValueError(f"existing uncommitted snapshot for run_id {clean_run_id!r} has different decisions fingerprint")
    if f"<!-- snapshot_complete_sha256={expected_dec_sha} -->" not in text:
        raise ValueError(
            f"incomplete or truncated snapshot for run_id {clean_run_id!r} at {cand_rel}; "
            "inspect and move aside before retrying"
        )
    if expected_cycle is not None:
        cm = re.search(r"^- \*\*Cycle Sequence:\*\* `(\d+)`$", text, re.MULTILINE)
        if cm is None or int(cm.group(1)) != expected_cycle:
            found_cycle = cm.group(1) if cm is not None else "unknown"
            raise ValueError(
                f"existing uncommitted snapshot for run_id {clean_run_id!r} at {cand_rel} has "
                f"Cycle Sequence {found_cycle}, expected {expected_cycle}"
            )
    return cand_rel


def _watermark_matches_target(saved_entry, target_wm):
    if not isinstance(saved_entry, dict) or not isinstance(target_wm, dict):
        return False
    return (
        saved_entry.get("mode") == target_wm.get("mode")
        and saved_entry.get("last_git_head") == target_wm.get("last_git_head")
        and saved_entry.get("capsule_sha256") == target_wm.get("capsule_sha256")
    )


def _plan_watermark_updates(root_path, layout, *, scoped_projects, diff_report, include_dirty, ledger_dir):
    state = _load_evolution_state(root_path, layout)
    ws_state = dict(state.get("workspaces", {}))
    planned = {}
    if diff_report is not None:
        source_workspaces = diff_report["workspaces"]
        if scoped_projects is not None:
            missing = [p for p in scoped_projects if p not in source_workspaces]
            if missing:
                raise ValueError(f"requested project(s) not present in diff_report: {', '.join(missing)}")
            selected_items = [(p, source_workspaces[p]) for p in scoped_projects]
        else:
            selected_items = list(source_workspaces.items())
        for pid, row in selected_items:
            clean_pid = _validate_project_child_name(pid)
            if not isinstance(row, dict) or row.get("status") == "ERROR":
                continue
            next_wm = row.get("next_watermark")
            if not isinstance(next_wm, dict):
                continue
            prev_saved = ws_state.get(clean_pid)
            if isinstance(prev_saved, dict) and not _watermark_matches_target(prev_saved, next_wm):
                if "last_git_head" in row and prev_saved.get("last_git_head") != row.get("last_git_head"):
                    raise ValueError(
                        f"stale diff_report for workspace {clean_pid!r}: git watermark changed since diff"
                    )
                if "prev_capsule_sha256" in row and prev_saved.get("capsule_sha256") != row.get("prev_capsule_sha256"):
                    raise ValueError(
                        f"stale diff_report for workspace {clean_pid!r}: capsule watermark changed since diff"
                    )
            planned[clean_pid] = next_wm
    else:
        diff_snapshot = evolution_diff(
            root_path,
            projects=scoped_projects,
            include_dirty=include_dirty,
            ledger_dir=ledger_dir,
        )
        for pid, row in diff_snapshot["workspaces"].items():
            if row.get("status") == "ERROR" or not isinstance(row.get("next_watermark"), dict):
                continue
            planned[pid] = row["next_watermark"]
    if planned:
        preview_ws = dict(ws_state)
        for pid, wm in planned.items():
            preview_ws[pid] = {
                **wm,
                "last_scan_at": "2026-01-01T00:00:00Z",
                "watermark_cycle_seq": 1,
            }
        validate_evolution_state_data({"schema_version": 1, "workspaces": preview_ws})
    return planned


def evolution_record(
    root,
    *,
    run_id,
    decisions,
    summary="",
    ledger_dir=None,
    projects=None,
    diff_report=None,
    advance_watermarks=True,
    include_dirty=False,
    force_projection=False,
    now=None,
    authorize_write=None,
):
    """Record an Evolution Radar run atomically in crash-safe order: Snapshot -> Ledger -> Watermark."""
    if not isinstance(run_id, str) or not _SLUG_RE.fullmatch(run_id.strip().lower()):
        raise ValueError(f"invalid evolution run_id: {run_id!r}")
    clean_run_id = run_id.strip().lower()
    if not isinstance(decisions, list):
        raise ValueError("decisions must be a list of decision objects")
    if diff_report is not None and (not isinstance(diff_report, dict) or not isinstance(diff_report.get("workspaces"), dict)):
        raise ValueError("diff_report must be a valid evolution-diff JSON object with a workspaces map")
    scoped_projects = [_validate_project_child_name(p) for p in projects] if projects else None

    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    now_dt = _parse_utc(now, label="now") if now is not None else datetime.now(timezone.utc)
    now_iso = _iso_utc(now_dt)
    ts_compact = now_dt.strftime("%Y-%m-%dT%H%M%SZ")

    evo_rel = _resolve_evo_dir_rel(layout, ledger_dir=ledger_dir)
    json_rel = f"{evo_rel}/DECISION_LEDGER.json"
    md_rel = f"{evo_rel}/DECISION_LEDGER.md"
    archive_rel = f"{evo_rel}/archive/ADOPTED_HISTORY.md"
    snapshot_rel = f"{evo_rel}/runs/{ts_compact}_{clean_run_id}.md"
    state_rel = f"{layout.config_dir}/{EVOLUTION_STATE_NAME}"
    prefs_rel = f"{layout.config_dir}/{USER_PREFERENCES_NAME}"
    ledger_lock_rel = f"{evo_rel}/{EVOLUTION_LOCK_NAME}"
    config_lock_rel = f"{layout.config_dir}/{EVOLUTION_LOCK_NAME}"

    write_checks = [evo_rel, json_rel, md_rel, archive_rel, snapshot_rel, ledger_lock_rel]
    if advance_watermarks:
        write_checks.extend([state_rel, prefs_rel])
        if config_lock_rel != ledger_lock_rel:
            write_checks.append(config_lock_rel)
    for rel_check in write_checks:
        safe_path(root_path, rel_check)
        if authorize_write is not None:
            authorize_write(rel_check)

    ledger_lock_path = safe_path(root_path, ledger_lock_rel)
    ledger_lock_path.parent.mkdir(parents=True, exist_ok=True)
    if advance_watermarks and config_lock_rel != ledger_lock_rel:
        config_lock_path = safe_path(root_path, config_lock_rel)
        config_lock_path.parent.mkdir(parents=True, exist_ok=True)
        outer_lock_ctx = file_lock(config_lock_path)
    else:
        outer_lock_ctx = nullcontext()

    # Fixed lock order: config lock (when advancing watermarks) -> ledger lock.
    with outer_lock_ctx, file_lock(ledger_lock_path):
        # Pre-flight projection guard BEFORE writing anything on disk.
        _verify_existing_projection_guard(root_path, md_rel, force_projection=force_projection)

        ledger = load_decision_ledger(root_path, ledger_dir=ledger_dir)
        recorded_runs = dict(ledger.get("recorded_runs", {}))
        probe_normalized = [
            _normalize_decision_entry(item, cycle_seq=0, run_id=clean_run_id, timestamp=now_iso)
            for item in decisions
        ]
        dec_sha = _decisions_fingerprint(probe_normalized)

        is_replay = clean_run_id in recorded_runs
        if is_replay:
            prev_rec = recorded_runs[clean_run_id]
            if not isinstance(prev_rec, dict) or prev_rec.get("decisions_sha256") != dec_sha:
                raise ValueError(f"run_id {clean_run_id!r} was already recorded with different decisions")
            # Idempotent retry after JSON commit: finish projections and non-superseded watermarks without incrementing cycle_seq.
            next_cycle = ledger["cycle_seq"]
            run_cycle = prev_rec.get("cycle_seq") if type(prev_rec.get("cycle_seq")) is int else next_cycle
            run_wm_seq = prev_rec.get("watermark_seq") if type(prev_rec.get("watermark_seq")) is int else run_cycle
            replay_recorded_at = prev_rec.get("recorded_at") if isinstance(prev_rec.get("recorded_at"), str) else now_iso
            final_ledger = ledger
            ledger_bytes = json_bytes(final_ledger)
            ledger_sha = digest(ledger_bytes)
            md_text, _ = _project_ledger_markdown(final_ledger, ledger_sha)
            md_bytes = md_text.encode("utf-8")
            snapshot_rel = prev_rec.get("snapshot_path") or snapshot_rel
            newly_archived = []
            normalized = probe_normalized
            planned_watermarks = (
                dict(prev_rec.get("watermark_targets", {}))
                if isinstance(prev_rec.get("watermark_targets"), dict)
                else {}
            )
            if final_ledger.get("archived_adopted"):
                _atomic_write_bytes(root_path, archive_rel, _render_adopted_archive_md(final_ledger["archived_adopted"]).encode("utf-8"))
            _atomic_write_bytes(root_path, md_rel, md_bytes)
        else:
            # Validate diff_report / scoped_projects BEFORE writing snapshot or ledger.
            planned_watermarks = (
                _plan_watermark_updates(
                    root_path,
                    layout,
                    scoped_projects=scoped_projects,
                    diff_report=diff_report,
                    include_dirty=include_dirty,
                    ledger_dir=ledger_dir,
                )
                if advance_watermarks
                else {}
            )

            next_cycle = ledger["cycle_seq"] + 1
            run_cycle = next_cycle
            if advance_watermarks:
                cur_state = _load_evolution_state(root_path, layout)
                cur_top = cur_state.get("watermark_seq", 0) if type(cur_state.get("watermark_seq")) is int else 0
                cur_ws_max = max(
                    (
                        e.get("watermark_cycle_seq", 0)
                        for e in cur_state.get("workspaces", {}).values()
                        if isinstance(e, dict) and type(e.get("watermark_cycle_seq")) is int
                    ),
                    default=0,
                )
                run_wm_seq = max(max(cur_top, cur_ws_max) + 1, next_cycle)
            else:
                run_wm_seq = next_cycle
            replay_recorded_at = now_iso
            normalized = [
                _normalize_decision_entry(item, cycle_seq=next_cycle, run_id=clean_run_id, timestamp=now_iso)
                for item in decisions
            ]

            # Merge into active entries by canonical_slug.
            by_slug = {row["canonical_slug"].casefold(): row for row in ledger["entries"]}
            for item in normalized:
                by_slug[item["canonical_slug"].casefold()] = item
            merged_entries = sorted(by_slug.values(), key=lambda r: (r["decision"], r["canonical_slug"]))

            # Pre-compute rollover so JSON and MD stay 100% consistent.
            provisional_ledger = {
                "schema_version": 1,
                "cycle_seq": next_cycle,
                "entries": merged_entries,
                "archived_adopted": list(ledger.get("archived_adopted", [])),
            }
            _, newly_archived = _project_ledger_markdown(provisional_ledger, "0" * 64)
            if newly_archived:
                archived_slugs = {row["canonical_slug"].casefold() for row in newly_archived}
                final_entries = [row for row in merged_entries if row["canonical_slug"].casefold() not in archived_slugs]
                final_archived = list(ledger.get("archived_adopted", [])) + newly_archived
            else:
                final_entries = merged_entries
                final_archived = list(ledger.get("archived_adopted", []))

            existing_snap = _find_existing_run_snapshot(
                root_path, evo_rel, clean_run_id, dec_sha, expected_cycle=next_cycle
            )
            if existing_snap is not None:
                snapshot_rel = existing_snap
                if authorize_write is not None:
                    authorize_write(snapshot_rel)
            else:
                # STEP 1: Write immutable Snapshot (exclusive 'xb' prevents clobbering existing run snapshot).
                snap_lines = [
                    f"<!-- decisions_sha256={dec_sha} -->",
                    f"# Evolution Radar Snapshot — {clean_run_id}",
                    "",
                    f"- **Timestamp (UTC):** `{now_iso}`",
                    f"- **Cycle Sequence:** `{next_cycle}`",
                    f"- **Summary:** {summary.strip() or 'No additional summary provided.'}",
                    f"- **Decisions Recorded:** `{len(normalized)}`",
                    "",
                    "## Decisions",
                    "| Slug | Decision | Source ID | Reason |",
                    "|---|---|---|---|",
                ]
                if normalized:
                    for item in normalized:
                        snap_lines.append(
                            f"| `{item['canonical_slug']}` | `{item['decision']}` "
                            f"| `{_md_cell(item.get('source_id') or '-', 32)}` | {_md_cell(item['reason'], 120)} |"
                        )
                else:
                    snap_lines.append("| _none_ | - | - | - |")
                snap_lines.append(f"<!-- snapshot_complete_sha256={dec_sha} -->")
                snap_bytes = ("\n".join(snap_lines) + "\n").encode("utf-8")
                snap_target = safe_path(root_path, snapshot_rel)
                snap_target.parent.mkdir(parents=True, exist_ok=True)
                safe_path(root_path, snapshot_rel)
                if snap_target.exists() or snap_target.is_symlink():
                    raise FileExistsError(f"snapshot already exists: {snapshot_rel}")
                fd, tmp_snap_name = tempfile.mkstemp(
                    dir=snap_target.parent,
                    prefix=f".{snap_target.name}.",
                    suffix=".tmp",
                )
                tmp_snap = Path(tmp_snap_name)
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(snap_bytes)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if os.name == "nt":
                        atomic_replace_with_retry(tmp_snap, snap_target, replace_fn=os.rename)
                    else:
                        os.link(tmp_snap, snap_target)
                        tmp_snap.unlink()
                except BaseException:
                    tmp_snap.unlink(missing_ok=True)
                    raise

            recorded_runs[clean_run_id] = {
                "cycle_seq": next_cycle,
                "watermark_seq": run_wm_seq,
                "decisions_sha256": dec_sha,
                "snapshot_path": snapshot_rel,
                "recorded_at": now_iso,
                "watermark_targets": planned_watermarks,
            }
            final_ledger = {
                "schema_version": 1,
                "cycle_seq": next_cycle,
                "entries": final_entries,
                "archived_adopted": final_archived,
                "recorded_runs": recorded_runs,
            }
            ledger_bytes = json_bytes(final_ledger)
            ledger_sha = digest(ledger_bytes)
            md_text, _ = _project_ledger_markdown(final_ledger, ledger_sha)
            md_bytes = md_text.encode("utf-8")

            # STEP 2: Commit DECISION_LEDGER.json first, then deterministically project Archive + MD.
            _atomic_write_bytes(root_path, json_rel, ledger_bytes)
            if final_archived:
                _atomic_write_bytes(root_path, archive_rel, _render_adopted_archive_md(final_archived).encode("utf-8"))
            _atomic_write_bytes(root_path, md_rel, md_bytes)

        # STEP 3 (LAST): Advance Watermarks + last_scan_at monotonically so any crash in Steps 1-2
        # preserves deltas while replaying an older superseded run never regresses newer watermarks.
        watermarks_updated = 0
        if advance_watermarks:
            state = _load_evolution_state(root_path, layout)
            ws_state = dict(state.get("workspaces", {}))
            cur_top_seq = state.get("watermark_seq", 0) if type(state.get("watermark_seq")) is int else 0
            for pid, target_wm in planned_watermarks.items():
                prev_ws = ws_state.get(pid) if isinstance(ws_state.get(pid), dict) else {}
                prev_seq = (
                    prev_ws.get("watermark_cycle_seq", 0)
                    if type(prev_ws.get("watermark_cycle_seq")) is int
                    else 0
                )
                if run_wm_seq < prev_seq:
                    continue
                ws_state[pid] = {
                    **target_wm,
                    "last_scan_at": replay_recorded_at if is_replay else now_iso,
                    "watermark_cycle_seq": run_wm_seq,
                }
                watermarks_updated += 1
            if watermarks_updated > 0 or not is_replay:
                new_state = {
                    "schema_version": 1,
                    "watermark_seq": max(cur_top_seq, run_wm_seq),
                    "workspaces": ws_state,
                }
                validate_evolution_state_data(new_state)
                _atomic_write_bytes(root_path, state_rel, json_bytes(new_state))

            prefs, _ = load_user_preferences(root_path, layout=layout, portable=False)
            if not is_replay:
                prefs["evolution_radar"]["last_scan_at"] = now_iso
                prefs["evolution_radar"]["snooze_until"] = None
                validate_user_preferences_data(prefs)
                _atomic_write_bytes(root_path, prefs_rel, json_bytes(prefs))
            elif prefs["evolution_radar"].get("last_scan_at") is None:
                prefs["evolution_radar"]["last_scan_at"] = replay_recorded_at
                validate_user_preferences_data(prefs)
                _atomic_write_bytes(root_path, prefs_rel, json_bytes(prefs))

    return {
        "status": "RECORDED",
        "run_id": clean_run_id,
        "cycle_seq": next_cycle,
        "recorded_count": len(normalized),
        "rolled_over_adopted": len(newly_archived),
        "snapshot_path": snapshot_rel,
        "ledger_json_path": json_rel,
        "ledger_md_path": md_rel,
        "ledger_md_lines": len(md_text.splitlines()),
        "ledger_sha256": ledger_sha,
        "watermarks_updated": watermarks_updated,
        "write_order": ["snapshot", "ledger", "watermark" if advance_watermarks else "watermark_skipped"],
    }

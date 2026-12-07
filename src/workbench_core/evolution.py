"""Opt-out Living Evolution Radar: zero-network status, dual watermarks, and bounded decision ledger."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import difflib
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
    read_optional_json,
    relative,
    resolve_library_root,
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
VALID_LIFECYCLE_ACTIONS = frozenset({
    "ADD", "KEEP", "SIMPLIFY", "MERGE", "REPLACE", "PRUNE", "DEFER", "REJECT_PROPOSAL",
})
PROTECTED_SAFETY_CATEGORIES = frozenset({
    "security_gate",
    "job_confinement",
    "crash_recovery",
    "fallback_guard",
    "hash_integrity",
    "data_egress_lock",
})
_DEFAULT_ACTION_BY_DECISION = {
    "ADOPTED": "ADD",
    "DEFERRED": "DEFER",
    "DECLINED": "REJECT_PROPOSAL",
}
_PRUNING_MUTATION_ACTIONS = frozenset({"PRUNE", "REPLACE", "MERGE", "SIMPLIFY"})
_MAX_DECISION_HISTORY = 5
_TRUNCATION_MARKER = "\n...[TRUNCATED]\n"
_TRUNCATION_MARKER_BYTES = _TRUNCATION_MARKER.encode("utf-8")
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
    out_block = {
        "enabled": enabled,
        "cadence_days": cadence,
        "last_scan_at": last_scan_at,
        "snooze_until": snooze_until,
    }
    if "last_recorded_run_id" in block:
        last_rid = block.get("last_recorded_run_id")
        if last_rid is not None and (
            not isinstance(last_rid, str) or not _SLUG_RE.fullmatch(last_rid.strip().lower())
        ):
            raise ValueError("evolution_radar.last_recorded_run_id must be a valid run_id string or null")
        out_block["last_recorded_run_id"] = last_rid.strip().lower() if isinstance(last_rid, str) else None
    return {
        **data,
        "evolution_radar": out_block,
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
        pending_cursor = entry.get("pending_cursor")
        if pending_cursor is not None:
            _validate_pending_cursor(pending_cursor, pid)
    return data


def _validate_pending_cursor(cursor, pid):
    if not isinstance(cursor, dict):
        raise ValueError(f"invalid pending_cursor for {pid!r}: expected object")
    cmode = cursor.get("mode")
    if cmode not in {"git", "non_git"}:
        raise ValueError(f"invalid pending_cursor.mode for {pid!r}: {cmode!r}")
    cfiles = cursor.get("files")
    if not isinstance(cfiles, dict):
        raise ValueError(f"invalid pending_cursor.files for {pid!r}")
    for rel, row in cfiles.items():
        if not isinstance(rel, str) or not rel or not isinstance(row, dict):
            raise ValueError(f"invalid pending_cursor file entry for {pid!r}: {rel!r}")
        raw_off = row.get("raw_offset")
        if type(raw_off) is not int or raw_off < 0:
            raise ValueError(f"invalid pending_cursor.raw_offset for {pid!r}/{rel!r}")
        for int_key in ("end_limit",):
            if int_key in row and row[int_key] is not None and (type(row[int_key]) is not int or row[int_key] < 0):
                raise ValueError(f"invalid pending_cursor.{int_key} for {pid!r}/{rel!r}")
        for hex_key in ("target_sha256", "prefix_sha256", "diff_sha256"):
            if hex_key in row and row[hex_key] is not None:
                val = row[hex_key]
                if not isinstance(val, str) or not HEX.fullmatch(val):
                    raise ValueError(f"invalid pending_cursor.{hex_key} for {pid!r}/{rel!r}")
    for list_key in ("completed_files", "completed_deleted"):
        if list_key in cursor and cursor[list_key] is not None:
            if not isinstance(cursor[list_key], list) or any(not isinstance(x, str) for x in cursor[list_key]):
                raise ValueError(f"invalid pending_cursor.{list_key} for {pid!r}")
    if "completed_shas" in cursor and cursor["completed_shas"] is not None:
        cshas = cursor["completed_shas"]
        if not isinstance(cshas, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) or not HEX.fullmatch(v)
            for k, v in cshas.items()
        ):
            raise ValueError(f"invalid pending_cursor.completed_shas for {pid!r}")
    if cursor.get("target_capsule_sha256") is not None:
        tc = cursor["target_capsule_sha256"]
        if not isinstance(tc, str) or not HEX.fullmatch(tc):
            raise ValueError(f"invalid pending_cursor.target_capsule_sha256 for {pid!r}")
    for sha_key in ("base_git_head", "target_git_head"):
        if cursor.get(sha_key) is not None and not isinstance(cursor[sha_key], str):
            raise ValueError(f"invalid pending_cursor.{sha_key} for {pid!r}")
    for bool_key in ("commits_emitted", "dirty_cursor"):
        if bool_key in cursor and cursor[bool_key] is not None and type(cursor[bool_key]) is not bool:
            raise ValueError(f"invalid pending_cursor.{bool_key} for {pid!r}")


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


def _truncate_utf8(text, max_bytes, marker=_TRUNCATION_MARKER):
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


def _snap_utf8_end(buf, pos, *, allow_zero=False):
    """Snap a byte index onto a valid UTF-8 character boundary without splitting multi-byte chars."""
    n = len(buf)
    if pos <= 0:
        return 0
    if pos >= n:
        return n
    idx = pos
    while idx > 0 and (buf[idx] & 0xC0) == 0x80:
        idx -= 1
    if idx == 0 and not allow_zero:
        end = 1
        while end < n and (buf[end] & 0xC0) == 0x80:
            end += 1
        return end
    return idx


_COMBINED_REDACT_RE = re.compile(
    f"(?P<secret>{_SECRET_REDACT_RE.pattern})|(?P<home>{_HOME_REDACT_RE.pattern})"
)


def _line_eol_bytes(raw_line):
    if raw_line.endswith(b"\r\n"):
        return raw_line[:-2], b"\r\n"
    if raw_line.endswith(b"\n"):
        return raw_line[:-1], b"\n"
    if raw_line.endswith(b"\r"):
        return raw_line[:-1], b"\r"
    return raw_line, b""


def _decode_utf8_with_spans(buf, base_offset):
    """Single-pass O(N) RFC 3629 UTF-8 decoder with U+FFFD maximal-subpart replacement and exact raw byte spans."""
    chars = []
    spans = []
    invalid_indices = set()
    pos = 0
    n = len(buf)
    while pos < n:
        b0 = buf[pos]
        if b0 < 0x80:
            chars.append(chr(b0))
            spans.append((base_offset + pos, base_offset + pos + 1))
            pos += 1
            continue
        if 0xC2 <= b0 <= 0xDF:
            if pos + 1 < n and 0x80 <= buf[pos + 1] <= 0xBF:
                chars.append(buf[pos:pos + 2].decode("utf-8"))
                spans.append((base_offset + pos, base_offset + pos + 2))
                pos += 2
            else:
                invalid_indices.add(len(chars))
                chars.append("\ufffd")
                spans.append((base_offset + pos, base_offset + pos + 1))
                pos += 1
            continue
        if 0xE0 <= b0 <= 0xEF:
            lo1 = 0xA0 if b0 == 0xE0 else 0x80
            hi1 = 0x9F if b0 == 0xED else 0xBF
            if pos + 1 >= n or not (lo1 <= buf[pos + 1] <= hi1):
                bad = 1
            elif pos + 2 >= n or not (0x80 <= buf[pos + 2] <= 0xBF):
                bad = 2
            else:
                chars.append(buf[pos:pos + 3].decode("utf-8"))
                spans.append((base_offset + pos, base_offset + pos + 3))
                pos += 3
                continue
            invalid_indices.add(len(chars))
            chars.append("\ufffd")
            spans.append((base_offset + pos, base_offset + pos + bad))
            pos += bad
            continue
        if 0xF0 <= b0 <= 0xF4:
            lo1 = 0x90 if b0 == 0xF0 else 0x80
            hi1 = 0x8F if b0 == 0xF4 else 0xBF
            if pos + 1 >= n or not (lo1 <= buf[pos + 1] <= hi1):
                bad = 1
            elif pos + 2 >= n or not (0x80 <= buf[pos + 2] <= 0xBF):
                bad = 2
            elif pos + 3 >= n or not (0x80 <= buf[pos + 3] <= 0xBF):
                bad = 3
            else:
                chars.append(buf[pos:pos + 4].decode("utf-8"))
                spans.append((base_offset + pos, base_offset + pos + 4))
                pos += 4
                continue
            invalid_indices.add(len(chars))
            chars.append("\ufffd")
            spans.append((base_offset + pos, base_offset + pos + bad))
            pos += bad
            continue
        invalid_indices.add(len(chars))
        chars.append("\ufffd")
        spans.append((base_offset + pos, base_offset + pos + 1))
        pos += 1
    return "".join(chars), spans, invalid_indices


def _build_line_segments(raw_line, r_start, *, force_pem_redact=False):
    """Build exact (raw_start, raw_end, out_bytes, is_atomic) segments for one raw line."""
    r_end = r_start + len(raw_line)
    body_b, eol_b = _line_eol_bytes(raw_line)
    if force_pem_redact:
        return [(r_start, r_end, b"[REDACTED_SECRET]" + eol_b, True)], True
    try:
        body_text = body_b.decode("utf-8", errors="strict")
        strict_utf8 = True
    except UnicodeDecodeError:
        strict_utf8 = False

    if strict_utf8:
        matches = list(_COMBINED_REDACT_RE.finditer(body_text))
        if not matches:
            return [(r_start, r_end, raw_line, False)], False
        segs = []
        c_pos = 0
        b_pos = r_start
        for m in matches:
            if m.start() > c_pos:
                gap_b = body_text[c_pos:m.start()].encode("utf-8")
                segs.append((b_pos, b_pos + len(gap_b), gap_b, False))
                b_pos += len(gap_b)
            raw_m_b = body_text[m.start():m.end()].encode("utf-8")
            rep_b = b"[REDACTED_SECRET]" if m.lastgroup == "secret" else b"[REDACTED_HOME_PATH]"
            segs.append((b_pos, b_pos + len(raw_m_b), rep_b, True))
            b_pos += len(raw_m_b)
            c_pos = m.end()
        tail_b = body_text[c_pos:].encode("utf-8") + eol_b
        if tail_b:
            segs.append((b_pos, r_end, tail_b, False))
        return segs, True

    # Non-UTF-8 line: emit fine-grained valid byte runs + 3-byte atomic U+FFFD spans so long lines never drop tails.
    body_text, char_spans, invalid_indices = _decode_utf8_with_spans(body_b, r_start)
    matches = list(_COMBINED_REDACT_RE.finditer(body_text))
    segs = []

    def _emit_plain(lo, hi):
        run_start = None
        for idx in range(lo, hi):
            if idx in invalid_indices:
                if run_start is not None:
                    b0 = char_spans[run_start][0]
                    b1 = char_spans[idx - 1][1]
                    segs.append((b0, b1, body_b[b0 - r_start:b1 - r_start], False))
                    run_start = None
                ib0, ib1 = char_spans[idx]
                segs.append((ib0, ib1, b"\xef\xbf\xbd", True))
            elif run_start is None:
                run_start = idx
        if run_start is not None:
            b0 = char_spans[run_start][0]
            b1 = char_spans[hi - 1][1]
            segs.append((b0, b1, body_b[b0 - r_start:b1 - r_start], False))

    c_pos = 0
    for m in matches:
        if m.end() <= m.start():
            continue
        if m.start() > c_pos:
            _emit_plain(c_pos, m.start())
        mb0 = char_spans[m.start()][0]
        mb1 = char_spans[m.end() - 1][1]
        rep_b = b"[REDACTED_SECRET]" if m.lastgroup == "secret" else b"[REDACTED_HOME_PATH]"
        segs.append((mb0, mb1, rep_b, True))
        c_pos = m.end()
    if c_pos < len(body_text):
        _emit_plain(c_pos, len(body_text))
    if eol_b:
        eol_start = r_start + len(body_b)
        if segs and not segs[-1][3] and segs[-1][1] == eol_start:
            ps, _pe, pb, _pa = segs[-1]
            segs[-1] = (ps, r_end, pb + eol_b, False)
        else:
            segs.append((eol_start, r_end, eol_b, False))
    return segs, bool(matches)


def _scrub_raw_lines(raw_bytes):
    """Scrub secrets (including multi-page PEM blocks) and home paths across the full buffer with exact byte segments."""
    raw_lines = raw_bytes.splitlines(keepends=True)
    if not raw_lines:
        return []
    decoded = []
    spans = []
    pos = 0
    for rb in raw_lines:
        end = pos + len(rb)
        spans.append((pos, end))
        pos = end
        body_b, _ = _line_eol_bytes(rb)
        decoded.append(body_b.decode("utf-8", errors="replace"))

    pem_flags = [False] * len(raw_lines)
    in_pem = False
    for idx, line in enumerate(decoded):
        if _PEM_BEGIN_RE.search(line):
            pem_flags[idx] = True
            in_pem = not bool(_PEM_END_RE.search(line))
            continue
        if in_pem:
            pem_flags[idx] = True
            if _PEM_END_RE.search(line):
                in_pem = False
            continue
        if _PEM_END_RE.search(line):
            back = idx - 1
            while back >= 0 and _BASE64_PEM_BODY_RE.fullmatch(decoded[back].strip()):
                pem_flags[back] = True
                back -= 1
            pem_flags[idx] = True

    rows = []
    for i, rb in enumerate(raw_lines):
        r_start, r_end = spans[i]
        segs, line_red = _build_line_segments(rb, r_start, force_pem_redact=pem_flags[i])
        full_out = b"".join(seg[2] for seg in segs)
        rows.append((r_start, r_end, full_out, line_red, segs))
    return rows


def _slice_raw_utf8_chunk(raw_bytes, start_offset, max_out_bytes, marker=_TRUNCATION_MARKER):
    """Scrub the full buffer first (closing cross-page PEM/token leaks), then slice cleanly with zero-drift byte offsets."""
    total_len = len(raw_bytes)
    if start_offset >= total_len:
        return "", total_len, False, False
    if max_out_bytes <= 0:
        return "", start_offset, True, False

    scrubbed_lines = _scrub_raw_lines(raw_bytes)
    first_idx = 0
    while first_idx < len(scrubbed_lines) and scrubbed_lines[first_idx][1] <= start_offset:
        first_idx += 1
    if first_idx >= len(scrubbed_lines):
        return "", total_len, False, False

    def _row_tail_bytes(row, offset):
        r_start, _r_end, full_out, _line_red, segs = row
        if offset <= r_start:
            return full_out, row[3]
        parts = []
        red = False
        for s_start, s_end, out_b, is_atomic in segs:
            if s_end <= offset:
                continue
            if is_atomic:
                parts.append(out_b)
                if out_b.startswith((b"[REDACTED_SECRET]", b"[REDACTED_HOME_PATH]")):
                    red = True
            else:
                local_off = max(0, offset - s_start)
                parts.append(out_b[local_off:])
        return b"".join(parts), red

    # Fast path: check if entire remaining scrubbed payload fits cleanly without truncation.
    rem_parts = []
    rem_bytes_len = 0
    rem_redacted = False
    for i in range(first_idx, len(scrubbed_lines)):
        tb, t_red = _row_tail_bytes(scrubbed_lines[i], start_offset if i == first_idx else scrubbed_lines[i][0])
        rem_parts.append(tb)
        rem_bytes_len += len(tb)
        if t_red:
            rem_redacted = True
    if rem_bytes_len <= max_out_bytes:
        return b"".join(rem_parts).decode("utf-8", errors="replace"), total_len, False, rem_redacted

    marker_bytes = marker.encode("utf-8")
    if max_out_bytes <= len(marker_bytes):
        return marker_bytes[:max_out_bytes].decode("utf-8", errors="ignore"), start_offset, True, False

    avail = max_out_bytes - len(marker_bytes)
    acc = []
    acc_len = 0
    any_redacted = False
    last_raw_end = start_offset

    for i in range(first_idx, len(scrubbed_lines)):
        r_start, r_end, _full_out, _line_red, segs = scrubbed_lines[i]
        line_off = start_offset if i == first_idx else r_start
        tb, t_red = _row_tail_bytes(scrubbed_lines[i], line_off)
        if acc_len + len(tb) <= avail:
            acc.append(tb)
            acc_len += len(tb)
            last_raw_end = r_end
            if t_red:
                any_redacted = True
            continue
        if acc:
            # Stop cleanly at the last complete line boundary before exceeding avail.
            break
        # Single line > avail: slice using exact raw-to-scrubbed segments (0 rounding drift, 0 split redaction tokens).
        for s_start, s_end, out_b, is_atomic in segs:
            if s_end <= line_off:
                continue
            rem_avail = avail - acc_len
            if is_atomic:
                is_red_tok = out_b.startswith((b"[REDACTED_SECRET]", b"[REDACTED_HOME_PATH]"))
                if len(out_b) <= rem_avail:
                    acc.append(out_b)
                    acc_len += len(out_b)
                    last_raw_end = s_end
                    if is_red_tok:
                        any_redacted = True
                    continue
                if acc:
                    break
                # Extreme case: single atomic segment exceeds entire avail budget -> emit safely truncated & advance past it.
                cut = _snap_utf8_end(out_b, rem_avail, allow_zero=True)
                acc.append(out_b[:cut])
                acc_len += cut
                last_raw_end = s_end
                if is_red_tok:
                    any_redacted = True
                break
            local_off = max(0, line_off - s_start)
            tail = out_b[local_off:]
            if len(tail) <= rem_avail:
                acc.append(tail)
                acc_len += len(tail)
                last_raw_end = s_end
                continue
            take = _snap_utf8_end(tail, rem_avail, allow_zero=bool(acc))
            if take > rem_avail:
                take = _snap_utf8_end(tail, rem_avail, allow_zero=True)
            if take > 0:
                acc.append(tail[:take])
                acc_len += take
                last_raw_end = s_start + local_off + take
            break
        break

    out_text = b"".join(acc).decode("utf-8", errors="replace") + marker
    if len(out_text.encode("utf-8")) > max_out_bytes:
        out_text, _ = _truncate_utf8(b"".join(acc).decode("utf-8", errors="replace"), max_out_bytes, marker=marker)
    return out_text, last_raw_end, last_raw_end < total_len, any_redacted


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


def _load_pending_partial_workspaces(root, *, layout=None, portable=False):
    if portable:
        return []
    root_path = Path(root)
    cfg_dir = _layout_config_dir(root_path, layout=layout)
    state_rel = f"{cfg_dir}/{EVOLUTION_STATE_NAME}"
    candidate = root_path / state_rel
    try:
        candidate.lstat()
    except OSError:
        return []
    resolved_root = root_path.resolve(strict=True)
    data = validate_evolution_state_data(read_json(resolved_root, state_rel))
    pending = []
    for pid, entry in sorted(data.get("workspaces", {}).items()):
        pc = entry.get("pending_cursor") if isinstance(entry, dict) else None
        if isinstance(pc, dict) and pc.get("files"):
            pending.append(pid)
    return pending


def evolution_status(root, *, layout=None, portable=False, now=None):
    """Compute read-only, zero-network Living Evolution Radar status (<10 ms)."""
    now_dt = _parse_utc(now, label="now") if now is not None else datetime.now(timezone.utc)
    prefs, has_local_file = load_user_preferences(root, layout=layout, portable=portable)
    cfg = prefs["evolution_radar"]
    enabled = cfg["enabled"]
    cadence_days = cfg["cadence_days"]
    last_scan_at = cfg["last_scan_at"]
    snooze_until = cfg["snooze_until"]
    pending_partial = _load_pending_partial_workspaces(root, layout=layout, portable=portable)

    days_since = None
    if last_scan_at is not None:
        last_dt = _parse_utc(last_scan_at, label="last_scan_at")
        days_since = max(0, int((now_dt - last_dt).total_seconds() // 86400))

    if not enabled:
        status = "DISABLED"
    elif snooze_until is not None and _parse_utc(snooze_until, label="snooze_until") > now_dt:
        status = "SNOOZED"
    elif pending_partial:
        status = "DUE"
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
        if pending_partial:
            ws_list = ", ".join(pending_partial[:3])
            suffix = f" (+{len(pending_partial) - 3} more)" if len(pending_partial) > 3 else ""
            age_txt = f"unread truncated deltas pending in {ws_list}{suffix}"
        else:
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
        "pending_partial_workspaces": pending_partial,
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


def _read_workspace_signal_meta(ws_dir, *, include_bytes=False):
    """Read SHA-256/size metadata for present signal and optional metadata files without following links."""
    files_meta = {}
    raw_map = {} if include_bytes else None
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
        if include_bytes:
            raw_map[rel] = raw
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
    if include_bytes:
        return files_meta, capsule_sha, raw_map
    return files_meta, capsule_sha


def _read_git_blob_text(ws_dir, ref, rel):
    show_rc, show_out, show_err = _run_git(ws_dir, ["show", f"{ref}:{rel}"])
    if show_rc == 0:
        return show_out, None
    se = (show_err or "").lower()
    missing_in_tree = show_rc != -1 and any(
        tok in se for tok in ("does not exist in", "exists on disk, but not in", "path '")
    )
    if missing_in_tree:
        return "", None
    return None, (show_err or "").strip() or f"git show {ref}:{rel} failed (rc={show_rc})"


def _scrub_git_diff_if_pem(ws_dir, rel, diff_out, base_ref, head_ref=None, *, dirty_raw=None):
    """Inspect full base & target versions for PEM markers so even short-line mid-PEM edits never leak key data."""
    if not diff_out:
        return diff_out, False, None
    old_text, old_err = _read_git_blob_text(ws_dir, base_ref, rel)
    if old_err is not None:
        return None, False, old_err
    if head_ref is not None:
        new_text, new_err = _read_git_blob_text(ws_dir, head_ref, rel)
        if new_err is not None:
            return None, False, new_err
    else:
        new_text = dirty_raw.decode("utf-8", errors="replace") if dirty_raw is not None else ""
    pem_present = any(
        _PEM_BEGIN_RE.search(txt) or _PEM_END_RE.search(txt)
        for txt in (old_text, new_text)
        if txt
    )
    if not pem_present:
        return diff_out, False, None
    old_s, old_red = _scrub_snippet(old_text)
    new_s, new_red = _scrub_snippet(new_text)
    rebuilt = "".join(
        difflib.unified_diff(
            old_s.splitlines(keepends=True),
            new_s.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
            n=2,
        )
    )
    if not rebuilt:
        rebuilt = f"--- a/{rel}\n+++ b/{rel}\n@@ -1 +1 @@\n-[REDACTED_SECRET]\n+[REDACTED_SECRET]\n"
        return rebuilt, True, None
    return rebuilt, bool(old_red or new_red), None


def _git_error_result(mode_label, prev_entry, error_msg, *, last_sha=None, head_sha=None):
    prev_cursor = prev_entry.get("pending_cursor") if isinstance(prev_entry, dict) else None
    return {
        "mode": mode_label,
        "status": "ERROR",
        "watermark_status": "GIT_ERROR",
        "error": error_msg,
        "last_git_head": last_sha,
        "current_git_head": head_sha,
        "prev_pending_cursor": prev_cursor,
        "commits": [],
        "total_diff_bytes": 0,
        "truncated": False,
        "has_more": False,
        "files": [],
        "next_watermark": prev_entry if isinstance(prev_entry, dict) and prev_entry else None,
        "full_target_watermark": prev_entry if isinstance(prev_entry, dict) and prev_entry else None,
    }


def _extract_git_workspace(ws_dir, prev_entry, *, include_dirty=False):
    mode_label = "git+dirty" if include_dirty else "git"
    last_sha = prev_entry.get("last_git_head") if isinstance(prev_entry, dict) else None
    prev_cursor = (
        prev_entry.get("pending_cursor")
        if isinstance(prev_entry, dict)
        and isinstance(prev_entry.get("pending_cursor"), dict)
        and prev_entry["pending_cursor"].get("mode") == "git"
        and prev_entry["pending_cursor"].get("files")
        else None
    )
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
    if include_dirty:
        files_meta, capsule_sha, raw_map = _read_workspace_signal_meta(ws_dir, include_bytes=True)
    else:
        files_meta, capsule_sha = _read_workspace_signal_meta(ws_dir)
        raw_map = {}
    full_target_watermark = {
        "mode": "git",
        "last_git_head": head_sha,
        "capsule_sha256": capsule_sha,
        "files": files_meta,
        "pending_cursor": None,
    }

    if last_sha == head_sha and not include_dirty:
        if prev_cursor is None or prev_cursor.get("dirty_cursor"):
            preserved = (
                {**prev_entry}
                if prev_cursor is not None and isinstance(prev_entry, dict)
                else full_target_watermark
            )
            return {
                "mode": mode_label,
                "status": "UNCHANGED",
                "watermark_status": "UP_TO_DATE",
                "last_git_head": last_sha,
                "current_git_head": head_sha,
                "prev_pending_cursor": prev_cursor,
                "commits": [],
                "total_diff_bytes": 0,
                "truncated": False,
                "has_more": False,
                "files": [],
                "next_watermark": preserved,
                "full_target_watermark": full_target_watermark,
            }

    ws_budget = MAX_WORKSPACE_DIFF_BYTES
    ws_truncated = False
    total_bytes = 0
    watermark_status = "ADVANCE_CLEAN"
    commits = []

    # Reconcile any active partial cursor against current HEAD.
    active_cursor = prev_cursor
    prev_target = active_cursor.get("target_git_head") if active_cursor else None
    prev_completed = set(active_cursor.get("completed_files") or []) if active_cursor else set()
    prev_completed_shas = dict(active_cursor.get("completed_shas") or {}) if active_cursor else {}
    prev_pc_files = dict(active_cursor.get("files") or {}) if active_cursor else {}
    cursor_advanced_head = False

    if active_cursor is not None and prev_target and prev_target != head_sha:
        t_rc, _, t_err = _run_git(ws_dir, ["merge-base", "--is-ancestor", prev_target, head_sha])
        if t_rc == -1 or (t_rc not in (0, 1, 128)):
            return _git_error_result(
                mode_label,
                prev_entry,
                (t_err or "").strip() or f"git merge-base failed (rc={t_rc})",
                last_sha=last_sha,
                head_sha=head_sha,
            )
        if t_rc == 0:
            cursor_advanced_head = True
        else:
            # Target commit was rebased away; discard cursor and scan from scratch.
            active_cursor = None
            prev_completed = set()
            prev_completed_shas = {}
            prev_pc_files = {}
            prev_target = None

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
            active_cursor = None
            prev_completed = set()
            prev_completed_shas = {}
            prev_pc_files = {}
            prev_target = None
        else:
            skip_commits = bool(
                active_cursor is not None
                and active_cursor.get("commits_emitted")
                and prev_target == head_sha
            )
            if not skip_commits:
                log_base = prev_target if (cursor_advanced_head and prev_target) else last_sha
                log_rc, log_out, log_err = _run_git(
                    ws_dir,
                    ["log", "--oneline", "-n", "20", f"{log_base}..{head_sha}", "--", *SIGNAL_FILES, *OPTIONAL_METADATA_FILES],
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
    next_pending_files = {}
    next_completed_files = set()
    next_completed_shas = {}

    for rel in SIGNAL_FILES:
        if active_cursor is not None and rel in prev_completed and not include_dirty:
            if not cursor_advanced_head:
                next_completed_files.add(rel)
                continue

        parts = []
        pre_redacted = False
        strategy = "GIT_DIFF"
        if active_cursor is not None and rel in prev_completed and not cursor_advanced_head:
            # Already consumed committed history through prev_target == head_sha; skip re-fetching committed diffs.
            pass
        elif active_cursor is not None and rel in prev_completed and cursor_advanced_head and prev_target:
            # Already consumed through prev_target; only inspect prev_target..head_sha for this file.
            diff_rc, diff_out, diff_err = _run_git(
                ws_dir, ["diff", "--unified=2", f"{prev_target}..{head_sha}", "--", rel]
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
                diff_out, d_red, pem_err = _scrub_git_diff_if_pem(ws_dir, rel, diff_out, prev_target, head_sha)
                if pem_err is not None:
                    return _git_error_result(mode_label, prev_entry, pem_err, last_sha=last_sha, head_sha=head_sha)
                pre_redacted = pre_redacted or d_red
                parts.append(diff_out)
        elif watermark_status in {"INITIAL_BASELINE", "WATERMARK_RESET_REBASED"}:
            strategy = "HEAD_SNAPSHOT_BOUNDED"
            show_out, show_err = _read_git_blob_text(ws_dir, head_sha, rel)
            if show_err is not None:
                return _git_error_result(
                    mode_label,
                    prev_entry,
                    show_err,
                    last_sha=last_sha,
                    head_sha=head_sha,
                )
            if show_out:
                parts.append(show_out)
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
                diff_out, d_red, pem_err = _scrub_git_diff_if_pem(ws_dir, rel, diff_out, last_sha, head_sha)
                if pem_err is not None:
                    return _git_error_result(mode_label, prev_entry, pem_err, last_sha=last_sha, head_sha=head_sha)
                pre_redacted = pre_redacted or d_red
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
                wt_out, w_red, pem_err = _scrub_git_diff_if_pem(
                    ws_dir, rel, wt_out, "HEAD", None, dirty_raw=raw_map.get(rel)
                )
                if pem_err is not None:
                    return _git_error_result(mode_label, prev_entry, pem_err, last_sha=last_sha, head_sha=head_sha)
                pre_redacted = pre_redacted or w_red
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
                if ls_out.strip() and rel in raw_map:
                    parts.append(raw_map[rel].decode("utf-8", errors="replace"))
                    strategy = "UNTRACKED_WORKING_TREE"

        combined = "\n".join(p for p in parts if p)
        if not combined:
            next_completed_files.add(rel)
            continue

        raw_diff = combined.encode("utf-8")
        raw_diff_sha = digest(raw_diff)
        if (
            active_cursor is not None
            and include_dirty
            and not cursor_advanced_head
            and prev_completed_shas.get(rel) == raw_diff_sha
        ):
            next_completed_files.add(rel)
            next_completed_shas[rel] = raw_diff_sha
            continue
        start_offset = 0
        pc_row = prev_pc_files.get(rel) if isinstance(prev_pc_files.get(rel), dict) else None
        if (
            pc_row is not None
            and pc_row.get("diff_sha256") == raw_diff_sha
            and 0 < pc_row.get("raw_offset", 0) < len(raw_diff)
        ):
            start_offset = pc_row["raw_offset"]
        elif pc_row is not None and pc_row.get("diff_sha256") == raw_diff_sha and pc_row.get("raw_offset", 0) >= len(raw_diff):
            next_completed_files.add(rel)
            if include_dirty:
                next_completed_shas[rel] = raw_diff_sha
            continue

        min_slice_budget = min(256, MAX_FILE_DIFF_BYTES) if file_entries else len(_TRUNCATION_MARKER_BYTES) + 1
        if ws_budget < min_slice_budget:
            ws_truncated = True
            next_pending_files[rel] = {
                "raw_offset": start_offset,
                "diff_sha256": raw_diff_sha,
                "strategy": strategy,
            }
            continue

        cap = min(MAX_FILE_DIFF_BYTES, ws_budget)
        bounded, next_off, file_trunc, redacted = _slice_raw_utf8_chunk(raw_diff, start_offset, cap)
        byte_len = len(bounded.encode("utf-8"))
        ws_budget -= byte_len
        total_bytes += byte_len
        if file_trunc:
            ws_truncated = True
            next_pending_files[rel] = {
                "raw_offset": next_off,
                "diff_sha256": raw_diff_sha,
                "strategy": strategy,
            }
        else:
            next_completed_files.add(rel)
            if include_dirty:
                next_completed_shas[rel] = raw_diff_sha
        file_entries.append({
            "path": rel,
            "strategy": strategy,
            "bytes": byte_len,
            "raw_start_offset": start_offset,
            "raw_end_offset": next_off,
            "raw_total_bytes": len(raw_diff),
            "truncated": file_trunc,
            "redacted": bool(redacted or pre_redacted),
            "diff": bounded,
        })

    has_more = bool(next_pending_files)
    if has_more:
        out_wm_status = "PARTIAL_CURSOR"
        prev_files_keep = prev_entry.get("files", {}) if isinstance(prev_entry, dict) and isinstance(prev_entry.get("files"), dict) else {}
        prev_cap_keep = prev_entry.get("capsule_sha256") if isinstance(prev_entry, dict) else None
        next_watermark = {
            "mode": "git",
            "last_git_head": last_sha,
            "capsule_sha256": prev_cap_keep,
            "files": prev_files_keep,
            "pending_cursor": {
                "mode": "git",
                "base_git_head": last_sha,
                "target_git_head": head_sha,
                "commits_emitted": True,
                "dirty_cursor": bool(include_dirty and last_sha == head_sha),
                "completed_files": sorted(next_completed_files),
                **({"completed_shas": next_completed_shas} if include_dirty and next_completed_shas else {}),
                "files": next_pending_files,
            },
        }
    else:
        out_wm_status = watermark_status
        next_watermark = full_target_watermark

    if watermark_status == "INITIAL_BASELINE" and active_cursor is None:
        status = "INITIAL_BASELINE"
    elif file_entries or has_more or watermark_status == "WATERMARK_RESET_REBASED":
        status = "CHANGED"
    else:
        status = "UNCHANGED"

    return {
        "mode": mode_label,
        "status": status,
        "watermark_status": out_wm_status,
        "last_git_head": last_sha,
        "current_git_head": head_sha,
        "prev_pending_cursor": prev_cursor,
        "commits": commits,
        "total_diff_bytes": total_bytes,
        "truncated": ws_truncated,
        "has_more": has_more,
        "files": file_entries,
        "next_watermark": next_watermark,
        "full_target_watermark": full_target_watermark,
    }


def _extract_non_git_workspace(ws_dir, prev_entry):
    files_meta, capsule_sha, raw_map = _read_workspace_signal_meta(ws_dir, include_bytes=True)
    prev_capsule = prev_entry.get("capsule_sha256") if isinstance(prev_entry, dict) else None
    prev_files = prev_entry.get("files", {}) if isinstance(prev_entry, dict) and isinstance(prev_entry.get("files"), dict) else {}
    prev_cursor = (
        prev_entry.get("pending_cursor")
        if isinstance(prev_entry, dict)
        and isinstance(prev_entry.get("pending_cursor"), dict)
        and prev_entry["pending_cursor"].get("mode") == "non_git"
        and prev_entry["pending_cursor"].get("files")
        else None
    )
    full_target_watermark = {
        "mode": "non_git",
        "last_git_head": None,
        "capsule_sha256": capsule_sha,
        "files": files_meta,
        "pending_cursor": None,
    }

    if prev_cursor is None and prev_capsule == capsule_sha:
        return {
            "mode": "non_git",
            "status": "UNCHANGED",
            "watermark_status": "UP_TO_DATE",
            "last_git_head": None,
            "current_git_head": None,
            "prev_capsule_sha256": prev_capsule,
            "prev_pending_cursor": None,
            "commits": [],
            "total_diff_bytes": 0,
            "truncated": False,
            "has_more": False,
            "files": [],
            "next_watermark": full_target_watermark,
            "full_target_watermark": full_target_watermark,
        }

    ws_budget = MAX_WORKSPACE_DIFF_BYTES
    ws_truncated = False
    total_bytes = 0
    file_entries = []

    prev_completed_shas = dict(prev_cursor.get("completed_shas") or {}) if prev_cursor else {}
    prev_completed_deleted = set(prev_cursor.get("completed_deleted") or []) if prev_cursor else set()
    prev_pc_files = dict(prev_cursor.get("files") or {}) if prev_cursor else {}

    next_pending_files = {}
    next_completed_shas = {}
    next_completed_deleted = set()
    partial_files_meta = {k: dict(v) for k, v in prev_files.items() if isinstance(v, dict)}

    for rel in SIGNAL_FILES:
        if rel not in files_meta:
            if rel in prev_files or rel in prev_pc_files:
                if rel in prev_completed_deleted:
                    next_completed_deleted.add(rel)
                    partial_files_meta.pop(rel, None)
                    continue
                marker_del = "[SIGNAL_FILE_DELETED]"
                del_bytes = len(marker_del.encode("utf-8"))
                if ws_budget < del_bytes:
                    ws_truncated = True
                    next_pending_files[rel] = {"raw_offset": 0, "strategy": "DELETED"}
                    continue
                ws_budget -= del_bytes
                total_bytes += del_bytes
                next_completed_deleted.add(rel)
                partial_files_meta.pop(rel, None)
                file_entries.append({
                    "path": rel,
                    "strategy": "DELETED",
                    "bytes": del_bytes,
                    "raw_start_offset": 0,
                    "raw_end_offset": 0,
                    "raw_total_bytes": 0,
                    "truncated": False,
                    "redacted": False,
                    "diff": marker_del,
                })
            continue

        cur = files_meta[rel]
        if prev_cursor is not None and prev_completed_shas.get(rel) == cur["sha256"]:
            next_completed_shas[rel] = cur["sha256"]
            partial_files_meta[rel] = cur
            continue

        old = prev_files.get(rel) if isinstance(prev_files.get(rel), dict) else None
        pc_row = prev_pc_files.get(rel) if isinstance(prev_pc_files.get(rel), dict) else None
        if pc_row is None and old and old.get("sha256") == cur["sha256"]:
            next_completed_shas[rel] = cur["sha256"]
            partial_files_meta[rel] = cur
            continue

        raw = raw_map[rel]
        old_offset = old.get("byte_offset") if old and type(old.get("byte_offset")) is int else None
        old_sha = old.get("sha256") if old else None

        if pc_row is not None and pc_row.get("strategy") != "DELETED":
            pc_off = pc_row.get("raw_offset", 0)
            pc_limit = pc_row.get("end_limit")
            if pc_row.get("target_sha256") == cur["sha256"]:
                strategy = pc_row.get("strategy") or "APPENDED_TAIL"
                target_bytes = raw[:pc_limit] if (type(pc_limit) is int and 0 <= pc_limit <= len(raw)) else raw
                start_offset = min(pc_off, len(target_bytes))
            elif (
                0 < pc_off <= len(raw)
                and pc_row.get("prefix_sha256")
                and digest(raw[:pc_off]) == pc_row.get("prefix_sha256")
            ):
                # File grew by pure append while paging -> continue seamlessly from pc_off without data loss.
                strategy = "APPENDED_TAIL"
                target_bytes = raw
                start_offset = pc_off
            else:
                strategy = "REWRITTEN_FULL_BOUNDED"
                target_bytes = raw
                start_offset = 0
        elif old is None:
            strategy = "INITIAL_BASELINE_BOUNDED"
            target_bytes = raw
            start_offset = 0
        elif old_offset is not None and 0 < old_offset < len(raw) and digest(raw[:old_offset]) == old_sha:
            strategy = "APPENDED_TAIL"
            target_bytes = raw
            start_offset = old_offset
        elif rel == "CHANGELOG.md" and old_offset is not None and len(raw) > old_offset:
            added_len = len(raw) - old_offset
            if digest(raw[added_len:]) == old_sha:
                strategy = "TOP_INSERTED_BOUNDED"
                target_bytes = raw[:added_len]
                start_offset = 0
            else:
                strategy = "REWRITTEN_FULL_BOUNDED"
                target_bytes = raw
                start_offset = 0
        else:
            strategy = "REWRITTEN_FULL_BOUNDED"
            target_bytes = raw
            start_offset = 0

        if start_offset >= len(target_bytes):
            next_completed_shas[rel] = cur["sha256"]
            partial_files_meta[rel] = cur
            continue

        min_slice_budget = min(256, MAX_FILE_DIFF_BYTES) if file_entries else len(_TRUNCATION_MARKER_BYTES) + 1
        if ws_budget < min_slice_budget:
            ws_truncated = True
            next_pending_files[rel] = {
                "raw_offset": start_offset,
                "end_limit": len(target_bytes),
                "target_sha256": cur["sha256"],
                "prefix_sha256": digest(target_bytes[:start_offset]),
                "strategy": strategy,
            }
            continue

        cap = min(MAX_FILE_DIFF_BYTES, ws_budget)
        bounded, next_off, file_trunc, redacted = _slice_raw_utf8_chunk(target_bytes, start_offset, cap)
        byte_len = len(bounded.encode("utf-8"))
        ws_budget -= byte_len
        total_bytes += byte_len
        if file_trunc:
            ws_truncated = True
            next_pending_files[rel] = {
                "raw_offset": next_off,
                "end_limit": len(target_bytes),
                "target_sha256": cur["sha256"],
                "prefix_sha256": digest(target_bytes[:next_off]),
                "strategy": strategy,
            }
            if strategy in {"APPENDED_TAIL", "INITIAL_BASELINE_BOUNDED", "REWRITTEN_FULL_BOUNDED"} and len(target_bytes) == len(raw):
                partial_files_meta[rel] = {
                    "sha256": digest(raw[:next_off]),
                    "byte_offset": next_off,
                    "line_count": len(raw[:next_off].splitlines()),
                    "tail_sha256": digest(raw[max(0, next_off - 512):next_off]) if next_off else digest(b""),
                }
        else:
            next_completed_shas[rel] = cur["sha256"]
            partial_files_meta[rel] = cur
        file_entries.append({
            "path": rel,
            "strategy": strategy,
            "bytes": byte_len,
            "raw_start_offset": start_offset,
            "raw_end_offset": next_off,
            "raw_total_bytes": len(target_bytes),
            "truncated": file_trunc,
            "redacted": redacted,
            "diff": bounded,
        })

    has_more = bool(next_pending_files)
    if has_more:
        watermark_status = "PARTIAL_CURSOR"
        next_watermark = {
            "mode": "non_git",
            "last_git_head": None,
            "capsule_sha256": prev_capsule,
            "files": partial_files_meta,
            "pending_cursor": {
                "mode": "non_git",
                "target_capsule_sha256": capsule_sha,
                "completed_files": sorted(next_completed_shas),
                "completed_shas": next_completed_shas,
                "completed_deleted": sorted(next_completed_deleted),
                "files": next_pending_files,
            },
        }
    else:
        watermark_status = "INITIAL_BASELINE" if (prev_capsule is None and prev_cursor is None) else "CAPSULE_CHANGED"
        next_watermark = full_target_watermark

    if prev_capsule is None and prev_cursor is None:
        status = "INITIAL_BASELINE"
    elif file_entries or has_more:
        status = "CHANGED"
    else:
        status = "UNCHANGED"

    return {
        "mode": "non_git",
        "status": status,
        "watermark_status": watermark_status,
        "last_git_head": None,
        "current_git_head": None,
        "prev_capsule_sha256": prev_capsule,
        "prev_pending_cursor": prev_cursor,
        "commits": [],
        "total_diff_bytes": total_bytes,
        "truncated": ws_truncated,
        "has_more": has_more,
        "files": file_entries,
        "next_watermark": next_watermark,
        "full_target_watermark": full_target_watermark,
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


def _entry_source_ids(entry):
    seen = set()
    ordered = []
    raw_list = entry.get("source_ids")
    if isinstance(raw_list, list):
        for item in raw_list:
            if isinstance(item, str) and item.strip():
                key = item.strip().casefold()
                if key not in seen:
                    seen.add(key)
                    ordered.append(item.strip())
    single = entry.get("source_id")
    if isinstance(single, str) and single.strip():
        key = single.strip().casefold()
        if key not in seen:
            seen.add(key)
            ordered.append(single.strip())
    return ordered


def _entry_refs(entry):
    seen = set()
    ordered = []
    raw_list = entry.get("refs")
    if isinstance(raw_list, list):
        for item in raw_list:
            if isinstance(item, str) and item.strip():
                norm = " ".join(item.split())
                key = norm.casefold()
                if key not in seen:
                    seen.add(key)
                    ordered.append(norm)
    single = entry.get("ref")
    if isinstance(single, str) and single.strip():
        norm = " ".join(single.split())
        key = norm.casefold()
        if key not in seen:
            seen.add(key)
            ordered.append(norm)
    return ordered


def filter_declined_candidates(candidates, ledger_data):
    """Layer-1 deterministic DECLINED filter matching ONLY normalized canonical_slug or recorded source_ids."""
    declined_slugs = {}
    declined_sources = {}
    for entry in ledger_data.get("entries", []):
        if not isinstance(entry, dict) or entry.get("decision") != "DECLINED":
            continue
        c_slug = entry.get("canonical_slug")
        if isinstance(c_slug, str) and c_slug.strip():
            declined_slugs[c_slug.strip().casefold()] = entry
        for sid in _entry_source_ids(entry):
            declined_sources[sid.casefold()] = entry

    active = []
    suppressed = []
    for cand in candidates:
        if not isinstance(cand, dict):
            raise ValueError("each candidate must be a JSON object")
        c_slug = str(cand.get("canonical_slug") or "").strip().casefold()
        cand_sids = _entry_source_ids(cand)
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
        else:
            matched_entry = next((declined_sources[s.casefold()] for s in cand_sids if s.casefold() in declined_sources), None)
            if matched_entry is not None:
                suppressed.append({
                    "candidate": cand,
                    "matched_on": "source_id",
                    "ledger_slug": matched_entry["canonical_slug"],
                    "reason": matched_entry.get("reason", ""),
                    "reconsider_only_if": matched_entry.get("reconsider_only_if", ""),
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
        "workspaces_with_more": sorted(name for name, row in scanned.items() if row.get("has_more")),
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
            "declined_source_ids": sorted({
                sid for e in declined_entries for sid in _entry_source_ids(e)
            }),
        },
    }


def _normalize_evaluation_block(raw_eval, c_slug):
    if raw_eval is None:
        return None
    if not isinstance(raw_eval, dict):
        raise ValueError(f"decision {c_slug!r} evaluation must be a JSON object")
    allowed_eval_keys = frozenset({
        "trigger_collision",
        "quality_impact",
        "cost_impact",
        "regression_check",
        "no_loss_consumer",
        "safety_equivalence_verified",
    })
    extra = sorted(set(raw_eval) - allowed_eval_keys)
    if extra:
        raise ValueError(f"decision {c_slug!r} evaluation contains unsupported keys: {extra}")
    cleaned = {}
    for key, val in raw_eval.items():
        if key == "safety_equivalence_verified":
            if type(val) is not bool:
                raise ValueError(f"decision {c_slug!r} evaluation.safety_equivalence_verified must be a boolean")
            cleaned[key] = val
        elif val is not None:
            if not isinstance(val, str):
                raise ValueError(f"decision {c_slug!r} evaluation.{key} must be a string")
            norm = " ".join(val.split())
            if norm:
                cleaned[key] = norm
    return cleaned or None


def _normalize_decision_entry(raw, *, cycle_seq, run_id, timestamp):
    if not isinstance(raw, dict):
        raise ValueError("each decision entry must be a JSON object")
    c_slug = str(raw.get("canonical_slug") or "").strip().lower()
    if not _SLUG_RE.fullmatch(c_slug):
        raise ValueError(f"invalid canonical_slug: {raw.get('canonical_slug')!r}")
    decision = str(raw.get("decision") or "").strip().upper()
    if decision not in VALID_DECISIONS:
        raise ValueError(f"invalid decision {decision!r}; expected one of {sorted(VALID_DECISIONS)}")
    raw_action = raw.get("lifecycle_action")
    if raw_action is None or (isinstance(raw_action, str) and not raw_action.strip()):
        lifecycle_action = _DEFAULT_ACTION_BY_DECISION[decision]
    elif isinstance(raw_action, str):
        lifecycle_action = raw_action.strip().upper()
    else:
        raise ValueError(f"decision {c_slug!r} lifecycle_action must be a string")
    if lifecycle_action not in VALID_LIFECYCLE_ACTIONS:
        raise ValueError(
            f"invalid lifecycle_action {lifecycle_action!r} for {c_slug!r}; expected one of {sorted(VALID_LIFECYCLE_ACTIONS)}"
        )
    reason = " ".join(str(raw.get("reason") or "").split())
    if not reason:
        raise ValueError(f"decision {c_slug!r} requires a non-empty reason")
    source_id = raw.get("source_id")
    if source_id is not None:
        source_id = str(source_id).strip() or None
    raw_sids = raw.get("source_ids")
    if raw_sids is not None and (not isinstance(raw_sids, list) or any(not isinstance(x, str) for x in raw_sids)):
        raise ValueError(f"decision {c_slug!r} source_ids must be a list of strings")
    source_ids = _entry_source_ids({"source_id": source_id, "source_ids": raw_sids or []})
    if source_id is None and source_ids:
        source_id = source_ids[0]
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
    replace_targets = raw.get("replace_target_projects", False)
    if type(replace_targets) is not bool:
        raise ValueError(f"decision {c_slug!r} replace_target_projects must be a boolean")
    ref = raw.get("ref")
    if ref is not None:
        ref = " ".join(str(ref).split()) or None
    raw_refs = raw.get("refs")
    if raw_refs is not None and (not isinstance(raw_refs, list) or any(not isinstance(x, str) for x in raw_refs)):
        raise ValueError(f"decision {c_slug!r} refs must be a list of strings")
    refs = _entry_refs({"ref": ref, "refs": raw_refs or []})
    if ref is None and refs:
        ref = refs[0]

    category = raw.get("category")
    if category is not None:
        if not isinstance(category, str):
            raise ValueError(f"decision {c_slug!r} category must be a string")
        category = category.strip().lower() or None
    replaced_by = raw.get("replaced_by")
    if replaced_by is not None:
        if not isinstance(replaced_by, str):
            raise ValueError(f"decision {c_slug!r} replaced_by must be a string")
        replaced_by = " ".join(replaced_by.split()) or None
    evaluation = _normalize_evaluation_block(raw.get("evaluation"), c_slug)

    # Validate Controlled Self-Pruning safety & 4-axis No-Loss invariants.
    out = {
        "canonical_slug": c_slug,
        "source_id": source_id,
        "source_ids": source_ids,
        "decision": decision,
        "lifecycle_action": lifecycle_action,
        "reason": reason,
        "tags": clean_tags,
        "reconsider_only_if": reconsider,
        "target_projects": sorted({t.strip() for t in targets if t.strip()}),
        "ref": ref,
        "refs": refs,
        "cycle_seq": cycle_seq,
        "run_id": run_id,
        "updated_at": timestamp,
    }
    if category is not None:
        out["category"] = category
    if replaced_by is not None:
        out["replaced_by"] = replaced_by
    if evaluation is not None:
        out["evaluation"] = evaluation
    if replace_targets:
        out["_replace_target_projects"] = True
    _validate_pruning_invariants(out)
    return out


def _validate_pruning_invariants(entry, *, prior_category=None, prior_tags=None):
    """Enforce protected safety/fallback exemptions (category + tags) and 4-axis No-Loss evaluation."""
    c_slug = entry.get("canonical_slug")
    decision = entry.get("decision")
    lifecycle_action = entry.get("lifecycle_action")
    evaluation = entry.get("evaluation") if isinstance(entry.get("evaluation"), dict) else None
    replaced_by = entry.get("replaced_by")

    prior_norm = prior_category.strip().lower() if isinstance(prior_category, str) and prior_category.strip() else None
    cur_norm = entry.get("category").strip().lower() if isinstance(entry.get("category"), str) and entry.get("category").strip() else None
    if prior_norm in PROTECTED_SAFETY_CATEGORIES and cur_norm != prior_norm:
        raise ValueError(
            f"cannot downgrade or remove protected safety/fallback category {prior_norm!r} for {c_slug!r}"
        )

    cur_tags = {t.strip().lower() for t in (entry.get("tags") or []) if isinstance(t, str) and t.strip()}
    prev_tags = {t.strip().lower() for t in (prior_tags or []) if isinstance(t, str) and t.strip()}
    dropped_protected_tags = sorted((prev_tags & PROTECTED_SAFETY_CATEGORIES) - cur_tags)
    if dropped_protected_tags:
        raise ValueError(
            f"cannot remove protected safety/fallback tag {dropped_protected_tags[0]!r} for {c_slug!r}"
        )

    if lifecycle_action in {"PRUNE", "REPLACE", "MERGE"}:
        norm_slug = c_slug.strip().lower() if isinstance(c_slug, str) else ""
        if isinstance(replaced_by, str) and replaced_by.strip() and replaced_by.strip().lower() == norm_slug:
            raise ValueError(
                f"lifecycle_action={lifecycle_action} for {c_slug!r} cannot self-reference replaced_by={replaced_by!r}"
            )
        nlc = evaluation.get("no_loss_consumer") if isinstance(evaluation, dict) else None
        if isinstance(nlc, str) and nlc.strip() and nlc.strip().lower() == norm_slug:
            raise ValueError(
                f"lifecycle_action={lifecycle_action} for {c_slug!r} cannot self-reference no_loss_consumer={nlc!r}"
            )

    effective_categories = {c for c in (cur_norm, prior_norm) if c} | cur_tags | prev_tags
    protected_hits = sorted(effective_categories & PROTECTED_SAFETY_CATEGORIES)
    if lifecycle_action in _PRUNING_MUTATION_ACTIONS and protected_hits:
        needs_replacement = lifecycle_action in {"PRUNE", "REPLACE", "MERGE"}
        has_equiv = bool(evaluation and evaluation.get("safety_equivalence_verified") is True)
        if not has_equiv or (needs_replacement and not replaced_by):
            req_msg = (
                "non-empty replaced_by and evaluation.safety_equivalence_verified=true"
                if needs_replacement
                else "evaluation.safety_equivalence_verified=true"
            )
            raise ValueError(
                f"protected safety/fallback category {protected_hits[0]!r} for {c_slug!r} cannot apply "
                f"lifecycle_action={lifecycle_action} without {req_msg}"
            )

    if decision == "ADOPTED" and lifecycle_action in _PRUNING_MUTATION_ACTIONS:
        required_eval = ("no_loss_consumer", "regression_check", "quality_impact", "cost_impact")
        missing_eval = [k for k in required_eval if not (evaluation and evaluation.get(k))]
        if missing_eval:
            raise ValueError(
                f"adopted lifecycle_action={lifecycle_action} for {c_slug!r} requires evaluation fields: "
                + ", ".join(missing_eval)
            )


def _merge_decision_entry(prev, current):
    """Merge an updated decision on the same canonical_slug while preserving multi-source provenance and history."""
    merged = dict(current)
    replace_targets = bool(merged.pop("_replace_target_projects", False))
    if prev is None:
        _validate_pruning_invariants(merged)
        return merged

    combined_sids = _entry_source_ids({"source_ids": _entry_source_ids(prev) + _entry_source_ids(merged)})
    merged["source_ids"] = combined_sids
    if not merged.get("source_id") and combined_sids:
        merged["source_id"] = combined_sids[-1]

    combined_refs = _entry_refs({"refs": _entry_refs(prev) + _entry_refs(merged)})
    merged["refs"] = combined_refs
    if not merged.get("ref") and combined_refs:
        merged["ref"] = combined_refs[-1]

    prev_tags = prev.get("tags") if isinstance(prev.get("tags"), list) else []
    merged["tags"] = sorted(set(prev_tags) | set(merged.get("tags") or []))

    if not replace_targets:
        prev_targets = prev.get("target_projects") if isinstance(prev.get("target_projects"), list) else []
        merged["target_projects"] = sorted(set(prev_targets) | set(merged.get("target_projects") or []))

    if "category" not in merged and prev.get("category"):
        merged["category"] = prev["category"]

    # Re-validate safety/fallback & 4-axis pruning invariants AFTER inheriting/merging prior category & tags!
    _validate_pruning_invariants(merged, prior_category=prev.get("category"), prior_tags=prev.get("tags"))

    prior_history = [h for h in (prev.get("history") or []) if isinstance(h, dict)]
    prior_snap = {
        "cycle_seq": prev.get("cycle_seq", 0),
        "run_id": prev.get("run_id"),
        "decision": prev.get("decision"),
        "lifecycle_action": prev.get("lifecycle_action") or _DEFAULT_ACTION_BY_DECISION.get(prev.get("decision"), "ADD"),
        "updated_at": prev.get("updated_at"),
    }
    prior_history.append(prior_snap)
    merged["history"] = prior_history[-_MAX_DECISION_HISTORY:]
    return merged


def _md_cell(text, max_len=90):
    clean = " ".join(str(text or "-").replace("|", "/").split())
    if len(clean) > max_len:
        return clean[: max_len - 3].rstrip() + "..."
    return clean or "-"


def _format_reason_with_action(row):
    reason = str(row.get("reason") or "-")
    action = str(row.get("lifecycle_action") or "").upper()
    if action and action not in {"ADD", "DEFER", "REJECT_PROPOSAL"}:
        return f"[{action}] {reason}"
    return reason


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
                f"| {_md_cell(_format_reason_with_action(row), max_reason)} | {_md_cell(row.get('reconsider_only_if'), 60)} |"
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
                f"| {_md_cell(_format_reason_with_action(row), max_reason)} | {_md_cell(row.get('reconsider_only_if'), 60)} |"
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
                f"| {_md_cell(targets, 32)} | {_md_cell(_format_reason_with_action(row), max_reason)} |"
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


def _verify_existing_projection_guard(root_path, md_rel, *, json_rel=None, force_projection=False):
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
    expected_ledger_sha = match.group(1)
    expected_body_sha = match.group(2)
    actual_body_sha = digest(body_text.encode("utf-8"))
    if actual_body_sha != expected_body_sha:
        raise ValueError(
            f"{md_rel} body was manually edited outside DECISION_LEDGER.json; "
            "reconcile edits into DECISION_LEDGER.json or pass --force-projection"
        )
    if json_rel is not None:
        json_target = safe_path(root_path, json_rel)
        if not json_target.exists() and not json_target.is_symlink():
            raise ValueError(
                f"{md_rel} exists on disk without source {json_rel}; "
                "restore DECISION_LEDGER.json or pass --force-projection"
            )
        _check_not_link(json_target)
        _, actual_json_sha = stable_read(root_path, json_rel)
        if actual_json_sha != expected_ledger_sha:
            raise ValueError(
                f"{md_rel} header sha256 is out of sync with {json_rel} "
                "(direct JSON edit or incomplete prior projection detected); "
                "pass --force-projection after verifying DECISION_LEDGER.json"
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
            "source_ids": item.get("source_ids", []),
            "decision": item["decision"],
            "lifecycle_action": item.get("lifecycle_action"),
            "reason": item["reason"],
            "tags": item["tags"],
            "reconsider_only_if": item["reconsider_only_if"],
            "target_projects": item["target_projects"],
            "ref": item["ref"],
            "refs": item.get("refs", []),
            "category": item.get("category"),
            "replaced_by": item.get("replaced_by"),
            "evaluation": item.get("evaluation"),
        }
        for item in sorted(normalized_entries, key=lambda r: (r["canonical_slug"], r["decision"]))
    ]
    return digest(json_bytes(canonical))


def _ledger_content_sha256(ledger_obj, *, exclude_run_id=None):
    recs = {}
    for rid, row in (ledger_obj.get("recorded_runs") or {}).items():
        if rid == exclude_run_id and isinstance(row, dict):
            recs[rid] = {k: v for k, v in row.items() if k != "ledger_content_sha256"}
        else:
            recs[rid] = row
    return digest(json_bytes({
        "schema_version": ledger_obj.get("schema_version", 1),
        "cycle_seq": ledger_obj.get("cycle_seq"),
        "entries": ledger_obj.get("entries", []),
        "archived_adopted": ledger_obj.get("archived_adopted", []),
        "recorded_runs": recs,
    }))


def _watermark_plan_fingerprint(*, advance_watermarks, ack_truncated, truncated_ack_projects, planned_watermarks):
    return digest(json_bytes({
        "advance_watermarks": bool(advance_watermarks),
        "ack_truncated": bool(ack_truncated),
        "truncation_acknowledged": sorted(set(truncated_ack_projects or [])),
        "watermark_targets": planned_watermarks or {},
    }))


def _find_existing_run_snapshot(
    root_path, evo_rel, clean_run_id, expected_dec_sha, *, expected_cycle=None, expected_wm_sha=None
):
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
    if expected_wm_sha is not None:
        wm_match = re.search(r"^<!-- watermark_plan_sha256=([0-9a-f]{64}) -->\r?$", text, re.MULTILINE)
        if wm_match is None or wm_match.group(1) != expected_wm_sha:
            raise ValueError(
                f"existing uncommitted snapshot for run_id {clean_run_id!r} at {cand_rel} "
                "has different watermark plan or --ack-truncated flag"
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
        and saved_entry.get("pending_cursor") == target_wm.get("pending_cursor")
    )


def _plan_watermark_updates(
    root_path,
    layout,
    *,
    scoped_projects,
    diff_report,
    include_dirty,
    ledger_dir,
    ack_truncated=False,
):
    state = _load_evolution_state(root_path, layout)
    ws_state = dict(state.get("workspaces", {}))
    planned = {}
    truncated_ack_projects = []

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
            has_more = bool(row.get("has_more"))
            if ack_truncated and has_more and isinstance(row.get("full_target_watermark"), dict):
                next_wm = row["full_target_watermark"]
                truncated_ack_projects.append(clean_pid)
            else:
                next_wm = row.get("next_watermark")
                if ack_truncated and row.get("truncated"):
                    truncated_ack_projects.append(clean_pid)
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
                saved_cursor = prev_saved.get("pending_cursor")
                if "prev_pending_cursor" in row:
                    if saved_cursor != row.get("prev_pending_cursor"):
                        raise ValueError(
                            f"stale diff_report for workspace {clean_pid!r}: partial cursor changed since diff"
                        )
                elif saved_cursor:
                    raise ValueError(
                        f"stale diff_report for workspace {clean_pid!r}: missing prev_pending_cursor "
                        "for active partial cursor; re-run evolution-diff"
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
            if row.get("status") == "ERROR":
                continue
            has_more = bool(row.get("has_more"))
            if ack_truncated and has_more and isinstance(row.get("full_target_watermark"), dict):
                next_wm = row["full_target_watermark"]
                truncated_ack_projects.append(pid)
            else:
                next_wm = row.get("next_watermark")
                if ack_truncated and row.get("truncated"):
                    truncated_ack_projects.append(pid)
            if not isinstance(next_wm, dict):
                continue
            planned[pid] = next_wm

    if planned:
        preview_ws = dict(ws_state)
        for pid, wm in planned.items():
            preview_ws[pid] = {
                **wm,
                "last_scan_at": "2026-01-01T00:00:00Z",
                "watermark_cycle_seq": 1,
            }
        validate_evolution_state_data({"schema_version": 1, "workspaces": preview_ws})
    return planned, sorted(set(truncated_ack_projects))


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
    ack_truncated=False,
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
        # Load ledger first to detect idempotent replay after a mid-step crash between JSON and MD writes.
        ledger = load_decision_ledger(root_path, ledger_dir=ledger_dir)
        recorded_runs = dict(ledger.get("recorded_runs", {}))
        probe_normalized = [
            _normalize_decision_entry(item, cycle_seq=0, run_id=clean_run_id, timestamp=now_iso)
            for item in decisions
        ]
        dec_sha = _decisions_fingerprint(probe_normalized)

        is_replay = clean_run_id in recorded_runs
        prev_rec = recorded_runs.get(clean_run_id) if is_replay else None
        disk_json_matches_canonical = False
        if (
            is_replay
            and isinstance(prev_rec, dict)
            and prev_rec.get("decisions_sha256") == dec_sha
            and prev_rec.get("cycle_seq") == ledger["cycle_seq"]
            and isinstance(prev_rec.get("ledger_content_sha256"), str)
            and prev_rec.get("ledger_content_sha256") == _ledger_content_sha256(ledger, exclude_run_id=clean_run_id)
        ):
            jt = safe_path(root_path, json_rel)
            if _check_not_link(jt) and jt.is_file():
                _, disk_sha = stable_read(root_path, json_rel)
                disk_json_matches_canonical = disk_sha == digest(json_bytes(ledger))
        verified_inflight_replay = disk_json_matches_canonical
        # Pre-flight projection guard BEFORE writing anything on disk (skip JSON-vs-MD mismatch ONLY on verified
        # unaltered in-flight replay where raw on-disk JSON bytes match canonical serialization and content hash).
        _verify_existing_projection_guard(
            root_path,
            md_rel,
            json_rel=None if verified_inflight_replay else json_rel,
            force_projection=force_projection,
        )

        if is_replay:
            if not isinstance(prev_rec, dict) or prev_rec.get("decisions_sha256") != dec_sha:
                raise ValueError(f"run_id {clean_run_id!r} was already recorded with different decisions")
            if "ack_truncated" in prev_rec and bool(prev_rec["ack_truncated"]) != bool(ack_truncated):
                raise ValueError(f"run_id {clean_run_id!r} was already recorded with different --ack-truncated flag")
            if "advance_watermarks" in prev_rec and bool(prev_rec["advance_watermarks"]) != bool(advance_watermarks):
                raise ValueError(f"run_id {clean_run_id!r} was already recorded with different advance_watermarks flag")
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
            truncated_ack_projects = (
                list(prev_rec.get("truncation_acknowledged", []))
                if isinstance(prev_rec.get("truncation_acknowledged"), list)
                else []
            )
            if final_ledger.get("archived_adopted"):
                _atomic_write_bytes(root_path, archive_rel, _render_adopted_archive_md(final_ledger["archived_adopted"]).encode("utf-8"))
            _atomic_write_bytes(root_path, md_rel, md_bytes)
        else:
            # Validate diff_report / scoped_projects BEFORE writing snapshot or ledger.
            if advance_watermarks:
                planned_watermarks, truncated_ack_projects = _plan_watermark_updates(
                    root_path,
                    layout,
                    scoped_projects=scoped_projects,
                    diff_report=diff_report,
                    include_dirty=include_dirty,
                    ledger_dir=ledger_dir,
                    ack_truncated=ack_truncated,
                )
            else:
                planned_watermarks, truncated_ack_projects = {}, []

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

            # Merge into active entries (and latest archived entry on slug resurrection) preserving provenance,
            # history, and protected safety/fallback categories & tags.
            by_slug = {row["canonical_slug"].casefold(): row for row in ledger["entries"]}
            archived_by_slug = {}
            for arow in ledger.get("archived_adopted", []):
                if isinstance(arow, dict) and isinstance(arow.get("canonical_slug"), str):
                    ak = arow["canonical_slug"].casefold()
                    prev_a = archived_by_slug.get(ak)
                    if prev_a is None or arow.get("cycle_seq", 0) >= prev_a.get("cycle_seq", 0):
                        archived_by_slug[ak] = arow
            for item in normalized:
                slug_key = item["canonical_slug"].casefold()
                prior_row = by_slug[slug_key] if slug_key in by_slug else archived_by_slug.get(slug_key)
                by_slug[slug_key] = _merge_decision_entry(prior_row, item)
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

            wm_plan_sha = _watermark_plan_fingerprint(
                advance_watermarks=advance_watermarks,
                ack_truncated=ack_truncated,
                truncated_ack_projects=truncated_ack_projects,
                planned_watermarks=planned_watermarks,
            )
            existing_snap = _find_existing_run_snapshot(
                root_path,
                evo_rel,
                clean_run_id,
                dec_sha,
                expected_cycle=next_cycle,
                expected_wm_sha=wm_plan_sha,
            )
            if existing_snap is not None:
                snapshot_rel = existing_snap
                if authorize_write is not None:
                    authorize_write(snapshot_rel)
            else:
                # STEP 1: Write immutable Snapshot (exclusive 'xb' prevents clobbering existing run snapshot).
                snap_lines = [
                    f"<!-- decisions_sha256={dec_sha} -->",
                    f"<!-- watermark_plan_sha256={wm_plan_sha} -->",
                    f"# Evolution Radar Snapshot — {clean_run_id}",
                    "",
                    f"- **Timestamp (UTC):** `{now_iso}`",
                    f"- **Cycle Sequence:** `{next_cycle}`",
                    f"- **Summary:** {summary.strip() or 'No additional summary provided.'}",
                    f"- **Decisions Recorded:** `{len(normalized)}`",
                ]
                if truncated_ack_projects:
                    snap_lines.append(
                        f"- **Truncation Acknowledged (`--ack-truncated`):** `{', '.join(truncated_ack_projects)}`"
                    )
                snap_lines.extend([
                    "",
                    "## Decisions",
                    "| Slug | Decision | Action | Source ID | Reason |",
                    "|---|---|---|---|---|",
                ])
                if normalized:
                    for item in normalized:
                        snap_lines.append(
                            f"| `{item['canonical_slug']}` | `{item['decision']}` "
                            f"| `{item.get('lifecycle_action', 'ADD')}` "
                            f"| `{_md_cell(item.get('source_id') or '-', 32)}` | {_md_cell(item['reason'], 120)} |"
                        )
                else:
                    snap_lines.append("| _none_ | - | - | - | - |")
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
                "watermark_plan_sha256": wm_plan_sha,
                "advance_watermarks": bool(advance_watermarks),
                "ack_truncated": bool(ack_truncated),
                "snapshot_path": snapshot_rel,
                "recorded_at": now_iso,
                "watermark_targets": planned_watermarks,
                "truncation_acknowledged": truncated_ack_projects,
            }
            final_ledger = {
                "schema_version": 1,
                "cycle_seq": next_cycle,
                "entries": final_entries,
                "archived_adopted": final_archived,
                "recorded_runs": recorded_runs,
            }
            recorded_runs[clean_run_id]["ledger_content_sha256"] = _ledger_content_sha256(
                final_ledger, exclude_run_id=clean_run_id
            )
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
        pending_cursor_workspaces = []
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
            pending_cursor_workspaces = sorted(
                pid
                for pid, row in ws_state.items()
                if isinstance(row, dict)
                and isinstance(row.get("pending_cursor"), dict)
                and row["pending_cursor"].get("files")
            )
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
                prefs["evolution_radar"]["last_recorded_run_id"] = clean_run_id
                validate_user_preferences_data(prefs)
                _atomic_write_bytes(root_path, prefs_rel, json_bytes(prefs))
            else:
                evo_block = prefs["evolution_radar"]
                prefs_run_done = evo_block.get("last_recorded_run_id") == clean_run_id
                is_latest_run = run_cycle >= ledger["cycle_seq"] and run_wm_seq >= cur_top_seq
                needs_finalize = (
                    is_latest_run
                    and not prefs_run_done
                    and (
                        evo_block.get("last_scan_at") is None
                        or "last_recorded_run_id" in evo_block
                        or evo_block.get("last_scan_at") != replay_recorded_at
                    )
                )
                if needs_finalize:
                    evo_block["last_scan_at"] = replay_recorded_at
                    evo_block["snooze_until"] = None
                    evo_block["last_recorded_run_id"] = clean_run_id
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
        "pending_partial_workspaces": pending_cursor_workspaces,
        "truncation_acknowledged": truncated_ack_projects,
        "write_order": ["snapshot", "ledger", "watermark" if advance_watermarks else "watermark_skipped"],
    }


def evaluate_skill_ablation(root, skill_id, *, queries=None, host="codex", project_scope="GENERAL"):
    """Zero-token counterfactual ablation report supporting Controlled Self-Pruning (routing + cost + portability)."""
    from . import catalog
    from .router import route

    if not isinstance(skill_id, str) or not skill_id.strip():
        raise ValueError("skill_id must be a non-empty string")
    target_id = skill_id.strip()

    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    reg_rel = catalog.OSS_REGISTRY if layout.mode == "oss" else catalog.REGISTRY_V2
    index = read_json(root_path, reg_rel)
    mech_rel = catalog.OSS_MECHANISMS if layout.mode == "oss" else catalog.MECHANISMS
    mechanisms = read_json(root_path, mech_rel) if (root_path / mech_rel).is_file() else None
    has_branch_reg = (
        (root_path / layout.branch_registry_path).is_file()
        or (root_path / layout.local_branch_registry_path).is_file()
    )
    valid_scopes = catalog.valid_project_scopes(root_path, include_local=True) if has_branch_reg else None
    aliases_rel = f"{layout.config_dir}/scope_aliases.json"
    raw_aliases = read_optional_json(root_path, aliases_rel)
    scope_aliases = raw_aliases if isinstance(raw_aliases, dict) else None

    canonical = index.get("canonical") or []
    target_row = next((row for row in canonical if row.get("id") == target_id), None)
    if target_row is None:
        return {
            "status": "NOT_FOUND",
            "skill_id": target_id,
            "present": False,
            "layout": layout.mode,
        }

    # Build deterministic counterfactual query set: explicit queries + skill id/name/triggers + mechanism cluster peers.
    eval_queries = []
    seen_q = set()

    def _add_q(q):
        if isinstance(q, str) and q.strip():
            norm = " ".join(q.split())
            key = norm.casefold()
            if key not in seen_q:
                seen_q.add(key)
                eval_queries.append(norm)

    if queries:
        for q in queries:
            _add_q(q)
    _add_q(target_id)
    if target_row.get("name") and target_row.get("name") != target_id:
        _add_q(target_row["name"])
    for trig in (target_row.get("positive_triggers") or [])[:6]:
        _add_q(trig)
    if target_row.get("description"):
        desc_words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{2,}", target_row["description"])][:8]
        if desc_words:
            _add_q(" ".join(desc_words))
    if isinstance(mechanisms, dict):
        for cluster in mechanisms.get("clusters", []):
            members = (
                set(cluster.get("canonical_owner") or [])
                | set(cluster.get("siblings_or_aliases") or [])
                | set((cluster.get("distinct_mechanism") or {}).keys())
                | set(cluster.get("demote_or_conflict") or [])
            )
            if target_id in members:
                for peer in sorted(members):
                    if peer != target_id:
                        _add_q(peer)
                for phrases in (cluster.get("distinct_mechanism") or {}).values():
                    for ph in (phrases or [])[:2]:
                        _add_q(ph)

    ablated_index = {
        **index,
        "canonical": [row for row in canonical if row.get("id") != target_id],
    }

    selected_with = 0
    unique_wins = []
    clean_fallbacks = []
    potential_shadowing_or_ties = []

    for q in eval_queries:
        res_with = route(
            index,
            q,
            host=host,
            mechanisms=mechanisms,
            valid_scopes=valid_scopes,
            scope_aliases=scope_aliases,
            project_scope=project_scope,
            root=root_path,
        )
        res_without = route(
            ablated_index,
            q,
            host=host,
            mechanisms=mechanisms,
            valid_scopes=valid_scopes,
            scope_aliases=scope_aliases,
            project_scope=project_scope,
            root=root_path,
        )
        p_with = (res_with.get("primary") or {}).get("id")
        p_without = (res_without.get("primary") or {}).get("id")
        st_with = res_with.get("status")
        st_without = res_without.get("status")

        if p_with == target_id:
            selected_with += 1
            if st_without == "NO_MATCH":
                unique_wins.append({"query": q, "without_status": st_without})
            elif st_without == "SELECTED" and p_without and p_without != target_id:
                clean_fallbacks.append({"query": q, "fallback_skill": p_without})
            else:
                unique_wins.append({"query": q, "without_status": st_without, "without_primary": p_without})
        elif st_with == "NEEDS_REVIEW" and st_without == "SELECTED" and p_without:
            potential_shadowing_or_ties.append({
                "query": q,
                "effect": "TIE_RESOLVED_WHEN_DISABLED",
                "without_primary": p_without,
            })

    skill_rel = target_row.get("path")
    ref_hashes = target_row.get("reference_hashes")
    if isinstance(ref_hashes, dict):
        linked_ref_count = len(ref_hashes)
    else:
        linked_ref_count = len(target_row.get("references") or [])
    if not isinstance(skill_rel, str) or not skill_rel.strip():
        return {
            "status": "MISSING_FILE",
            "skill_id": target_id,
            "present": False,
            "layout": layout.mode,
            "error": f"registry entry for {target_id!r} has empty skill path",
        }
    read_root = root_path
    if skill_rel.startswith(("02_SKILL_LIBRARY/local_catalog/", "skills/local_catalog/")) and not (root_path / skill_rel).is_file():
        read_root = resolve_library_root(root_path)
    cand_path = safe_path(read_root, skill_rel)
    if not _check_not_link(cand_path) or not cand_path.is_file():
        return {
            "status": "MISSING_FILE",
            "skill_id": target_id,
            "present": False,
            "layout": layout.mode,
            "path": skill_rel,
            "error": f"skill file missing on disk: {skill_rel}",
        }
    raw_md, _ = stable_read(read_root, skill_rel)
    skill_bytes = len(raw_md)
    skill_lines = len(raw_md.splitlines())

    deps = list(target_row.get("dependencies") or [])
    has_mcp_dep = any(isinstance(d, str) and d.strip().casefold().startswith("mcp:") for d in deps)
    is_core_partition = (
        (layout.mode == "oss" and isinstance(skill_rel, str) and skill_rel.startswith("skills/core/"))
        or "CORE" in (target_row.get("project_scopes") or [])
    )

    if is_core_partition or (len(unique_wins) > 0 and not potential_shadowing_or_ties):
        automated_signal = "PROTECTED_CORE_OR_UNIQUE_VALUE"
    elif len(unique_wins) > 0 and potential_shadowing_or_ties:
        automated_signal = "MIXED_UNIQUE_VALUE_WITH_TIES"
    elif potential_shadowing_or_ties:
        automated_signal = "CANDIDATE_FOR_MERGE_OR_SIMPLIFY"
    else:
        automated_signal = "CANDIDATE_FOR_PRUNE_NEEDS_QUALITY_CHECK"

    return {
        "status": "OK",
        "skill_id": target_id,
        "present": True,
        "layout": layout.mode,
        "host": host,
        "project_scope": project_scope,
        "routing_ablation": {
            "queries_tested": len(eval_queries),
            "selected_with_skill": selected_with,
            "unique_wins": unique_wins,
            "clean_fallbacks": clean_fallbacks,
            "potential_shadowing_or_ties": potential_shadowing_or_ties,
        },
        "footprint_cost": {
            "skill_md_bytes": skill_bytes,
            "skill_md_lines": skill_lines,
            "linked_ref_count": linked_ref_count,
            "estimated_tokens": (skill_bytes + 3) // 4,
        },
        "portability_and_deps": {
            "license": target_row.get("license"),
            "dependencies": deps,
            "has_mcp_dep": has_mcp_dep,
            "supported_hosts": target_row.get("supported_hosts"),
            "project_scopes": target_row.get("project_scopes"),
        },
        "pruning_rubric": {
            "automated_signal": automated_signal,
            "mandatory_human_checks": [
                "behavioral_output_quality_vs_baseline",
                "downstream_consumer_trace",
                "regression_suite_pass",
            ],
            "note": (
                "Routing ablation alone never authorizes PRUNE; pair with real-task output quality, "
                "context/maintenance cost, No-Loss consumer mapping, and safety/fallback exemption checks."
            ),
        },
    }

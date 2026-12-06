"""Append-only process-safe JSONL for cooperating Workbench processes."""
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import re
import stat
import time
from uuid import uuid4

from .models import TOKEN
from .paths import HEX, digest, is_junction, relative, safe_path, strict_json_loads

TYPES = {"selected","read","invoked","task_tested","verified","failed","feedback"}
CODES = {
    "", "ROUTING_MISS","WRONG_SKILL","ANTI_TRIGGER_MISSED","HOST_UNSUPPORTED","LOADER_FAILURE",
    "STALE_REGISTRY","DUPLICATE_SKILL","UNNECESSARY_LOAD","SKILL_CONFLICT","INTEGRATOR_FAILURE",
    "VERIFICATION_FAILURE","IMPROVEMENT_CANDIDATE","INPUT_FAILURE",
}
OUTCOMES = {"PASS","FAIL","HOLD","RECORDED","OBSERVED"}
SENSITIVE = re.compile(
    r"(?i)(?:(?:api[-_]?key|secret(?:[-_]?key)?|password|access[-_]?token|private[-_]?key)[\"']?\s*[:=]\s*\S+|"
    r"\bbearer\s+(?:(?=[A-Za-z0-9._\-+/=]*[0-9._\-+/=])[A-Za-z0-9._\-+/=]{8,}|[A-Za-z0-9._\-+/=]{16,})|"
    r"gh[pousr]_[A-Za-z0-9_]{8,}|sk-[A-Za-z0-9]{8,}|"
    r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)

def _serialize(event):
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

def _win_lock_helpers():
    import ctypes
    import ctypes.wintypes as wt

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _Offset(ctypes.Structure):
        _fields_ = [("Offset", wt.DWORD), ("OffsetHigh", wt.DWORD)]

    class _OffsetUnion(ctypes.Union):
        _fields_ = [("s", _Offset), ("Pointer", ctypes.c_void_p)]

    class _Overlapped(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("u", _OffsetUnion),
            ("hEvent", wt.HANDLE),
        ]

    k32.LockFileEx.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.POINTER(_Overlapped)]
    k32.LockFileEx.restype = wt.BOOL
    k32.UnlockFileEx.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.POINTER(_Overlapped)]
    k32.UnlockFileEx.restype = wt.BOOL
    return ctypes, k32, _Overlapped


_WIN_LOCK = _win_lock_helpers() if os.name == "nt" else None


@contextmanager
def _lock(stream, *, shared=False):
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("ledger requires a regular file without hardlink aliases")
    if os.name == "nt":
        import msvcrt
        ctypes_mod, k32, overlapped_cls = _WIN_LOCK
        handle = msvcrt.get_osfhandle(stream.fileno())
        flags = 0x1 if shared else 0x3  # LOCKFILE_FAIL_IMMEDIATELY [| LOCKFILE_EXCLUSIVE_LOCK]
        for attempt in range(100):
            ov = overlapped_cls()
            if k32.LockFileEx(handle, flags, 0, 1, 0, ctypes_mod.byref(ov)):
                break
            winerr = ctypes_mod.get_last_error()
            if winerr not in {32, 33}:
                raise ctypes_mod.WinError(winerr)
            if attempt == 99:
                raise TimeoutError("timed out acquiring ledger lock") from ctypes_mod.WinError(winerr)
            time.sleep(0.05)
        try:
            yield
        finally:
            ov_u = overlapped_cls()
            k32.UnlockFileEx(handle, 0, 1, 0, ctypes_mod.byref(ov_u))
    else:
        import fcntl
        lock_mode = (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB
        for attempt in range(100):
            try:
                fcntl.flock(stream, lock_mode)
                break
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                    raise
                if attempt == 99:
                    raise TimeoutError("timed out acquiring ledger lock") from exc
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)

def _read(stream):
    stream.seek(0)
    rows = []
    previous = None
    for line in stream:
        try:
            event = strict_json_loads(line.decode("utf-8"))
            if not isinstance(event, dict):
                raise ValueError("ledger row must be an object")
            entry_hash = event.pop("event_hash")
            if not line.endswith(b"\n") or event["previous_hash"] != previous or digest(_serialize(event)) != entry_hash:
                raise ValueError("invalid link")
            event["event_hash"] = entry_hash
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as exc:
            raise ValueError("ledger chain is invalid") from exc
        rows.append(event)
        previous = entry_hash
    return rows


def _confined_ledger_path(path, root=None):
    target = Path(path)
    if root is not None:
        base = Path(root).resolve(strict=True)
        rel = None
        try:
            rel = target.relative_to(base).as_posix()
        except ValueError:
            # Handle OS path aliases of root (Windows 8.3 short paths like RUNNER~1, macOS /var -> /private/var)
            # walking shallowest-to-deepest so a symlink loop inside root cannot spoof base.
            for anc in reversed(target.parents):
                try:
                    if not (anc.is_symlink() or is_junction(anc)) and anc.exists() and os.path.samefile(anc, base):
                        rel = target.relative_to(anc).as_posix()
                        break
                except OSError:
                    continue
        if rel is None or rel == ".":
            raise ValueError("ledger path escapes approved root")
        return safe_path(base, rel)
    # Without an explicit root, reject direct symlink/junction parent without breaking OS aliases like macOS /var.
    if target.parent.is_symlink() or is_junction(target.parent):
        raise ValueError("ledger path traverses symlink or junction")
    return safe_path(target.parent.resolve(strict=True), target.name)


def _open_regular_ledger(target, *, write=False, root=None):
    base_flags = (
        (os.O_RDWR | os.O_CREAT if write else os.O_RDONLY)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    if root is not None and hasattr(os, "O_DIRECTORY") and os.name != "nt":
        # Anchor directory traversal from trusted root handle via dir_fd on POSIX.
        rel_parts = relative(target.relative_to(root).as_posix()).parts
        dir_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
        cur_fd = os.open(root, dir_flags)
        try:
            for part in rel_parts[:-1]:
                nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
                os.close(cur_fd)
                cur_fd = nxt_fd
            fd = os.open(rel_parts[-1], base_flags, 0o600, dir_fd=cur_fd)
        finally:
            os.close(cur_fd)
    else:
        fd = os.open(target, base_flags, 0o600)
    try:
        # Re-verify confinement after open to narrow Windows parent-swap windows.
        _confined_ledger_path(target, root)
        finfo = os.fstat(fd)
        linfo = target.lstat()
        if (not stat.S_ISREG(finfo.st_mode) or finfo.st_nlink != 1
                or stat.S_ISLNK(linfo.st_mode)
                or getattr(linfo, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not os.path.samestat(finfo, linfo)):
            raise ValueError("ledger requires a regular confined file without link aliases")
        return os.fdopen(fd, "r+b" if write else "rb", buffering=0)
    except Exception:
        os.close(fd)
        raise


class Ledger:
    def __init__(self, path, *, root=None):
        self.path = Path(path)
        self.root = Path(root).resolve(strict=True) if root is not None else None

    def read(self):
        target = _confined_ledger_path(self.path, self.root)
        try:
            stream = _open_regular_ledger(target, write=False, root=self.root)
        except FileNotFoundError:
            return []
        with stream, _lock(stream, shared=True):
            return _read(stream)

    def append(self, event, *, job_id, skill_id, host, source, version, content_hash,
               evidence, outcome, notes="", observation=None, evidence_hash=None, contract_hash=None):
        values = (job_id, skill_id, host, source, version)
        if event not in TYPES or not all(isinstance(v, str) and TOKEN.fullmatch(v) for v in values):
            raise ValueError("invalid ledger type or identifier")
        evidence = relative(evidence).as_posix()
        if any(SENSITIVE.search(value) for value in (*values, evidence)) or notes not in CODES:
            raise ValueError("ledger accepts sanitized identifiers, paths and classification codes only")
        if not isinstance(content_hash,str) or not HEX.fullmatch(content_hash) or outcome not in OUTCOMES:
            raise ValueError("invalid ledger hash or outcome")
        for label, checksum in (("evidence", evidence_hash), ("contract", contract_hash)):
            if checksum is not None and (not isinstance(checksum, str) or not HEX.fullmatch(checksum)):
                raise ValueError(f"invalid {label} hash")
        if event in {"invoked", "task_tested", "verified"}:
            expected = {"invoked":"native-observed","task_tested":"task-observed","verified":"output-contract"}[event]
            required_outcomes = {"invoked":{"OBSERVED"}, "task_tested":{"PASS","FAIL"}, "verified":{"PASS"}}
            if observation != expected or evidence_hash is None or outcome not in required_outcomes[event]:
                raise ValueError(f"{event} requires typed, hash-bound evidence")
        elif observation is not None:
            raise ValueError("unexpected observation on ledger event")
        target = _confined_ledger_path(self.path, self.root)
        with _open_regular_ledger(target, write=True, root=self.root) as stream, _lock(stream):
            rows = _read(stream)
            identity = (job_id, skill_id, host, source, version, content_hash.lower(), contract_hash)
            prior = [row for row in rows if tuple(row.get(key) for key in
                     ("job_id","skill_id","host","source","version","content_hash","contract_hash")) == identity]
            prerequisite = {"read":"selected","invoked":"read","task_tested":"read","verified":"read"}.get(event)
            if prerequisite and not any(row["event"] == prerequisite for row in prior):
                raise ValueError(f"{event} requires a prior {prerequisite} event")
            entry = dict(event=event, event_id=str(uuid4()), timestamp_utc=datetime.now(timezone.utc).isoformat(),
                         job_id=job_id, skill_id=skill_id, host=host, source=source, version=version,
                         content_hash=content_hash.lower(), evidence=evidence, evidence_hash=evidence_hash,
                         observation=observation, outcome=outcome, notes=notes, contract_hash=contract_hash,
                         previous_hash=rows[-1]["event_hash"] if rows else None)
            entry["event_hash"] = digest(_serialize(entry))
            row = _serialize(entry) + b"\n"
            start_offset = stream.seek(0, os.SEEK_END)
            try:
                written = stream.write(row)
                if written != len(row):
                    raise OSError("short append")
                os.fsync(stream.fileno())
            except Exception:
                try:
                    stream.seek(start_offset)
                    stream.truncate(start_offset)
                    os.fsync(stream.fileno())
                except OSError:
                    pass
                raise
        return entry

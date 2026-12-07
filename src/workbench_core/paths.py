"""Portable workspace paths and cooperative local readback primitives.

Note: path checks provide cooperative local confinement (rejecting traversal,
symlinks, junctions, unrecognized hard-link aliases, and non-regular files)
rather than an OS-kernel sandbox.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import time

HEX = re.compile(r"[0-9a-fA-F]{64}\Z")
_TEMP_ALIAS_SUFFIXES = (".tmp", ".integrating")
JSON_MISSING = object()
_ASCII_LOWER_TABLE = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "abcdefghijklmnopqrstuvwxyz",
)


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def strict_json_loads(text):
    """Parse JSON while rejecting duplicate object keys at any nesting level."""
    return json.loads(text, object_pairs_hook=_unique_object)


def is_junction(path):
    """Return True if path is a Windows directory junction (Python 3.11+ compatible)."""
    candidate = Path(path)
    if hasattr(candidate, "is_junction"):
        return candidate.is_junction()
    if os.name == "nt":
        try:
            info = candidate.lstat()
        except OSError:
            return False
        return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) and not stat.S_ISLNK(info.st_mode)
    return False


def _known_temporary_alias(path):
    """Read-only check for the two reserved atomic-publication temp aliases."""
    candidates = [path.with_name(path.name + suffix) for suffix in _TEMP_ALIAS_SUFFIXES]
    for suffix in _TEMP_ALIAS_SUFFIXES:
        if path.name.endswith(suffix) and len(path.name) > len(suffix):
            candidates.append(path.with_name(path.name[:-len(suffix)]))
    for alias in candidates:
        try:
            info = alias.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISREG(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            try:
                if os.path.samefile(path, alias):
                    return True
            except FileNotFoundError:
                continue
    return False


def _safe_link_count(path, info):
    if info.st_nlink == 1:
        return True
    if info.st_nlink != 2:
        return False
    if _known_temporary_alias(path):
        return True
    # The writer may have removed the alias while this read was inspecting it.
    try:
        return path.lstat().st_nlink == 1
    except FileNotFoundError:
        return False


def digest(data):
    return hashlib.sha256(data).hexdigest()


def relative(value):
    if not isinstance(value, str) or not value:
        raise ValueError("expected a workspace-relative path")
    value = value.replace("\\", "/")
    parts = value.split("/")
    if any(
        not part or part in {".", ".."} or part.endswith((" ", "."))
        or re.search(r'[:<>|"*?\x00-\x1f]', part)
        or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(?:\..*)?", part)
        for part in parts
    ):
        raise ValueError(f"unsafe relative path: {value!r}")
    return PurePosixPath(*parts)


def within(path, roots, *, case_insensitive=None):
    path = relative(path)
    normalized_roots = [relative(root) for root in roots]
    fold = (os.name == "nt") if case_insensitive is None else case_insensitive
    if fold:
        # ASCII-only 1-to-1 folding avoids multi-character Unicode casefold collisions (e.g. 'ß' -> 'ss').
        path = PurePosixPath(path.as_posix().translate(_ASCII_LOWER_TABLE))
        normalized_roots = [PurePosixPath(root.as_posix().translate(_ASCII_LOWER_TABLE)) for root in normalized_roots]
    return any(path.is_relative_to(root) for root in normalized_roots)


def _normalize_resolved_win_path(path):
    """Strip Win32 extended-length prefix left by ntpath.realpath under concurrent WinError 32."""
    if os.name != "nt":
        return path
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + text[8:])
    if len(text) >= 7 and text.startswith("\\\\?\\") and text[5:7] == ":\\":
        return Path(text[4:])
    return path


def safe_path(root, path):
    root = _normalize_resolved_win_path(Path(root).resolve(strict=True))
    cursor = root
    missing = False
    for part in relative(path).parts:
        cursor = cursor / part
        if missing:
            continue
        try:
            info = cursor.lstat()
        except FileNotFoundError:
            missing = True
            continue
        if (cursor.is_symlink()
                or stat.S_ISLNK(info.st_mode)
                or is_junction(cursor)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"symlink or junction rejected: {path}")
        if stat.S_ISDIR(info.st_mode):
            continue
        if stat.S_ISREG(info.st_mode):
            if not _safe_link_count(cursor, info):
                raise ValueError(f"unrecognized hard-link alias rejected: {path}")
            continue
        raise ValueError(f"non-regular file rejected: {path}")
    if not _normalize_resolved_win_path(cursor.resolve()).is_relative_to(root):
        raise ValueError(f"path escapes workspace: {path}")
    return cursor


def _read_regular_snapshot(root, path, *, max_bytes=None):
    if max_bytes is not None and (isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0):
        raise ValueError("max_bytes must be a non-negative integer")
    target = safe_path(root, path)
    before = target.lstat()
    if (stat.S_ISLNK(before.st_mode)
            or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"symlink or junction rejected: {path}")
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"expected a regular file: {path}")
    if not _safe_link_count(target, before):
        raise ValueError(f"unrecognized hard-link alias rejected: {path}")
    if max_bytes is not None and before.st_size > max_bytes:
        raise ValueError(f"file exceeds {max_bytes} byte read cap: {path}")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    fd = os.open(target, flags)
    try:
        finfo = os.fstat(fd)
        if not stat.S_ISREG(finfo.st_mode):
            raise ValueError(f"expected a regular file: {path}")
        if not os.path.samestat(before, finfo):
            raise ValueError(f"file drift during read: {path}")
        if not _safe_link_count(target, finfo):
            raise ValueError(f"unrecognized hard-link alias rejected: {path}")
        if max_bytes is not None and finfo.st_size > max_bytes:
            raise ValueError(f"file exceeds {max_bytes} byte read cap: {path}")
        with os.fdopen(fd, "rb") as stream:
            fd = None
            data = stream.read(max_bytes + 1) if max_bytes is not None else stream.read()
            if max_bytes is not None and len(data) > max_bytes:
                raise ValueError(f"file exceeds {max_bytes} byte read cap: {path}")
            after = os.fstat(stream.fileno())
    finally:
        if fd is not None:
            os.close(fd)
    after_lstat = target.lstat()
    if (not stat.S_ISREG(after_lstat.st_mode)
            or getattr(after_lstat, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not _safe_link_count(target, after)
            or not _safe_link_count(target, after_lstat)
            or not os.path.samestat(finfo, after)
            or not os.path.samestat(after, after_lstat)):
        raise ValueError(f"file drift during read: {path}")
    return data, finfo


def _read_regular_bytes(root, path):
    return _read_regular_snapshot(root, path)[0]


def stable_read(root, path, expected=None, *, max_bytes=None):
    first, first_stat = _read_regular_snapshot(root, path, max_bytes=max_bytes)
    checksum = digest(first)
    if expected is not None and (not HEX.fullmatch(expected) or checksum != expected.lower()):
        raise ValueError(f"hash mismatch: {path}")
    second, second_stat = _read_regular_snapshot(root, path, max_bytes=max_bytes)
    if second != first or not os.path.samestat(first_stat, second_stat):
        raise ValueError(f"hash drift during read: {path}")
    return second, checksum


def read_json(root, path):
    data, _ = stable_read(root, path)
    return strict_json_loads(data.decode("utf-8-sig"))


def read_optional_json(root, path, default=JSON_MISSING):
    """Read an optional JSON file; only FileNotFoundError returns default (distinguishing JSON null)."""
    try:
        return read_json(root, path)
    except FileNotFoundError:
        return default


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def atomic_replace_with_retry(src, dst, *, replace_fn=None, retries=4, delay_s=0.025, os_name=None):
    """Replace dst with src, retrying briefly on transient Windows read-lock errors (WinError 5/32)."""
    if type(retries) is not int or retries < 0:
        raise ValueError(f"retries must be a non-negative integer, got {retries!r}")
    fn = os.replace if replace_fn is None else replace_fn
    target_os = os.name if os_name is None else os_name
    dst_str = os.fspath(dst)
    for attempt in range(retries + 1):
        try:
            fn(src, dst)
            return
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            is_transient_lock = (
                (isinstance(exc, PermissionError) and winerr in {None, 5, 32})
                or winerr in {5, 32}
            )
            if target_os == "nt" and is_transient_lock and attempt < retries and not os.path.isdir(dst_str):
                time.sleep(delay_s)
                continue
            raise


def _has_library_dirs(path):
    return (path / "02_SKILL_LIBRARY/local_catalog").is_dir() and (path / "02_SKILL_LIBRARY/source_archives").is_dir()


def _is_clean_dir(path):
    return (
        path.is_absolute()
        and path.is_dir()
        and not any(part.is_symlink() or is_junction(part) for part in (path, *path.parents))
    )


def resolve_library_root(root):
    """Resolve immutable skill library root, falling back via git common dir for worktrees."""
    root_path = Path(root).resolve(strict=True)
    if _has_library_dirs(root_path):
        return root_path

    env_var_name = None
    env_root = None
    for candidate_var in ("WORKBENCH_LIBRARY_ROOT", "ARBORGRAFT_LIBRARY_ROOT"):
        val = os.environ.get(candidate_var)
        if val:
            env_var_name = candidate_var
            env_root = val
            break
    if env_root:
        candidate = Path(env_root)
        if not _is_clean_dir(candidate):
            raise ValueError(f"invalid {env_var_name}: {env_root!r} (must be an existing absolute non-symlink directory)")
        resolved = candidate.resolve(strict=True)
        if not _has_library_dirs(resolved):
            raise ValueError(
                f"invalid {env_var_name}: {env_root!r} "
                "(missing 02_SKILL_LIBRARY/local_catalog or 02_SKILL_LIBRARY/source_archives)"
            )
        return resolved

    try:
        proc = subprocess.run(
            ["git", "-C", str(root_path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return root_path

    if proc.returncode == 0 and proc.stdout.strip():
        common_dir = Path(proc.stdout.strip())
        if common_dir.is_dir():
            candidate = common_dir.resolve(strict=True).parent
            if _is_clean_dir(candidate) and _has_library_dirs(candidate):
                return candidate
    return root_path

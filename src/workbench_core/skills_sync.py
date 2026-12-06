"""Stdlib-only sync utility for curated external skill packs into local_catalog/."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import urllib.parse
import urllib.request
import uuid
import zipfile

from .layout import detect_layout
from .ledger import _lock
from .paths import (
    HEX,
    _safe_link_count,
    atomic_replace_with_retry,
    is_junction,
    json_bytes,
    read_json,
    relative,
    safe_path,
)

_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
_MAX_EXTRACTED_BYTES = 100 * 1024 * 1024
_MAX_ARCHIVE_FILES = 2000
_MAX_PATH_DEPTH = 12
_UNSAFE_URL_CHARS = frozenset(" \t\r\n\0'\"<>")
_ALLOWED_REDIRECT_HOSTS = frozenset({
    "github.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})


class _SafeGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforce HTTPS and allowlisted GitHub hosts across every HTTP redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_archive_url(resolved, allow_codeload=True)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _sanitize_archive_url(url):
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def _validate_archive_url(url, *, allow_codeload=False, expected_repo=None):
    if not isinstance(url, str) or any(ch in _UNSAFE_URL_CHARS for ch in url):
        raise ValueError("unsafe archive URL")
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    allowed_hosts = _ALLOWED_REDIRECT_HOSTS if allow_codeload else {"github.com", "codeload.github.com"}
    if parsed.scheme != "https" or host not in allowed_hosts or parsed.port not in {None, 443}:
        raise ValueError("disallowed archive host or scheme")
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        raise ValueError("credentials/userinfo are forbidden in archive URL")
    if expected_repo is not None:
        clean_repo = expected_repo.strip().strip("/").lower()
        norm_path = (parsed.path or "").lower()
        if not norm_path.startswith(f"/{clean_repo}/"):
            raise ValueError(f"archive URL path does not match curated repo {expected_repo!r}")
    return url


def load_curated_sources(root):
    """Validate and return curated_skill_sources.json entries."""
    layout = detect_layout(root)
    data = read_json(root, layout.curated_sources_path)
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("curated_skill_sources.json schema_version must be 1")
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("curated_skill_sources.json must define a non-empty sources list")
    seen = set()
    validated = []
    for entry in sources:
        if not isinstance(entry, dict):
            raise ValueError("curated source entry must be an object")
        for key in ("id", "repo", "url", "ref", "license"):
            val = entry.get(key)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"curated source entry missing non-empty {key!r}")
        if type(entry.get("vendored")) is not bool:
            raise ValueError(f"curated source {entry['id']!r} vendored field must be boolean")
        sid = entry["id"].strip()
        if sid in seen:
            raise ValueError(f"duplicate curated source id: {sid}")
        seen.add(sid)
        url = entry["url"].strip()
        repo = entry["repo"].strip().strip("/")
        if "/" not in repo or any(ch in _UNSAFE_URL_CHARS for ch in repo):
            raise ValueError(f"invalid curated source repo: {sid}")
        if not url.startswith("https://github.com/") or any(ch in _UNSAFE_URL_CHARS for ch in url):
            raise ValueError(f"curated source URL must start with https://github.com/: {sid}")
        parsed_url = urllib.parse.urlsplit(url)
        if parsed_url.username is not None or parsed_url.password is not None or "@" in (parsed_url.netloc or ""):
            raise ValueError(f"credentials/userinfo forbidden in curated source URL: {sid}")
        url_path_norm = (parsed_url.path or "").lower().rstrip("/")
        repo_prefix = f"/{repo.lower()}"
        if not (
            url_path_norm in {repo_prefix, f"{repo_prefix}.git"}
            or url_path_norm.startswith(f"{repo_prefix}/")
        ):
            raise ValueError(f"curated source URL does not match repo {repo!r}: {sid}")
        if "archive_url" in entry and entry["archive_url"] is not None:
            _validate_archive_url(entry["archive_url"], expected_repo=repo)
        if "commit" in entry and entry["commit"] is not None:
            commit = entry["commit"]
            if not isinstance(commit, str) or not commit.strip() or any(ch in _UNSAFE_URL_CHARS for ch in commit):
                raise ValueError(f"invalid commit revision for curated source {sid}")
        if "sha256" in entry and entry["sha256"] is not None:
            if not isinstance(entry["sha256"], str) or not HEX.fullmatch(entry["sha256"]):
                raise ValueError(f"invalid sha256 digest for curated source {sid}")
        validated.append(dict(entry))
    return validated


def list_curated_sources(root):
    """Return all curated external skill sources with archive URLs sanitized."""
    layout = detect_layout(root)
    sources = []
    for entry in load_curated_sources(root):
        row = dict(entry)
        if isinstance(row.get("archive_url"), str) and row["archive_url"].strip():
            row["archive_url"] = _sanitize_archive_url(_validate_archive_url(row["archive_url"]))
        sources.append(row)
    return {
        "status": "OK",
        "sources_path": layout.curated_sources_path,
        "count": len(sources),
        "sources": sources,
    }


def _archive_url(entry):
    repo = entry["repo"].strip().strip("/")
    explicit = entry.get("archive_url")
    if explicit is not None:
        return _validate_archive_url(explicit, expected_repo=repo)
    ref = entry["ref"].strip()
    commit = (entry.get("commit") or "").strip()
    if any(ch in _UNSAFE_URL_CHARS for ch in repo + ref + commit) or "/" not in repo:
        raise ValueError(f"invalid repo/ref for {entry['id']}")
    if commit:
        return _validate_archive_url(f"https://github.com/{repo}/archive/{commit}.zip")
    return _validate_archive_url(f"https://github.com/{repo}/archive/refs/heads/{ref}.zip")


def _strip_common_root(names):
    top_segments = {name.split("/", 1)[0] for name in names if name and not name.endswith("/")}
    return next(iter(top_segments)) if len(top_segments) == 1 else None


def _make_inherited_temp_dir(parent, prefix):
    """Create a unique staging directory inheriting parent NTFS ACLs and POSIX umask."""
    parent_path = Path(parent)
    while True:
        candidate = parent_path / f"{prefix}{uuid.uuid4().hex[:12]}"
        try:
            candidate.mkdir(mode=0o755)
            return candidate
        except FileExistsError:
            continue


def _rmtree_force_writable(path, *, ignore_errors=False):
    """Remove a directory tree while clearing Windows read-only attributes on files/dirs."""
    target = Path(path)
    if not target.exists() and not target.is_symlink():
        return

    def _clear_ro(func, item_path, exc_info):
        try:
            os.chmod(item_path, stat.S_IWRITE | stat.S_IREAD)
            func(item_path)
        except OSError:
            if not ignore_errors:
                raise

    try:
        shutil.rmtree(target, onexc=_clear_ro)
    except TypeError:
        shutil.rmtree(target, onerror=_clear_ro)


def _sweep_orphaned_sync_dirs(base_catalog, source_id):
    pat = re.compile(rf"^\.sync-{len(source_id)}-{re.escape(source_id)}-[A-Za-z0-9_-]+$")
    if not base_catalog.is_dir():
        return
    for child in sorted(base_catalog.iterdir()):
        if not pat.fullmatch(child.name):
            continue
        if child.is_symlink() or is_junction(child) or not child.is_dir():
            continue
        marker = child / ".apwu_sync_staging"
        has_marker = marker.is_file() and not marker.is_symlink() and not is_junction(marker)
        if not has_marker and any(child.iterdir()):
            continue
        _rmtree_force_writable(child, ignore_errors=True)


def _recover_orphaned_backup(backup_dir, target_dir):
    """Recover a real backup directory left by an interrupted swap, rejecting links/reparse points."""
    try:
        binfo = backup_dir.lstat()
    except FileNotFoundError:
        return
    if (backup_dir.is_symlink()
            or stat.S_ISLNK(binfo.st_mode)
            or is_junction(backup_dir)
            or getattr(binfo, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not stat.S_ISDIR(binfo.st_mode)):
        raise ValueError(f"unsafe sync backup entry rejected: {backup_dir.name}")
    if not target_dir.exists() and not target_dir.is_symlink():
        atomic_replace_with_retry(backup_dir, target_dir, replace_fn=os.replace)


def _default_urlopen(url, timeout=30):
    _validate_archive_url(url)
    opener = urllib.request.build_opener(_SafeGitHubRedirectHandler)
    return opener.open(url, timeout=timeout)


_ZIP_MAGIC_PREFIXES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_ALLOWED_ZIP_COMPRESS_TYPES = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})


def _contains_zip_payload(data):
    """Detect ZIP archive payloads both at offset 0 and with prepended non-ZIP bytes."""
    if data[:4] in _ZIP_MAGIC_PREFIXES:
        return True
    if any(sig in data for sig in _ZIP_MAGIC_PREFIXES):
        try:
            if zipfile.is_zipfile(io.BytesIO(data)):
                return True
        except OSError:
            pass
    return False


def read_zip_member_bounded(archive, info, *, remaining_total_bytes, max_member_bytes=None, chunk_size=65536):
    """Stream-read a ZipInfo member while counting actual decompressed bytes to stop spoofed zip-bombs."""
    if info.flag_bits & 0x1:
        raise ValueError(f"encrypted zip entry rejected: {info.filename}")
    if info.compress_type not in _ALLOWED_ZIP_COMPRESS_TYPES:
        raise ValueError(f"unsupported zip compression method {info.compress_type}: {info.filename}")
    if info.file_size < 0:
        raise ValueError(f"invalid zip entry size: {info.filename}")
    member_cap = remaining_total_bytes if max_member_bytes is None else min(remaining_total_bytes, max_member_bytes)
    if info.file_size > member_cap:
        raise ValueError("extracted archive size exceeds limit")
    chunks = []
    total_read = 0
    with archive.open(info, "r") as member:
        while True:
            chunk = member.read(chunk_size)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > member_cap:
                raise ValueError("extracted archive size exceeds limit")
            chunks.append(chunk)
    if total_read != info.file_size:
        raise ValueError(f"zip entry size mismatch (header={info.file_size}, actual={total_read}): {info.filename}")
    return b"".join(chunks)


def _precheck_zip_central_directory(zip_bytes, raw_entry_cap):
    """Fail fast on absurd EOCD / ZIP64 central directory entry counts before ZipFile parses metadata."""
    total_len = len(zip_bytes)
    if total_len < 22:
        raise ValueError("invalid zip archive: truncated end of central directory")
    search_start = max(0, total_len - (65536 + 22))
    eocd_pos = -1
    cursor = total_len - 22
    while cursor >= search_start:
        pos = zip_bytes.rfind(b"PK\x05\x06", search_start, cursor + 4)
        if pos < 0:
            break
        _, _, _, _, _, _, c_len = struct.unpack_from("<HHHHIIH", zip_bytes, pos + 4)
        if pos + 22 + c_len == total_len:
            eocd_pos = pos
            break
        cursor = pos - 1
    if eocd_pos < 0 or eocd_pos + 22 > total_len:
        raise ValueError("invalid zip archive: missing end of central directory")
    _disk, _cd_disk, _disk_entries, total_entries, cd_size, cd_offset, comment_len = struct.unpack_from(
        "<HHHHIIH", zip_bytes, eocd_pos + 4
    )
    if total_entries != 0xFFFF and total_entries > raw_entry_cap:
        raise ValueError(f"archive total entry count ({total_entries}) exceeds {raw_entry_cap} cap")
    if cd_size != 0xFFFFFFFF and cd_size > total_len:
        raise ValueError("invalid zip archive: central directory exceeds payload size")
    eff_cd_size = cd_size
    eff_cd_offset = cd_offset
    expected_cd_end = eocd_pos
    # Also inspect ZIP64 EOCD locator (signature PK\x06\x07 20 bytes immediately preceding EOCD)
    loc_pos = eocd_pos - 20
    if loc_pos >= 0 and zip_bytes[loc_pos:loc_pos + 4] == b"PK\x06\x07":
        _z64_disk, z64_offset, _total_disks = struct.unpack_from("<IQI", zip_bytes, loc_pos + 4)
        if z64_offset + 56 > loc_pos or zip_bytes[z64_offset:z64_offset + 4] != b"PK\x06\x06":
            raise ValueError("invalid zip archive: corrupt zip64 end of central directory locator")
        _rec_sz, _vm, _vn, _d, _cdd, _de64, total_entries_64, cd_size_64, cd_offset_64 = struct.unpack_from(
            "<QHHIIQQQQ", zip_bytes, z64_offset + 4
        )
        if total_entries_64 > raw_entry_cap:
            raise ValueError(f"archive total entry count ({total_entries_64}) exceeds {raw_entry_cap} cap")
        if cd_size_64 > total_len:
            raise ValueError("invalid zip archive: zip64 central directory exceeds payload size")
        eff_cd_size = cd_size_64
        eff_cd_offset = cd_offset_64
        expected_cd_end = z64_offset
    max_cd_bytes = min(total_len, 8 * 1024 * 1024)
    if eff_cd_size > max_cd_bytes or eff_cd_offset + eff_cd_size != expected_cd_end:
        raise ValueError("invalid zip archive: central directory bounds mismatch EOCD")
    # Walk actual PK\x01\x02 central directory records before instantiating ZipFile().
    cd_pos = eff_cd_offset
    cd_end = eff_cd_offset + eff_cd_size
    actual_entries = 0
    while cd_pos < cd_end:
        if cd_pos + 46 > cd_end or zip_bytes[cd_pos:cd_pos + 4] != b"PK\x01\x02":
            raise ValueError("invalid zip archive: malformed central directory record")
        actual_entries += 1
        if actual_entries > raw_entry_cap:
            raise ValueError(f"archive actual entry count exceeds {raw_entry_cap} cap")
        fname_len, extra_len, cmt_len = struct.unpack_from("<HHH", zip_bytes, cd_pos + 28)
        cd_pos += 46 + fname_len + extra_len + cmt_len
    if cd_pos != cd_end:
        raise ValueError("invalid zip archive: truncated central directory record")


@contextmanager
def _confined_sync_lock(root_path, lock_rel):
    lock_path = safe_path(root_path, lock_rel)
    if lock_path.is_symlink() or is_junction(lock_path):
        raise ValueError(f"unsafe lock path: {lock_rel}")
    flags = (
        os.O_CREAT
        | os.O_RDWR
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(lock_path, flags, 0o600)
    try:
        finfo = os.fstat(fd)
        linfo = lock_path.lstat()
        if (not stat.S_ISREG(finfo.st_mode)
                or not stat.S_ISREG(linfo.st_mode)
                or getattr(linfo, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not _safe_link_count(lock_path, finfo)
                or not os.path.samestat(finfo, linfo)):
            raise ValueError(f"unsafe lock file state: {lock_rel}")
        with os.fdopen(fd, "a+b", buffering=0) as stream:
            fd = None
            with _lock(stream):
                if not os.path.samestat(os.fstat(stream.fileno()), lock_path.lstat()):
                    raise ValueError(f"sync lock identity drift: {lock_rel}")
                yield stream
    finally:
        if fd is not None:
            os.close(fd)


def extract_safe_zip(
    zip_bytes,
    *,
    max_files,
    max_total_bytes,
    max_member_bytes=None,
    max_depth=_MAX_PATH_DEPTH,
    strip_common_root=False,
    flat_only=False,
    reject_nested_zip=False,
    allowed_filenames_fn=None,
    reserved_names=(),
):
    """Validate and unpack ZIP bytes into memory with pre-norm checks and actual-byte streaming limits."""
    files = {}
    file_hashes = {}
    seen_casefolded = set()
    extracted_bytes = 0
    reserved_folded = {name.casefold() for name in reserved_names}
    raw_entry_cap = max(max_files * 8, max_files + 256)
    _precheck_zip_central_directory(zip_bytes, raw_entry_cap)
    try:
        archive_cm = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"invalid zip archive: {exc}") from exc
    try:
        with archive_cm as archive:
            raw_infos = archive.infolist()
            if len(raw_infos) > raw_entry_cap:
                raise ValueError(f"archive total entry count ({len(raw_infos)}) exceeds {raw_entry_cap} cap")
            if flat_only:
                for info in raw_infos:
                    orig_name = getattr(info, "orig_filename", info.filename)
                    if info.is_dir() or info.filename.endswith(("/", "\\")) or orig_name.endswith(("/", "\\")):
                        raise ValueError(f"directory entry rejected in flat archive: {info.filename}")
            infos = [info for info in raw_infos if not info.is_dir()]
            if len(infos) > max_files:
                raise ValueError(f"archive file count exceeds {max_files} limit")
            if not infos:
                raise ValueError("archive contains no extractable files")
            prefix = _strip_common_root([info.filename.replace("\\", "/") for info in infos]) if strip_common_root else None
            for info in infos:
                if info.flag_bits & 0x1:
                    raise ValueError(f"encrypted zip entry rejected: {info.filename}")
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise ValueError(f"symlink entry rejected in zip archive: {info.filename}")
                raw_orig = getattr(info, "orig_filename", info.filename)
                if "\0" in raw_orig or "\0" in info.filename:
                    raise ValueError("NUL byte rejected in zip entry name")
                if flat_only and ("/" in raw_orig or "\\" in raw_orig):
                    raise ValueError(f"nested path rejected in flat archive: {raw_orig}")
                if not strip_common_root and (raw_orig.startswith(("/", "\\")) or ":" in raw_orig):
                    raise ValueError(f"unsafe archive entry path: {raw_orig}")
                raw_parts = raw_orig.replace("\\", "/").split("/")
                if any(part == ".." for part in raw_parts):
                    raise ValueError(f"unsafe relative path in archive: {raw_orig}")
                raw_name = raw_orig.replace("\\", "/").lstrip("/")
                if prefix and raw_name.startswith(prefix + "/"):
                    raw_name = raw_name[len(prefix) + 1:]
                if not raw_name:
                    continue
                rel = relative(raw_name)
                if len(rel.parts) > max_depth:
                    raise ValueError(f"archive entry exceeds max path depth: {rel.as_posix()}")
                rel_posix = rel.as_posix()
                folded = rel_posix.casefold()
                if folded in reserved_folded:
                    raise ValueError(f"archive contains reserved {rel_posix} entry")
                if allowed_filenames_fn is not None and not allowed_filenames_fn(rel_posix):
                    raise ValueError(f"disallowed archive member filename: {rel_posix}")
                if reject_nested_zip and folded.endswith(".zip"):
                    raise ValueError(f"nested zip archive rejected: {rel_posix}")
                if folded in seen_casefolded:
                    raise ValueError(f"archive contains duplicate or case-colliding path: {rel_posix}")
                seen_casefolded.add(folded)
                remaining = max_total_bytes - extracted_bytes
                data = read_zip_member_bounded(
                    archive,
                    info,
                    remaining_total_bytes=remaining,
                    max_member_bytes=max_member_bytes,
                )
                if reject_nested_zip and _contains_zip_payload(data):
                    raise ValueError(f"nested zip payload rejected: {rel_posix}")
                extracted_bytes += len(data)
                files[rel_posix] = data
                file_hashes[rel_posix] = hashlib.sha256(data).hexdigest()
    except zipfile.BadZipFile as exc:
        raise ValueError(f"invalid zip archive: {exc}") from exc
    if not files:
        raise ValueError("archive contains no extractable files")
    return files, file_hashes, extracted_bytes


def sync_curated_source(root, source_id, *, dry_run=False, urlopen_fn=None):
    """Download and atomically replace local_catalog/<source_id>/ with lock & rollback safety."""
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    sources = {entry["id"]: entry for entry in load_curated_sources(root_path)}
    entry = sources.get(source_id)
    if entry is None:
        raise ValueError(f"unknown curated skill source: {source_id!r}")
    if any(ch in _UNSAFE_URL_CHARS or ch in {"/", "\\", "."} for ch in source_id):
        raise ValueError(f"invalid curated source id: {source_id!r}")

    archive_url = _archive_url(entry)
    safe_archive_url = _sanitize_archive_url(archive_url)
    target_rel = f"{layout.local_catalog_dir}/{source_id}"
    if dry_run:
        return {
            "status": "DRY_RUN",
            "activation": "DRY_RUN_STAGED_ONLY",
            "source_id": source_id,
            "repo": entry["repo"],
            "ref": entry["ref"],
            "commit": entry.get("commit"),
            "license": entry["license"],
            "vendored": entry["vendored"],
            "archive_url": safe_archive_url,
            "target": target_rel,
        }

    base_catalog = safe_path(root_path, layout.local_catalog_dir)
    base_catalog.mkdir(parents=True, exist_ok=True)
    target_dir = safe_path(root_path, target_rel)
    lock_rel = f"{layout.local_catalog_dir}/.sync-{source_id}.lock"
    backup_dir = base_catalog / f".backup-{source_id}.tmp"

    # Recover any orphaned backup left by an interrupted swap under lock BEFORE any network call.
    with _confined_sync_lock(root_path, lock_rel):
        _recover_orphaned_backup(backup_dir, target_dir)

    opener = urlopen_fn or _default_urlopen
    with opener(safe_archive_url, timeout=30) as response:
        payload = response.read(_MAX_ARCHIVE_BYTES + 1)
    if len(payload) > _MAX_ARCHIVE_BYTES:
        raise ValueError(f"archive exceeds {_MAX_ARCHIVE_BYTES} byte limit")

    actual_archive_sha = hashlib.sha256(payload).hexdigest()
    expected_archive_sha = entry.get("sha256")
    if expected_archive_sha and actual_archive_sha != expected_archive_sha.lower():
        raise ValueError(f"archive SHA-256 mismatch for {source_id}")

    with _confined_sync_lock(root_path, lock_rel):
        # Re-check orphaned backup and sweep prior crashed staging dirs under swap lock.
        _recover_orphaned_backup(backup_dir, target_dir)
        _sweep_orphaned_sync_dirs(base_catalog, source_id)

        staging_dir = _make_inherited_temp_dir(base_catalog, f".sync-{len(source_id)}-{source_id}-")
        staging_marker = staging_dir / ".apwu_sync_staging"
        staging_marker.write_bytes(b"")
        file_hashes = {}
        moved_backup = False
        try:
            files, file_hashes, _ = extract_safe_zip(
                payload,
                max_files=_MAX_ARCHIVE_FILES,
                max_total_bytes=_MAX_EXTRACTED_BYTES,
                max_depth=_MAX_PATH_DEPTH,
                strip_common_root=True,
                reserved_names=("local_sync_manifest.json", ".apwu_sync_staging"),
            )
            for rel_posix, data in files.items():
                dest = staging_dir.joinpath(*relative(rel_posix).parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)

            from .catalog import verify_upstream_license
            actual_spdx, _ = verify_upstream_license(staging_dir)
            if actual_spdx != entry["license"]:
                raise ValueError(
                    f"curated source {source_id} license mismatch: archive has {actual_spdx}, expected {entry['license']}"
                )

            manifest = {
                "schema_version": 1,
                "source_id": source_id,
                "repo": entry["repo"],
                "ref": entry["ref"],
                "commit": entry.get("commit"),
                "archive_sha256": actual_archive_sha,
                "license": entry["license"],
                "archive_url": safe_archive_url,
                "file_count": len(file_hashes),
                "files": dict(sorted(file_hashes.items())),
            }
            (staging_dir / "LOCAL_SYNC_MANIFEST.json").write_bytes(json_bytes(manifest))
            staging_marker.unlink(missing_ok=True)

            if target_dir.exists():
                if backup_dir.exists():
                    _rmtree_force_writable(backup_dir)
                atomic_replace_with_retry(target_dir, backup_dir, replace_fn=os.replace)
                moved_backup = True
            atomic_replace_with_retry(staging_dir, target_dir, replace_fn=os.replace)
            if moved_backup and backup_dir.exists():
                _rmtree_force_writable(backup_dir, ignore_errors=True)
        except Exception as exc:
            if moved_backup and backup_dir.exists() and not target_dir.exists():
                try:
                    atomic_replace_with_retry(backup_dir, target_dir, replace_fn=os.replace)
                except OSError as rb_exc:
                    raise RuntimeError(
                        f"sync failed and rollback left prior catalog in {backup_dir}: {rb_exc}"
                    ) from exc
            raise
        finally:
            if staging_dir.exists():
                _rmtree_force_writable(staging_dir, ignore_errors=True)

    return {
        "status": "SYNCED",
        "activation": "STAGED_ONLY_NOT_AUTO_ROUTED",
        "source_id": source_id,
        "repo": entry["repo"],
        "ref": entry["ref"],
        "commit": entry.get("commit"),
        "archive_sha256": actual_archive_sha,
        "license": entry["license"],
        "target": target_rel,
        "file_count": len(file_hashes),
    }

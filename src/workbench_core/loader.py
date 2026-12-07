"""Read selected bytes and requested local documentation from approved roots."""
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
import stat
from urllib.parse import unquote
import zipfile

from .paths import HEX, digest, read_json, relative, resolve_library_root, stable_read, within

LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\(\s*(?:<([^>\n]+)>|([^\s)\n]+))(?:\s+\"[^\"\n]*\")?\s*\)")
INLINE_PATH = re.compile(r"(?<!\x60)\x60([^\x60\s]+)\x60(?!\x60)")
LINK_DEF = re.compile(r"^[ ]{0,3}\[[^\]\n]+\]:[ \t]*(?:<([^>\n]+)>|([^\s\n]+))", re.MULTILINE)
REF_TYPES = {".md", ".txt", ".rst", ".adoc", ".markdown"}
_CORE_IMPORTED_MANIFEST = "02_SKILL_LIBRARY/registry/IMPORTED_SKILL_FILES_SHA256_MANIFEST_V0.1.json"
_CORE_THIRD_PARTY_MANIFEST = "02_SKILL_LIBRARY/registry/THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json"


def _read_manifest_hashes(root_path, manifest_rel, label):
    manifest_path = root_path / manifest_rel
    if not manifest_path.exists() and not manifest_path.is_symlink():
        return {}
    data = read_json(root_path, manifest_rel)
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        raise ValueError(f"invalid {label} manifest: {manifest_rel}")
    hashes = {}
    for row in data["files"]:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str) or not isinstance(row.get("sha256"), str):
            raise ValueError(f"invalid entry in {label} manifest: {manifest_rel}")
        rel_p = row["path"]
        sha_v = row["sha256"].lower()
        if not HEX.fullmatch(sha_v):
            raise ValueError(f"invalid sha256 in {label} manifest for {rel_p!r}: {manifest_rel}")
        if rel_p in hashes:
            raise ValueError(f"duplicate path in {label} manifest: {rel_p!r}")
        hashes[rel_p] = sha_v
    return hashes


def _core_imported_reference_hashes(root_path):
    return _read_manifest_hashes(root_path, _CORE_IMPORTED_MANIFEST, "imported skill files")


def _core_third_party_reference_hashes(root_path):
    return _read_manifest_hashes(root_path, _CORE_THIRD_PARTY_MANIFEST, "third-party skill files")


_MAX_CANONICAL_MEMBER_BYTES = 10 * 1024 * 1024


def _zip_member_bytes(archive_bytes, member_rel, archive_rel):
    """Safely look up and stream-read a normalized member inside verified in-memory ZIP bytes."""
    target = relative(member_rel).as_posix()
    try:
        zf_cm = zipfile.ZipFile(BytesIO(archive_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"invalid source archive {archive_rel}: {exc}") from exc
    with zf_cm as zf:
        members = {}
        for info in zf.infolist():
            unix_mode = info.external_attr >> 16
            if stat.S_ISLNK(unix_mode):
                raise ValueError(f"symlink entry rejected in source archive: {archive_rel}")
            if info.is_dir():
                continue
            raw_name = info.filename.replace("\\", "/")
            while raw_name.startswith("./"):
                raw_name = raw_name[2:]
            try:
                norm_name = relative(raw_name).as_posix()
            except ValueError as exc:
                raise ValueError(f"unsafe member path in source archive: {archive_rel}") from exc
            if norm_name in members:
                raise ValueError(f"duplicate normalized member path in source archive: {archive_rel}")
            members[norm_name] = info
        info = members.get(target)
        if info is None:
            raise ValueError(f"canonical skill reference missing from verified source archive: {member_rel}")
        if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
            raise ValueError(f"unsupported compression method in source archive {archive_rel}")
        if info.file_size < 0 or info.file_size > _MAX_CANONICAL_MEMBER_BYTES:
            raise ValueError(f"canonical skill reference exceeds byte cap: {member_rel}")
        chunks = []
        total_read = 0
        with zf.open(info, "r") as stream:
            while True:
                chunk = stream.read(65536)
                if not chunk:
                    break
                total_read += len(chunk)
                if total_read > _MAX_CANONICAL_MEMBER_BYTES:
                    raise ValueError(f"canonical skill reference exceeds byte cap: {member_rel}")
                chunks.append(chunk)
        if total_read != info.file_size:
            raise ValueError(f"canonical archive size mismatch for {member_rel}")
        return b"".join(chunks)


def _core_canonical_archive_hash(read_root, full_rel, *, pinned_source=None):
    """Look up pinned reference SHA-256 from the partition's verified source archive ZIP."""
    prefix = "02_SKILL_LIBRARY/local_catalog/"
    if not full_rel.startswith(prefix):
        raise ValueError(f"not a canonical local_catalog path: {full_rel}")
    tail = full_rel[len(prefix):]
    partition, sep, member = tail.partition("/")
    if not sep or not partition or not member:
        raise ValueError(f"invalid canonical local_catalog reference path: {full_rel}")
    if (not isinstance(pinned_source, dict)
            or not isinstance(pinned_source.get("archive"), str)
            or not isinstance(pinned_source.get("archive_sha256"), str)
            or not HEX.fullmatch(pinned_source["archive_sha256"])):
        raise ValueError(f"Core canonical skill selection is missing pinned source archive metadata: {full_rel}")
    expected_archive = relative(pinned_source["archive"]).as_posix()
    expected_sha = pinned_source["archive_sha256"].lower()
    manifest_rel = f"{prefix}{partition}/LOCAL_SKILL_MANIFEST.json"
    try:
        manifest = read_json(read_root, manifest_rel)
    except (OSError, ValueError) as exc:
        raise ValueError(f"missing or invalid partition manifest: {manifest_rel}") from exc
    if not isinstance(manifest, dict):
        raise ValueError(f"invalid partition manifest archive metadata: {manifest_rel}")
    archive_name = manifest.get("source_archive")
    archive_sha = manifest.get("source_archive_sha256")
    if not isinstance(archive_name, str) or not isinstance(archive_sha, str) or not HEX.fullmatch(archive_sha):
        raise ValueError(f"invalid partition manifest archive metadata: {manifest_rel}")
    archive_rel = relative(f"02_SKILL_LIBRARY/source_archives/{archive_name}").as_posix()
    if archive_rel != expected_archive or archive_sha.lower() != expected_sha:
        raise ValueError(
            f"partition manifest archive metadata disagrees with selected skill pin: {manifest_rel}"
        )
    archive_bytes, _ = stable_read(read_root, archive_rel, expected_sha)
    member_bytes = _zip_member_bytes(archive_bytes, member, archive_rel)
    return digest(member_bytes)


def _link_paths(data):
    text = data.decode("utf-8-sig")
    fenced = None
    list_indent = None
    visible = []
    for line in text.splitlines():
        marker = re.match(r"^[ ]{0,3}(\x60{3,}|~{3,})(.*)$", line)
        if fenced:
            if marker and marker[1][0] == fenced[0] and len(marker[1]) >= len(fenced) and not marker[2].strip():
                fenced = None
            continue
        if marker:
            fenced = marker[1]
            continue
        if not line.strip():
            list_indent = None
            visible.append(line)
            continue
        expanded = line.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        is_bullet = bool(re.match(r"^(?:[-*+]|\d+[.)])\s+", expanded.lstrip(" ")))
        if list_indent is None:
            if indent >= 4:
                continue
            if is_bullet:
                list_indent = indent
            visible.append(line)
        else:
            if indent >= list_indent + 4 and not is_bullet and indent >= list_indent + 6:
                continue
            if is_bullet:
                list_indent = indent
            elif indent <= list_indent:
                list_indent = None
            visible.append(line)
    text = re.sub(r"<!--.*?-->", "", "\n".join(visible), flags=re.DOTALL)
    inline = INLINE_PATH.findall(text)
    prose = re.sub(r"\x60+[^\x60]*\x60+", "", text)
    targets = inline + [first or second for pattern in (LINK, LINK_DEF) for first, second in pattern.findall(prose)]
    found = set()
    for value in targets:
        target = unquote(value.split("#", 1)[0]).removeprefix("./")
        try:
            found.add(relative(target).as_posix())
        except ValueError:
            continue
    return found


def load(root, selection, *, approved_roots, references=(), contract=None):
    if selection["status"] not in {"selected", "canonical"} or selection.get("route_enabled") is False:
        raise ValueError("Skill is not an enabled selection")
    path = relative(selection["path"])
    expected = selection["sha256"]
    if path.name != "SKILL.md" or not isinstance(expected, str) or not HEX.fullmatch(expected):
        raise ValueError("invalid Skill path or hash")

    def check(artifact):
        if not within(artifact, approved_roots) or (contract and not contract.allows(artifact)):
            raise ValueError(f"path is outside approved read scope: {artifact}")

    check(path.as_posix())
    skill_posix = path.as_posix()
    for protected_prefix in (
        "skills/core",
        "skills/third-party",
        "02_SKILL_LIBRARY/third_party",
        "02_SKILL_LIBRARY/source_candidates",
        "02_SKILL_LIBRARY/source_variants",
        "02_SKILL_LIBRARY/local_catalog",
    ):
        if within(skill_posix, [protected_prefix], case_insensitive=True) and not skill_posix.startswith(protected_prefix + "/"):
            raise ValueError(f"non-canonical protected skill path casing rejected: {skill_posix}")
    read_root = root
    if skill_posix.startswith(("02_SKILL_LIBRARY/local_catalog/", "skills/local_catalog/")) and not (Path(root) / skill_posix).is_file():
        read_root = resolve_library_root(root)
    is_core_third_party = skill_posix.startswith("02_SKILL_LIBRARY/third_party/")
    tp_manifest_hashes = None
    if is_core_third_party:
        parts = path.parts
        sel_id = selection.get("id")
        if len(parts) != 5 or (isinstance(sel_id, str) and parts[3] != sel_id):
            raise ValueError(f"non-canonical Core third-party Skill path: {skill_posix}")
        tp_manifest_hashes = _core_third_party_reference_hashes(Path(root))
        manifest_skill_sha = tp_manifest_hashes.get(skill_posix)
        if manifest_skill_sha is None:
            raise ValueError(f"Core third-party Skill missing from manifest: {skill_posix}")
        if expected.lower() != manifest_skill_sha:
            raise ValueError(f"Core third-party Skill hash disagrees with manifest: {skill_posix}")
    data, checksum = stable_read(read_root, skill_posix, expected)
    requested = sorted({relative(ref.removeprefix("./")).as_posix() for ref in references})
    links = _link_paths(data) if requested else set()
    pinned_refs = selection.get("reference_hashes")
    if pinned_refs is not None and not isinstance(pinned_refs, dict):
        raise ValueError("invalid reference_hashes in Skill selection")
    core_manifest_hashes = None
    loaded = []
    is_oss_managed = skill_posix.startswith(("skills/core/", "skills/third-party/"))
    is_core_imported = skill_posix.startswith((
        "02_SKILL_LIBRARY/source_candidates/",
        "02_SKILL_LIBRARY/source_variants/",
    ))
    is_core_canonical = skill_posix.startswith("02_SKILL_LIBRARY/local_catalog/")
    for ref in requested:
        if ref not in links or PurePosixPath(ref).suffix.lower() not in REF_TYPES:
            raise ValueError(f"reference is not an approved linked document: {ref}")
        full = (path.parent / ref).as_posix()
        check(full)
        if is_core_canonical:
            expected_ref_hash = _core_canonical_archive_hash(
                read_root, full, pinned_source=selection.get("source")
            )
            if pinned_refs is not None and ref in pinned_refs:
                if not isinstance(pinned_refs[ref], str) or pinned_refs[ref].lower() != expected_ref_hash:
                    raise ValueError(f"selection reference_hashes disagrees with verified archive pin: {ref}")
        elif is_core_third_party:
            expected_ref_hash = tp_manifest_hashes.get(full)
            if expected_ref_hash is None:
                raise ValueError(f"Core third-party skill reference lacks a pinned hash in manifest: {full}")
            if pinned_refs is not None and ref in pinned_refs:
                if not isinstance(pinned_refs[ref], str) or pinned_refs[ref].lower() != expected_ref_hash:
                    raise ValueError(f"selection reference_hashes disagrees with third-party manifest pin: {ref}")
        elif is_core_imported:
            if core_manifest_hashes is None:
                core_manifest_hashes = _core_imported_reference_hashes(Path(root))
            expected_ref_hash = core_manifest_hashes.get(full)
            if expected_ref_hash is None:
                raise ValueError(f"imported Core skill reference lacks a pinned hash in manifest: {full}")
            if pinned_refs is not None and ref in pinned_refs:
                if not isinstance(pinned_refs[ref], str) or pinned_refs[ref].lower() != expected_ref_hash:
                    raise ValueError(f"selection reference_hashes disagrees with imported manifest pin: {ref}")
        elif is_oss_managed:
            if pinned_refs is None:
                raise ValueError(f"OSS skill selection is missing pinned reference_hashes for linked reference: {ref}")
            if ref not in pinned_refs:
                raise ValueError(f"linked reference lacks a pinned hash in skill index: {ref}")
            expected_ref_hash = pinned_refs[ref]
            if not isinstance(expected_ref_hash, str) or not HEX.fullmatch(expected_ref_hash):
                raise ValueError(f"invalid pinned reference hash: {ref}")
        elif pinned_refs is not None:
            if ref not in pinned_refs:
                raise ValueError(f"linked reference lacks a pinned hash in skill index: {ref}")
            expected_ref_hash = pinned_refs[ref]
            if not isinstance(expected_ref_hash, str) or not HEX.fullmatch(expected_ref_hash):
                raise ValueError(f"invalid pinned reference hash: {ref}")
        else:
            if core_manifest_hashes is None:
                core_manifest_hashes = _core_imported_reference_hashes(Path(root))
            expected_ref_hash = core_manifest_hashes.get(full)
        ref_data, ref_hash = stable_read(read_root, full, expected_ref_hash)
        loaded.append({
            "path": full,
            "sha256": ref_hash,
            "integrity": "PINNED_SHA256" if expected_ref_hash is not None else "OBSERVED_ONLY",
            "bytes": ref_data,
        })
    return {"path": path.as_posix(), "sha256": checksum, "bytes": data, "references": loaded, "status": "read"}

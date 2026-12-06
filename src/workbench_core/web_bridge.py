"""Optional local-only Big-3 Web-AI context packer and fail-closed return ingester (0 network calls)."""
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import zipfile

from .layout import detect_layout
from .ledger import _lock
from .linter import scan_text_for_leaks
from .paths import (
    HEX,
    _normalize_resolved_win_path,
    _safe_link_count,
    atomic_replace_with_retry,
    digest,
    is_junction,
    json_bytes,
    relative,
    safe_path,
    stable_read,
    strict_json_loads,
    within,
)
from .projects import (
    _no_authorization_required,
    branch_relative,
    confined,
    evidence_path,
    safe_text,
    slug,
    workspace_lock,
)
from .skills_sync import _ZIP_MAGIC_PREFIXES, _contains_zip_payload, _make_inherited_temp_dir, extract_safe_zip

MAX_PACK_ZIP_BYTES = 20_000_000
MAX_RETURN_ZIP_BYTES = 5_242_880
MAX_RETURN_EXTRACTED_BYTES = 10_485_760
MAX_RETURN_MEMBER_BYTES = 5_242_880
MAX_RETURN_FILES = 32
ALLOWED_WEB_PROVIDERS = frozenset({"chatgpt_web", "claude_web", "gemini_web"})
_RETURN_MEMBER_RE = re.compile(r"(?:RETURN(?:_[A-Za-z0-9_-]+)?\.md|findings\.json|evidence\.csv)\Z")
_RETURN_MD_RE = re.compile(r"RETURN(?:_[A-Za-z0-9_-]+)?\.md\Z")
_META_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*)?(job_id|track|context_id|baseline)(?:\*\*)?\s*:\s*(?:\*\*)?`?([^`\r\n*]+?)`?(?:\*\*)?\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _normalize_pack_member(root_path, layout, project_id, raw_path):
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("pack-context file path must be a non-empty string")
    rel_norm = relative(raw_path).as_posix()
    branch_prefix = f"{layout.projects_dir}/{project_id}"
    case_ins = os.name == "nt"

    if within(rel_norm, [layout.projects_dir], case_insensitive=case_ins):
        if not within(rel_norm, [branch_prefix], case_insensitive=case_ins) or rel_norm == branch_prefix:
            raise ValueError(f"pack-context cannot read another project branch: {rel_norm}")
        repo_rel = rel_norm
        archive_rel = rel_norm[len(branch_prefix) + 1:]
    else:
        branch_candidate = f"{branch_prefix}/{rel_norm}"
        if (root_path / branch_candidate).exists():
            repo_rel = branch_candidate
            archive_rel = rel_norm
        else:
            repo_rel = rel_norm
            archive_rel = rel_norm

    parts = relative(repo_rel).parts
    if any(part.casefold() == ".git" for part in parts):
        raise ValueError(f"pack-context rejects .git path: {repo_rel}")
    if parts[-1].casefold().endswith(".local.json"):
        raise ValueError(f"pack-context rejects machine-local config file: {repo_rel}")
    evidence_path(archive_rel)
    if archive_rel.casefold().startswith(("data/", "work/web_packs/", "work/web_returns/")):
        raise ValueError(f"pack-context rejects bulk or recursive pack directory path: {archive_rel}")
    target = safe_path(root_path, repo_rel)
    if target.is_dir():
        raise ValueError(f"pack-context requires explicit regular files, not directories: {repo_rel}")
    if not target.is_file():
        raise FileNotFoundError(f"pack-context file not found: {repo_rel}")
    return repo_rel, archive_rel


def _deterministic_zip_bytes(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for arc_name, payload in sorted(entries.items()):
            info = zipfile.ZipInfo(filename=arc_name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, payload)
    return buf.getvalue()


def _parse_utc_expiry(raw_ts, *, label="expires_at"):
    safe_text(raw_ts, limit=80)
    parsed = datetime.fromisoformat(raw_ts.strip())
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        raise ValueError(f"Group D Data-Egress consent expired ({label})")
    return parsed


def _parse_egress_binding_constraints(constraints):
    """Extract optional Group D binding tokens (manifest, provider, expires) declared in JOB constraints."""
    bindings = {}
    for entry in constraints:
        if not isinstance(entry, str):
            continue
        text = entry.strip()
        for key in ("data_egress_manifest=", "data_egress_provider=", "data_egress_expires="):
            if text.startswith(key):
                val = text[len(key):].strip()
                kname = key[:-1]
                if kname == "data_egress_manifest":
                    if not HEX.fullmatch(val):
                        raise ValueError("invalid JOB data_egress_manifest binding constraint (expected 64 hex chars)")
                    val = val.lower()
                elif kname == "data_egress_provider" and val not in ALLOWED_WEB_PROVIDERS:
                    raise ValueError(
                        f"invalid JOB data_egress_provider binding constraint {val!r}; allowed: {sorted(ALLOWED_WEB_PROVIDERS)}"
                    )
                if kname in bindings and bindings[kname] != val:
                    raise ValueError(f"conflicting JOB {kname} binding constraints")
                bindings[kname] = val
    return bindings


def _cleanup_orphaned_staging(base_dir, prefix):
    if not base_dir.is_dir():
        return
    for entry in sorted(base_dir.iterdir()):
        sentinel = entry / ".apwu-staging"
        if (entry.name.startswith(prefix)
                and not entry.is_symlink()
                and not is_junction(entry)
                and entry.is_dir()
                and sentinel.is_file()
                and not sentinel.is_symlink()
                and not is_junction(sentinel)):
            shutil.rmtree(entry, ignore_errors=True)


def pack_context(
    root,
    project_id,
    contract,
    brief_rel,
    *,
    track,
    files=(),
    target_provider="chatgpt_web",
    purpose="deep-research-or-qa",
    expires_at=None,
    baseline="working-tree",
    gate=None,
    egress_gate="data_egress",
    approved_manifest_sha=None,
    dry_run=False,
    authorize_read=_no_authorization_required,
    authorize_write=_no_authorization_required,
):
    """Build a bounded, leak-scanned ZIP_STORED Web-AI context pack behind Dual Group D Data-Egress lock."""
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    slug(project_id)
    slug(track)
    if contract.project != project_id:
        raise ValueError("JOB project does not match target project")
    if target_provider not in ALLOWED_WEB_PROVIDERS:
        raise ValueError(
            f"unsupported Web-AI provider {target_provider!r}; allowed: {sorted(ALLOWED_WEB_PROVIDERS)}"
        )
    safe_text(purpose, limit=300)
    safe_text(baseline, limit=200)
    parsed_expires = _parse_utc_expiry(expires_at, label="expires_at") if expires_at is not None else None
    egress_bindings = _parse_egress_binding_constraints(contract.constraints)
    parsed_bound_expires = (
        _parse_utc_expiry(egress_bindings["data_egress_expires"], label="JOB constraint data_egress_expires")
        if "data_egress_expires" in egress_bindings
        else None
    )
    if parsed_expires is not None and parsed_bound_expires is not None and parsed_expires > parsed_bound_expires:
        raise ValueError("Group D Data-Egress expires_at exceeds JOB constraint data_egress_expires")
    effective_expires_at = expires_at if expires_at is not None else egress_bindings.get("data_egress_expires")
    if approved_manifest_sha is not None:
        if not isinstance(approved_manifest_sha, str) or not HEX.fullmatch(approved_manifest_sha.strip()):
            raise ValueError("approved_manifest_sha must be a 64-char SHA-256 hex digest")

    brief_repo_rel, brief_arc_rel = _normalize_pack_member(root_path, layout, project_id, brief_rel)
    raw_inputs = list(files) if files else [entry["path"] for entry in contract.inputs]
    normalized_members = [(brief_repo_rel, brief_arc_rel)]
    seen_repo = {brief_repo_rel.casefold()}
    seen_arc = {brief_arc_rel.casefold()}
    for item in raw_inputs:
        r_rel, a_rel = _normalize_pack_member(root_path, layout, project_id, item)
        if r_rel.casefold() in seen_repo:
            continue
        if a_rel.casefold() in seen_arc:
            raise ValueError(f"duplicate archive path in pack-context: {a_rel}")
        seen_repo.add(r_rel.casefold())
        seen_arc.add(a_rel.casefold())
        normalized_members.append((r_rel, a_rel))

    file_records = []
    zip_entries = {}
    running_raw_bytes = 0
    for repo_rel, arc_rel in normalized_members:
        authorize_read(repo_rel)
        if not contract.allows(repo_rel):
            raise ValueError(f"JOB does not allow reading {repo_rel}")
        target = confined(root_path, repo_rel)
        pre_size = target.stat().st_size
        remaining_bytes = MAX_PACK_ZIP_BYTES - running_raw_bytes
        if pre_size > remaining_bytes:
            raise ValueError(
                f"context pack raw input bytes exceed {MAX_PACK_ZIP_BYTES} byte cap before packing; "
                "narrow selected excerpts"
            )
        raw_bytes, sha = stable_read(root_path, repo_rel, max_bytes=remaining_bytes)
        running_raw_bytes += len(raw_bytes)
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"pack-context requires UTF-8 text files (binary rejected: {repo_rel})") from exc
        leaks = scan_text_for_leaks(
            text,
            root=root_path,
            layout=layout,
            include_local=True,
            check_secrets=True,
            check_home=True,
            check_private=True,
            check_domain=True,
            is_json=(Path(repo_rel).suffix.casefold() == ".json"),
            strict_rules=True,
        )
        if leaks:
            raise ValueError(f"pack-context leak scan failed for {repo_rel}: {leaks[0]}")
        zip_arc = f"WEB_JOB_{track}.md" if repo_rel == brief_repo_rel else f"files/{arc_rel}"
        zip_entries[zip_arc] = raw_bytes
        file_records.append({
            "repo_path": repo_rel,
            "archive_path": zip_arc,
            "sha256": sha,
            "bytes": len(raw_bytes),
        })

    manifest_body = {
        "schema_version": 1,
        "job_id": contract.job_id,
        "project_id": project_id,
        "track": track,
        "target_provider": target_provider,
        "purpose": purpose.strip(),
        "expires_at": effective_expires_at,
        "baseline": baseline.strip(),
        "brief": brief_repo_rel,
        "files": sorted(file_records, key=lambda row: row["archive_path"]),
    }
    manifest_sha256 = digest(json_bytes(manifest_body))
    context_id = f"ctx-{manifest_sha256[:16]}"
    context_doc = {
        **manifest_body,
        "context_id": context_id,
        "manifest_sha256": manifest_sha256,
    }
    context_json_bytes = json_bytes(context_doc)
    meta_leaks = scan_text_for_leaks(
        context_json_bytes.decode("utf-8"),
        root=root_path,
        layout=layout,
        include_local=True,
        check_secrets=True,
        check_home=True,
        check_private=True,
        check_domain=True,
        is_json=True,
        strict_rules=True,
    )
    if meta_leaks:
        raise ValueError(f"pack-context leak scan failed for CONTEXT.json metadata: {meta_leaks[0]}")
    zip_entries["CONTEXT.json"] = context_json_bytes
    zip_payload = _deterministic_zip_bytes(zip_entries)
    if len(zip_payload) > MAX_PACK_ZIP_BYTES:
        raise ValueError(
            f"context pack ZIP size ({len(zip_payload)} bytes) exceeds {MAX_PACK_ZIP_BYTES} byte cap; "
            "narrow selected excerpts"
        )

    pack_id = f"{track}-{manifest_sha256[:12]}"
    branch_prefix = f"{layout.projects_dir}/{project_id}"
    pack_dir_rel = f"{branch_prefix}/work/web_packs/{pack_id}"
    zip_rel = f"{pack_dir_rel}/{pack_id}.zip"
    context_rel = f"{pack_dir_rel}/CONTEXT.json"

    if egress_gate != "data_egress":
        raise ValueError(f"Group D Data-Egress lock requires fixed 'data_egress' gate (got {egress_gate!r})")

    consent_binding_constraints = [
        f"data_egress_manifest={manifest_sha256}",
        f"data_egress_provider={target_provider}",
    ]
    if effective_expires_at is not None:
        consent_binding_constraints.append(f"data_egress_expires={effective_expires_at}")

    bound_provider = egress_bindings.get("data_egress_provider")
    bound_manifest = (
        approved_manifest_sha.strip().lower()
        if approved_manifest_sha is not None
        else egress_bindings.get("data_egress_manifest", "").lower() or None
    )
    write_gate = gate or "data_egress"
    consent_binding_mode = "MANIFEST_BOUND" if bound_manifest is not None else "GATE_APPROVED_UNBOUND"

    block_reason = None
    if "external_data_egress" in contract.forbidden_side_effects:
        block_reason = "Group D Data-Egress BLOCKED: 'external_data_egress' is present in JOB forbidden_side_effects"
    elif contract.approval_gates.get("data_egress") != "APPROVED":
        block_reason = "Group D Data-Egress BLOCKED: JOB approval_gates['data_egress'] must be 'APPROVED'"
    elif bound_provider is not None and bound_provider != target_provider:
        block_reason = (
            f"Group D Data-Egress consent binding mismatch: provider {target_provider!r} != {bound_provider!r}"
        )
    elif (
        approved_manifest_sha is not None
        and "data_egress_manifest" in egress_bindings
        and egress_bindings["data_egress_manifest"].lower() != bound_manifest
    ):
        block_reason = (
            "Group D Data-Egress consent binding mismatch: --approved-manifest-sha disagrees with JOB constraint"
        )
    elif bound_manifest is not None and bound_manifest != manifest_sha256:
        block_reason = "Group D Data-Egress consent binding mismatch: manifest_sha256 changed after approval"
    elif not contract.allows(pack_dir_rel, write=True, gate=write_gate):
        block_reason = f"JOB does not allow writing Web-AI pack at {pack_dir_rel} under gate {write_gate!r}"

    packs_base_rel = f"{branch_prefix}/work/web_packs"
    lock_rel = f"{branch_prefix}/state/.web-bridge.lock"

    if dry_run:
        if block_reason is None and authorize_write is not _no_authorization_required:
            try:
                for p_rel in (packs_base_rel, pack_dir_rel, lock_rel):
                    authorize_write(p_rel)
            except ValueError as exc:
                block_reason = str(exc)
        dry_res = {
            "status": "DRY_RUN",
            "project_id": project_id,
            "track": track,
            "target_provider": target_provider,
            "context_id": context_id,
            "manifest_sha256": manifest_sha256,
            "pack_id": pack_id,
            "zip_bytes": len(zip_payload),
            "file_count": len(file_records),
            "files": file_records,
            "target_pack_dir": pack_dir_rel,
            "consent_binding_mode": consent_binding_mode,
            "consent_binding_constraints": consent_binding_constraints,
            "egress_permitted_if_executed": block_reason is None,
        }
        if block_reason is not None:
            dry_res["block_reason"] = block_reason
        return dry_res

    # Dual Fail-Closed Group D Data-Egress Lock (both conditions mandatory + consent binding!)
    if block_reason is not None:
        raise ValueError(block_reason)

    for p_rel in (packs_base_rel, pack_dir_rel, lock_rel):
        authorize_write(p_rel)
    confined(root_path, f"{branch_prefix}/state").mkdir(parents=True, exist_ok=True)
    packs_base = confined(root_path, packs_base_rel)
    packs_base.mkdir(parents=True, exist_ok=True)

    receipt_doc = {
        "schema_version": 1,
        "status": "PACKED_FOR_MANUAL_WEB_UPLOAD",
        "network_calls": 0,
        "project_id": project_id,
        "job_id": contract.job_id,
        "track": track,
        "target_provider": target_provider,
        "context_id": context_id,
        "manifest_sha256": manifest_sha256,
        "egress_gate": egress_gate,
        "zip_path": zip_rel,
        "zip_sha256": digest(zip_payload),
        "zip_bytes": len(zip_payload),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    brief_pack_rel = f"{pack_dir_rel}/WEB_JOB_{track}.md"
    pack_receipt_rel = f"{pack_dir_rel}/WEB_PACK_RECEIPT.json"

    with workspace_lock(root_path, lock_rel, authorize_write):
        _cleanup_orphaned_staging(packs_base, ".pack-")
        target_dir = confined(root_path, pack_dir_rel)
        if target_dir.exists():
            try:
                existing_ctx_bytes, _ = stable_read(root_path, context_rel, max_bytes=MAX_PACK_ZIP_BYTES)
                existing_brief_bytes, _ = stable_read(root_path, brief_pack_rel, max_bytes=MAX_PACK_ZIP_BYTES)
                existing_receipt_bytes, _ = stable_read(root_path, pack_receipt_rel, max_bytes=65536)
                existing_zip_bytes, existing_zip_sha = stable_read(root_path, zip_rel, max_bytes=MAX_PACK_ZIP_BYTES)
                existing_receipt = strict_json_loads(existing_receipt_bytes.decode("utf-8-sig"))
                existing_matches = (
                    existing_ctx_bytes == zip_entries["CONTEXT.json"]
                    and existing_brief_bytes == zip_entries[f"WEB_JOB_{track}.md"]
                    and existing_zip_sha == digest(zip_payload)
                    and len(existing_zip_bytes) == len(zip_payload)
                    and isinstance(existing_receipt, dict)
                    and existing_receipt.get("schema_version") == 1
                    and existing_receipt.get("status") == "PACKED_FOR_MANUAL_WEB_UPLOAD"
                    and existing_receipt.get("network_calls") == 0
                    and existing_receipt.get("project_id") == project_id
                    and existing_receipt.get("job_id") == contract.job_id
                    and existing_receipt.get("track") == track
                    and existing_receipt.get("target_provider") == target_provider
                    and existing_receipt.get("context_id") == context_id
                    and existing_receipt.get("manifest_sha256") == manifest_sha256
                    and existing_receipt.get("egress_gate") == egress_gate
                    and existing_receipt.get("zip_path") == zip_rel
                    and existing_receipt.get("zip_bytes") == len(zip_payload)
                    and existing_receipt.get("zip_sha256") == receipt_doc["zip_sha256"]
                    and isinstance(existing_receipt.get("created_at"), str)
                    and bool(datetime.fromisoformat(existing_receipt["created_at"]))
                )
            except (FileNotFoundError, ValueError, OSError, UnicodeDecodeError):
                existing_matches = False
            if existing_matches:
                stale_sentinel = target_dir / ".apwu-staging"
                if stale_sentinel.exists() and not stale_sentinel.is_symlink() and not is_junction(stale_sentinel):
                    stale_sentinel.unlink(missing_ok=True)
                return {
                    "status": "ALREADY_PACKED",
                    "project_id": project_id,
                    "track": track,
                    "context_id": context_id,
                    "manifest_sha256": manifest_sha256,
                    "pack_dir": pack_dir_rel,
                    "zip_path": zip_rel,
                    "context_path": context_rel,
                    "zip_bytes": len(zip_payload),
                }
            raise ValueError(f"conflicting pack directory already exists: {pack_dir_rel}")
        staging_dir = _make_inherited_temp_dir(packs_base, f".pack-{track}-")
        try:
            sentinel = staging_dir / ".apwu-staging"
            sentinel.write_bytes(b"")
            (staging_dir / "CONTEXT.json").write_bytes(zip_entries["CONTEXT.json"])
            (staging_dir / f"WEB_JOB_{track}.md").write_bytes(zip_entries[f"WEB_JOB_{track}.md"])
            (staging_dir / f"{pack_id}.zip").write_bytes(zip_payload)
            (staging_dir / "WEB_PACK_RECEIPT.json").write_bytes(json_bytes(receipt_doc))
            if effective_expires_at is not None:
                _parse_utc_expiry(effective_expires_at, label="expires_at")
            atomic_replace_with_retry(staging_dir, target_dir, replace_fn=os.replace)
            (target_dir / ".apwu-staging").unlink(missing_ok=True)
        except BaseException:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise

    return {
        "status": "PACKED",
        "network_calls": 0,
        "project_id": project_id,
        "track": track,
        "target_provider": target_provider,
        "context_id": context_id,
        "manifest_sha256": manifest_sha256,
        "pack_dir": pack_dir_rel,
        "zip_path": zip_rel,
        "context_path": context_rel,
        "zip_bytes": len(zip_payload),
        "file_count": len(file_records),
        "consent_binding_mode": consent_binding_mode,
    }


def _is_macos_system_symlink(cursor):
    """Allow macOS root OS symlinks (/var -> /private/var, /tmp -> /private/tmp) without allowing user symlinks."""
    if sys.platform != "darwin":
        return False
    posix = cursor.as_posix()
    if posix not in {"/var", "/tmp"}:
        return False
    try:
        return cursor.resolve(strict=True).as_posix() == f"/private{posix}"
    except OSError:
        return False


def _read_bounded_regular_source(root_path, layout, project_id, file_path, *, max_bytes, authorize_read):
    raw_candidate = Path(file_path)
    if not raw_candidate.is_absolute():
        rel = relative(file_path).as_posix()
        case_ins = os.name == "nt"
        branch_prefix = f"{layout.projects_dir}/{project_id}"
        if within(rel, [layout.projects_dir], case_insensitive=case_ins) and not within(rel, [branch_prefix], case_insensitive=case_ins):
            raise ValueError(f"ingest-return cannot read another project branch: {rel}")
        authorize_read(rel)
        target = confined(root_path, rel)
    else:
        try:
            raw_lstat = raw_candidate.lstat()
        except FileNotFoundError:
            raise ValueError(f"return artifact does not exist: {file_path}") from None
        if raw_candidate.is_symlink() or stat.S_ISLNK(raw_lstat.st_mode) or is_junction(raw_candidate):
            raise ValueError("return artifact path contains symlink or reparse point")
        try:
            resolved_candidate = _normalize_resolved_win_path(raw_candidate.resolve(strict=True))
        except FileNotFoundError:
            raise ValueError(f"return artifact does not exist: {file_path}") from None
        norm_root = _normalize_resolved_win_path(root_path)
        raw_abs = Path(os.path.abspath(str(raw_candidate)))
        try:
            syntactic_in_root = raw_abs.is_relative_to(norm_root)
        except ValueError:
            syntactic_in_root = False
        if syntactic_in_root and not resolved_candidate.is_relative_to(norm_root):
            raise ValueError("return artifact path contains symlink or reparse point")
        if resolved_candidate.is_relative_to(norm_root):
            cursor = raw_candidate
            while True:
                try:
                    cinfo = cursor.lstat()
                except FileNotFoundError:
                    raise ValueError(f"return artifact does not exist: {file_path}") from None
                if (cursor.is_symlink() or stat.S_ISLNK(cinfo.st_mode) or is_junction(cursor)
                        or getattr(cinfo, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    if not _is_macos_system_symlink(cursor):
                        raise ValueError("return artifact path contains symlink or reparse point")
                if cursor.parent == cursor:
                    break
                cursor = cursor.parent
            target = resolved_candidate
            rel_in_root = target.relative_to(norm_root).as_posix()
            branch_prefix = f"{layout.projects_dir}/{project_id}"
            if within(rel_in_root, [layout.projects_dir], case_insensitive=True) and not within(rel_in_root, [branch_prefix], case_insensitive=True):
                raise ValueError(f"ingest-return cannot read another project branch: {rel_in_root}")
            authorize_read(rel_in_root)
        else:
            # External user drop path (e.g. Windows OneDrive Known Folder Move Downloads/Desktop):
            # block symlinks and directory junctions on every ancestor and on the target itself,
            # while tolerating OS cloud-sync reparse points on ancestor folders.
            cursor = raw_candidate.parent
            while True:
                try:
                    cinfo = cursor.lstat()
                except FileNotFoundError:
                    raise ValueError(f"return artifact does not exist: {file_path}") from None
                if cursor.is_symlink() or stat.S_ISLNK(cinfo.st_mode) or is_junction(cursor):
                    if not _is_macos_system_symlink(cursor):
                        raise ValueError("return artifact path contains symlink or reparse point")
                if cursor.parent == cursor:
                    break
                cursor = cursor.parent
            target = resolved_candidate

    before = target.lstat()
    if (stat.S_ISLNK(before.st_mode)
            or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not stat.S_ISREG(before.st_mode)):
        raise ValueError("return artifact must be a regular file")
    if not _safe_link_count(target, before):
        raise ValueError("return artifact has an unrecognized hard-link alias")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    fd = os.open(target, flags)
    try:
        finfo = os.fstat(fd)
        if not stat.S_ISREG(finfo.st_mode) or not os.path.samestat(before, finfo):
            raise ValueError("return artifact changed or is not a regular file")
        with os.fdopen(fd, "rb") as stream:
            fd = None
            data = stream.read(max_bytes + 1)
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > max_bytes:
        raise ValueError(f"return artifact exceeds {max_bytes} byte limit")
    return target.name, data


def _resolve_pack_context_rel(layout, project_id, pack_context_rel):
    """Normalize --pack-context whether supplied as branch-relative or repo-relative under projects_dir."""
    rel_norm = relative(pack_context_rel).as_posix()
    branch_prefix = f"{layout.projects_dir}/{project_id}"
    case_ins = os.name == "nt"
    if within(rel_norm, [layout.projects_dir], case_insensitive=case_ins):
        if not within(rel_norm, [branch_prefix], case_insensitive=case_ins) or rel_norm == branch_prefix:
            raise ValueError("pack_context_rel cannot read another project branch")
        repo_rel = rel_norm
        branch_rel = rel_norm[len(branch_prefix) + 1:]
    else:
        branch_rel = branch_relative(rel_norm)
        repo_rel = f"{branch_prefix}/{branch_rel}"
    if not within(branch_rel, ["work/web_packs"], case_insensitive=case_ins):
        raise ValueError(f"pack_context_rel must point inside {branch_prefix}/work/web_packs/: {pack_context_rel}")
    return branch_rel, repo_rel


def _extract_return_metadata(markdown_text):
    meta = {}
    in_fence = False
    fence_char = None
    fence_len = 0
    fence_re = re.compile(r"^(`{3,}|~{3,})(.*)$")
    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        fm = fence_re.match(stripped)
        if fm:
            marker, rest = fm.group(1), fm.group(2)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not rest.strip():
                in_fence = False
                fence_char = None
                fence_len = 0
            continue
        if in_fence:
            continue
        match = _META_LINE_RE.match(raw_line)
        if not match:
            continue
        key = match.group(1).casefold()
        val = match.group(2).strip()
        if not val:
            continue
        if key in meta and meta[key] != val:
            raise ValueError(f"conflicting duplicate return metadata for {key!r}: {meta[key]!r} != {val!r}")
        meta[key] = val
    return meta


def ingest_return(
    root,
    project_id,
    contract,
    track,
    file_path,
    *,
    gate=None,
    pack_context_rel=None,
    expected_context_id=None,
    expected_baseline=None,
    dry_run=False,
    authorize_read=_no_authorization_required,
    authorize_write=_no_authorization_required,
):
    """Ingest and quarantine a Web-AI return ZIP or merged RETURN_<track>.md as UNTRUSTED_EXTERNAL_RETURN."""
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    slug(project_id)
    slug(track)
    if contract.project != project_id:
        raise ValueError("JOB project does not match target project")
    if expected_context_id is not None:
        if not isinstance(expected_context_id, str) or not expected_context_id.strip():
            raise ValueError("expected_context_id must be a non-empty string")
        expected_context_id = expected_context_id.strip()
    if expected_baseline is not None:
        if not isinstance(expected_baseline, str) or not expected_baseline.strip():
            raise ValueError("expected_baseline must be a non-empty string")
        expected_baseline = expected_baseline.strip()

    source_name, raw_bytes = _read_bounded_regular_source(
        root_path,
        layout,
        project_id,
        file_path,
        max_bytes=MAX_RETURN_ZIP_BYTES,
        authorize_read=authorize_read,
    )
    source_sha256 = digest(raw_bytes)
    is_zip = _contains_zip_payload(raw_bytes) or Path(source_name).suffix.casefold() == ".zip"

    if is_zip:
        raw_members, member_hashes, total_extracted = extract_safe_zip(
            raw_bytes,
            max_files=MAX_RETURN_FILES,
            max_total_bytes=MAX_RETURN_EXTRACTED_BYTES,
            max_member_bytes=MAX_RETURN_MEMBER_BYTES,
            strip_common_root=False,
            flat_only=True,
            reject_nested_zip=True,
            allowed_filenames_fn=lambda name: bool(_RETURN_MEMBER_RE.fullmatch(name)),
        )
    else:
        if not _RETURN_MD_RE.fullmatch(source_name):
            raise ValueError(
                f"non-ZIP return must be a flat RETURN_<track>.md file (got {source_name!r})"
            )
        raw_members = {source_name: raw_bytes}
        member_hashes = {source_name: source_sha256}
        total_extracted = len(raw_bytes)

    decoded = {}
    for mname, mbytes in raw_members.items():
        try:
            text = mbytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"return member is not valid UTF-8: {mname}") from exc
        if mname.casefold().endswith(".json"):
            try:
                strict_json_loads(text)
            except (json.JSONDecodeError, ValueError, RecursionError) as exc:
                raise ValueError(f"return JSON member {mname} is invalid: {exc}") from exc
        decoded[mname] = text

    md_names = sorted(name for name in decoded if _RETURN_MD_RE.fullmatch(name))
    if not md_names:
        raise ValueError("return package must include at least one RETURN*.md report")
    preferred_md = f"RETURN_{track}.md"
    primary_md = preferred_md if preferred_md in decoded else md_names[0]
    meta = _extract_return_metadata(decoded[primary_md])

    for req_key in ("job_id", "track", "context_id", "baseline"):
        if not meta.get(req_key):
            raise ValueError(f"return {primary_md} missing required '{req_key}' metadata")
    if meta["job_id"] != contract.job_id:
        raise ValueError(f"return job_id {meta['job_id']!r} does not match JOB {contract.job_id!r}")
    if meta["track"] != track:
        raise ValueError(f"return track {meta['track']!r} does not match expected {track!r}")

    branch_prefix = f"{layout.projects_dir}/{project_id}"
    known_contexts = {}
    if pack_context_rel is not None:
        _, ctx_rel = _resolve_pack_context_rel(layout, project_id, pack_context_rel)
        if not contract.allows(ctx_rel):
            raise ValueError(f"JOB scope does not allow read: {ctx_rel}")
        authorize_read(ctx_rel)
        ctx_obj = strict_json_loads(stable_read(root_path, ctx_rel, max_bytes=MAX_PACK_ZIP_BYTES)[0].decode("utf-8-sig"))
        if ctx_obj.get("project_id") != project_id:
            raise ValueError(f"pack_context project_id {ctx_obj.get('project_id')!r} does not match {project_id!r}")
        if ctx_obj.get("job_id") != contract.job_id or ctx_obj.get("track") != track:
            raise ValueError(
                f"pack_context job/track ({ctx_obj.get('job_id')!r}, {ctx_obj.get('track')!r}) "
                f"does not match ({contract.job_id!r}, {track!r})"
            )
        known_contexts[ctx_obj["context_id"]] = ctx_obj
    else:
        packs_dir = confined(root_path, f"{branch_prefix}/work/web_packs")
        if packs_dir.is_dir():
            for child in sorted(packs_dir.iterdir()):
                if child.name.startswith("."):
                    continue
                ctx_file = child / "CONTEXT.json"
                rcpt_file = child / "WEB_PACK_RECEIPT.json"
                if (child.is_dir() and not child.is_symlink() and not is_junction(child)
                        and ctx_file.is_file() and rcpt_file.is_file()):
                    rel_ctx = f"{branch_prefix}/work/web_packs/{child.name}/CONTEXT.json"
                    rel_rcpt = f"{branch_prefix}/work/web_packs/{child.name}/WEB_PACK_RECEIPT.json"
                    if not contract.allows(rel_ctx) or not contract.allows(rel_rcpt):
                        if expected_context_id is None:
                            raise ValueError(
                                f"JOB does not allow reading existing web_packs at {rel_ctx} to verify return context "
                                "(grant read access to work/web_packs or pass --expected-context-id)"
                            )
                        continue
                    authorize_read(rel_ctx)
                    authorize_read(rel_rcpt)
                    ctx_obj = strict_json_loads(stable_read(root_path, rel_ctx, max_bytes=MAX_PACK_ZIP_BYTES)[0].decode("utf-8-sig"))
                    rcpt_obj = strict_json_loads(stable_read(root_path, rel_rcpt, max_bytes=65536)[0].decode("utf-8-sig"))
                    ctx_id = ctx_obj.get("context_id") if isinstance(ctx_obj, dict) else None
                    ctx_sha = ctx_obj.get("manifest_sha256") if isinstance(ctx_obj, dict) else None
                    rcpt_sha = rcpt_obj.get("manifest_sha256") if isinstance(rcpt_obj, dict) else None
                    if (
                        isinstance(ctx_obj, dict)
                        and isinstance(rcpt_obj, dict)
                        and isinstance(ctx_id, str)
                        and ctx_id.strip()
                        and isinstance(ctx_sha, str)
                        and HEX.fullmatch(ctx_sha)
                        and isinstance(rcpt_sha, str)
                        and rcpt_sha == ctx_sha
                        and ctx_obj.get("project_id") == project_id
                        and ctx_obj.get("track") == track
                        and ctx_obj.get("job_id") == contract.job_id
                        and rcpt_obj.get("project_id") == project_id
                        and rcpt_obj.get("track") == track
                        and rcpt_obj.get("job_id") == contract.job_id
                        and rcpt_obj.get("context_id") == ctx_id
                    ):
                        known_contexts[ctx_id] = ctx_obj

    verified_match = False
    if expected_context_id is not None:
        if meta["context_id"] != expected_context_id:
            raise ValueError(
                f"return context_id {meta['context_id']!r} does not match expected {expected_context_id!r}"
            )
        verified_match = True
    if expected_baseline is not None and meta["baseline"] != expected_baseline:
        raise ValueError(
            f"return baseline {meta['baseline']!r} does not match expected {expected_baseline!r}"
        )
    if known_contexts:
        matched_ctx = known_contexts.get(meta["context_id"])
        if matched_ctx is None:
            raise ValueError(
                f"return context_id {meta['context_id']!r} does not match any packed context for track {track!r}"
            )
        if matched_ctx.get("baseline") and meta["baseline"] != matched_ctx["baseline"]:
            raise ValueError(
                f"return baseline {meta['baseline']!r} does not match packed baseline {matched_ctx['baseline']!r}"
            )
        verified_match = True
    context_binding_status = "VERIFIED_PACK_MATCH" if verified_match else "UNBOUND_QUARANTINE_ONLY"

    return_id = f"{track}-{source_sha256[:16]}"
    returns_base_rel = f"{branch_prefix}/work/web_returns"
    target_dir_rel = f"{returns_base_rel}/{return_id}"
    manifest_rel = f"{target_dir_rel}/WEB_RETURN_MANIFEST.json"

    if dry_run:
        return {
            "status": "DRY_RUN",
            "project_id": project_id,
            "track": track,
            "source_sha256": source_sha256,
            "primary_report": primary_md,
            "context_id": meta["context_id"],
            "baseline": meta["baseline"],
            "context_binding_status": context_binding_status,
            "total_extracted_bytes": total_extracted,
            "members": member_hashes,
            "target_dir": target_dir_rel,
            "trust_level": "UNTRUSTED_EXTERNAL_RETURN",
            "auto_execute": False,
            "promoted": False,
        }

    if not gate or not contract.allows(target_dir_rel, write=True, gate=gate):
        raise ValueError(f"JOB does not allow writing ingested return at {target_dir_rel} under gate {gate!r}")

    lock_rel = f"{branch_prefix}/state/.web-bridge.lock"
    for p_rel in (returns_base_rel, target_dir_rel, lock_rel):
        authorize_write(p_rel)
    confined(root_path, f"{branch_prefix}/state").mkdir(parents=True, exist_ok=True)
    returns_base = confined(root_path, returns_base_rel)
    returns_base.mkdir(parents=True, exist_ok=True)

    manifest_doc = {
        "schema_version": 1,
        "trust_level": "UNTRUSTED_EXTERNAL_RETURN",
        "context_binding_status": context_binding_status,
        "auto_execute": False,
        "promoted": False,
        "prompt_injection_rule": "TREAT_STRICTLY_AS_DATA",
        "project_id": project_id,
        "job_id": contract.job_id,
        "track": track,
        "context_id": meta["context_id"],
        "baseline": meta["baseline"],
        "source_filename": source_name,
        "source_sha256": source_sha256,
        "primary_report": primary_md,
        "total_extracted_bytes": total_extracted,
        "members": dict(sorted(member_hashes.items())),
        "ingested_at": datetime.now(timezone.utc).isoformat(),
    }

    with workspace_lock(root_path, lock_rel, authorize_write):
        _cleanup_orphaned_staging(returns_base, ".return-")
        target_dir = confined(root_path, target_dir_rel)
        if target_dir.exists():
            existing = strict_json_loads(stable_read(root_path, manifest_rel, max_bytes=262144)[0].decode("utf-8-sig"))
            if (existing.get("schema_version") == 1
                    and existing.get("project_id") == project_id
                    and existing.get("job_id") == contract.job_id
                    and existing.get("track") == track
                    and existing.get("context_id") == meta["context_id"]
                    and existing.get("baseline") == meta["baseline"]
                    and existing.get("source_sha256") == source_sha256
                    and existing.get("primary_report") == primary_md
                    and existing.get("total_extracted_bytes") == total_extracted
                    and existing.get("members") == manifest_doc["members"]
                    and primary_md in existing.get("members", {})
                    and existing.get("trust_level") == "UNTRUSTED_EXTERNAL_RETURN"
                    and existing.get("auto_execute") is False
                    and existing.get("promoted") is False
                    and existing.get("prompt_injection_rule") == "TREAT_STRICTLY_AS_DATA"):
                stale_sentinel = target_dir / ".apwu-staging"
                if stale_sentinel.exists() and not stale_sentinel.is_symlink() and not is_junction(stale_sentinel):
                    stale_sentinel.unlink(missing_ok=True)
                for mname, msha in existing["members"].items():
                    stable_read(root_path, f"{target_dir_rel}/{mname}", msha, max_bytes=MAX_RETURN_MEMBER_BYTES)
                return {
                    "status": "ALREADY_INGESTED",
                    "trust_level": "UNTRUSTED_EXTERNAL_RETURN",
                    "context_binding_status": existing.get("context_binding_status", context_binding_status),
                    "auto_execute": False,
                    "promoted": False,
                    "project_id": project_id,
                    "track": track,
                    "source_sha256": source_sha256,
                    "return_dir": target_dir_rel,
                    "manifest_path": manifest_rel,
                    "members": existing["members"],
                }
            raise ValueError(f"conflicting return directory already exists: {target_dir_rel}")
        staging_dir = _make_inherited_temp_dir(returns_base, f".return-{track}-")
        try:
            sentinel = staging_dir / ".apwu-staging"
            sentinel.write_bytes(b"")
            for mname, mbytes in raw_members.items():
                (staging_dir / mname).write_bytes(mbytes)
            (staging_dir / "WEB_RETURN_MANIFEST.json").write_bytes(json_bytes(manifest_doc))
            atomic_replace_with_retry(staging_dir, target_dir, replace_fn=os.replace)
            (target_dir / ".apwu-staging").unlink(missing_ok=True)
        except BaseException:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise

    return {
        "status": "INGESTED",
        "trust_level": "UNTRUSTED_EXTERNAL_RETURN",
        "context_binding_status": context_binding_status,
        "auto_execute": False,
        "promoted": False,
        "project_id": project_id,
        "track": track,
        "context_id": meta["context_id"],
        "baseline": meta["baseline"],
        "source_sha256": source_sha256,
        "primary_report": primary_md,
        "total_extracted_bytes": total_extracted,
        "return_dir": target_dir_rel,
        "manifest_path": manifest_rel,
        "members": manifest_doc["members"],
    }

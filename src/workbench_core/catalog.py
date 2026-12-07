"""Build and validate the shared Skill index from immutable local sources."""
from collections import Counter, defaultdict
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import tempfile

from .frontmatter import parse
from .layout import detect_layout
from .ledger import _lock
from .loader import REF_TYPES, _link_paths
from .paths import (
    HEX,
    JSON_MISSING,
    _safe_link_count,
    atomic_replace_with_retry,
    is_junction,
    json_bytes,
    read_json,
    read_optional_json,
    resolve_library_root,
    safe_path,
    stable_read,
    within,
)

LIBRARY = "02_SKILL_LIBRARY"
LOCAL = LIBRARY + "/local_catalog"
RECEIPT = LIBRARY + "/SOURCE_VARIANT_IMPORT_RECEIPT_2026-11-28.json"
SUMS = LIBRARY + "/LOCAL_SKILL_LIBRARY_SHA256SUMS.txt"
RETIRED = LIBRARY + "/retired_31/RETIRED_SKILLS.md"
REGISTRY = LIBRARY + "/registry/SHARED_SKILL_REGISTRY_V0.1.json"
REGISTRY_V2 = LIBRARY + "/registry/SHARED_SKILL_REGISTRY_V0.2.json"
MECHANISMS = LIBRARY + "/registry/MECHANISM_REGISTRY_V0.1.json"
RULES = "03_CAPABILITY_ROUTING/config/routing_rules.json"
SCOPE_ALIASES = "03_CAPABILITY_ROUTING/config/scope_aliases.json"
V2_POLICY = "03_CAPABILITY_ROUTING/config/skill_v2_policy.json"
BRANCH_REGISTRY = "04_PROJECT_FACTORY/PROJECT_BRANCH_REGISTRY.json"
IMPORTED_FILES = LIBRARY + "/registry/IMPORTED_SKILL_FILES_SHA256_MANIFEST_V0.1.json"
CORE_THIRD_PARTY = LIBRARY + "/third_party"
THIRD_PARTY_MANIFEST = LIBRARY + "/registry/THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json"
PARTITIONS = {"main": "main", "secondary": "secondary", "secondary_design": "design"}
_ALLOWED_RULE_KEYS = frozenset({"dependencies", "supported_hosts", "negative_triggers", "positive_triggers", "conflicts_with"})
_COMPACT_CATALOG_MAX_BYTES = 50 * 1024


def _raise_walk_error(exc):
    raise ValueError(f"unable to inspect upstream pack directory {getattr(exc, 'filename', '')!r}: {exc}") from exc


def _validate_rule_entry(sid, rule):
    if not isinstance(rule, dict):
        raise ValueError(f"routing rule for {sid} must be a JSON object")
    extra = set(rule) - _ALLOWED_RULE_KEYS
    if extra:
        raise ValueError(f"unsupported routing rule keys for {sid}: {sorted(extra)}")
    for key, val in rule.items():
        if not isinstance(val, list) or not all(isinstance(item, str) and item.strip() for item in val):
            raise ValueError(f"routing rule {sid}.{key} must be a list of non-empty strings")
    return rule
CANDIDATE_DEPENDENCIES = {
    "bmad-deep-recon": "runtime:bmad-project",
    "bmad-review": "runtime:bmad-project",
    "bmad-toolsmith": "runtime:bmad-project",
    "cli-anything": "runtime:cli-anything",
    "mobile-harness": "runtime:mobile-harness",
}
IMPORT_GROUPS = {
    "mattpocock_variant": "source_variants/mattpocock_skills_v1.3.2/skills",
    "codex_variant": "source_variants/codex_user_variants_2026-11-28/skills",
    "antigravity_variant": "source_variants/antigravity_global_variants_2026-11-28/skills",
    "codex_user_candidate": "source_candidates/codex_user_2026-11-28/skills",
    "codex_agents_candidate": "source_candidates/codex_agents_2026-11-28/skills",
}

def _unique(values, label):
    if len(values) != len(set(values)):
        raise ValueError(f"duplicate {label}")

def retired(root):
    if detect_layout(root).mode == "oss" and not (Path(root) / RETIRED).is_file():
        return []
    text = safe_path(root, RETIRED).read_text(encoding="utf-8-sig")
    ids = re.findall(r"^- ([a-z0-9][a-z0-9-]*)[ \t]*$", text, re.MULTILINE)
    _unique(ids, "retired IDs")
    return sorted(ids)

def sums(root, path):
    rows = {}
    for line in safe_path(root, path).read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        checksum, filename = line.split(maxsplit=1)
        filename = filename.replace("\\", "/")
        if not HEX.fullmatch(checksum) or filename in rows:
            raise ValueError(f"invalid SHA manifest entry: {filename}")
        rows[filename] = checksum.lower()
    return rows

def _record(root, path, checksum, skill_id, **fields):
    data, actual = stable_read(root, path, checksum)
    meta = parse(data)
    return dict(id=skill_id, path=path, sha256=actual, **meta, **fields)

def _canonical(root, exclusions, rules):
    lib_root = resolve_library_root(root)
    expected = sums(root, SUMS)
    found = set()
    retired_ids = []
    result = []
    for partition, source_partition in PARTITIONS.items():
        manifest_path = f"{LOCAL}/{partition}/LOCAL_SKILL_MANIFEST.json"
        manifest = read_json(lib_root, manifest_path)
        ids = manifest["skill_ids"]
        excluded = manifest["excluded_skill_ids"]
        if (manifest["partition"] != source_partition or len(ids) != manifest["extracted_skill_count"]
                or len(excluded) != manifest["excluded_skill_count"]
                or len(ids) + len(excluded) != manifest["source_manifest_skill_count"]):
            raise ValueError(f"invalid partition inventory: {manifest_path}")
        retired_ids.extend(excluded)
        archive = f"{LIBRARY}/source_archives/{manifest['source_archive']}"
        stable_read(lib_root, archive, manifest["source_archive_sha256"])
        for skill_id in ids:
            rel = f"{partition}/skills/{skill_id}/SKILL.md"
            if skill_id in exclusions or rel not in expected or rel in found:
                raise ValueError(f"invalid canonical Skill: {rel}")
            rule = _validate_rule_entry(skill_id, rules.get(skill_id, {}))
            result.append(_record(lib_root, f"{LOCAL}/{rel}", expected[rel], skill_id,
                                  key=skill_id, partition=partition, status="canonical",
                                  route_enabled=True, source_version="0.3.7",
                                  source={"archive": archive, "archive_sha256": manifest["source_archive_sha256"].lower(),
                                          "manifest": manifest_path},
                                  routing_evidence=RULES if rule else None,
                                  **({"dependencies": []} | rule)))
            found.add(rel)
        actual = {p.parent.name for p in safe_path(lib_root, f"{LOCAL}/{partition}/skills").glob("*/SKILL.md")}
        if actual != set(ids):
            raise ValueError(f"inventory disagrees with files: {manifest_path}")
    if found != set(expected) or sorted(retired_ids) != exclusions:
        raise ValueError("original hash manifest or retired list disagrees with partitions")
    _unique([item["id"] for item in result], "canonical IDs")
    return sorted(result, key=lambda row: row["id"])


def _core_third_party(root, exclusions, rules, seen_ids):
    """Load and verify tracked Core third-party MIT/Apache-2.0/BSD skill packs."""
    root_path = Path(root).resolve(strict=True)
    tp_dir = safe_path(root_path, CORE_THIRD_PARTY)
    man_path = safe_path(root_path, THIRD_PARTY_MANIFEST)
    has_dir = tp_dir.exists() or tp_dir.is_symlink()
    has_man = man_path.exists() or man_path.is_symlink()
    if not has_dir and not has_man:
        return []
    if not has_dir or not has_man:
        raise ValueError("Core third_party directory and THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json must both exist")
    if tp_dir.is_symlink() or is_junction(tp_dir) or not tp_dir.is_dir():
        raise ValueError(f"Core third_party root must be a regular directory: {CORE_THIRD_PARTY}")

    manifest = read_json(root_path, THIRD_PARTY_MANIFEST)
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("schema_version")) is not int
        or manifest["schema_version"] != 1
        or not isinstance(manifest.get("files"), list)
        or type(manifest.get("file_count")) is not int
        or len(manifest["files"]) != manifest["file_count"]
    ):
        raise ValueError("invalid THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json")

    expected_files = {}
    for item in manifest["files"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("sha256"), str):
            raise ValueError("invalid file entry in third-party SHA manifest")
        rel = item["path"]
        if "\\" in rel or not rel.startswith(CORE_THIRD_PARTY + "/") or rel in expected_files or not HEX.fullmatch(item["sha256"]):
            raise ValueError(f"invalid third-party manifest entry: {rel}")
        stable_read(root_path, rel, item["sha256"])
        expected_files[rel] = item["sha256"].lower()

    actual_files = set()
    for dirpath, dirnames, filenames in os.walk(tp_dir, followlinks=False, onerror=_raise_walk_error):
        cur_dir = Path(dirpath)
        kept = []
        for dname in sorted(dirnames):
            if dname == "__pycache__":
                continue
            sub = cur_dir / dname
            if sub.is_symlink() or is_junction(sub):
                raise ValueError(f"symlink or junction rejected inside {CORE_THIRD_PARTY}: {dname}")
            kept.append(dname)
        dirnames[:] = kept
        for fname in sorted(filenames):
            if fname.endswith(".pyc") or fname == ".DS_Store":
                continue
            fpath = cur_dir / fname
            if fpath.is_symlink() or is_junction(fpath):
                raise ValueError(f"symlink or junction rejected inside {CORE_THIRD_PARTY}: {fname}")
            actual_files.add(fpath.relative_to(root_path).as_posix())
    if actual_files != set(expected_files):
        missing = sorted(set(expected_files) - actual_files)
        extra = sorted(actual_files - set(expected_files))
        raise ValueError(f"third-party SHA manifest disagrees with files (missing={missing[:3]}, extra={extra[:3]})")

    rows = []
    for upstream_dir in sorted(p for p in tp_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        spdx, lic_name = verify_upstream_license(upstream_dir)
        for skill_md in sorted(upstream_dir.glob("*/SKILL.md")):
            sid = skill_md.parent.name
            if sid in exclusions or sid in seen_ids:
                raise ValueError(f"invalid or duplicate Core third-party Skill ID: {sid}")
            seen_ids.add(sid)
            rel = f"{CORE_THIRD_PARTY}/{upstream_dir.name}/{sid}/SKILL.md"
            if rel not in expected_files:
                raise ValueError(f"Core third-party Skill missing from manifest: {rel}")
            rule = _validate_rule_entry(sid, rules.get(sid, {}))
            rec = _record(
                root_path,
                rel,
                expected_files[rel],
                sid,
                key=sid,
                partition="third-party",
                status="canonical",
                route_enabled=True,
                source_version="1.0.0",
                source={
                    "type": "third-party",
                    "upstream": upstream_dir.name,
                    "license": spdx,
                    "license_file": lic_name,
                    "manifest": THIRD_PARTY_MANIFEST,
                },
                routing_evidence=RULES if rule else None,
                reference_hashes=_oss_reference_hashes(root_path, rel),
                **({"dependencies": []} | rule),
            )
            _validate_third_party_skill_license(
                rec.get("license"), spdx, f"{upstream_dir.name}/{sid}/SKILL.md"
            )
            bad_issues = [
                iss for iss in rec.get("issues", ())
                if not iss.startswith("missing:") or iss in {"missing:name", "missing:description"}
            ]
            if bad_issues or not str(rec.get("name") or "").strip() or not str(rec.get("description") or "").strip():
                raise ValueError(
                    f"Core third-party skill {upstream_dir.name}/{sid} has invalid SKILL.md frontmatter: "
                    f"{bad_issues or ['empty name/description']}"
                )
            mcp_deps = [d for d in (rec.get("dependencies") or []) if isinstance(d, str) and d.strip().casefold().startswith("mcp:")]
            if mcp_deps:
                raise ValueError(
                    f"Core third-party skill {upstream_dir.name}/{sid!r} declares disallowed MCP dependency {mcp_deps!r}"
                )
            rows.append(rec)
    return sorted(rows, key=lambda row: row["id"])

def _imports(root, canonical, exclusions):
    imported = read_json(root, RECEIPT)
    sources = imported["copied_skill_folders"]
    if len(sources) != imported["total_skill_folders_copied"]:
        raise ValueError("invalid source import receipt count")
    candidates, variants = [], []
    for row in sources:
        group, skill_id = row["group"], row["skill_id"]
        parts = PureWindowsPath(row["library_path"]).parts
        try:
            path = "/".join(parts[parts.index(LIBRARY):]) + "/SKILL.md"
        except ValueError as exc:
            raise ValueError("invalid receipt library path") from exc
        source_hash = row["source_skill_sha256"].lower()
        copy_hash = row["copied_skill_sha256"].lower()
        if (not row["verified"] or source_hash != copy_hash or skill_id in exclusions
                or not path.startswith(f"{LIBRARY}/{IMPORT_GROUPS[group]}/")
                or not path.endswith(f"/{skill_id}/SKILL.md")):
            raise ValueError(f"rejected import: {skill_id} ({group})")
        candidate = group.endswith("_candidate")
        if candidate == (skill_id in canonical):
            raise ValueError(f"invalid source classification: {skill_id} ({group})")
        if not candidate and canonical[skill_id]["sha256"] == copy_hash:
            raise ValueError(f"variant duplicates canonical bytes: {skill_id}")
        origin = {"receipt": RECEIPT, "group": group, "source_sha256": source_hash,
                  "copy_sha256": copy_hash, "source_folder": PureWindowsPath(row["source_path"]).name}
        version = None
        if group == "mattpocock_variant":
            origin.update(imported["mattpocock"])
            version = origin["version"]
        fields = dict(key=skill_id if candidate else f"{skill_id}@{group}", route_enabled=False,
                      partition=group, status="candidate" if candidate else "variant",
                      source=origin, source_version=version, dependencies=[])
        if candidate:
            dependency = ("cli:openspec" if group == "codex_agents_candidate"
                          else CANDIDATE_DEPENDENCIES[skill_id])
            fields.update(dependencies=[dependency], host_notes="Imported from Codex. Runtime unverified.")
        target = candidates if candidate else variants
        target.append(_record(root, path, copy_hash, skill_id, **fields))
    groups = {
        "codex_user_candidate": "codex_user_candidates", "codex_agents_candidate": "codex_agents_candidates",
        "codex_variant": "codex_user_variants", "antigravity_variant": "antigravity_variants",
    }
    all_items = candidates + variants
    _unique([item["key"] for item in all_items], "import keys")
    for group, key in groups.items():
        if sorted(x["id"] for x in all_items if x["partition"] == group) != sorted(imported[key]):
            raise ValueError(f"import group disagrees with receipt: {group}")
    matt_count = sum(x["partition"] == "mattpocock_variant" for x in variants)
    if (matt_count != imported["mattpocock"]["active_skill_count"]
            or not set(imported["no_route_not_imported"]).issubset(exclusions)):
        raise ValueError("imported inventory or no-route evidence disagrees with receipt")
    return sorted(candidates, key=lambda x: x["key"]), sorted(variants, key=lambda x: x["key"])

def build(root):
    exclusions = retired(root)
    rules = read_json(root, RULES)
    if not isinstance(rules, dict):
        raise ValueError("routing_rules.json must be a JSON object")
    archive_canonical = _canonical(root, exclusions, rules)
    seen_ids = {row["id"] for row in archive_canonical}
    tp_canonical = _core_third_party(root, exclusions, rules, seen_ids)
    canonical = sorted(archive_canonical + tp_canonical, key=lambda row: row["id"])
    _unique([item["id"] for item in canonical], "canonical IDs")
    canonical_ids = {item["id"] for item in canonical}
    if set(rules) - canonical_ids:
        raise ValueError("routing rule points to unknown Skill")
    for sid, rdata in rules.items():
        if not isinstance(rdata, dict):
            continue
        conflicts = rdata.get("conflicts_with") or []
        if not isinstance(conflicts, list):
            raise ValueError(f"conflicts_with for {sid} must be a list")
        for peer in conflicts:
            if peer == sid or peer not in canonical_ids:
                raise ValueError(f"invalid conflicts_with target {peer!r} for {sid}")
            peer_conflicts = (rules.get(peer) or {}).get("conflicts_with") or []
            if sid not in peer_conflicts:
                raise ValueError(f"asymmetric conflicts_with relation between {sid} and {peer}")
    candidates, variants = _imports(root, {row["id"]: row for row in canonical}, exclusions)
    links = defaultdict(list)
    for row in variants:
        links[row["id"]].append(row["key"])
    for row in canonical:
        row["variants"] = links[row["id"]]
    counts = dict(Counter(row["partition"] for row in variants))
    counts.update(canonical=len(canonical), candidate=len(candidates), no_route=len(exclusions))
    if tp_canonical:
        counts["third_party"] = len(tp_canonical)
    return dict(schema_version=1, canonical=canonical, candidates=candidates, variants=variants,
                exclusions=exclusions, counts=counts)

def _read_scope_ids(root_path, rel_path, *, optional=False):
    branch_data = read_optional_json(root_path, rel_path) if optional else read_json(root_path, rel_path)
    if branch_data is JSON_MISSING:
        return set()
    if (not isinstance(branch_data, dict)
            or type(branch_data.get("schema_version")) is not int
            or branch_data["schema_version"] != 1
            or not isinstance(branch_data.get("projects"), list)):
        raise ValueError(f"{rel_path}: invalid project registry structure")
    ids = set()
    for entry in branch_data["projects"]:
        if not isinstance(entry, dict):
            raise ValueError(f"{rel_path}: project entry must be an object")
        pid = entry.get("project_id")
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError(f"{rel_path}: project entry requires non-empty string project_id")
        if pid in ids:
            raise ValueError(f"{rel_path}: duplicate project_id {pid}")
        ids.add(pid)
    return ids


def valid_project_scopes(root, *, include_local=False):
    """Return fixed system scopes plus dynamic branch project_ids from tracked (and optional local) registry."""
    root_path = Path(root)
    layout = detect_layout(root_path)
    tracked_ids = _read_scope_ids(root_path, layout.branch_registry_path, optional=include_local)
    branch_ids = set(tracked_ids)
    if include_local:
        local_ids = _read_scope_ids(root_path, layout.local_branch_registry_path, optional=True)
        overlap = sorted(tracked_ids & local_ids)
        if overlap:
            raise ValueError(
                f"duplicate project across tracked and local branch registries: {', '.join(overlap)}"
            )
        branch_ids.update(local_ids)
    return frozenset({"CORE", "GENERAL"}) | branch_ids


def _apply_v2_policy(canonical_rows, allowed_scopes, policy, mechanisms):
    canon_ids = {row["id"] for row in canonical_rows}

    protected_ids = set(policy.get("protected_active_ids", []))
    extra_ids = set(policy.get("active_extra_ids", []))
    core_ids = set(policy.get("core_scope_ids", []))
    exclusive_ids = set(policy.get("branch_exclusive_ids", []))
    branch_assignments = policy.get("branch_scope_assignments", {})

    for label, id_set in (
        ("protected_active_ids", protected_ids),
        ("active_extra_ids", extra_ids),
        ("core_scope_ids", core_ids),
        ("branch_exclusive_ids", exclusive_ids),
    ):
        unknown = id_set - canon_ids
        if unknown:
            raise ValueError(f"v2 policy {label} contains unknown canonical IDs: {sorted(unknown)}")
    for branch_id, branch_sids in branch_assignments.items():
        unknown = set(branch_sids) - canon_ids
        if unknown:
            raise ValueError(f"v2 policy branch {branch_id} contains unknown canonical IDs: {sorted(unknown)}")

    for cluster in mechanisms.get("clusters", []):
        cluster_ids = (
            set(cluster.get("canonical_owner", []))
            | set(cluster.get("siblings_or_aliases", []))
            | set(cluster.get("distinct_mechanism", {}).keys())
            | set(cluster.get("demote_or_conflict", []))
        )
        unknown = cluster_ids - canon_ids
        if unknown:
            raise ValueError(f"mechanism cluster {cluster.get('cluster_id')} has unknown IDs: {sorted(unknown)}")

    unknown_branch_scopes = sorted(set(branch_assignments) - set(allowed_scopes))
    if unknown_branch_scopes:
        raise ValueError(f"branch_scope_assignments references unknown scope(s): {unknown_branch_scopes}")

    active_ids = protected_ids | extra_ids
    canonical_v2 = []
    for row in canonical_rows:
        item = dict(row)
        sid = item["id"]
        if sid in active_ids:
            scopes = set()
            if sid in core_ids:
                scopes.add("CORE")
            for branch_id, branch_sids in branch_assignments.items():
                if branch_id in allowed_scopes and sid in branch_sids:
                    scopes.add(branch_id)
            if sid in exclusive_ids and not scopes:
                raise ValueError(f"branch_exclusive skill {sid!r} has no valid assigned branch scope")
            if sid not in exclusive_ids or not scopes:
                scopes.add("GENERAL")
            if not scopes <= allowed_scopes:
                raise ValueError(f"invalid project_scopes for {sid}: {sorted(scopes)}")
            item["project_scopes"] = sorted(scopes)
            item["lifecycle_tier"] = "ACTIVE"
            item["route_enabled"] = True
            item["demotion_reason"] = None
        else:
            item["project_scopes"] = ["GENERAL"]
            item["lifecycle_tier"] = "COLD_ARCHIVE"
            item["route_enabled"] = False
            item["demotion_reason"] = "COLD_ARCHIVED_NOISE"
        canonical_v2.append(item)

    if any(row["id"] in protected_ids and row["lifecycle_tier"] != "ACTIVE" for row in canonical_v2):
        raise ValueError("protected active skill was demoted to COLD_ARCHIVE")
    return canonical_v2


def build_v2(root):
    base = build(root)
    allowed_scopes, policy, mechanisms = _validate_v2_policy_and_mechanisms(root)
    canonical_v2 = _apply_v2_policy(base["canonical"], allowed_scopes, policy, mechanisms)

    counts = dict(base["counts"])
    counts["active"] = sum(1 for row in canonical_v2 if row["lifecycle_tier"] == "ACTIVE")
    counts["cold_archive"] = sum(1 for row in canonical_v2 if row["lifecycle_tier"] == "COLD_ARCHIVE")
    return dict(
        schema_version=2,
        scope_source=BRANCH_REGISTRY,
        mechanisms_path=MECHANISMS,
        valid_scopes=sorted(allowed_scopes),
        canonical=canonical_v2,
        candidates=base["candidates"],
        variants=base["variants"],
        exclusions=base["exclusions"],
        counts=counts,
    )


def _validate_v2_policy_and_mechanisms(root):
    allowed_scopes = valid_project_scopes(root, include_local=False)
    policy = read_json(root, V2_POLICY)
    mechanisms = read_json(root, MECHANISMS)
    return allowed_scopes, policy, mechanisms


def validate_portable(root, path=REGISTRY):
    """Validate tracked registry integrity without requiring local_catalog/ or source_archives/."""
    actual = read_json(root, path)
    version = actual.get("schema_version")
    if version not in {1, 2}:
        raise ValueError(f"unsupported registry schema_version: {version!r}")
    if safe_path(root, path).read_bytes() != json_bytes(actual):
        raise ValueError("registry serialization differs from canonical JSON format")

    exclusions = retired(root)
    if actual.get("exclusions") != exclusions:
        raise ValueError("registry exclusions differ from RETIRED_SKILLS.md")

    expected_sums = sums(root, SUMS)
    canonical = actual.get("canonical") or []
    canon_by_id = {}
    found_rels = set()
    tp_rows = []
    for row in canonical:
        sid = row["id"]
        if sid in exclusions or sid in canon_by_id:
            raise ValueError(f"invalid or duplicate canonical Skill in portable check: {sid}")
        if row.get("partition") == "third-party":
            tp_rows.append(row)
        else:
            expected_rel = f"{row['partition']}/skills/{sid}/SKILL.md"
            if row.get("path") != f"{LOCAL}/{expected_rel}" or expected_rel not in expected_sums:
                raise ValueError(f"canonical Skill path missing from SHA manifest: {sid}")
            if row.get("sha256") != expected_sums[expected_rel]:
                raise ValueError(f"canonical Skill SHA differs from manifest: {sid}")
            found_rels.add(expected_rel)
        canon_by_id[sid] = row
    if found_rels != set(expected_sums):
        raise ValueError("canonical registry does not cover LOCAL_SKILL_LIBRARY_SHA256SUMS.txt")

    legacy_ids = {sid for sid, r in canon_by_id.items() if r.get("partition") != "third-party"}
    tp_root_path = Path(root) / CORE_THIRD_PARTY
    tp_man_path = Path(root) / THIRD_PARTY_MANIFEST
    has_tp_surface = (
        bool(tp_rows)
        or tp_root_path.exists()
        or tp_root_path.is_symlink()
        or tp_man_path.exists()
        or tp_man_path.is_symlink()
    )
    if has_tp_surface:
        rules = read_json(root, RULES)
        if not isinstance(rules, dict):
            raise ValueError("routing_rules.json must be a JSON object")
        expected_tp = _core_third_party(root, exclusions, rules, set(legacy_ids))
    else:
        expected_tp = []
    if len(tp_rows) != len(expected_tp):
        raise ValueError(f"portable registry third-party skill count mismatch: {len(tp_rows)} != {len(expected_tp)}")

    # Verify tracked source_candidates/ and source_variants/ files against IMPORTED_SKILL_FILES_SHA256_MANIFEST_V0.1.json.
    imported_manifest = read_json(root, IMPORTED_FILES)
    manifest_files = imported_manifest.get("files") or []
    if len(manifest_files) != imported_manifest.get("file_count"):
        raise ValueError("imported file manifest file_count mismatch")
    for item in manifest_files:
        stable_read(root, item["path"], item["sha256"])

    candidates, variants = _imports(root, canon_by_id, exclusions)
    if actual.get("candidates") != candidates or actual.get("variants") != variants:
        raise ValueError("candidates or variants differ from tracked source imports")
    if any(row.get("route_enabled") is not False for row in actual["candidates"] + actual["variants"]):
        raise ValueError("inactive candidate or variant cannot have route_enabled=True")

    links = defaultdict(list)
    for row in variants:
        links[row["id"]].append(row["key"])
    for exp_tp in expected_tp:
        exp_tp_full = dict(exp_tp, variants=links[exp_tp["id"]])
        act_tp = canon_by_id.get(exp_tp["id"])
        if act_tp is None:
            raise ValueError(f"portable registry missing third-party skill: {exp_tp['id']}")
        if version == 2:
            act_tp_base = {
                k: v for k, v in act_tp.items()
                if k not in {"project_scopes", "lifecycle_tier", "demotion_reason"}
            }
            act_tp_base["route_enabled"] = True
        else:
            act_tp_base = dict(act_tp)
        if act_tp_base != exp_tp_full:
            raise ValueError(f"portable registry third-party skill differs from tracked source: {exp_tp['id']}")

    expected_counts = dict(Counter(row["partition"] for row in variants))
    expected_counts.update(
        canonical=len(canonical),
        candidate=len(candidates),
        no_route=len(exclusions),
    )
    if expected_tp:
        expected_counts["third_party"] = len(expected_tp)

    counts = actual.get("counts") or {}
    if counts.get("canonical") != len(canonical) or counts.get("no_route") != len(exclusions):
        raise ValueError("portable registry counts mismatch")
    for key, val in expected_counts.items():
        if counts.get(key) != val:
            raise ValueError(f"portable registry count mismatch for {key!r}")

    if version == 2:
        allowed_scopes, policy, mechanisms = _validate_v2_policy_and_mechanisms(root)
        if actual.get("valid_scopes") != sorted(allowed_scopes):
            raise ValueError("v2 valid_scopes differs from PROJECT_BRANCH_REGISTRY.json")
        expected_canonical_v2 = _apply_v2_policy(canonical, allowed_scopes, policy, mechanisms)
        if canonical != expected_canonical_v2:
            raise ValueError("v2 canonical skills differ from active scope/lifecycle policy")
        active_count = sum(1 for row in expected_canonical_v2 if row["lifecycle_tier"] == "ACTIVE")
        cold_count = sum(1 for row in expected_canonical_v2 if row["lifecycle_tier"] == "COLD_ARCHIVE")
        expected_counts.update(active=active_count, cold_archive=cold_count)
        if counts != expected_counts:
            raise ValueError("v2 registry counts mismatch")
    elif counts != expected_counts:
        raise ValueError("v1 registry counts mismatch")
    return counts


def validate(root, path=REGISTRY):
    actual = read_json(root, path)
    if actual.get("schema_version") == 2:
        expected = build_v2(root)
    else:
        expected = build(root)
    if actual != expected or safe_path(root, path).read_bytes() != json_bytes(expected):
        raise ValueError("registry differs from reproducible source build")
    return expected["counts"]

def write_registry(root, path=REGISTRY, *, overwrite=False):
    payload = build_v2(root) if path.endswith("V0.2.json") else build(root)
    content = json_bytes(payload)
    target = safe_path(root, path)
    target.parent.mkdir(exist_ok=True)
    if overwrite:
        _atomic_pair_write(target, content)
    else:
        with safe_path(root, path).open("xb") as stream:
            stream.write(content)
    return validate(root, path)


OSS_REGISTRY = "skills/registry/skills_index.json"
APPROVED_OSS_LICENSES = frozenset({"MIT", "Apache-2.0", "BSD"})
_DISALLOWED_LICENSES_RE = re.compile(
    r"(?i)CC[- ]?BY[- ]?(?:NC|SA)|CREATIVE\s+COMMONS[^\n]*NON[- ]?COMMERCIAL|\bNON[- ]?COMMERCIAL\b|"
    r"GNU\s+(?:AFFERO\s+|LESSER\s+)?GENERAL\s+PUBLIC\s+LICENSE|"
    r"\b(?:AGPL|GPL|LGPL|MPL|EUPL|CDDL|EPL|SSPL|OSL|CPAL)(?:v?\d(?:\.\d)?(?:-(?:only|or-later))?)?\b"
)


def _classify_license_text(text, label):
    header = text[:800]
    if re.search(r"(?im)^\s*GNU\s+AFFERO\s+GENERAL\s+PUBLIC\s+LICENSE\b[\s\r\n]*Version\s+3\b", header) and re.search(
        r"(?i)\bTERMS AND CONDITIONS\b", text
    ):
        raise ValueError(f"disallowed copyleft license (AGPL-3.0) in {label}; Public OSS requires MIT/Apache-2.0/BSD")
    if re.search(r"(?im)^\s*GNU\s+GENERAL\s+PUBLIC\s+LICENSE\b[\s\r\n]*Version\s+3\b", header) and re.search(
        r"(?i)\bTERMS AND CONDITIONS\b", text
    ):
        raise ValueError(f"disallowed copyleft license (GPL-3.0) in {label}; Public OSS requires MIT/Apache-2.0/BSD")
    if _DISALLOWED_LICENSES_RE.search(text):
        raise ValueError(f"disallowed or unsupported license terms in {label}")
    if re.search(r"(?im)^\s*Apache\s+License\b[\s\r\n]*(?:\bVersion\s+)?2\.0\b", header) and re.search(
        r"(?i)TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION", text
    ):
        return "Apache-2.0"
    if (
        re.search(r"(?im)^\s*MIT\s+License\b", header)
        and re.search(r"(?i)Permission\s+is\s+hereby\s+granted,\s+free\s+of\s+charge", text)
        and re.search(r"(?i)THE\s+SOFTWARE\s+IS\s+PROVIDED", text)
    ):
        return "MIT"
    if re.search(r"(?i)Redistribution\s+and\s+use\s+in\s+source\s+and\s+binary\s+forms", header) and re.search(
        r"(?i)THIS\s+SOFTWARE\s+IS\s+PROVIDED", text
    ):
        return "BSD"
    raise ValueError(f"missing approved OSS permissive license (MIT/Apache-2.0/BSD) in {label}")


_classify_permissive_license_text = _classify_license_text


def _read_regular_license_text(path, *, label=None):
    target = Path(path)
    if target.is_symlink() or is_junction(target):
        raise ValueError(f"symlink or junction rejected in license check: {label or target.name}")
    info = target.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not _safe_link_count(target, info)):
        raise ValueError(f"license file must be a regular single-link file: {label or target.name}")
    return target.read_text(encoding="utf-8-sig", errors="replace")


def verify_upstream_license(upstream_dir):
    """Require explicit permissive MIT, Apache-2.0, or BSD license files without disallowed terms."""
    upath = Path(upstream_dir)
    if upath.is_symlink() or is_junction(upath) or not upath.is_dir():
        raise ValueError(f"upstream skill pack must be a regular directory: {upath}")

    lic_paths = []
    for candidate_name in ("LICENSE", "LICENSE.txt", "LICENSE.md"):
        candidate = upath / candidate_name
        if candidate.exists() or candidate.is_symlink():
            if candidate.is_dir():
                continue
            lic_paths.append(candidate)
    if not lic_paths:
        raise ValueError(f"vendored third-party skill pack missing LICENSE file: {upath.name}")

    spdx_found = []
    for lp in lic_paths:
        spdx_found.append(_classify_license_text(_read_regular_license_text(lp, label=f"{upath.name}/{lp.name}"), f"{upath.name}/{lp.name}"))
    if len(set(spdx_found)) > 1:
        raise ValueError(f"conflicting top-level license types in {upath.name}: {spdx_found}")

    seen_lic = set(lic_paths)
    for dirpath, dirnames, filenames in os.walk(upath, followlinks=False, onerror=_raise_walk_error):
        cur_dir = Path(dirpath)
        kept = []
        for dname in sorted(dirnames):
            sub = cur_dir / dname
            if sub.is_symlink() or is_junction(sub):
                raise ValueError(f"symlink or junction rejected inside upstream pack: {upath.name}/{dname}")
            kept.append(dname)
        dirnames[:] = kept
        for fname in sorted(filenames):
            extra = cur_dir / fname
            if extra in seen_lic:
                continue
            uname = extra.name.upper()
            is_notice_file = uname.startswith(("NOTICE", "THIRD-PARTY-NOTICE", "THIRD_PARTY_NOTICE"))
            if uname.startswith(("LICENSE", "COPYING")) or is_notice_file:
                rel_lbl = f"{upath.name}/{extra.relative_to(upath).as_posix()}"
                txt = _read_regular_license_text(extra, label=rel_lbl)
                if _DISALLOWED_LICENSES_RE.search(txt) or (is_notice_file and re.search(r"(?i)\bproprietary\b", txt)):
                    raise ValueError(f"disallowed license notice in {rel_lbl}")
                if uname.startswith(("LICENSE", "COPYING")):
                    nested_spdx = _classify_license_text(txt, rel_lbl)
                    if nested_spdx != spdx_found[0]:
                        raise ValueError(
                            f"conflicting nested license {nested_spdx} in {rel_lbl} (expected {spdx_found[0]})"
                        )

    return spdx_found[0], lic_paths[0].name


def _validate_third_party_skill_license(skill_lic, upstream_spdx, label):
    """Ensure optional per-skill SKILL.md frontmatter license is compatible with upstream permissive SPDX."""
    if skill_lic is None:
        return
    if not isinstance(skill_lic, str):
        raise ValueError(f"invalid frontmatter license value in {label}: {skill_lic!r}")
    text = skill_lic.strip()
    if not text:
        return
    if _DISALLOWED_LICENSES_RE.search(text) or re.search(r"(?i)\b(?:proprietary|all\s+rights\s+reserved)\b", text):
        raise ValueError(f"disallowed skill frontmatter license {text!r} in {label}")
    if text in APPROVED_OSS_LICENSES:
        if text != upstream_spdx:
            raise ValueError(
                f"conflicting skill frontmatter license {text!r} in {label} (upstream pack is {upstream_spdx!r})"
            )
        return
    if re.search(r"(?i)\bLICENSE(?:\.(?:txt|md))?\b", text):
        return
    raise ValueError(
        f"unrecognized or unapproved skill frontmatter license {text!r} in {label} "
        f"(expected {upstream_spdx!r} or LICENSE file reference)"
    )


def _oss_reference_hashes(root_path, skill_rel):
    data, _ = stable_read(root_path, skill_rel)
    skill_parent = PurePosixPath(skill_rel).parent
    parent_str = skill_parent.as_posix()
    ref_hashes = {}
    for ref in sorted(_link_paths(data)):
        if PurePosixPath(ref).suffix.lower() not in REF_TYPES:
            continue
        full = (skill_parent / ref).as_posix()
        if not within(full, [parent_str]):
            continue
        if (root_path / full).is_file():
            _, ref_sha = stable_read(root_path, full)
            ref_hashes[ref] = ref_sha
    return ref_hashes


def build_oss(root):
    """Build deterministic v2-compatible index from clean OSS layout (skills/core + skills/third-party)."""
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    rules_rel = f"{layout.config_dir}/routing_rules.json"
    rules = read_json(root_path, rules_rel) if (root_path / rules_rel).is_file() else {}
    if not isinstance(rules, dict):
        raise ValueError("routing_rules.json must be a JSON object")
    allowed_scopes = ["CORE", "GENERAL"]

    canonical = []
    seen_ids = set()

    root_license_path = root_path / "LICENSE"
    root_spdx = (
        _classify_license_text(_read_regular_license_text(root_license_path, label="LICENSE"), "LICENSE")
        if (root_license_path.exists() or root_license_path.is_symlink())
        else None
    )

    core_dir = safe_path(root_path, "skills/core")
    if core_dir.is_dir():
        for skill_md in sorted(core_dir.glob("*/SKILL.md")):
            sid = skill_md.parent.name
            if sid in seen_ids:
                raise ValueError(f"duplicate OSS core skill id: {sid}")
            seen_ids.add(sid)
            rel = f"skills/core/{sid}/SKILL.md"
            rule = _validate_rule_entry(sid, rules.get(sid, {}))
            rec = _record(
                root_path,
                rel,
                None,
                sid,
                key=sid,
                partition="core",
                status="canonical",
                lifecycle_tier="ACTIVE",
                route_enabled=True,
                project_scopes=["CORE", "GENERAL"],
                demotion_reason=None,
                source_version="1.0.0",
                source={"type": "core", "upstream": "starter-core", "license": root_spdx or "MIT"},
                routing_evidence=rules_rel if rule else None,
                reference_hashes=_oss_reference_hashes(root_path, rel),
                variants=[],
                **({"dependencies": []} | rule),
            )
            core_lic = rec.get("license")
            if core_lic not in APPROVED_OSS_LICENSES:
                raise ValueError(f"core skill {sid} must declare an approved OSS license in frontmatter, got {core_lic!r}")
            if root_spdx is not None and core_lic != root_spdx:
                raise ValueError(f"core skill {sid} license {core_lic!r} differs from repository LICENSE {root_spdx!r}")
            bad_issues = [
                iss for iss in rec.get("issues", ())
                if not iss.startswith("missing:") or iss in {"missing:name", "missing:description"}
            ]
            if bad_issues or not str(rec.get("name") or "").strip() or not str(rec.get("description") or "").strip():
                raise ValueError(f"core skill {sid} has invalid SKILL.md frontmatter: {bad_issues or ['empty name/description']}")
            rec["source"]["license"] = core_lic
            mcp_deps = [d for d in (rec.get("dependencies") or []) if isinstance(d, str) and d.strip().casefold().startswith("mcp:")]
            if mcp_deps:
                raise ValueError(f"OSS Zero-Orphan MCP-Skill violation: bundled core skill {sid!r} declares MCP dependency {mcp_deps!r}")
            canonical.append(rec)

    tp_dir = safe_path(root_path, "skills/third-party")
    if tp_dir.is_dir():
        for upstream_dir in sorted(p for p in tp_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
            spdx, lic_name = verify_upstream_license(upstream_dir)
            for skill_md in sorted(upstream_dir.glob("*/SKILL.md")):
                sid = skill_md.parent.name
                if sid in seen_ids:
                    raise ValueError(f"duplicate OSS skill id across packs: {sid}")
                seen_ids.add(sid)
                rel = f"skills/third-party/{upstream_dir.name}/{sid}/SKILL.md"
                rule = _validate_rule_entry(sid, rules.get(sid, {}))
                rec = _record(
                    root_path,
                    rel,
                    None,
                    sid,
                    key=sid,
                    partition="third-party",
                    status="canonical",
                    lifecycle_tier="ACTIVE",
                    route_enabled=True,
                    project_scopes=["GENERAL"],
                    demotion_reason=None,
                    source_version="1.0.0",
                    source={
                        "type": "third-party",
                        "upstream": upstream_dir.name,
                        "license": spdx,
                        "license_file": lic_name,
                    },
                    routing_evidence=rules_rel if rule else None,
                    reference_hashes=_oss_reference_hashes(root_path, rel),
                    variants=[],
                    **({"dependencies": []} | rule),
                )
                _validate_third_party_skill_license(
                    rec.get("license"), spdx, f"{upstream_dir.name}/{sid}/SKILL.md"
                )
                bad_issues = [
                    iss for iss in rec.get("issues", ())
                    if not iss.startswith("missing:") or iss in {"missing:name", "missing:description"}
                ]
                if bad_issues or not str(rec.get("name") or "").strip() or not str(rec.get("description") or "").strip():
                    raise ValueError(
                        f"third-party skill {upstream_dir.name}/{sid} has invalid SKILL.md frontmatter: "
                        f"{bad_issues or ['empty name/description']}"
                    )
                mcp_deps = [d for d in (rec.get("dependencies") or []) if isinstance(d, str) and d.strip().casefold().startswith("mcp:")]
                if mcp_deps:
                    raise ValueError(
                        f"OSS Zero-Orphan MCP-Skill violation: bundled third-party skill {upstream_dir.name}/{sid!r} declares MCP dependency {mcp_deps!r}"
                    )
                canonical.append(rec)

    # Validate routing rule keys and symmetric conflicts_with invariants across discovered skills.
    unknown_rule_keys = sorted(set(rules) - seen_ids)
    if unknown_rule_keys:
        raise ValueError(f"routing_rules.json references unknown skill IDs: {unknown_rule_keys}")
    for sid, rdata in rules.items():
        conflicts = rdata.get("conflicts_with") or []
        if not isinstance(conflicts, list):
            raise ValueError(f"conflicts_with for {sid} must be a list")
        for peer in conflicts:
            if peer == sid or peer not in seen_ids:
                raise ValueError(f"invalid conflicts_with target {peer!r} for {sid}")
            peer_conflicts = (rules.get(peer) or {}).get("conflicts_with") or []
            if sid not in peer_conflicts:
                raise ValueError(f"asymmetric conflicts_with relation between {sid} and {peer}")

    canonical.sort(key=lambda row: row["id"])
    core_count = sum(1 for row in canonical if row["partition"] == "core")
    tp_count = sum(1 for row in canonical if row["partition"] == "third-party")
    counts = {
        "canonical": len(canonical),
        "active": len(canonical),
        "cold_archive": 0,
        "core": core_count,
        "third_party": tp_count,
        "candidate": 0,
        "no_route": 0,
    }
    return {
        "schema_version": 2,
        "layout": "oss",
        "scope_source": layout.branch_registry_path,
        "valid_scopes": allowed_scopes,
        "canonical": canonical,
        "candidates": [],
        "variants": [],
        "exclusions": [],
        "counts": counts,
    }


OSS_COMPACT_REGISTRY = "skills/registry/skills_catalog_compact.json"
OSS_MECHANISMS = "skills/registry/mechanisms.json"


def _concise_summary(description):
    text = " ".join(str(description or "").split())
    first_sentence = text.split(". ")[0].strip()
    summary = first_sentence if first_sentence else text
    if len(summary) > 140:
        summary = summary[:137].rstrip() + "..."
    return summary


def build_oss_compact(index_payload):
    """Build a lightweight (< 50 KB) agent-browsable catalog from the full OSS skill index."""
    rows = []
    for entry in index_payload.get("canonical", []):
        src = entry.get("source") or {}
        rows.append({
            "id": entry["id"],
            "partition": entry["partition"],
            "upstream": src.get("upstream"),
            "license": src.get("license"),
            "path": entry["path"],
            "summary": _concise_summary(entry.get("description")),
        })
    return {
        "schema_version": 1,
        "full_index_path": OSS_REGISTRY,
        "counts": dict(index_payload.get("counts", {})),
        "skills": rows,
    }


def _write_exclusive_temp(directory, prefix, suffix, payload):
    fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=prefix, suffix=suffix)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o644)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _atomic_pair_write(target, payload_bytes, companion_target=None, companion_bytes=None):
    """Write primary (and optional companion) registry files with lock & exclusive rollback."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or is_junction(target):
        raise ValueError(f"refusing to write symlink/junction target: {target}")
    if companion_target is not None and (companion_target.is_symlink() or is_junction(companion_target)):
        raise ValueError(f"refusing to write symlink/junction target: {companion_target}")
    lock_path = target.with_name(f".{target.name}.lock")
    if lock_path.is_symlink() or is_junction(lock_path):
        raise ValueError(f"refusing to follow symlink/junction lock file: {lock_path}")
    open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    lock_fd = os.open(lock_path, open_flags, 0o600)
    with os.fdopen(lock_fd, "r+b", buffering=0) as lock_stream, _lock(lock_stream):
        tmp_primary = None
        tmp_companion = None
        backup_primary = None
        committed = False
        replaced_primary = False
        had_primary = target.is_file()
        if had_primary:
            backup_primary = _write_exclusive_temp(target.parent, f".{target.name}.", ".bak", target.read_bytes())

        try:
            tmp_primary = _write_exclusive_temp(target.parent, f".{target.name}.", ".tmp", payload_bytes)
            if companion_target is not None:
                companion_target.parent.mkdir(parents=True, exist_ok=True)
                tmp_companion = _write_exclusive_temp(
                    companion_target.parent, f".{companion_target.name}.", ".tmp", companion_bytes
                )
            atomic_replace_with_retry(tmp_primary, target, replace_fn=os.replace)
            tmp_primary = None
            replaced_primary = True
            if companion_target is not None:
                atomic_replace_with_retry(tmp_companion, companion_target, replace_fn=os.replace)
                tmp_companion = None
            committed = True
        except Exception as exc:
            rollback_failed = False
            if not committed and replaced_primary:
                if had_primary and backup_primary is not None and backup_primary.exists():
                    try:
                        atomic_replace_with_retry(backup_primary, target, replace_fn=os.replace)
                        backup_primary = None
                    except OSError:
                        rollback_failed = True
                elif not had_primary:
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        rollback_failed = True
            for leftover in (tmp_primary, tmp_companion):
                if leftover is not None and leftover.exists():
                    leftover.unlink(missing_ok=True)
            if not rollback_failed and backup_primary is not None and backup_primary.exists():
                backup_primary.unlink(missing_ok=True)
            if rollback_failed:
                raise RuntimeError(f"registry rollback failed for {target}; preserved backup: {backup_primary}") from exc
            raise
        if backup_primary is not None:
            try:
                backup_primary.unlink(missing_ok=True)
            except OSError:
                pass


def write_oss_registry(root, path=OSS_REGISTRY):
    """Build and atomically write OSS skills_index.json and compact catalog, then verify both."""
    payload = build_oss(root)
    content = json_bytes(payload)
    target = safe_path(root, path)
    if path == OSS_REGISTRY:
        compact_target = safe_path(root, OSS_COMPACT_REGISTRY)
        compact_bytes = json_bytes(build_oss_compact(payload))
        if len(compact_bytes) >= _COMPACT_CATALOG_MAX_BYTES:
            raise ValueError(
                f"OSS compact skill catalog size ({len(compact_bytes)} bytes) exceeds < {_COMPACT_CATALOG_MAX_BYTES} byte limit"
            )
        _atomic_pair_write(target, content, compact_target, compact_bytes)
        mech_target = safe_path(root, OSS_MECHANISMS)
        if not mech_target.exists() and not mech_target.is_symlink():
            _atomic_pair_write(mech_target, json_bytes({"schema_version": 1, "clusters": []}))
    else:
        _atomic_pair_write(target, content)
    return validate_oss(root, path)


def validate_oss(root, path=OSS_REGISTRY):
    """Verify OSS skills_index.json, compact catalog, and curated_skill_sources.json."""
    from .skills_sync import load_curated_sources

    root_path = Path(root).resolve(strict=True)
    curated_rel = detect_layout(root_path).curated_sources_path
    if not (root_path / curated_rel).is_file():
        raise ValueError(f"missing curated sources manifest: {curated_rel}")
    load_curated_sources(root_path)

    actual = read_json(root_path, path)
    expected = build_oss(root_path)
    if actual != expected or safe_path(root_path, path).read_bytes() != json_bytes(expected):
        raise ValueError(
            "OSS skills_index.json differs from reproducible skill library build "
            "(run 'python wb.py build-registry' or 'PYTHONPATH=src python -B -m workbench_core build-registry' "
            "if you intentionally edited a skill)"
        )
    if path == OSS_REGISTRY:
        if not (root_path / OSS_COMPACT_REGISTRY).is_file():
            raise ValueError(f"missing compact skill catalog: {OSS_COMPACT_REGISTRY}")
        expected_compact = build_oss_compact(expected)
        expected_compact_bytes = json_bytes(expected_compact)
        if len(expected_compact_bytes) >= _COMPACT_CATALOG_MAX_BYTES:
            raise ValueError(
                f"OSS compact skill catalog size ({len(expected_compact_bytes)} bytes) exceeds < {_COMPACT_CATALOG_MAX_BYTES} byte limit"
            )
        actual_compact = read_json(root_path, OSS_COMPACT_REGISTRY)
        if actual_compact != expected_compact or safe_path(root_path, OSS_COMPACT_REGISTRY).read_bytes() != expected_compact_bytes:
            raise ValueError(
                "OSS skills_catalog_compact.json differs from reproducible skill library build "
                "(run 'python wb.py build-registry' or 'PYTHONPATH=src python -B -m workbench_core build-registry' "
                "if you intentionally edited a skill)"
            )
        if not (root_path / OSS_MECHANISMS).is_file():
            raise ValueError(f"missing OSS mechanisms registry: {OSS_MECHANISMS}")
        mech = read_json(root_path, OSS_MECHANISMS)
        if (
            not isinstance(mech, dict)
            or type(mech.get("schema_version")) is not int
            or mech["schema_version"] != 1
            or not isinstance(mech.get("clusters"), list)
        ):
            raise ValueError(f"invalid OSS mechanisms registry: {OSS_MECHANISMS}")
        if safe_path(root_path, OSS_MECHANISMS).read_bytes() != json_bytes(mech):
            raise ValueError(f"{OSS_MECHANISMS} differs from canonical JSON format")
        seen_ids = {row["id"] for row in expected["canonical"]}
        seen_clusters = set()
        for cluster in mech["clusters"]:
            if not isinstance(cluster, dict):
                raise ValueError(f"invalid cluster entry in {OSS_MECHANISMS}")
            cid = cluster.get("cluster_id")
            if not isinstance(cid, str) or not cid.strip() or cid in seen_clusters:
                raise ValueError(f"invalid or duplicate cluster_id in {OSS_MECHANISMS}: {cid!r}")
            seen_clusters.add(cid)
            distinct = cluster.get("distinct_mechanism")
            if distinct is not None:
                if not isinstance(distinct, dict) or any(
                    not isinstance(k, str)
                    or not isinstance(v, list)
                    or not all(isinstance(p, str) and p.strip() for p in v)
                    for k, v in distinct.items()
                ):
                    raise ValueError(f"invalid distinct_mechanism mapping in cluster {cid!r}")
            cluster_ids = (
                set(cluster.get("canonical_owner", []))
                | set(cluster.get("siblings_or_aliases", []))
                | set((distinct or {}).keys())
                | set(cluster.get("demote_or_conflict", []))
            )
            unknown = cluster_ids - seen_ids
            if unknown:
                raise ValueError(
                    f"OSS mechanism cluster {cid} references unknown IDs: {sorted(unknown)}"
                )
    return expected["counts"]

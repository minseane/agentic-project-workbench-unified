"""Fast deterministic structural linter (< 2s) for Workbench Core v2."""
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from . import catalog
from .evolution import EVOLUTION_STATE_NAME, USER_PREFERENCES_NAME, validate_evolution_state_data, validate_user_preferences_data
from .host import inventory
from .layout import detect_layout
from .paths import JSON_MISSING, is_junction, read_json, read_optional_json, safe_path
from .runtimes import load_runtime_profiles
from .skills_sync import load_curated_sources

_STUB_RE = re.compile(
    "\\x5b\\x5bFILL:[^\\]]*\\x5d\\x5d|^\\s*(?:#|//)\\s*(?:TO" + "DO|FIX" + "ME|T" + "BD)\\b|"
    "\\bNotImplemented" + "Error\\b|\\bbreak" + "point\\s*\\(|\\bpdb\\.set_" + "trace\\s*\\(",
    re.MULTILINE,
)
_OSS_README_TELEMETRY_RE = re.compile(
    r"(?:\b(?:Cycle\s*0?\d+|Wave\s*\d+(?:\.\d+)?|R0\d+[_\s-]?V\d+|Q\d{2}|QA_RECEIPT|WORKBENCH_CORE_READ_FIRST)\b|"
    r"(?<![A-Za-z0-9_])(?:06_QA|08_HANDOFF|00_GOVERNANCE)/)"
)
_IGNORED_SCAN_PARTS = frozenset({
    "__pycache__", ".git", ".venv", "venv", "node_modules",
    "workspaces", "local_catalog", "source_archives",
})
_INSTRUCTION_CAPS = (
    ("AGENTS.md", 120),
    ("README.md", 80),
    ("08_HANDOFF/WORKBENCH_CORE_READ_FIRST.md", 60),
)
_OSS_INSTRUCTION_CAPS = (
    ("AGENTS.md", 120),
    ("CLAUDE.md", 10),
    ("README.md", 360),
    ("docs/architecture.md", 120),
)
_CORE_DUPLICATION_MARKERS = (
    "workbench_core",
    "src/workbench_core",
    "03_CAPABILITY_ROUTING",
    "02_SKILL_LIBRARY",
)
_SECRET_LEAK_RE = re.compile(
    r"gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    "\x2d----BEGIN [A-Z ]*PRIVATE KEY\x2d----|"
    r"(?i:(?:api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]\s*[\"'][A-Za-z0-9_\-]{12,}[\"'])"
)
_MASKED_SECRET_PLACEHOLDER_RE = re.compile(r"^(?:[a-z]{1,8}-){0,2}[xX]{4,}$")
_QUOTED_SECRET_VALUE_RE = re.compile(r"[:=]\s*[\"']([^\"']+)[\"']\Z")
_HOME_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[/\\]Users[/\\][^/\\\s\"'`<>]+|/(?:Users|home)/[^/\s\"'`<>]+)"
)
_OSS_SKILL_SCRIPT_GLOBS = (
    "skills/**/*.py",
    "skills/**/*.sh",
    "skills/**/*.ps1",
    "skills/**/*.cmd",
    "skills/**/*.bat",
    "skills/**/*.js",
    "skills/**/*.mjs",
    "skills/**/*.ts",
)
_L08_SECRET_PATTERNS = (
    "AGENTS.md",
    "README.md",
    "01_ARCHITECTURE/*.md",
    "03_CAPABILITY_ROUTING/README.md",
    "03_CAPABILITY_ROUTING/src/**/*.py",
    "03_CAPABILITY_ROUTING/config/*.json",
    "04_PROJECT_FACTORY/README.md",
    "04_PROJECT_FACTORY/templates/**/PROJECT.json",
    "07_OPERATIONS/*.md",
    "08_HANDOFF/WORKBENCH_CORE_READ_FIRST.md",
    "09_EXECUTION_PROMPTS/CEO_EXECUTION_PROMPT_TEMPLATE_V1.md",
)
_L08_HOME_PATH_PATTERNS = (
    "AGENTS.md",
    "README.md",
    "03_CAPABILITY_ROUTING/README.md",
    "03_CAPABILITY_ROUTING/src/**/*.py",
    "03_CAPABILITY_ROUTING/config/*.json",
    "04_PROJECT_FACTORY/README.md",
    "04_PROJECT_FACTORY/templates/**/PROJECT.json",
    "08_HANDOFF/WORKBENCH_CORE_READ_FIRST.md",
)


def _strip_dot_slash(rel_path):
    normalized = rel_path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _match_surface(rel_path, patterns):
    normalized = _strip_dot_slash(rel_path)
    for pattern in patterns:
        pat = _strip_dot_slash(pattern)
        if pat.endswith("/**"):
            prefix = pat[:-3]
            if normalized == prefix or normalized.startswith(prefix + "/"):
                return True
        elif fnmatch.fnmatchcase(normalized, pat):
            return True
    return False


def _file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _check_instruction_budget(root, layout=None):
    layout = layout or detect_layout(root)
    caps = _OSS_INSTRUCTION_CAPS if layout.mode == "oss" else _INSTRUCTION_CAPS
    failures = []
    for rel, limit in caps:
        target = root / rel
        if not target.is_file():
            failures.append(f"missing instruction file: {rel}")
            continue
        text = target.read_text(encoding="utf-8-sig")
        lines = len(text.splitlines())
        if lines > limit:
            failures.append(f"{rel} has {lines} lines (limit {limit})")
        if layout.mode == "oss" and rel == "CLAUDE.md" and "@AGENTS.md" not in text:
            failures.append("CLAUDE.md must reference @AGENTS.md")
    return failures


_LINTER_REL_PATHS = frozenset()


def _leak_rule_candidates(root, layout=None, *, include_local=True):
    layout = layout or detect_layout(root)
    cfg = Path(root) / layout.config_dir
    if layout.mode == "oss":
        if not include_local:
            return []
        return [cfg / "private_leak_rules.json", cfg / "private_leak_rules.local.json"]
    candidates = [cfg / "private_leak_rules.json"]
    if include_local:
        candidates.append(cfg / "private_leak_rules.local.json")
    candidates.append(Path(__file__).resolve().parents[2] / "config" / "private_leak_rules.json")
    return candidates


def compile_domain_terms_re(terms):
    """Compile escaped domain terms using edge-aware non-word boundaries (supports 'c++', '.internal', etc.)."""
    parts = []
    for raw in terms:
        if not isinstance(raw, str):
            continue
        term = raw.strip()
        if not term:
            continue
        body = r"\s+".join(re.escape(seg) for seg in term.split())
        prefix = r"(?<!\w)" if (term[0].isalnum() or term[0] == "_") else ""
        suffix = r"(?!\w)" if (term[-1].isalnum() or term[-1] == "_") else ""
        parts.append(f"{prefix}{body}{suffix}")
    return re.compile(r"(?i)(?:" + "|".join(parts) + r")") if parts else None


def compile_oss_private_re(terms):
    """Compile escaped OSS private terms as case-insensitive substring matches."""
    parts = [re.escape(t.strip()) for t in terms if isinstance(t, str) and t.strip()]
    return re.compile(r"(?i)(?:" + "|".join(parts) + r")") if parts else None


_LEAK_RULE_KEYS = ("domain_terms", "oss_private_terms", "protected_branches")


def _validate_leak_rules_object(data, label, *, require_all_keys=False):
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be a JSON object")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError(f"{label} must have integer schema_version 1")
    for key in _LEAK_RULE_KEYS:
        if require_all_keys and key not in data:
            raise ValueError(f"{label} missing required key: {key}")
        val = data.get(key, [])
        if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
            raise ValueError(f"{label} {key} must be a list of non-empty strings")
    return data


def _load_leak_rules(root, layout=None, *, include_local=True, require_core_baseline=False):
    layout = layout or detect_layout(root)
    domain_terms = []
    oss_terms = []
    protected_branches = set()
    used_core_local = False
    loaded_baseline = False
    fallback_path = (Path(__file__).resolve().parents[2] / "config" / "private_leak_rules.json").resolve()
    seen = set()
    for candidate in _leak_rule_candidates(root, layout, include_local=include_local):
        if not candidate.is_file():
            continue
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        if resolved == fallback_path and used_core_local:
            continue
        seen.add(resolved)
        data = json.loads(candidate.read_text(encoding="utf-8-sig"))
        is_core_baseline = layout.mode == "core" and candidate.name == "private_leak_rules.json"
        _validate_leak_rules_object(data, candidate.name, require_all_keys=is_core_baseline)
        domain_terms.extend(t.strip() for t in data.get("domain_terms", []))
        oss_terms.extend(t.strip() for t in data.get("oss_private_terms", []))
        protected_branches.update(t.strip() for t in data.get("protected_branches", []))
        if candidate.name == "private_leak_rules.json":
            used_core_local = True
            loaded_baseline = True
    if require_core_baseline and layout.mode == "core" and not loaded_baseline:
        raise ValueError("Core baseline private_leak_rules.json is missing")
    domain_re = compile_domain_terms_re(domain_terms)
    oss_private_re = compile_oss_private_re(oss_terms)
    return domain_re, oss_private_re, frozenset(protected_branches)


def _safe_load_leak_rules(root, layout=None, *, include_local=True, require_core_baseline=False):
    try:
        return _load_leak_rules(
            root, layout, include_local=include_local, require_core_baseline=require_core_baseline
        )
    except (OSError, ValueError, json.JSONDecodeError, re.error):
        return None, None, frozenset()


def _match_recursive_suffix(rel_parts, suffix):
    if "/" not in suffix:
        return bool(rel_parts) and fnmatch.fnmatchcase(rel_parts[-1], suffix)
    return any(fnmatch.fnmatchcase("/".join(rel_parts[idx:]), suffix) for idx in range(len(rel_parts)))


def _iter_core_scan_files(root, patterns, *, exclude_rels=(), exclude_names=()):
    seen = set()
    for pattern in patterns:
        pat = pattern.replace("\\", "/")
        if pat.startswith("**/") or "/**/" in pat:
            if pat.startswith("**/"):
                prefix_rel, suffix = "", pat[3:]
            else:
                prefix_rel, suffix = pat.split("/**/", 1)
            base = root / prefix_rel if prefix_rel else root
            if not base.is_dir() or base.is_symlink() or is_junction(base):
                continue
            matched = []
            for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                current_dir = Path(dirpath)
                kept = []
                for dname in sorted(dirnames):
                    if dname in _IGNORED_SCAN_PARTS:
                        continue
                    sub = current_dir / dname
                    if sub.is_symlink() or is_junction(sub):
                        continue
                    kept.append(dname)
                dirnames[:] = kept
                for fname in sorted(filenames):
                    cand = current_dir / fname
                    rel_parts = cand.relative_to(base).parts
                    if _match_recursive_suffix(rel_parts, suffix):
                        matched.append(cand)
            candidates = sorted(matched)
        else:
            candidates = sorted(root.glob(pat))

        for path in candidates:
            if not path.is_file() or path in seen or path.is_symlink() or is_junction(path):
                continue
            rel = path.relative_to(root).as_posix()
            if any(part in _IGNORED_SCAN_PARTS for part in path.relative_to(root).parts[:-1]):
                continue
            if rel in exclude_rels or path.name in exclude_names:
                continue
            seen.add(path)
            yield path


def _check_zero_stubs(root, layout=None):
    layout = layout or detect_layout(root)
    if layout.mode == "oss":
        patterns = (
            "AGENTS.md",
            "CLAUDE.md",
            "README.md",
            "docs/**/*.md",
            "presets/**/*.md",
            "presets/*.json",
            ".agents/**/*.md",
            ".opencode/**/*.md",
            "src/**/*.py",
            "config/*.json",
            "templates/**/PROJECT.json",
            "skills/core/**/*.md",
            "skills/core/**/*.py",
        )
    else:
        patterns = (
            "AGENTS.md",
            "README.md",
            "08_HANDOFF/WORKBENCH_CORE_READ_FIRST.md",
            "01_ARCHITECTURE/*.md",
            "03_CAPABILITY_ROUTING/src/**/*.py",
            "03_CAPABILITY_ROUTING/config/*.json",
            "04_PROJECT_FACTORY/templates/**/PROJECT.json",
            "04_PROJECT_FACTORY/presets/**/*.md",
            ".agents/**/*.md",
            ".opencode/**/*.md",
            "07_OPERATIONS/*.md",
        )
    findings = []
    for path in _iter_core_scan_files(root, patterns, exclude_rels=_LINTER_REL_PATHS):
        text = path.read_text(encoding="utf-8-sig")
        matches = _STUB_RE.findall(text)
        if matches:
            rel = path.relative_to(root).as_posix()
            findings.append(f"{rel}: stub marker(s) {matches[:3]}")
    return findings


def _check_registry_invariants(root, layout=None, *, portable=False):
    layout = layout or detect_layout(root)
    errors = []
    try:
        # Validate tracked neutral baseline and (when not portable) merged local overrides.
        tables = inventory(root, include_local=False)
        if not portable:
            tables = inventory(root, include_local=True)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return [f"capability inventory error: {exc}"]

    surfaces_path = layout.surfaces_path
    try:
        surfaces = read_json(root, surfaces_path)
        if not isinstance(surfaces, dict):
            raise ValueError("must be a JSON object")
        if type(surfaces.get("schema_version")) is not int or surfaces.get("schema_version") != 1:
            errors.append("harness_surfaces.json schema_version must be 1")
        surf_map = surfaces.get("surfaces")
        expected_keys = {"LOCKED", "EDITABLE", "APPEND_ONLY", "HUMAN_CONTROLLED"}
        if not isinstance(surf_map, dict) or set(surf_map) != expected_keys:
            errors.append("harness_surfaces.json must define exact 4 surfaces")
        elif any(not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v)
                 for v in surf_map.values()):
            errors.append("harness_surfaces.json surfaces must be non-empty string lists")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"harness_surfaces.json invalid: {exc}")

    branch_reg_path = layout.branch_registry_path
    tracked_ids = set()
    try:
        branch_reg = read_json(root, branch_reg_path)
        if not isinstance(branch_reg, dict):
            raise ValueError("registry must be a JSON object")
        projects = branch_reg.get("projects")
        if type(branch_reg.get("schema_version")) is not int or branch_reg["schema_version"] != 1 or not isinstance(projects, list):
            errors.append(f"{branch_reg_path} invalid schema_version or projects list")
        else:
            ids = []
            for idx, entry in enumerate(projects):
                if not isinstance(entry, dict) or not isinstance(entry.get("project_id"), str) or not entry["project_id"]:
                    errors.append(f"{branch_reg_path} entries[{idx}] invalid project_id")
                else:
                    ids.append(entry["project_id"])
            if len(ids) != len(set(ids)):
                errors.append(f"{branch_reg_path} duplicate project_id")
            tracked_ids = set(ids)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"{branch_reg_path} invalid: {exc}")

    local_branch_reg_path = layout.local_branch_registry_path
    if not portable:
        try:
            local_reg = read_optional_json(root, local_branch_reg_path)
            if local_reg is not JSON_MISSING:
                if not isinstance(local_reg, dict):
                    raise ValueError("registry must be a JSON object")
                local_projects = local_reg.get("projects")
                if type(local_reg.get("schema_version")) is not int or local_reg["schema_version"] != 1 or not isinstance(local_projects, list):
                    errors.append(f"{local_branch_reg_path} invalid schema_version or projects list")
                else:
                    local_ids = []
                    for idx, entry in enumerate(local_projects):
                        if not isinstance(entry, dict) or not isinstance(entry.get("project_id"), str) or not entry["project_id"]:
                            errors.append(f"{local_branch_reg_path} entries[{idx}] invalid project_id")
                        else:
                            local_ids.append(entry["project_id"])
                    if len(local_ids) != len(set(local_ids)):
                        errors.append(f"{local_branch_reg_path} duplicate project_id")
                    overlap = sorted(tracked_ids & set(local_ids))
                    if overlap:
                        errors.append(f"{local_branch_reg_path} duplicates tracked project_id(s): {overlap}")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{local_branch_reg_path} invalid: {exc}")

    cfg_dir = layout.config_dir
    include_local = not portable
    if ((root / f"{cfg_dir}/runtime_profiles.json").is_file()
            or (include_local and (root / f"{cfg_dir}/runtime_profiles.local.json").is_file())):
        try:
            load_runtime_profiles(root, include_local=include_local)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"runtime_profiles invalid: {exc}")

    rule_files = ["private_leak_rules.json"] if layout.mode == "core" or include_local else []
    if include_local:
        rule_files.append("private_leak_rules.local.json")
    validated_rules = False
    if layout.mode == "core" and not (root / f"{cfg_dir}/private_leak_rules.json").is_file():
        errors.append(f"missing required Core baseline {cfg_dir}/private_leak_rules.json")
    for rname in rule_files:
        if (root / f"{cfg_dir}/{rname}").is_file():
            validated_rules = True
            try:
                rules_obj = read_json(root, f"{cfg_dir}/{rname}")
                _validate_leak_rules_object(
                    rules_obj,
                    rname,
                    require_all_keys=(layout.mode == "core" and rname == "private_leak_rules.json"),
                )
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"{rname} invalid: {exc}")
    if validated_rules or layout.mode == "core":
        try:
            _load_leak_rules(
                root, layout, include_local=include_local, require_core_baseline=(layout.mode == "core")
            )
        except (OSError, ValueError, json.JSONDecodeError, re.error) as exc:
            errors.append(f"private_leak_rules invalid: {exc}")

    if include_local:
        for local_name, validator_fn in (
            (USER_PREFERENCES_NAME, validate_user_preferences_data),
            (EVOLUTION_STATE_NAME, validate_evolution_state_data),
        ):
            local_rel = f"{cfg_dir}/{local_name}"
            if (root / local_rel).exists() or (root / local_rel).is_symlink():
                try:
                    validator_fn(read_json(root, local_rel))
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    errors.append(f"{local_name} invalid: {exc}")

    if layout.mode == "core":
        mech_rel = "02_SKILL_LIBRARY/registry/MECHANISM_REGISTRY_V0.1.json"
        if (root / mech_rel).is_file():
            try:
                mech = read_json(root, mech_rel)
                if not isinstance(mech, dict) or type(mech.get("schema_version")) is not int or mech.get("schema_version") != 1 or not isinstance(mech.get("clusters"), list):
                    errors.append("MECHANISM_REGISTRY_V0.1.json invalid structure")
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"MECHANISM_REGISTRY_V0.1.json invalid: {exc}")
    else:
        if (root / "pyproject.toml").is_file():
            root_lic = root / "LICENSE"
            if not (root_lic.exists() or root_lic.is_symlink()):
                errors.append("ROOT_LICENSE_MISSING: missing root LICENSE file")
            else:
                try:
                    root_spdx = catalog._classify_license_text(
                        catalog._read_regular_license_text(root_lic, label="LICENSE"),
                        "LICENSE",
                    )
                    if root_spdx not in catalog.APPROVED_OSS_LICENSES:
                        errors.append(f"ROOT_LICENSE_INVALID: {root_spdx}")
                except ValueError as exc:
                    errors.append(str(exc))
        if (root / layout.curated_sources_path).is_file():
            try:
                load_curated_sources(root)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"{layout.curated_sources_path} invalid: {exc}")
        tp_dir = root / "skills/third-party"
        if tp_dir.is_dir():
            for upstream in sorted(p for p in tp_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
                try:
                    catalog.verify_upstream_license(upstream)
                except ValueError as exc:
                    errors.append(str(exc))

    _ = tables
    return errors


def _check_no_core_duplication(root, layout=None, *, include_local=True):
    layout = layout or detect_layout(root)
    projects_dir = root / layout.projects_dir
    if not projects_dir.is_dir():
        return []
    _, _, protected_branches = _safe_load_leak_rules(root, layout, include_local=include_local)
    findings = []
    forbidden_dirs = {"workbench_core", "03_CAPABILITY_ROUTING", "02_SKILL_LIBRARY"}
    skip_walk_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", "work", "data", "novels", "corpus"}
    for branch in sorted(projects_dir.iterdir()):
        if not branch.is_dir() or branch.is_symlink() or is_junction(branch):
            continue
        # Core legacy guard: avoid deep data traversal inside protected parent branch directories.
        if layout.mode == "core" and branch.name in protected_branches:
            for marker in _CORE_DUPLICATION_MARKERS:
                if (branch / marker).exists():
                    findings.append(f"10_PROJECTS/{branch.name}/{marker}: Core duplication forbidden")
            for match in branch.glob("SHARED_SKILL_REGISTRY_*.json"):
                findings.append(f"10_PROJECTS/{branch.name}/{match.name}: registry duplication forbidden")
            continue

        stack = [(branch, 0)]
        while stack:
            current, depth = stack.pop()
            try:
                children = sorted(current.iterdir())
            except OSError:
                continue
            for child in children:
                if child.is_symlink() or is_junction(child):
                    continue
                if child.is_file() and (
                    (child.name.startswith("SHARED_SKILL_REGISTRY_") and child.suffix == ".json")
                    or child.name == "skills_index.json"
                ):
                    rel = child.relative_to(root).as_posix()
                    findings.append(f"{rel}: registry duplication forbidden")
                elif child.is_dir():
                    if child.name in forbidden_dirs:
                        rel = child.relative_to(root).as_posix()
                        findings.append(f"{rel}: Core duplication forbidden")
                    elif depth < 4 and child.name not in skip_walk_dirs:
                        stack.append((child, depth + 1))
    return findings


def _check_domain_leakage(root, layout=None, *, include_local=True):
    layout = layout or detect_layout(root)
    if layout.mode == "oss":
        patterns = (
            "AGENTS.md",
            "CLAUDE.md",
            "README.md",
            "docs/**/*.md",
            "presets/**/*.md",
            "presets/*.json",
            ".agents/**/*.md",
            ".opencode/**/*.md",
            "src/**/*.py",
            "config/*.json",
            "templates/**/PROJECT.json",
            "skills/core/**/*.md",
            *_OSS_SKILL_SCRIPT_GLOBS,
        )
        allowlisted_names = ()
    else:
        patterns = (
            "01_ARCHITECTURE/*.md",
            "03_CAPABILITY_ROUTING/src/**/*.py",
            "03_CAPABILITY_ROUTING/config/*.json",
            "04_PROJECT_FACTORY/templates/**/PROJECT.json",
            "04_PROJECT_FACTORY/presets/**/*.md",
            ".agents/**/*.md",
            ".opencode/**/*.md",
        )
        allowlisted_names = (
            "R_WORKBENCH_HARNESS_BENCHMARK_AND_CORE_V2_PROPOSAL_2026-12-02.md",
        )
    try:
        domain_re, oss_private_re, _ = _load_leak_rules(root, layout, include_local=include_local)
    except (OSError, ValueError, json.JSONDecodeError, re.error) as exc:
        return [f"private_leak_rules.json invalid: {exc}"]
    if domain_re is None and (layout.mode != "oss" or oss_private_re is None):
        return []
    findings = []
    scan_excludes = tuple(allowlisted_names) + ("private_leak_rules.json", "private_leak_rules.local.json")
    for path in _iter_core_scan_files(root, patterns, exclude_rels=_LINTER_REL_PATHS, exclude_names=scan_excludes):
        if path.name.endswith(".local.json"):
            continue
        text = path.read_text(encoding="utf-8-sig")
        matches = domain_re.findall(text) if domain_re is not None else []
        if layout.mode == "oss" and oss_private_re is not None:
            matches.extend(oss_private_re.findall(text))
        if matches:
            rel = path.relative_to(root).as_posix()
            findings.append(f"{rel}: domain leakage term(s) {sorted(set(matches))}")
    return findings


def _canonical_skill_shas(root):
    sums_map = catalog.sums(root, catalog.SUMS)
    return {Path(rel).parent.name: checksum for rel, checksum in sums_map.items()}


def _default_bridge_dirs(root):
    home = Path.home()
    return (
        ("global_agents", home / ".agents/skills"),
        ("global_claude", home / ".claude/skills"),
        ("global_codex", home / ".codex/skills"),
        ("global_gemini", home / ".gemini/config/skills"),
        ("repo_agents", root / ".agents/skills"),
    )


def _check_bridge_hygiene(root, *, bridge_dirs=None):
    findings = []
    canonical_shas = _canonical_skill_shas(root)
    retired_ids = set(catalog.retired(root))
    plugin_data = read_json(root, "03_CAPABILITY_ROUTING/config/plugin_registry.json")
    plugin_skills = {
        skill
        for entry in plugin_data.get("entries", [])
        if entry.get("enabled")
        for skill in entry.get("declarations", [])
    }
    dirs = list(bridge_dirs) if bridge_dirs is not None else list(_default_bridge_dirs(root))
    other_global_names = set()
    for label, bdir in dirs:
        bpath = Path(bdir)
        if label != "repo_agents" and bpath.is_dir():
            for child in bpath.iterdir():
                if child.is_dir() and not child.name.startswith("."):
                    other_global_names.add(child.name)

    for label, bdir in dirs:
        bpath = Path(bdir)
        if not bpath.is_dir():
            continue
        for child in sorted(bpath.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            sid = child.name
            if sid in retired_ids:
                findings.append(f"RETIRED_SKILL_LEAK [{label}] {sid} in {bpath}")
            skill_md = child / "SKILL.md"
            if label != "repo_agents" and sid in canonical_shas and skill_md.is_file():
                actual = _file_sha256(skill_md)
                if actual != canonical_shas[sid]:
                    findings.append(
                        f"SHA_DRIFT [{label}] {sid}: {actual[:12]} != canonical {canonical_shas[sid][:12]}"
                    )
            if label == "repo_agents":
                if sid in canonical_shas or sid in plugin_skills or sid in other_global_names:
                    findings.append(f"ZERO_SHADOWING_VIOLATION [repo_agents] {sid} shadows global/canonical skill")
    return findings


def _check_locked_surface_diff(root, layout=None, *, allow_locked_job=False, base_ref=None):
    layout = layout or detect_layout(root)
    if not (root / ".git").exists():
        return "SKIP", [], "no .git repository at root"
    if base_ref is not None:
        if not isinstance(base_ref, str) or not base_ref.strip() or base_ref.startswith("-") or "\0" in base_ref:
            return "FAIL", [f"invalid base_ref: {base_ref!r}"], ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain=v1", "-z"],
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return "SKIP", [], f"git status unavailable: {exc}"
    if proc.returncode != 0:
        return "SKIP", [], f"git status rc={proc.returncode}"
    surfaces = read_json(root, layout.surfaces_path)["surfaces"]
    locked_patterns = surfaces["LOCKED"]
    touched = []
    tokens = proc.stdout.split("\0")
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if len(entry) < 4:
            continue
        status_xy = entry[:2]
        path1 = entry[3:]
        paths_to_check = [path1]
        if ("R" in status_xy or "C" in status_xy) and idx < len(tokens):
            paths_to_check.append(tokens[idx])
            idx += 1
        for candidate in paths_to_check:
            if _match_surface(candidate, locked_patterns) and candidate not in touched:
                touched.append(candidate)
    if base_ref:
        try:
            diff_proc = subprocess.run(
                ["git", "-C", str(root), "diff", "--no-renames", "--name-only", "-z", f"{base_ref}...HEAD"],
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return "FAIL", [f"git diff {base_ref}...HEAD unavailable: {exc}"], ""
        if diff_proc.returncode != 0:
            detail = (diff_proc.stderr or diff_proc.stdout or "").strip()
            return "FAIL", [f"git diff {base_ref}...HEAD failed (rc={diff_proc.returncode}): {detail}"], ""
        for candidate in diff_proc.stdout.split("\0"):
            if candidate and _match_surface(candidate, locked_patterns) and candidate not in touched:
                touched.append(candidate)
    if touched and not allow_locked_job:
        return "FAIL", [f"LOCKED surface modified without --allow-locked-job: {p}" for p in touched], ""
    if touched and allow_locked_job:
        return "PASS", [], f"allowed by --allow-locked-job ({len(touched)} locked path(s))"
    return "PASS", [], "no locked surface modifications"


_SECRET_KEY_NAME_RE = re.compile(r"(?i)^(?:api[_-]?key|secret[_-]?key|access[_-]?token|private[_-]?key|token)$")
_JSON_SECRET_VAL_RE = re.compile(r"^[A-Za-z0-9_\-+/=]{12,}$")


_MAX_JSON_SCAN_DEPTH = 256


def _iter_json_items(node, key_hint=None, *, max_depth=_MAX_JSON_SCAN_DEPTH):
    stack = [(node, key_hint, 0)]
    while stack:
        cur, hint, depth = stack.pop()
        if depth > max_depth:
            raise RecursionError("JSON nesting exceeds maximum scan depth")
        if isinstance(cur, dict):
            for k, v in reversed(list(cur.items())):
                stack.append((v, str(k), depth + 1))
        elif isinstance(cur, list):
            for item in reversed(cur):
                stack.append((item, hint, depth + 1))
        elif isinstance(cur, str):
            yield hint, cur


_ONBOARDING_PROJECTIONS = (
    ".agents/skills/apwu-new/SKILL.md",
    ".opencode/commands/apwu-new.md",
)
_ARBORGRAFT_ONBOARDING_PROJECTIONS = (
    ".agents/skills/arborgraft-new/SKILL.md",
    ".opencode/commands/arborgraft-new.md",
)
_ONBOARDING_GUARDRAIL_TERMS = (
    "doctor",
    "Gate 1",
    "Gate 2",
    "Data-Egress",
    "--bootstrap",
    "--approve-gate1",
    "READY_WITH_LIMITATIONS",
    "BLOCKED",
    "data",
)


def _strip_frontmatter(text):
    lines = text.splitlines()
    if lines and lines[0].rstrip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].rstrip() == "---":
                return "\n".join(lines[idx + 1:]), True
        return "", False
    return text, True


def _is_full_apwu_repo(root, layout=None):
    layout = layout or detect_layout(root)
    return (
        (root / layout.presets_dir / "presets_manifest.json").is_file()
        or (layout.mode == "oss" and (root / "wb.py").is_file())
    )


def _check_oss_readme_hygiene(root, layout=None):
    """Pillar 10: guard OSS Human Showcase READMEs against stub collapse, missing links/sections, and internal telemetry."""
    layout = layout or detect_layout(root)
    if layout.mode != "oss":
        return []
    findings = []
    full_repo = _is_full_apwu_repo(root, layout)
    targets = (("README.md", True), ("docs/readme.vi.md", full_repo))
    texts = {}
    for rel, required in targets:
        target = root / rel
        if target.is_symlink() or is_junction(target):
            findings.append(f"OSS_README_LINK_INVALID [{rel}]: symlink or junction rejected")
            continue
        if not target.is_file():
            if required:
                findings.append(f"OSS_README_MISSING: {rel}")
            continue
        text = target.read_text(encoding="utf-8-sig")
        texts[rel] = text
        telemetry = _OSS_README_TELEMETRY_RE.findall(text)
        if telemetry:
            findings.append(f"OSS_README_INTERNAL_TELEMETRY [{rel}]: {sorted(set(telemetry))[:3]}")
        if full_repo:
            lines = len(text.splitlines())
            if lines < 140 or lines > 360:
                findings.append(f"OSS_README_SUBSTANCE_RANGE [{rel}]: {lines} lines (expected 140..360)")

    if full_repo:
        en_text = texts.get("README.md")
        vi_text = texts.get("docs/readme.vi.md")
        if en_text is not None:
            en_visible = re.sub(r"```[\s\S]*?```|<!--[\s\S]*?-->", "", en_text)
            if not re.search(r"\]\((?:\./)?docs/readme\.vi\.md(?:#[^)\s]*)?\s*\)", en_visible):
                findings.append("OSS_README_CROSS_LINK_MISSING [README.md]: missing link to docs/readme.vi.md")
            en_headings = [h.casefold() for h in re.findall(r"(?m)^#{2,6}\s+(.+)$", en_visible)]
            for key in ("why", "features", "quick start", "cli", "faq"):
                pat = re.compile(r"(?<![A-Za-z])" + re.escape(key) + r"(?![A-Za-z])", re.IGNORECASE)
                if not any(pat.search(heading) for heading in en_headings):
                    findings.append(f"OSS_README_HEADING_MISSING [README.md]: missing '{key}' section")
        if vi_text is not None:
            vi_visible = re.sub(r"```[\s\S]*?```|<!--[\s\S]*?-->", "", vi_text)
            if not re.search(r"\]\(\.\./README\.md(?:#[^)\s]*)?\s*\)", vi_visible):
                findings.append("OSS_README_CROSS_LINK_MISSING [docs/readme.vi.md]: missing link to ../README.md")
            vi_headings = [h.casefold() for h in re.findall(r"(?m)^#{2,6}\s+(.+)$", vi_visible)]
            for group in (("vì sao",), ("tính năng",), ("chạy nhanh",), ("cli",), ("câu hỏi thường gặp", "faq")):
                pats = [re.compile(r"(?<![A-Za-zÀ-ỹ])" + re.escape(tok) + r"(?![A-Za-zÀ-ỹ])", re.IGNORECASE) for tok in group]
                if not any(any(p.search(heading) for p in pats) for heading in vi_headings):
                    findings.append(f"OSS_README_HEADING_MISSING [docs/readme.vi.md]: missing '{group[0]}' section")
    return findings


def _check_onboarding_projections(root, layout=None):
    """Always-on Q19 guard: verify onboarding projection SHA-256 headers and Markdown body guardrails."""
    layout = layout or detect_layout(root)
    spec_rel = "docs/new-onboarding.md" if layout.mode == "oss" else "01_ARCHITECTURE/NEW_ONBOARDING.md"
    spec_path = root / spec_rel
    profile_rel = "docs/project-profile.md" if layout.mode == "oss" else "01_ARCHITECTURE/PROJECT_PROFILE.md"
    require_arborgraft = (
        (root / profile_rel).is_file()
        or any((root / rel).exists() or (root / rel).is_symlink() for rel in _ARBORGRAFT_ONBOARDING_PROJECTIONS)
    )
    active_projections = _ONBOARDING_PROJECTIONS + (_ARBORGRAFT_ONBOARDING_PROJECTIONS if require_arborgraft else ())
    proj_paths = [(rel, root / rel) for rel in active_projections]
    if not _is_full_apwu_repo(root, layout) and not spec_path.exists() and not any(p.exists() or p.is_symlink() for _, p in proj_paths):
        return []
    findings = []
    if spec_path.is_symlink() or is_junction(spec_path) or not spec_path.is_file():
        return [f"ONBOARDING_SPEC_MISSING: {spec_rel}"]
    expected_sha = hashlib.sha256(spec_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    expected_header = f"# GENERATED FROM {spec_rel} sha256={expected_sha}"
    for rel, ppath in proj_paths:
        if ppath.is_symlink() or is_junction(ppath) or not ppath.is_file():
            findings.append(f"ONBOARDING_PROJECTION_MISSING: {rel}")
            continue
        text = ppath.read_text(encoding="utf-8-sig")
        if expected_header not in text.splitlines()[:15]:
            findings.append(f"ONBOARDING_PROJECTION_SHA_DRIFT: {rel} (expected {expected_header})")
        body, frontmatter_closed = _strip_frontmatter(text)
        if not frontmatter_closed:
            findings.append(f"ONBOARDING_PROJECTION_UNCLOSED_FRONTMATTER: {rel}")
            continue
        visible_body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
        missing_terms = [term for term in _ONBOARDING_GUARDRAIL_TERMS if term not in visible_body]
        if missing_terms:
            findings.append(f"ONBOARDING_PROJECTION_BODY_DRIFT [{rel}]: missing {missing_terms}")
    return findings


def _check_forbidden_model_aliases_oss(root, *, include_local=True):
    """Guard active OSS docs and config against configured forbidden model aliases."""
    try:
        profiles = load_runtime_profiles(root, include_local=include_local)
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    raw_aliases = profiles.get("forbidden_opaque_aliases") or []
    aliases = sorted({a.strip() for a in raw_aliases if isinstance(a, str) and a.strip()})
    if not aliases:
        return []
    alias_set = {a.casefold() for a in aliases}
    alias_re = re.compile(r"\b(?:" + "|".join(re.escape(a) for a in aliases) + r")\b", re.IGNORECASE)
    findings = []
    patterns = (
        "AGENTS.md",
        "CLAUDE.md",
        "docs/**/*.md",
        "skills/core/**/*.md",
    )
    for path in _iter_core_scan_files(root, patterns):
        text = path.read_text(encoding="utf-8-sig")
        hits = [m.group(0) for m in alias_re.finditer(text) if m.group(0).casefold() in alias_set]
        if hits:
            rel = path.relative_to(root).as_posix()
            findings.append(f"{rel}: forbidden model alias {sorted(set(hits))}")
    return findings


def _real_home_path_hits(text):
    hits = []
    for match in _HOME_PATH_RE.findall(text):
        seg = re.split(r"[/\\]", match)[-1].rstrip(",;:)")
        if seg == "..." or seg.startswith(("<", "$", "%")):
            continue
        hits.append(match)
    return hits


def _has_secret_leak(text):
    for match in _SECRET_LEAK_RE.finditer(text):
        raw = match.group(0)
        if "=" in raw or ":" in raw:
            val_match = _QUOTED_SECRET_VALUE_RE.search(raw)
            if val_match:
                val = val_match.group(1)
                if _MASKED_SECRET_PLACEHOLDER_RE.fullmatch(val) and not _SECRET_LEAK_RE.search(val):
                    continue
        return True
    return False


def scan_text_for_leaks(
    text,
    *,
    root=None,
    layout=None,
    include_local=True,
    check_secrets=True,
    check_home=True,
    check_private=False,
    check_domain=False,
    is_json=False,
    oss_private_re=None,
    domain_re=None,
    strict_rules=False,
):
    """Shared deterministic secret/home-path/private-term leak scanner reused by L08 and web_bridge."""
    if ((check_private and oss_private_re is None) or (check_domain and domain_re is None)) and root is not None:
        loader_fn = _load_leak_rules if strict_rules else _safe_load_leak_rules
        loaded_domain, loaded_private, _ = loader_fn(
            root, layout, include_local=include_local, require_core_baseline=strict_rules
        )
        if domain_re is None:
            domain_re = loaded_domain
        if oss_private_re is None:
            oss_private_re = loaded_private

    parsed = None
    json_items = None
    json_recursion_error = False
    if is_json:
        try:
            parsed = json.loads(text)
            json_items = list(_iter_json_items(parsed))
        except json.JSONDecodeError:
            parsed = None
            json_items = None
        except RecursionError:
            parsed = None
            json_items = None
            json_recursion_error = True

    findings = []
    if json_recursion_error:
        findings.append("JSON_RECURSION_LIMIT: deeply nested JSON exceeded parser recursion limit")
    if check_secrets:
        secret_hit = _has_secret_leak(text)
        if not secret_hit and json_items is not None:
            for key, val in json_items:
                if _has_secret_leak(val) or (
                    key
                    and _SECRET_KEY_NAME_RE.match(key)
                    and _JSON_SECRET_VAL_RE.match(val)
                    and not _MASKED_SECRET_PLACEHOLDER_RE.fullmatch(val)
                ):
                    secret_hit = True
                    break
        if secret_hit:
            findings.append("SECRET_PATTERN: secret/token-like pattern detected")

    leak_hits = []
    if check_home:
        leak_hits.extend(_real_home_path_hits(text))
    if check_private and oss_private_re is not None:
        leak_hits.extend(oss_private_re.findall(text))
    if check_domain and domain_re is not None:
        leak_hits.extend(domain_re.findall(text))
    if json_items is not None and (check_home or (check_private and oss_private_re is not None) or (check_domain and domain_re is not None)):
        for _, val in json_items:
            if check_home:
                leak_hits.extend(_real_home_path_hits(val))
            if check_private and oss_private_re is not None:
                leak_hits.extend(oss_private_re.findall(val))
            if check_domain and domain_re is not None:
                leak_hits.extend(domain_re.findall(val))
    if leak_hits:
        findings.append(f"LEAK_MATCH: {sorted(set(leak_hits))[:3]}")
    return findings


def _check_secret_pii_and_portability(root, layout=None, *, include_local=True):
    """L08: guard active code/config/templates/docs against secrets, home paths, and case collisions."""
    root = Path(root).resolve(strict=True)
    layout = layout or detect_layout(root)
    if layout.mode == "oss":
        secret_patterns = (
            "AGENTS.md",
            "CLAUDE.md",
            "README.md",
            "THIRD_PARTY_LICENSES.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "SECURITY.md",
            "UPGRADE.md",
            "pyproject.toml",
            "wb.py",
            "docs/**/*.md",
            "docs/assets/**/*.svg",
            "presets/**/*.md",
            "presets/**/*.json",
            ".agents/**/*.md",
            ".opencode/**/*.md",
            "src/**/*.py",
            "tests/**/*.py",
            "config/*.json",
            "templates/**/PROJECT.json",
            "templates/project-manifest.schema.json",
            "skills/**/*.md",
            "skills/third-party/**/*.json",
            "skills/third-party/**/*.jsonl",
            "skills/third-party/**/*.csv",
            "skills/third-party/**/*.yml",
            "skills/third-party/**/*.yaml",
            "skills/third-party/**/*.txt",
            "skills/third-party/**/LICENSE*",
            "skills/third-party/**/COPYING*",
            "skills/third-party/**/NOTICE*",
            "skills/third-party/**/THIRD-PARTY-NOTICE*",
            "skills/third-party/**/THIRD_PARTY_NOTICE*",
            *_OSS_SKILL_SCRIPT_GLOBS,
            "skills/curated_skill_sources.json",
            "skills/registry/*.json",
            ".github/**/*",
        )
        home_patterns = secret_patterns
    else:
        secret_patterns = _L08_SECRET_PATTERNS + (
            "02_SKILL_LIBRARY/third_party/**/*.md",
            "02_SKILL_LIBRARY/third_party/**/*.py",
            "02_SKILL_LIBRARY/third_party/**/*.json",
            "02_SKILL_LIBRARY/third_party/**/*.jsonl",
            "02_SKILL_LIBRARY/third_party/**/*.csv",
            "02_SKILL_LIBRARY/third_party/**/*.yml",
            "02_SKILL_LIBRARY/third_party/**/*.yaml",
            "02_SKILL_LIBRARY/third_party/**/*.txt",
            "03_CAPABILITY_ROUTING/tests/**/*.py",
            "04_PROJECT_FACTORY/presets/**/*.md",
            "04_PROJECT_FACTORY/presets/**/*.json",
            "04_PROJECT_FACTORY/publishing/**/*.md",
            "04_PROJECT_FACTORY/schemas/*.json",
            ".agents/**/*.md",
            ".opencode/**/*.md",
        )
        home_patterns = _L08_HOME_PATH_PATTERNS + (
            "02_SKILL_LIBRARY/third_party/**/*.md",
            "02_SKILL_LIBRARY/third_party/**/*.py",
            "02_SKILL_LIBRARY/third_party/**/*.json",
            "02_SKILL_LIBRARY/third_party/**/*.jsonl",
            "02_SKILL_LIBRARY/third_party/**/*.csv",
            "02_SKILL_LIBRARY/third_party/**/*.yml",
            "02_SKILL_LIBRARY/third_party/**/*.yaml",
            "02_SKILL_LIBRARY/third_party/**/*.txt",
            "03_CAPABILITY_ROUTING/tests/**/*.py",
            "04_PROJECT_FACTORY/presets/**/*.md",
            "04_PROJECT_FACTORY/presets/**/*.json",
            "04_PROJECT_FACTORY/publishing/**/*.md",
            "04_PROJECT_FACTORY/schemas/*.json",
            ".agents/**/*.md",
            ".opencode/**/*.md",
        )

    findings = []
    try:
        _, oss_private_re, _ = _load_leak_rules(
            root, layout, include_local=include_local, require_core_baseline=(layout.mode == "core")
        )
    except (OSError, ValueError, json.JSONDecodeError, re.error) as exc:
        findings.append(f"PRIVATE_LEAK_RULES_INVALID: {exc}")
        oss_private_re = None

    secret_files = list(_iter_core_scan_files(root, secret_patterns, exclude_rels=_LINTER_REL_PATHS))
    manifest_extra = []
    if layout.mode == "core":
        tp_manifest_rel = "02_SKILL_LIBRARY/registry/THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json"
        tp_manifest_path = root / tp_manifest_rel
        if tp_manifest_path.exists() or tp_manifest_path.is_symlink():
            tp_manifest = None
            try:
                safe_man = safe_path(root, tp_manifest_rel)
                if not safe_man.is_file():
                    raise ValueError(f"expected regular file at {tp_manifest_rel}")
                tp_manifest = json.loads(safe_man.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                findings.append(f"THIRD_PARTY_MANIFEST_INVALID: {exc}")
                tp_manifest = None
            if tp_manifest is not None:
                raw_entries = tp_manifest.get("files") if isinstance(tp_manifest, dict) else None
                if not isinstance(tp_manifest, dict) or not isinstance(raw_entries, list):
                    findings.append("THIRD_PARTY_MANIFEST_INVALID: expected JSON object with 'files' list")
                else:
                    for idx, entry in enumerate(raw_entries):
                        rel_item = entry.get("path") if isinstance(entry, dict) else None
                        if not isinstance(rel_item, str) or not rel_item.startswith("02_SKILL_LIBRARY/third_party/"):
                            findings.append(f"THIRD_PARTY_MANIFEST_INVALID: invalid path at files[{idx}]")
                            continue
                        try:
                            cand = safe_path(root, rel_item)
                        except ValueError as exc:
                            findings.append(f"THIRD_PARTY_MANIFEST_INVALID [{rel_item}]: {exc}")
                            continue
                        if cand.is_file() and not cand.is_symlink():
                            manifest_extra.append(cand)
    seen_secret = set(secret_files)
    for extra_p in manifest_extra:
        if extra_p not in seen_secret:
            secret_files.append(extra_p)
            seen_secret.add(extra_p)
    if home_patterns == secret_patterns:
        home_set = set(secret_files)
        scan_files = secret_files
        secret_set = home_set
    else:
        secret_set = set(secret_files)
        home_files = list(_iter_core_scan_files(root, home_patterns, exclude_rels=_LINTER_REL_PATHS))
        for extra_p in manifest_extra:
            if extra_p not in home_files:
                home_files.append(extra_p)
        home_set = set(home_files)
        scan_files = secret_files + [p for p in home_files if p not in secret_set]

    for path in scan_files:
        if path.name.endswith(".local.json"):
            continue
        rel = path.relative_to(root).as_posix()
        try:
            raw_bytes = path.read_bytes()
            if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = raw_bytes.decode("utf-16")
            else:
                text = raw_bytes.decode("utf-8-sig")
        except (OSError, UnicodeDecodeError):
            findings.append(f"UNREADABLE_ENCODING [{rel}]: scanned text/script file is not valid UTF-8/UTF-16")
            continue
        is_json = path.suffix.lower() == ".json"
        do_secrets = path in secret_set
        do_home = path in home_set
        check_private = (
            do_home
            and layout.mode == "oss"
            and oss_private_re is not None
            and path.name not in {"private_leak_rules.json", "private_leak_rules.local.json"}
        )
        scan_hits = scan_text_for_leaks(
            text,
            check_secrets=do_secrets,
            check_home=do_home,
            check_private=check_private,
            check_domain=False,
            is_json=is_json,
            oss_private_re=oss_private_re,
        )
        for hit in scan_hits:
            if hit.startswith("SECRET_PATTERN:"):
                findings.append(f"SECRET_PATTERN [{rel}]: secret/token-like pattern detected")
            elif hit.startswith("LEAK_MATCH:"):
                detail = hit.removeprefix("LEAK_MATCH: ")
                findings.append(f"HOME_PATH_LEAK [{rel}]: {detail}")
            elif hit.startswith("JSON_RECURSION_LIMIT:"):
                findings.append(f"UNREADABLE_JSON [{rel}]: deeply nested JSON exceeded parser recursion limit")

    if (root / ".git").exists():
        try:
            proc = subprocess.run(
                ["git", "-C", str(root), "ls-files", "-z"],
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                if proc.stdout:
                    seen = {}
                    dir_prefixes = {}
                    reported_dir_pairs = set()
                    paths = [rel for rel in proc.stdout.split("\0") if rel]
                    for rel in paths:
                        parts = rel.split("/")
                        for idx in range(1, len(parts)):
                            prefix = "/".join(parts[:idx])
                            folded_prefix = prefix.casefold()
                            prior_dir = dir_prefixes.get(folded_prefix)
                            if prior_dir is not None and prior_dir != prefix:
                                pair = tuple(sorted((prior_dir, prefix)))
                                if pair not in reported_dir_pairs:
                                    reported_dir_pairs.add(pair)
                                    findings.append(f"CASE_COLLISION: dir {pair[0]} <-> dir {pair[1]}")
                            else:
                                dir_prefixes[folded_prefix] = prefix
                    for rel in paths:
                        folded = rel.casefold()
                        if folded.endswith(".local.json"):
                            findings.append(f"TRACKED_LOCAL_ONLY_FILE: {rel}")
                        elif layout.mode == "oss" and (
                            folded == "config/private_leak_rules.json"
                            or (folded.startswith("skills/local_catalog/") and not folded.endswith("/.gitkeep"))
                            or (folded.startswith("workspaces/") and not folded.endswith("/.gitkeep"))
                        ):
                            findings.append(f"TRACKED_LOCAL_ONLY_FILE: {rel}")
                        prior = seen.get(folded)
                        if prior is not None and prior != rel:
                            findings.append(f"CASE_COLLISION: {prior} <-> {rel}")
                        else:
                            seen[folded] = rel
                        if folded in dir_prefixes:
                            findings.append(f"CASE_COLLISION: file {rel} <-> dir {dir_prefixes[folded]}")
            else:
                findings.append(f"GIT_LS_FILES_FAILED: rc={proc.returncode}")
        except (OSError, subprocess.SubprocessError) as exc:
            findings.append(f"GIT_LS_FILES_FAILED: {exc}")
    return findings


def lint(root, *, check_bridges=False, check_diff=False, allow_locked_job=False,
         bridge_dirs=None, portable=False, base_ref=None):
    started = time.perf_counter()
    root_path = Path(root).resolve(strict=True)
    layout = detect_layout(root_path)
    checks = []
    errors = []
    warnings = []

    def record(check_id, issues, *, warn_only=False, skipped_note=None):
        if skipped_note is not None:
            checks.append({"id": check_id, "status": "SKIP", "findings": [], "note": skipped_note})
            return
        if not issues:
            checks.append({"id": check_id, "status": "PASS", "findings": []})
        elif warn_only:
            checks.append({"id": check_id, "status": "WARN", "findings": issues})
            warnings.extend(f"[{check_id}] {item}" for item in issues)
        else:
            checks.append({"id": check_id, "status": "FAIL", "findings": issues})
            errors.extend(f"[{check_id}] {item}" for item in issues)

    include_local = not portable
    l01_issues = _check_instruction_budget(root_path, layout) + _check_oss_readme_hygiene(root_path, layout)
    record("L01_INSTRUCTION_BUDGET", l01_issues)
    record("L02_ZERO_STUBS", _check_zero_stubs(root_path, layout))
    record("L03_REGISTRY_INVARIANTS", _check_registry_invariants(root_path, layout, portable=portable))
    record("L04_NO_CORE_DUPLICATION_IN_BRANCHES", _check_no_core_duplication(root_path, layout, include_local=include_local))
    record("L05_NO_DOMAIN_LEAKAGE_IN_CORE", _check_domain_leakage(root_path, layout, include_local=include_local))
    if layout.mode == "oss":
        l06_issues = (
            _check_forbidden_model_aliases_oss(root_path, include_local=include_local)
            + _check_onboarding_projections(root_path, layout)
        )
        record("L06_FORBIDDEN_MODEL_ALIASES", l06_issues)
    else:
        proj_issues = _check_onboarding_projections(root_path, layout)
        bridge_issues = _check_bridge_hygiene(root_path, bridge_dirs=bridge_dirs)
        if proj_issues:
            record("L06_ADE_BRIDGE_HYGIENE", proj_issues + bridge_issues, warn_only=False)
        else:
            record("L06_ADE_BRIDGE_HYGIENE", bridge_issues, warn_only=not check_bridges)

    if not check_diff:
        record("L07_LOCKED_SURFACE_GUARD", [], skipped_note="pass --check-diff to inspect git diff")
    else:
        status, l07_issues, note = _check_locked_surface_diff(
            root_path, layout, allow_locked_job=allow_locked_job, base_ref=base_ref
        )
        if status == "SKIP":
            record("L07_LOCKED_SURFACE_GUARD", [], skipped_note=note)
        else:
            record("L07_LOCKED_SURFACE_GUARD", l07_issues)

    record("L08_SECRET_PII_AND_PORTABILITY_GUARD", _check_secret_pii_and_portability(root_path, layout, include_local=include_local))

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "status": "FAIL" if errors else "PASS",
        "elapsed_ms": elapsed_ms,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }

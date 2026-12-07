"""Repository layout abstraction supporting both Core and OSS starter topologies."""
from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class RepoLayout:
    mode: str
    src_dir: str
    tests_dir: str
    config_dir: str
    skills_dir: str
    local_catalog_dir: str
    registry_dir: str
    templates_dir: str
    presets_dir: str
    branch_registry_path: str
    local_branch_registry_path: str
    registry_lock_path: str
    projects_dir: str
    qa_dir: str
    qa_runs_dir: str
    docs_dir: str
    surfaces_path: str
    curated_sources_path: str
    default_registry: str
    default_registry_v2: str


CORE_LAYOUT = RepoLayout(
    mode="core",
    src_dir="03_CAPABILITY_ROUTING/src",
    tests_dir="03_CAPABILITY_ROUTING/tests",
    config_dir="03_CAPABILITY_ROUTING/config",
    skills_dir="02_SKILL_LIBRARY",
    local_catalog_dir="02_SKILL_LIBRARY/local_catalog",
    registry_dir="02_SKILL_LIBRARY/registry",
    templates_dir="04_PROJECT_FACTORY/templates",
    presets_dir="04_PROJECT_FACTORY/presets",
    branch_registry_path="04_PROJECT_FACTORY/PROJECT_BRANCH_REGISTRY.json",
    local_branch_registry_path="04_PROJECT_FACTORY/PROJECT_BRANCH_REGISTRY.local.json",
    registry_lock_path="04_PROJECT_FACTORY/.project-registry.lock",
    projects_dir="10_PROJECTS",
    qa_dir="06_QA",
    qa_runs_dir="06_QA/workbench_runs",
    docs_dir="01_ARCHITECTURE",
    surfaces_path="03_CAPABILITY_ROUTING/config/harness_surfaces.json",
    curated_sources_path="02_SKILL_LIBRARY/curated_skill_sources.json",
    default_registry="02_SKILL_LIBRARY/registry/SHARED_SKILL_REGISTRY_V0.1.json",
    default_registry_v2="02_SKILL_LIBRARY/registry/SHARED_SKILL_REGISTRY_V0.2.json",
)

OSS_LAYOUT = RepoLayout(
    mode="oss",
    src_dir="src",
    tests_dir="tests",
    config_dir="config",
    skills_dir="skills",
    local_catalog_dir="skills/local_catalog",
    registry_dir="skills/registry",
    templates_dir="templates",
    presets_dir="presets",
    branch_registry_path="config/project_registry.json",
    local_branch_registry_path="config/project_registry.local.json",
    registry_lock_path="config/.project-registry.lock",
    projects_dir="workspaces",
    qa_dir="workspaces/qa",
    qa_runs_dir="workspaces/qa/runs",
    docs_dir="docs",
    surfaces_path="config/harness_surfaces.json",
    curated_sources_path="skills/curated_skill_sources.json",
    default_registry="skills/registry/skills_index.json",
    default_registry_v2="skills/registry/skills_index.json",
)


def _match_layout(root_path, *, strict_oss=False):
    if (root_path / "03_CAPABILITY_ROUTING/config").is_dir():
        return CORE_LAYOUT
    if (root_path / "config").is_dir() and (root_path / "skills").is_dir():
        if not strict_oss or (root_path / "src/workbench_core").is_dir() or (root_path / "wb.py").is_file():
            return OSS_LAYOUT
    if (root_path / "pyproject.toml").is_file() and (root_path / "src/workbench_core").is_dir():
        return OSS_LAYOUT
    return None


def detect_layout(root, *, strict=False):
    """Detect whether root follows Core numbered layout or clean OSS starter layout."""
    matched = _match_layout(Path(root))
    if matched is not None:
        return matched
    if strict:
        raise ValueError(f"unrecognized Workbench repository layout at {root}")
    return CORE_LAYOUT


def discover_repo_root(module_file):
    """Discover the repository root cleanly for both Core and OSS layouts."""
    resolved = Path(module_file).resolve()
    for cursor in (resolved.parent, *resolved.parent.parents):
        if _match_layout(cursor, strict_oss=True) is not None:
            return cursor

    env_var_name = None
    env_root = None
    for candidate_var in ("WORKBENCH_ROOT", "ARBORGRAFT_ROOT"):
        val = os.environ.get(candidate_var)
        if val:
            env_var_name = candidate_var
            env_root = val
            break
    if env_root:
        candidate = Path(env_root)
        if not candidate.is_dir():
            raise ValueError(f"invalid {env_var_name}: {env_root!r}")
        env_resolved = candidate.resolve()
        if _match_layout(env_resolved, strict_oss=False) is None:
            raise ValueError(f"invalid {env_var_name} layout: {env_root!r}")
        return env_resolved

    cwd = Path.cwd().resolve()
    for cursor in (cwd, *cwd.parents):
        if _match_layout(cursor, strict_oss=True) is not None:
            return cursor

    raise ValueError(
        "unable to locate ArborGraft/APWU repository root; run inside an ArborGraft workspace or set WORKBENCH_ROOT / ARBORGRAFT_ROOT"
    )

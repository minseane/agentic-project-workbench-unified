"""Read-only, zero-token diagnostics and unified fail-fast ACI verification gate."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

from . import catalog
from .evolution import _load_protected_branches, evolution_status
from .host import inventory, resolve_host
from .layout import detect_layout
from .linter import lint
from .paths import is_junction, read_json, resolve_library_root, strict_json_loads
from .runtimes import (
    _resolve_external_executable,
    _safe_runtime_environment,
    load_runtime_profiles,
    resolve_qa_runtime,
)

_UNITTEST_SUMMARY_RE = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+([0-9.]+s)")
_SEMVER_RE = re.compile(r"^\s*v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?\s*$")
_GITHUB_REPO_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")
_MAX_PYPROJECT_BYTES = 65536
_MAX_RELEASE_JSON_BYTES = 65536
_ALLOWED_GITHUB_API_HOSTS = frozenset({"api.github.com", "github.com"})
_GITHUB_REPO_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_LEGACY_SAME_OWNER_SLUGS = {
    "minseane/arborgraft": "minseane/agentic-project-workbench-unified",
}
VERIFICATION_SCOPES = frozenset({"FULL", "TARGETED_SUBSET", "PARTIAL_SKIP_TESTS"})
_UNSAFE_TEST_PATTERN_CHARS = frozenset("/\\\x00\r\n")


def _validate_test_pattern(test_pattern):
    if test_pattern is None:
        return None
    if not isinstance(test_pattern, str) or not test_pattern.strip() or test_pattern != test_pattern.strip():
        raise ValueError("test_pattern must be a non-empty filename glob without surrounding whitespace")
    if (
        any(ch in _UNSAFE_TEST_PATTERN_CHARS for ch in test_pattern)
        or ".." in test_pattern
        or test_pattern.startswith("-")
    ):
        raise ValueError(f"invalid test_pattern {test_pattern!r}: must be a safe filename glob (e.g. 'test_cli.py')")
    return test_pattern


def require_full_verification(report, *, context="release/export gate"):
    """Fail closed unless a verify_core() report proved a FULL PASS with zero skipped stages."""
    if not isinstance(report, dict):
        raise ValueError(f"{context} requires a verify_core report dict")
    if report.get("status") != "PASS" or report.get("failed_stage") is not None:
        raise ValueError(
            f"{context} requires verify_core status=='PASS' with failed_stage=None, "
            f"got status={report.get('status')!r}, failed_stage={report.get('failed_stage')!r}"
        )
    scope = report.get("verification_scope")
    if scope != "FULL":
        raise ValueError(
            f"{context} requires verification_scope=='FULL', got {scope!r} "
            "(partial/targeted verify-core runs cannot certify release or export)"
        )
    if report.get("tests_skipped") is not False:
        raise ValueError(f"{context} requires tests_skipped is False, got {report.get('tests_skipped')!r}")
    if report.get("test_pattern") is not None:
        raise ValueError(f"{context} forbids test_pattern on FULL verification, got {report.get('test_pattern')!r}")
    if report.get("partial_verification_warning") is not None:
        raise ValueError(f"{context} forbids partial_verification_warning on FULL verification")
    skipped = report.get("skipped_stages")
    if not isinstance(skipped, list) or skipped:
        raise ValueError(f"{context} requires empty skipped_stages, got {skipped!r}")
    stages = report.get("stages")
    if not isinstance(stages, dict):
        raise ValueError(f"{context} requires stages dict in verify_core report")
    for stage_name in ("lint", "validate", "doctor", "unittest"):
        stage_obj = stages.get(stage_name)
        if not isinstance(stage_obj, dict) or stage_obj.get("status") != "PASS":
            raise ValueError(f"{context} requires stages.{stage_name}.status=='PASS'")
    if stages["unittest"].get("test_pattern") is not None:
        raise ValueError(
            f"{context} forbids stages.unittest.test_pattern on FULL verification, "
            f"got {stages['unittest'].get('test_pattern')!r}"
        )
    unit_rc = stages["unittest"].get("returncode")
    if unit_rc is not None and (isinstance(unit_rc, bool) or unit_rc != 0):
        raise ValueError(f"{context} requires stages.unittest.returncode == 0, got {unit_rc!r}")
    tests_ran = stages["unittest"].get("tests_ran")
    if isinstance(tests_ran, bool) or not isinstance(tests_ran, int) or tests_ran <= 0:
        raise ValueError(f"{context} requires positive stages.unittest.tests_ran, got {tests_ran!r}")
    return report


class _SafeGitHubApiRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, expected_owner=None):
        super().__init__()
        self.expected_owner = expected_owner.casefold() if isinstance(expected_owner, str) and expected_owner else None
        self.used_repo_id_redirect = False

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if "\\" in target or any(ord(ch) < 0x20 for ch in target):
            raise ValueError("disallowed GitHub update redirect target: invalid characters")
        parsed = urllib.parse.urlsplit(target)
        host = parsed.netloc.casefold()
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.port is not None
            or host not in _ALLOWED_GITHUB_API_HOSTS
        ):
            raise ValueError(f"disallowed GitHub update redirect target: {parsed.scheme}://{host}")
        if self.expected_owner is not None:
            raw_segs = [s for s in parsed.path.split("/") if s]
            decoded_segs = [urllib.parse.unquote(s) for s in raw_segs]
            if (
                host != "api.github.com"
                or parsed.query
                or parsed.fragment
                or ";" in parsed.path
                or any(seg in {".", ".."} or "/" in seg or "\\" in seg or ";" in seg for seg in decoded_segs)
            ):
                raise ValueError(f"disallowed GitHub update redirect target: {parsed.scheme}://{host}{parsed.path}")
            same_owner_release = (
                len(decoded_segs) == 5
                and decoded_segs[0] == "repos"
                and decoded_segs[1].casefold() == self.expected_owner
                and bool(_GITHUB_REPO_SEGMENT_RE.fullmatch(decoded_segs[2]))
                and decoded_segs[3] == "releases"
                and decoded_segs[4] == "latest"
            )
            repo_id_release = (
                len(decoded_segs) == 4
                and decoded_segs[0] == "repositories"
                and decoded_segs[1].isascii()
                and decoded_segs[1].isdigit()
                and decoded_segs[2] == "releases"
                and decoded_segs[3] == "latest"
            )
            if repo_id_release:
                self.used_repo_id_redirect = True
            elif not same_owner_release:
                raise ValueError(f"disallowed GitHub update redirect target: {parsed.scheme}://{host}{parsed.path}")
        return super().redirect_request(req, fp, code, msg, headers, target)


def _parse_semver(raw):
    if not isinstance(raw, str):
        return None
    match = _SEMVER_RE.fullmatch(raw)
    if not match:
        return None
    if any(len(match.group(idx)) > 64 for idx in (1, 2, 3)):
        return None
    major, minor, patch = (int(match.group(idx)) for idx in (1, 2, 3))
    raw_pre = match.group(4)
    if raw_pre is None:
        return (major, minor, patch, (), f"{major}.{minor}.{patch}")
    pre_parts = []
    for part in raw_pre.split("."):
        if part.isdigit():
            if len(part) > 1 and part.startswith("0"):
                return None
            pre_parts.append((0, (len(part), part)))
        else:
            pre_parts.append((1, part))
    return (major, minor, patch, tuple(pre_parts), f"{major}.{minor}.{patch}-{raw_pre}")


def _compare_semver(lhs, rhs):
    """Compare two _parse_semver tuples following SemVer 2.0.0 precedence."""
    l_core, r_core = lhs[:3], rhs[:3]
    if l_core != r_core:
        return -1 if l_core < r_core else 1
    l_pre, r_pre = lhs[3], rhs[3]
    if not l_pre and not r_pre:
        return 0
    if not l_pre:
        return 1
    if not r_pre:
        return -1
    for lp, rp in zip(l_pre, r_pre):
        if lp != rp:
            return -1 if lp < rp else 1
    if len(l_pre) == len(r_pre):
        return 0
    return -1 if len(l_pre) < len(r_pre) else 1


def _read_local_version_and_repo(root_path):
    pyproject_path = root_path / "pyproject.toml"
    if pyproject_path.is_symlink() or is_junction(pyproject_path) or not pyproject_path.is_file():
        return None, None
    try:
        with pyproject_path.open("rb") as stream:
            raw_bytes = stream.read(_MAX_PYPROJECT_BYTES + 1)
        if len(raw_bytes) > _MAX_PYPROJECT_BYTES:
            return None, None
        data = tomllib.loads(raw_bytes.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None, None
    proj = data.get("project") if isinstance(data, dict) else None
    if not isinstance(proj, dict):
        return None, None
    version = proj.get("version") if isinstance(proj.get("version"), str) else None
    urls = proj.get("urls") if isinstance(proj.get("urls"), dict) else {}
    repo_slug = None
    for key in ("Repository", "repository", "Homepage", "homepage"):
        val = urls.get(key)
        if isinstance(val, str):
            m = _GITHUB_REPO_URL_RE.fullmatch(val.strip())
            if m:
                repo_slug = m.group(1)
                break
    return version, repo_slug


def _safe_upgrade_steps(install_mode, layout):
    cli_entry = "wb.py" if layout.mode == "oss" else "-m workbench_core"
    if install_mode == "git_clone":
        return [
            "git checkout main && git pull --ff-only origin main",
            f"python -B {cli_entry} --json doctor",
            f"python -B {cli_entry} --json verify-core --portable",
            "Review any pinned _project/pdp.json diff against presets/presets_manifest.json (2-Way Update Preview)",
        ]
    return [
        "Download the new release ZIP + .sha256 checksum and verify hash integrity before extracting",
        "Extract the new release archive into a NEW sibling directory (never overwrite your active folder in place)",
        (
            f"Copy ONLY your isolated {layout.projects_dir}/, {layout.config_dir}/*.local.json, "
            f"optional {layout.config_dir}/private_leak_rules.json, and optional {layout.local_catalog_dir}/ "
            "(merge tracked registry entries only if you used --track-registry)"
        ),
        f"Run `python -B {cli_entry} --json doctor` and `python -B {cli_entry} --json verify-core --portable`, then preview _project/pdp.json diffs",
    ]


def check_upstream_update(root_path, *, fetch_fn=None, timeout=5):
    """Opt-in read-only check for newer upstream GitHub releases without ever mutating local files."""
    layout = detect_layout(root_path)
    install_mode = "git_clone" if (root_path / ".git").exists() else "zip_extract"
    steps = _safe_upgrade_steps(install_mode, layout)
    current_version, repo_slug = _read_local_version_and_repo(root_path)
    if not current_version or not repo_slug:
        return {
            "status": "NOT_CONFIGURED",
            "current_version": current_version,
            "latest_version": None,
            "update_available": False,
            "auto_applied": False,
            "install_mode": install_mode,
            "release_url": None,
            "safe_upgrade_steps": steps,
        }

    expected_owner = repo_slug.split("/")[0].casefold()
    used_repo_id_redirect = False

    def _fetch_latest_payload(target_slug):
        nonlocal used_repo_id_redirect
        target_api = f"https://api.github.com/repos/{target_slug}/releases/latest"
        if fetch_fn is not None:
            payload_obj = fetch_fn(target_api, timeout=timeout)
            if isinstance(payload_obj, (bytes, bytearray)):
                if len(payload_obj) > _MAX_RELEASE_JSON_BYTES:
                    raise ValueError("release metadata exceeds byte cap")
                return strict_json_loads(bytes(payload_obj).decode("utf-8-sig"))
            if isinstance(payload_obj, str):
                if len(payload_obj.encode("utf-8")) > _MAX_RELEASE_JSON_BYTES:
                    raise ValueError("release metadata exceeds byte cap")
                return strict_json_loads(payload_obj)
            if isinstance(payload_obj, dict):
                return payload_obj
            raise ValueError("invalid fetch_fn response type")
        req = urllib.request.Request(
            target_api,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "arborgraft-doctor",
            },
        )
        redirect_handler = _SafeGitHubApiRedirectHandler(expected_owner=expected_owner)
        opener = urllib.request.build_opener(redirect_handler)
        with opener.open(req, timeout=timeout) as resp:
            raw_bytes = resp.read(_MAX_RELEASE_JSON_BYTES + 1)
        if redirect_handler.used_repo_id_redirect:
            used_repo_id_redirect = True
        if len(raw_bytes) > _MAX_RELEASE_JSON_BYTES:
            raise ValueError("release metadata exceeds byte cap")
        return strict_json_loads(raw_bytes.decode("utf-8-sig"))

    effective_slug = repo_slug
    try:
        try:
            payload = _fetch_latest_payload(repo_slug)
        except urllib.error.HTTPError as exc:
            fallback_slug = _LEGACY_SAME_OWNER_SLUGS.get(repo_slug.casefold()) if exc.code == 404 else None
            if fallback_slug:
                exc.close()
                payload = _fetch_latest_payload(fallback_slug)
                effective_slug = fallback_slug
            else:
                raise
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        status = "NO_RELEASE_PUBLISHED" if code == 404 else "OFFLINE_OR_UNREACHABLE"
        return {
            "status": status,
            "current_version": current_version,
            "latest_version": None,
            "update_available": False,
            "auto_applied": False,
            "install_mode": install_mode,
            "release_url": f"https://github.com/{effective_slug}/releases",
            "detail": f"HTTP {exc.code}",
            "safe_upgrade_steps": steps,
        }
    except (OSError, urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError, RecursionError) as exc:
        if isinstance(exc, (RecursionError, json.JSONDecodeError)):
            detail = "invalid release metadata json"
        elif isinstance(exc, ValueError):
            msg = str(exc)
            if "exceeds byte cap" in msg:
                detail = "release metadata exceeds byte cap"
            elif "disallowed GitHub update redirect" in msg:
                detail = "disallowed GitHub update redirect"
            elif "fetch_fn" in msg:
                detail = "invalid fetch_fn response type"
            else:
                detail = "invalid release metadata json"
        else:
            detail = "network timeout or transport error"
        return {
            "status": "OFFLINE_OR_UNREACHABLE",
            "current_version": current_version,
            "latest_version": None,
            "update_available": False,
            "auto_applied": False,
            "install_mode": install_mode,
            "release_url": f"https://github.com/{effective_slug}/releases",
            "detail": detail,
            "safe_upgrade_steps": steps,
        }

    tag_name = payload.get("tag_name") if isinstance(payload, dict) else None
    latest_parsed = _parse_semver(tag_name)
    current_parsed = _parse_semver(current_version)
    latest_clean = latest_parsed[4] if latest_parsed else None
    raw_html = payload.get("html_url") if isinstance(payload, dict) else None
    safe_html = f"https://github.com/{effective_slug}/releases"
    html_owner_verified = False
    has_raw_html = isinstance(raw_html, str) and bool(raw_html.strip())
    if has_raw_html:
        cand_url = raw_html.strip()
        try:
            parsed_u = urllib.parse.urlsplit(cand_url)
        except ValueError:
            parsed_u = None
        if parsed_u is not None and not any(ord(ch) < 0x20 for ch in cand_url):
            raw_segs = [s for s in parsed_u.path.split("/") if s]
            decoded_segs = [urllib.parse.unquote(s) for s in raw_segs]
            if (
                parsed_u.scheme == "https"
                and parsed_u.netloc.casefold() == "github.com"
                and parsed_u.port is None
                and not parsed_u.query
                and not parsed_u.fragment
                and "\\" not in cand_url
                and not any(seg in {".", ".."} or "/" in seg or "\\" in seg for seg in decoded_segs)
                and len(decoded_segs) >= 3
                and decoded_segs[0].casefold() == expected_owner
                and bool(_GITHUB_REPO_SEGMENT_RE.fullmatch(decoded_segs[1]))
                and decoded_segs[2].casefold() == "releases"
            ):
                safe_html = cand_url
                html_owner_verified = True
    if (has_raw_html and not html_owner_verified) or (used_repo_id_redirect and not html_owner_verified):
        return {
            "status": "UNVERIFIED_RELEASE_OWNER",
            "current_version": current_version,
            "latest_version": None,
            "update_available": False,
            "auto_applied": False,
            "install_mode": install_mode,
            "release_url": f"https://github.com/{effective_slug}/releases",
            "detail": "release metadata owner could not be verified against configured repository owner",
            "safe_upgrade_steps": steps,
        }
    if not has_raw_html and latest_parsed is not None and isinstance(tag_name, str) and tag_name.strip() and "/" not in tag_name and ".." not in tag_name:
        safe_html = f"https://github.com/{effective_slug}/releases/tag/{urllib.parse.quote(tag_name.strip(), safe='')}"
    if latest_parsed is None or current_parsed is None:
        return {
            "status": "OFFLINE_OR_UNREACHABLE",
            "current_version": current_version,
            "latest_version": tag_name if isinstance(tag_name, str) else None,
            "update_available": False,
            "auto_applied": False,
            "install_mode": install_mode,
            "release_url": safe_html,
            "detail": "unrecognized release semver",
            "safe_upgrade_steps": steps,
        }

    has_update = _compare_semver(latest_parsed, current_parsed) > 0
    return {
        "status": "UPDATE_AVAILABLE" if has_update else "UP_TO_DATE",
        "current_version": current_version,
        "latest_version": latest_clean,
        "update_available": has_update,
        "auto_applied": False,
        "install_mode": install_mode,
        "release_url": safe_html,
        "safe_upgrade_steps": steps,
    }


def _has_link_in_chain(base_dir, *parts):
    cur = base_dir
    for part in parts:
        cur = cur / part
        if cur.is_symlink() or is_junction(cur):
            return True
    return False


def _inspect_workspaces_hygiene(root_path, layout, raw_root=None):
    """Read-only hygiene scan for dangling work/staging dirs, expired leases, worktrees, and cold cache."""
    now = time.time()
    dangling_staging = []
    expired_leases = []
    cold_cache_branches = []
    secondary_worktrees = []
    unreadable_work_files = []

    projects_dir_name = getattr(layout, "projects_dir", None)
    if not isinstance(projects_dir_name, str) or not projects_dir_name:
        projects_dir_name = "workspaces" if getattr(layout, "mode", None) == "oss" else "10_PROJECTS"
    projects_root = root_path / projects_dir_name
    protected = _load_protected_branches(root_path, layout) if (root_path / getattr(layout, "config_dir", "")).is_dir() else set()

    if projects_root.is_dir() and not projects_root.is_symlink() and not is_junction(projects_root):
        for child in sorted(projects_root.iterdir()):
            name = child.name
            if name in {"qa", ".git", "__pycache__"} or name.startswith((".", "_")):
                continue
            if name.casefold() in protected:
                continue
            if child.is_symlink() or is_junction(child) or not child.is_dir():
                continue
            active_task_ids = set()
            work_unreadable = False
            work_rel = f"{projects_dir_name}/{name}/tasks/WORK.json"
            work_file = root_path / work_rel
            if _has_link_in_chain(child, "tasks", "WORK.json"):
                work_unreadable = True
                unreadable_work_files.append(name)
            elif work_file.is_file():
                try:
                    wdata = read_json(root_path, work_rel)
                except (OSError, ValueError, json.JSONDecodeError):
                    wdata = None
                    work_unreadable = True
                    unreadable_work_files.append(name)
                if wdata is not None and not isinstance(wdata, dict):
                    work_unreadable = True
                    unreadable_work_files.append(name)
                elif isinstance(wdata, dict):
                    for wrow in wdata.get("work") or []:
                        if not isinstance(wrow, dict):
                            continue
                        wid = wrow.get("package_id") or wrow.get("task_id")
                        if wid and wrow.get("state") in {"CLAIMED", "IN_PROGRESS", "REVIEW", "ACCEPTED"}:
                            active_task_ids.add(str(wid))
                    for lrow in wdata.get("claims") or []:
                        if not isinstance(lrow, dict):
                            continue
                        exp = lrow.get("expires_at")
                        if isinstance(exp, (int, float)) and exp <= now:
                            expired_leases.append({
                                "project_id": name,
                                "lease_id": lrow.get("lease_id"),
                                "owner": lrow.get("owner"),
                                "paths": list(lrow.get("paths") or []),
                                "expired_seconds_ago": max(0, int(now - exp)),
                            })

            staging_root = child / "work/staging"
            if (
                not work_unreadable
                and not _has_link_in_chain(child, "work", "staging")
                and staging_root.is_dir()
            ):
                for sdir in sorted(staging_root.iterdir()):
                    if sdir.is_symlink() or is_junction(sdir) or not sdir.is_dir():
                        continue
                    has_contents = any(sdir.iterdir())
                    if has_contents and sdir.name not in active_task_ids:
                        dangling_staging.append({
                            "project_id": name,
                            "task_id": sdir.name,
                            "path": f"{projects_dir_name}/{name}/work/staging/{sdir.name}",
                        })

            state_file = child / "_project/state.md"
            if not _has_link_in_chain(child, "_project", "state.md") and state_file.is_file():
                try:
                    idle_minutes = (now - state_file.stat().st_mtime) / 60.0
                except OSError:
                    idle_minutes = 0.0
                if 45.0 <= idle_minutes <= 1440.0:
                    cold_cache_branches.append({
                        "project_id": name,
                        "idle_minutes": round(idle_minutes, 1),
                        "hint": "KV-cache cold boundary (>45m idle); re-anchor _project/state.md before editing.",
                    })

    if (root_path / ".git").exists():
        try:
            git_exe = _resolve_external_executable("git", workspace=root_path, raw_workspace=raw_root or root_path)
            proc = subprocess.run(
                [str(git_exe), "worktree", "list", "--porcelain"],
                cwd=root_path,
                env=_safe_runtime_environment(),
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
                wt_paths = [
                    line[len("worktree "):].strip()
                    for line in proc.stdout.splitlines()
                    if line.startswith("worktree ")
                ]
                main_norm = os.path.normcase(os.path.realpath(str(root_path)))
                for wt in wt_paths:
                    if os.path.normcase(os.path.realpath(wt)) != main_norm:
                        secondary_worktrees.append(wt)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    return {
        "dangling_staging_dirs": dangling_staging,
        "expired_leases": expired_leases,
        "secondary_worktrees": secondary_worktrees,
        "cold_cache_branches": cold_cache_branches,
        "unreadable_work_files": unreadable_work_files,
        "issues_found": len(dangling_staging) + len(expired_leases) + len(secondary_worktrees) + len(unreadable_work_files),
    }


def run_doctor(
    root,
    *,
    which_fn=None,
    os_name=None,
    portable=None,
    check_update=False,
    update_fetch_fn=None,
    check_workspaces=False,
    _precomputed_lint=None,
):
    """Report OS, catalog mode, local overrides, ADE CLIs, lint status, and QA fallback chain."""
    if portable is None:
        portable = os.environ.get("WORKBENCH_PORTABLE_CI") == "1"
    root_path = Path(root).resolve(strict=True)
    target_os = os_name or os.name
    finder = which_fn or shutil.which
    layout = detect_layout(root_path)

    if layout.mode == "oss":
        local_dir = root_path / layout.local_catalog_dir
        has_synced = local_dir.is_dir() and any(
            child.is_dir() and not child.name.startswith(".") for child in local_dir.iterdir()
        )
        catalog_mode = "OSS_WITH_LOCAL_CATALOG" if has_synced else "OSS_STARTER_SKILLS"
    else:
        lib_root = resolve_library_root(root_path)
        has_full_catalog = (
            (lib_root / "02_SKILL_LIBRARY/local_catalog").is_dir()
            and (lib_root / "02_SKILL_LIBRARY/source_archives").is_dir()
        )
        catalog_mode = "FULL_LOCAL_CATALOG" if has_full_catalog else "PORTABLE_NO_CATALOG"

    cfg_dir = root_path / layout.config_dir
    local_branch_rel = getattr(layout, "local_branch_registry_path", None)
    if not isinstance(local_branch_rel, str) or not local_branch_rel:
        local_branch_rel = f"{layout.config_dir}/project_registry.local.json"
    local_overrides = {
        name: (cfg_dir / f"{name}.local.json").is_file()
        for name in (
            "runtime_profiles",
            "cli_registry",
            "mcp_registry",
            "plugin_registry",
            "user_preferences",
            "private_leak_rules",
            "evolution_state",
        )
    }
    local_overrides["project_registry"] = (root_path / local_branch_rel).is_file()

    if _precomputed_lint is not None:
        if (
            not isinstance(_precomputed_lint, dict)
            or not {"status", "elapsed_ms", "errors", "warnings"} <= set(_precomputed_lint)
            or not isinstance(_precomputed_lint.get("errors"), list)
            or not isinstance(_precomputed_lint.get("warnings"), list)
        ):
            raise ValueError("invalid _precomputed_lint report")
        lint_report = _precomputed_lint
    else:
        lint_report = lint(root_path, portable=portable)
    include_local = not portable
    profiles = load_runtime_profiles(root_path, include_local=include_local).get("runtimes", {})
    exe_key = "executable_nt" if target_os == "nt" else "executable_posix"
    ade_clis = {}
    for runtime_id, cfg in sorted(profiles.items()):
        exe = cfg.get(exe_key) or runtime_id
        resolved = finder(exe)
        ade_clis[runtime_id] = {
            "executable": exe,
            "installed": bool(resolved),
        }

    detected_host, detected_host_source = resolve_host(None)
    qa_fallback = resolve_qa_runtime(
        root_path,
        which_fn=finder,
        os_name=target_os,
        include_local=include_local,
        active_host=detected_host,
        active_host_source=detected_host_source,
    )
    evo_report = evolution_status(root_path, layout=layout, portable=portable)
    path_warnings = []
    if target_os == "nt" and len(str(root_path)) > 120:
        path_warnings.append(
            f"repository path length ({len(str(root_path))}) exceeds 120 chars on Windows; "
            "clone closer to drive root to avoid MAX_PATH (260) issues"
        )
    report = {
        "status": lint_report["status"],
        "layout": layout.mode,
        "detected_host": detected_host,
        "detected_host_source": detected_host_source,
        "os_name": target_os,
        "platform": sys.platform,
        "python_version": platform.python_version(),
        "catalog_mode": catalog_mode,
        "git_repo": (root_path / ".git").exists(),
        "path_warnings": path_warnings,
        "local_overrides": local_overrides,
        "evolution_radar": evo_report,
        "lint": {
            "status": lint_report["status"],
            "elapsed_ms": lint_report["elapsed_ms"],
            "errors": list(lint_report["errors"]),
            "warnings": list(lint_report["warnings"]),
        },
        "ade_clis": ade_clis,
        "qa_fallback": qa_fallback,
    }
    if check_workspaces:
        report["workspace_hygiene"] = _inspect_workspaces_hygiene(root_path, layout, raw_root=Path(root))
    if check_update:
        report["update_check"] = check_upstream_update(root_path, fetch_fn=update_fetch_fn)
    return report


def _default_test_runner(root_path, *, portable=False, test_pattern=None):
    validated_pattern = _validate_test_pattern(test_pattern)
    layout = detect_layout(root_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root_path / layout.src_dir)
    if portable:
        env["WORKBENCH_PORTABLE_CI"] = "1"
    cmd = [sys.executable, "-B", "-m", "unittest", "discover", "-s", layout.tests_dir]
    if validated_pattern is not None:
        cmd.extend(["-p", validated_pattern])
    try:
        proc = subprocess.run(
            cmd,
            cwd=root_path,
            shell=False,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired:
        res = {
            "status": "FAIL",
            "returncode": None,
            "tests_ran": 0,
            "elapsed": None,
            "failure_tail": "unittest timed out after 180s",
        }
        if validated_pattern is not None:
            res["test_pattern"] = validated_pattern
        return res
    combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
    summary_match = _UNITTEST_SUMMARY_RE.search(combined)
    ran = int(summary_match.group(1)) if summary_match else None
    elapsed = summary_match.group(2) if summary_match else None
    ok = proc.returncode == 0 and ran is not None and ran > 0
    if not ok and ran == 0 and proc.returncode == 0:
        tail = "unittest discovered 0 tests"
    elif not ok:
        tail = "\n".join(combined.splitlines()[-8:])
    else:
        tail = ""
    res = {
        "status": "PASS" if ok else "FAIL",
        "returncode": proc.returncode,
        "tests_ran": ran,
        "elapsed": elapsed,
        "failure_tail": tail,
    }
    if validated_pattern is not None:
        res["test_pattern"] = validated_pattern
    return res


def verify_core(root, *, portable=False, check_bridges=False, check_diff=False,
                allow_locked_job=False, skip_tests=False, test_runner=None,
                base_ref=None, test_pattern=None):
    """Unified fail-fast verification gate: lint -> validate (V0.1 & V0.2) -> doctor -> unittest."""
    started = time.perf_counter()
    validated_pattern = _validate_test_pattern(test_pattern)
    if skip_tests and validated_pattern is not None:
        raise ValueError("--skip-tests cannot be combined with --test-pattern")
    root_path = Path(root).resolve(strict=True)
    stages = {}
    if skip_tests:
        verification_scope = "PARTIAL_SKIP_TESTS"
    elif validated_pattern is not None:
        verification_scope = "TARGETED_SUBSET"
    else:
        verification_scope = "FULL"

    def finish(status, failed_stage=None):
        skipped_stages = [
            stage_name
            for stage_name, stage_data in stages.items()
            if isinstance(stage_data, dict) and stage_data.get("status") == "SKIP"
        ]
        payload = {
            "status": status,
            "mode": "portable" if portable else "full",
            "verification_scope": verification_scope,
            "tests_skipped": bool(skip_tests),
            "skipped_stages": skipped_stages,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            "failed_stage": failed_stage,
            "stages": stages,
        }
        if validated_pattern is not None:
            payload["test_pattern"] = validated_pattern
        if verification_scope == "PARTIAL_SKIP_TESTS":
            payload["partial_verification_warning"] = (
                "Partial verification (PARTIAL_SKIP_TESTS): unittest stage was skipped; "
                "do not use for release or export certification."
            )
        elif verification_scope == "TARGETED_SUBSET":
            payload["partial_verification_warning"] = (
                f"Partial verification (TARGETED_SUBSET: {validated_pattern!r}): only matching tests ran; "
                "run full verify-core without --test-pattern before release or export certification."
            )
        return payload

    lint_report = lint(
        root_path,
        check_bridges=check_bridges,
        check_diff=check_diff,
        allow_locked_job=allow_locked_job,
        portable=portable,
        base_ref=base_ref,
    )
    stages["lint"] = {
        "status": lint_report["status"],
        "elapsed_ms": lint_report["elapsed_ms"],
        "checks": {item["id"]: item["status"] for item in lint_report["checks"]},
        "skipped_checks": [item["id"] for item in lint_report["checks"] if item["status"] == "SKIP"],
        "errors": list(lint_report["errors"]),
        "warnings": list(lint_report["warnings"]),
    }
    if lint_report["status"] != "PASS":
        return finish("FAIL", "lint")

    try:
        layout = detect_layout(root_path)
        inventory(root_path, include_local=not portable)
        if layout.mode == "oss":
            oss_counts = catalog.validate_oss(root_path)
            stages["validate"] = {
                "status": "PASS",
                "v01_canonical": oss_counts["canonical"],
                "v02_active": oss_counts["active"],
                "v02_cold_archive": oss_counts["cold_archive"],
            }
        else:
            validator = catalog.validate_portable if portable else catalog.validate
            v1_counts = validator(root_path, catalog.REGISTRY)
            v2_counts = validator(root_path, catalog.REGISTRY_V2)
            stages["validate"] = {
                "status": "PASS",
                "v01_canonical": v1_counts["canonical"],
                "v02_active": v2_counts["active"],
                "v02_cold_archive": v2_counts["cold_archive"],
            }
    except (OSError, ValueError, KeyError) as exc:
        stages["validate"] = {"status": "FAIL", "error": str(exc)}
        return finish("FAIL", "validate")

    doc_report = run_doctor(root_path, portable=portable, _precomputed_lint=lint_report)
    stages["doctor"] = {
        "status": doc_report["status"],
        "catalog_mode": doc_report["catalog_mode"],
        "detected_host": doc_report["detected_host"],
        "detected_host_source": doc_report["detected_host_source"],
        "qa_selected": doc_report["qa_fallback"]["selected"],
        "qa_provenance": doc_report["qa_fallback"]["provenance"],
        "qa_evidence_status": doc_report["qa_fallback"].get("evidence_status"),
    }
    if doc_report["status"] != "PASS":
        return finish("FAIL", "doctor")

    if skip_tests:
        stages["unittest"] = {"status": "SKIP", "note": "--skip-tests passed"}
        return finish("PASS")

    runner = test_runner or _default_test_runner
    if runner is _default_test_runner or validated_pattern is not None:
        test_res = runner(root_path, portable=portable, test_pattern=validated_pattern)
    else:
        test_res = runner(root_path, portable=portable)
    stages["unittest"] = test_res
    if not isinstance(test_res, dict) or test_res.get("status") != "PASS":
        return finish("FAIL", "unittest")
    return finish("PASS")

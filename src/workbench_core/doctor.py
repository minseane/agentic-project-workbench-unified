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
INCIDENT_CLASSES = frozenset({
    "CLASS_0_BOOTSTRAP_ENV",
    "CLASS_1_FILE_WORKSPACE_LEASE",
    "CLASS_2_TOOL_RUNTIME",
    "CLASS_3_WORKFLOW_GATE_STATE",
    "CLASS_4_CORE_BUG",
})
RESOLUTION_AUTHORITIES = frozenset({
    "LOCAL_AUTO_SAFE",
    "LOCAL_OWNER_ACTION",
    "UPSTREAM_BUG",
})
_UNSAFE_TEST_PATTERN_CHARS = frozenset("/\\\x00\r\n")
_PY_VER_RE = re.compile(r"^\s*(\d+)\.(\d+)")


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
    prunable_worktrees = []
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
                    work_unreadable = True
                    unreadable_work_files.append(name)
                    wdata = None
                if not work_unreadable:
                    schema_ok = (
                        isinstance(wdata, dict)
                        and set(wdata) == {"project_id", "work", "claims", "links", "events"}
                        and wdata.get("project_id") == name
                        and all(isinstance(wdata[k], list) for k in ("work", "claims", "events"))
                        and isinstance(wdata["links"], dict)
                    )
                    proj_active = set()
                    review_task_ids = set()
                    proj_expired = []
                    if schema_ok:
                        for wid_k, lid_v in wdata["links"].items():
                            if not isinstance(wid_k, str) or not wid_k.strip() or not isinstance(lid_v, str) or not lid_v.strip():
                                schema_ok = False
                                break
                    if schema_ok:
                        for wrow in wdata["work"]:
                            if not isinstance(wrow, dict):
                                schema_ok = False
                                break
                            wid = wrow.get("package_id") or wrow.get("task_id")
                            wstate = wrow.get("state")
                            if not isinstance(wid, str) or not wid.strip() or not isinstance(wstate, str) or not wstate.strip():
                                schema_ok = False
                                break
                            if wstate in {"CLAIMED", "IN_PROGRESS", "REVIEW", "ACCEPTED"}:
                                proj_active.add(wid)
                            if wstate == "REVIEW":
                                review_task_ids.add(wid)
                    if schema_ok:
                        retained_review_leases = {
                            lid
                            for wid, lid in wdata["links"].items()
                            if wid in review_task_ids
                        }
                        for lrow in wdata["claims"]:
                            if not isinstance(lrow, dict):
                                schema_ok = False
                                break
                            exp = lrow.get("expires_at")
                            lid = lrow.get("lease_id")
                            lpaths = lrow.get("paths")
                            if (
                                not isinstance(lid, str)
                                or not lid.strip()
                                or not isinstance(exp, (int, float))
                                or isinstance(exp, bool)
                                or not isinstance(lpaths, list)
                                or not all(isinstance(p, str) for p in lpaths)
                            ):
                                schema_ok = False
                                break
                            if exp <= now and lid not in retained_review_leases:
                                proj_expired.append({
                                    "project_id": name,
                                    "lease_id": lid,
                                    "owner": lrow.get("owner"),
                                    "paths": list(lpaths),
                                    "expired_seconds_ago": max(0, int(now - exp)),
                                })
                    if not schema_ok:
                        work_unreadable = True
                        unreadable_work_files.append(name)
                    else:
                        active_task_ids.update(proj_active)
                        expired_leases.extend(proj_expired)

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
                main_norm = os.path.normcase(os.path.realpath(str(root_path)))
                cur_wt = None
                cur_prunable = False
                for line in proc.stdout.splitlines() + [""]:
                    if line.startswith("worktree "):
                        cur_wt = line[len("worktree "):].strip()
                        cur_prunable = False
                    elif line.startswith("prunable"):
                        cur_prunable = True
                    elif not line.strip() and cur_wt is not None:
                        if os.path.normcase(os.path.realpath(cur_wt)) != main_norm:
                            secondary_worktrees.append(cur_wt)
                            if cur_prunable:
                                prunable_worktrees.append(cur_wt)
                        cur_wt = None
                        cur_prunable = False
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    return {
        "dangling_staging_dirs": dangling_staging,
        "expired_leases": expired_leases,
        "secondary_worktrees": secondary_worktrees,
        "prunable_worktrees": prunable_worktrees,
        "cold_cache_branches": cold_cache_branches,
        "unreadable_work_files": unreadable_work_files,
        "issues_found": len(dangling_staging) + len(expired_leases) + len(secondary_worktrees) + len(unreadable_work_files),
    }


def _parse_python_major_minor(raw_version):
    if not isinstance(raw_version, str):
        return None
    m = _PY_VER_RE.match(raw_version)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def classify_doctor_incidents(report, *, layout_mode=None):
    """Pure read-only classifier turning doctor findings into 5-Class incidents & actionable recovery guidance."""
    if not isinstance(report, dict):
        raise ValueError("doctor report must be a dict")
    mode = layout_mode or report.get("layout") or "oss"
    cli_entry = "python -B wb.py" if mode == "oss" else "python -B -m workbench_core"
    incidents = []

    def _add(incident_id, incident_class, severity, resolution_authority, summary, root_cause_hint, recommended_recovery):
        incidents.append({
            "incident_id": incident_id,
            "incident_class": incident_class,
            "severity": severity,
            "resolution_authority": resolution_authority,
            "summary": summary,
            "root_cause_hint": root_cause_hint,
            "recommended_recovery": recommended_recovery,
            "preserves_progress": True,
        })

    py_ver = report.get("python_version")
    py_mm = _parse_python_major_minor(py_ver)
    if py_mm is not None and py_mm < (3, 11):
        _add(
            "INC_PY_UNSUPPORTED",
            "CLASS_0_BOOTSTRAP_ENV",
            "ERROR",
            "LOCAL_OWNER_ACTION",
            f"Unsupported Python runtime {py_ver!r}; ArborGraft requires Python 3.11-3.15.",
            "Active interpreter is older than Python 3.11 (missing tomllib/stdlib requirements).",
            [
                "Install or activate Python 3.11-3.15 in this shell.",
                f"Re-run `{cli_entry} --json doctor` to confirm environment readiness.",
            ],
        )

    for idx, pw in enumerate(report.get("path_warnings") or [], start=1):
        if isinstance(pw, str) and pw.strip():
            _add(
                f"INC_PATH_WARN_{idx}",
                "CLASS_0_BOOTSTRAP_ENV",
                "WARN",
                "LOCAL_OWNER_ACTION",
                pw.strip(),
                "Deep Windows repository path approaches MAX_PATH (260 chars).",
                [
                    "Move or clone the workspace closer to drive root (e.g., C:/work/arborgraft) or enable Windows LongPathsEnabled.",
                ],
            )

    lint_block = report.get("lint") if isinstance(report.get("lint"), dict) else {}
    lint_errors = [e for e in (lint_block.get("errors") or []) if isinstance(e, str) and e.strip()]
    if lint_errors:
        core_bug_prefixes = ("INTERNAL_ERROR:", "SCHEMA_ENGINE_ERROR:", "CORRUPT_CORE_ENGINE:")
        hygiene_prefixes = ("L08", "SECRET_LEAK", "HOME_PATH_LEAK", "TRACKED_LOCAL_ONLY_FILE", "SYMLINK")
        registry_prefixes = ("L03", "REGISTRY_")
        projection_prefixes = ("L06", "PROJECTION_")
        grouped = {
            "core_bug": [],
            "hygiene": [],
            "registry": [],
            "projection": [],
            "other": [],
        }
        for err in lint_errors:
            lead = err.lstrip()
            lead_u = lead.upper()
            if lead.startswith(core_bug_prefixes):
                grouped["core_bug"].append(err)
            elif lead_u.startswith(hygiene_prefixes):
                grouped["hygiene"].append(err)
            elif lead_u.startswith(registry_prefixes):
                grouped["registry"].append(err)
            elif lead_u.startswith(projection_prefixes):
                grouped["projection"].append(err)
            else:
                grouped["other"].append(err)

        if grouped["hygiene"]:
            _add(
                "INC_LINT_HYGIENE",
                "CLASS_1_FILE_WORKSPACE_LEASE",
                "ERROR",
                "LOCAL_OWNER_ACTION",
                f"Hygiene/portability lint reported {len(grouped['hygiene'])} error(s); first: {grouped['hygiene'][0]}",
                "Machine-local *.local.json, secret/home path leak, or symlink detected in tracked files.",
                [
                    "Remove machine-local *.local.json files, secrets, or symlinks from tracked paths without deleting user workspaces.",
                    f"Re-run `{cli_entry} --json verify-core --portable` to confirm clean state.",
                ],
            )
        if grouped["registry"]:
            rebuild_cmd = (
                f"`{cli_entry} --json build-registry`"
                if mode == "oss"
                else f"`{cli_entry} --json build-registry --job <JOB> --gate <GATE>`"
            )
            _add(
                "INC_LINT_REGISTRY",
                "CLASS_3_WORKFLOW_GATE_STATE",
                "ERROR",
                "LOCAL_OWNER_ACTION",
                f"Registry invariant lint reported {len(grouped['registry'])} error(s); first: {grouped['registry'][0]}",
                "Skill registry index or routing rule invariants drifted from source skill files.",
                [
                    f"Rebuild the skill registry cleanly via {rebuild_cmd} after verifying source skill files.",
                    f"Re-run `{cli_entry} --json doctor` to verify zero remaining lint errors.",
                ],
            )
        if grouped["projection"]:
            _add(
                "INC_LINT_PROJECTION",
                "CLASS_3_WORKFLOW_GATE_STATE",
                "ERROR",
                "LOCAL_OWNER_ACTION",
                f"ADE bridge/projection lint reported {len(grouped['projection'])} error(s); first: {grouped['projection'][0]}",
                "Derived onboarding or ADE bridge projection hash drifted from its canonical source doc.",
                [
                    "Refresh derived onboarding/ADE projections so their source SHA-256 header matches the canonical doc.",
                    f"Re-run `{cli_entry} --json doctor` to verify zero remaining lint errors.",
                ],
            )
        if grouped["other"]:
            _add(
                "INC_LINT_ERRORS",
                "CLASS_3_WORKFLOW_GATE_STATE",
                "ERROR",
                "LOCAL_OWNER_ACTION",
                f"Repository linter reported {len(grouped['other'])} error(s); first: {grouped['other'][0]}",
                "Local tracked config, doc sync, or surface contract drifted from linter rules.",
                [
                    f"Inspect the {len(grouped['other'])} lint error(s) in `lint.errors` and resolve the root contract mismatch.",
                    f"Re-run `{cli_entry} --json verify-core --portable` once fixed.",
                ],
            )
        if grouped["core_bug"]:
            _add(
                "INC_CORE_ENGINE_ERROR",
                "CLASS_4_CORE_BUG",
                "ERROR",
                "UPSTREAM_BUG",
                f"Core engine invariant failure ({len(grouped['core_bug'])} hit(s)); first: {grouped['core_bug'][0]}",
                "Unexpected internal workbench_core or schema defect outside local workspace state.",
                [
                    "Stop further mutations to preserve workspace state and checkpoints.",
                    "Export a Sanitized Bug Report (strip private project names, local paths, and secrets) with `doctor --json` output for upstream triage.",
                ],
            )

    rt_err = report.get("runtime_profiles_error")
    if isinstance(rt_err, str) and rt_err.strip():
        _add(
            "INC_RUNTIME_PROFILES_INVALID",
            "CLASS_1_FILE_WORKSPACE_LEASE",
            "ERROR",
            "LOCAL_OWNER_ACTION",
            f"Runtime profiles config could not be loaded: {rt_err.strip()}",
            "Tracked runtime_profiles.json or local runtime_profiles.local.json contains invalid JSON or schema.",
            [
                "Inspect `config/runtime_profiles.local.json` (or `runtime_profiles.json`) and fix or move the broken local override aside.",
                f"Re-run `{cli_entry} --json doctor` to verify runtime detection recovers.",
            ],
        )

    hyg = report.get("workspace_hygiene") if isinstance(report.get("workspace_hygiene"), dict) else None
    if hyg is not None:
        exp_leases = hyg.get("expired_leases") or []
        if exp_leases:
            projs = sorted({str(row.get("project_id", "")) for row in exp_leases if isinstance(row, dict) and row.get("project_id")})
            _add(
                "INC_EXPIRED_LEASES",
                "CLASS_1_FILE_WORKSPACE_LEASE",
                "WARN",
                "LOCAL_AUTO_SAFE",
                f"Found {len(exp_leases)} expired FileLease(s) across project(s): {', '.join(projs) or 'unknown'}.",
                "An interrupted worker or session exited before releasing its task lease.",
                [
                    "Check active subagents/CLIs first (`RESUME FIRST — RE-DISPATCH LAST`); resume unfinished sessions if alive.",
                    "Reclaim expired leases automatically on the next safe TaskStore operation or inspect `tasks/WORK.json`.",
                ],
            )
        dangling = hyg.get("dangling_staging_dirs") or []
        if dangling:
            projs = sorted({str(row.get("project_id", "")) for row in dangling if isinstance(row, dict) and row.get("project_id")})
            _add(
                "INC_DANGLING_STAGING",
                "CLASS_1_FILE_WORKSPACE_LEASE",
                "WARN",
                "LOCAL_AUTO_SAFE",
                f"Found {len(dangling)} dangling staging directory(ies) across project(s): {', '.join(projs) or 'unknown'}.",
                "A prior task left staging files after completion, interruption, or crash.",
                [
                    "Run `TaskStore.recover_accepted()` / reconcile accepted outputs first so zero valid work is lost.",
                    "Archive or prune only verified obsolete staging directories after checking `tasks/WORK.json`.",
                ],
            )
        unreadable = hyg.get("unreadable_work_files") or []
        if unreadable:
            _add(
                "INC_UNREADABLE_WORK_JSON",
                "CLASS_3_WORKFLOW_GATE_STATE",
                "ERROR",
                "LOCAL_OWNER_ACTION",
                f"Unreadable or symlinked `tasks/WORK.json` in project(s): {', '.join(str(x) for x in unreadable)}.",
                "Task state JSON is corrupted, truncated, or replaced by a symlink/junction.",
                [
                    "Do not overwrite `tasks/WORK.json` blindly; inspect the file and restore from the latest checkpoint or backup.",
                    f"Re-run `{cli_entry} --json doctor --check-workspaces` after restoration.",
                ],
            )
        prunable_wt = hyg.get("prunable_worktrees") or []
        if prunable_wt:
            _add(
                "INC_PRUNABLE_WORKTREES",
                "CLASS_1_FILE_WORKSPACE_LEASE",
                "WARN",
                "LOCAL_OWNER_ACTION",
                f"Detected {len(prunable_wt)} prunable stale git worktree(s).",
                "A secondary git worktree directory was removed or orphaned.",
                [
                    "Run `git worktree list` and `git worktree prune` after confirming no uncommitted work remains.",
                ],
            )

    qa_fb = report.get("qa_fallback") if isinstance(report.get("qa_fallback"), dict) else {}
    if qa_fb.get("evidence_status") == "RUNTIME_PROFILES_UNREADABLE":
        pass
    elif (
        qa_fb.get("provenance") == "MANUAL_FRESH_CONTEXT_REQUIRED"
        or qa_fb.get("mode") == "MANUAL_REVIEW_FALLBACK"
    ):
        _add(
            "INC_QA_RUNTIME_MANUAL_FALLBACK",
            "CLASS_2_TOOL_RUNTIME",
            "INFO",
            "LOCAL_AUTO_SAFE",
            "No independent read-only CLI or host subagent was auto-detected; Blind QA falls back to manual fresh-session review.",
            "External read-only CLIs are absent/unconfigured and active IDE host was not identified.",
            [
                "Run Tier 0 `verify-core` locally, then use a fresh chat session with a compact diff pack for Blind QA (or pass `--host <ade>`).",
            ],
        )

    auto_n = sum(1 for item in incidents if item["resolution_authority"] == "LOCAL_AUTO_SAFE")
    owner_n = sum(1 for item in incidents if item["resolution_authority"] == "LOCAL_OWNER_ACTION")
    upstream_n = sum(1 for item in incidents if item["resolution_authority"] == "UPSTREAM_BUG")
    if upstream_n > 0:
        rec_mode = "STOP_AND_REPORT_UPSTREAM"
    elif owner_n > 0:
        rec_mode = "OWNER_DECISION_NEEDED"
    elif auto_n > 0:
        rec_mode = "AUTO_RESOLVE_FIRST"
    else:
        rec_mode = "HEALTHY"

    return incidents, {
        "total_incidents": len(incidents),
        "auto_resolvable_count": auto_n,
        "owner_action_count": owner_n,
        "upstream_bug_count": upstream_n,
        "preserves_progress": True,
        "recommended_mode": rec_mode,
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
    detected_host, detected_host_source = resolve_host(None)
    exe_key = "executable_nt" if target_os == "nt" else "executable_posix"
    ade_clis = {}
    runtime_profiles_error = None
    try:
        profiles = load_runtime_profiles(root_path, include_local=include_local).get("runtimes", {})
        for runtime_id, cfg in sorted(profiles.items()):
            exe = cfg.get(exe_key) or runtime_id
            resolved = finder(exe)
            ade_clis[runtime_id] = {
                "executable": exe,
                "installed": bool(resolved),
            }
        qa_fallback = resolve_qa_runtime(
            root_path,
            which_fn=finder,
            os_name=target_os,
            include_local=include_local,
            active_host=detected_host,
            active_host_source=detected_host_source,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        runtime_profiles_error = str(exc)
        qa_fallback = {
            "selected": "manual-fresh-session-review",
            "executable": None,
            "provenance": "MANUAL_FRESH_CONTEXT_REQUIRED",
            "mode": "MANUAL_REVIEW_FALLBACK",
            "evidence_status": "RUNTIME_PROFILES_UNREADABLE",
            "active_host": detected_host,
            "attempted": [],
            "error": runtime_profiles_error,
        }
    evo_report = evolution_status(root_path, layout=layout, portable=portable)
    path_warnings = []
    if target_os == "nt" and len(str(root_path)) > 120:
        path_warnings.append(
            f"repository path length ({len(str(root_path))}) exceeds 120 chars on Windows; "
            "clone closer to drive root to avoid MAX_PATH (260) issues"
        )
    overall_status = "FAIL" if (lint_report["status"] != "PASS" or runtime_profiles_error is not None) else "PASS"
    report = {
        "status": overall_status,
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
    if runtime_profiles_error is not None:
        report["runtime_profiles_error"] = runtime_profiles_error
    if check_workspaces:
        report["workspace_hygiene"] = _inspect_workspaces_hygiene(root_path, layout, raw_root=Path(root))
    if check_update:
        report["update_check"] = check_upstream_update(root_path, fetch_fn=update_fetch_fn)
    incidents, recovery_summary = classify_doctor_incidents(report, layout_mode=layout.mode)
    report["incidents"] = incidents
    report["recovery_summary"] = recovery_summary
    if any(item.get("severity") == "ERROR" for item in incidents):
        report["status"] = "FAIL"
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

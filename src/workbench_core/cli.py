"""Offline CLI for registry, routing, preparation and evidence."""
import argparse
from base64 import b64encode
from dataclasses import asdict
import json
import os
import re
from pathlib import Path
from pprint import pprint
import stat
import sys
import unittest

from . import catalog
from .checkpoints import CheckpointStore
from .doctor import run_doctor, verify_core
from .evolution import (
    evaluate_skill_ablation,
    evolution_diff,
    evolution_record,
    evolution_status,
    evolution_toggle,
)
from .host import adapter, inventory, resolve_host
from .layout import detect_layout, discover_repo_root
from .ledger import CODES, Ledger
from .linter import lint
from .loader import load
from .models import Job
from .orchestration import TRANSITIONS, FileEvidence, Task, TaskStore, WorkPackage
from .projects import (
    FACTORY, PROJECTS, PROJECT_TYPES, REGISTRY, VALID_W5_SUBLOOP_MODES, ProjectFactory, ProjectManifest,
    _validate_comm_mode, bootstrap_job_contract, branch_relative, confined,
    evidence_path, file_hash, slug, validate_project_slug, workspace_lock,
)
from .paths import (
    atomic_replace_with_retry, digest, json_bytes, read_json, relative, stable_read, strict_json_loads, within,
)
from .router import route
from .skills_sync import list_curated_sources, sync_curated_source
from .sync_capabilities import sync_capabilities
from .web_bridge import ALLOWED_WEB_PROVIDERS, ingest_return, pack_context
from .workflow import prepare, verify_outputs

ROOT = discover_repo_root(__file__)
LAYOUT = detect_layout(ROOT)
HOSTS = ("antigravity", "claude-code", "codex", "opencode", "vscode", "cursor", "chatgpt")
QA_RUNS = LAYOUT.qa_runs_dir
CATALOG_ROOT = LAYOUT.local_catalog_dir
APPROVED_LOAD_ROOTS = (
    [f"{LAYOUT.skills_dir}/core", f"{LAYOUT.skills_dir}/third-party", CATALOG_ROOT]
    if LAYOUT.mode == "oss"
    else [CATALOG_ROOT, f"{LAYOUT.skills_dir}/third_party"]
)

def _scope(path, directory, suffix):
    rel = relative(path).as_posix()
    if rel == directory or not within(rel, [directory]) or not rel.endswith(suffix):
        raise ValueError(f"expected a {suffix} file under {directory}")
    return rel

def _registry_path(path):
    return _scope(path, LAYOUT.registry_dir, ".json")

def _index(path):
    value = read_json(ROOT, path)
    if value.get("schema_version") not in {1, 2} or value["exclusions"] != catalog.retired(ROOT):
        raise ValueError("index schema or exclusion list differs from source")
    return value


def _routing_context():
    mech_path = catalog.MECHANISMS if LAYOUT.mode == "core" else catalog.OSS_MECHANISMS
    mechanisms = (
        read_json(ROOT, mech_path)
        if (ROOT / mech_path).is_file()
        else None
    )
    valid_scopes = (
        catalog.valid_project_scopes(ROOT, include_local=True)
        if ((ROOT / LAYOUT.branch_registry_path).is_file()
            or (ROOT / LAYOUT.local_branch_registry_path).is_file())
        else None
    )
    scope_aliases_path = f"{LAYOUT.config_dir}/scope_aliases.json"
    scope_aliases = (
        read_json(ROOT, scope_aliases_path).get("aliases")
        if (ROOT / scope_aliases_path).is_file()
        else None
    )
    return {
        "mechanisms": mechanisms,
        "valid_scopes": valid_scopes,
        "scope_aliases": scope_aliases,
        "root": ROOT,
    }

def _bind_selection(item, original):
    if LAYOUT.mode == "oss":
        stable_read(ROOT, item["path"], item["sha256"])
        return
    if item.get("partition") == "third-party":
        from .loader import _core_third_party_reference_hashes
        rel_path = relative(item["path"])
        parts = rel_path.parts
        if (
            len(parts) != 5
            or parts[0] != "02_SKILL_LIBRARY"
            or parts[1] != "third_party"
            or parts[3] != item["id"]
            or parts[4] != "SKILL.md"
        ):
            raise ValueError(f"selection path is not a canonical third-party skill: {item['id']}")
        tp_hashes = _core_third_party_reference_hashes(ROOT)
        manifest_sha = tp_hashes.get(rel_path.as_posix())
        if not manifest_sha or manifest_sha != str(item["sha256"]).lower():
            raise ValueError(f"selection path/hash differs from third-party manifest: {item['id']}")
        stable_read(ROOT, rel_path.as_posix(), manifest_sha)
        return
    rel = relative(item["path"]).relative_to(CATALOG_ROOT).as_posix()
    expected = f"{item['partition']}/skills/{item['id']}/SKILL.md"
    if rel != expected or original.get(rel) != item["sha256"]:
        raise ValueError(f"selection path/hash differs from original manifest: {item['id']}")

def _selection(index, skill_id, host):
    selected = route(index, skill_id, host=host, root=ROOT)
    item = selected["primary"]
    if not item or item["id"].casefold() != skill_id.casefold():
        raise ValueError(f"Skill unavailable for load: {skill_id} ({selected['status']})")
    original = None if LAYOUT.mode == "oss" else catalog.sums(ROOT, catalog.SUMS)
    _bind_selection(item, original)
    return item

def _is_stage3_receipt_path(rel, layout):
    """Return True iff rel resides under <qa_runs_dir>/<project_id>/stage3/... (writable Stage 3 receipt dir)."""
    if not within(rel, [layout.qa_runs_dir]):
        return False
    rel_parts = relative(rel).parts
    qa_runs_len = len(relative(layout.qa_runs_dir).parts)
    sub_parts = rel_parts[qa_runs_len:]
    return len(sub_parts) >= 2 and sub_parts[1].casefold() == "stage3"


def _job(path):
    layout = detect_layout(ROOT)
    qa_dir = layout.qa_dir
    rel = _scope(path, qa_dir, ".json")
    if _is_stage3_receipt_path(rel, layout):
        raise ValueError("JOB contract must not reside inside writable stage3 directory")
    if not re.fullmatch(r"(?i)job(?:[-_][a-z0-9_.-]+)?\.json", Path(rel).name):
        raise ValueError(f"JOB contract must be stored under {qa_dir} with a JOB*.json filename")
    confined(ROOT, rel)
    raw_bytes, _ = stable_read(ROOT, rel)
    value = Job.from_dict(strict_json_loads(raw_bytes.decode("utf-8-sig")))
    if not value.allows(rel):
        raise ValueError("JOB must allow reading its own contract")
    return value

def _mapping(values, *, many=False):
    result = {}
    for value in values:
        key, sep, item = value.partition("=")
        if not sep or not key or not item:
            raise ValueError("expected ID=value")
        if many:
            result.setdefault(key, []).append(item)
        elif key in result:
            raise ValueError(f"duplicate ID: {key}")
        else:
            result[key] = item
    return result

def _public(value, *, include_bytes=True):
    if isinstance(value, bytes):
        return {"encoding":"base64","data":b64encode(value).decode("ascii")}
    if isinstance(value, list):
        return [_public(item, include_bytes=include_bytes) for item in value]
    if isinstance(value, dict):
        return {key:_public(item, include_bytes=include_bytes) for key, item in value.items()
                if include_bytes or key != "bytes"}
    return value

def _add_routes(parser):
    parser.add_argument("query")
    parser.add_argument("--host", choices=HOSTS, default=None)
    parser.add_argument("--secondary", action="store_true", help="Restrict lexical search to Secondary")
    parser.add_argument("--project-scope", help="Filter routing to a registered project scope or CORE/GENERAL")
    parser.add_argument("--include-cold", action="store_true", help="Include COLD_ARCHIVE skills in lexical search")
    parser.add_argument("--support", action="append", default=[], metavar="ID=REASON")

def _add_evidence(parser):
    parser.add_argument("--ledger", metavar="PATH")
    parser.add_argument("--receipt", metavar="PATH")
    parser.add_argument("--gate", help="Approved JOB gate for receipt and ledger writes")

def _require_write_args(sub):
    sub.add_argument("--job", required=True)
    sub.add_argument("--gate", required=True)


def _add_project_commands(commands):
    project = commands.add_parser("project").add_subparsers(dest="action", required=True)
    for action in ("list", "validate", "status"):
        sub = project.add_parser(action)
        if action != "list":
            sub.add_argument("project_id")
        else:
            sub.add_argument("--portable", action="store_true",
                             help="List tracked seed projects only (ignore git-ignored .local.json)")
        if action == "validate":
            sub.add_argument("--check-pdp", action="store_true",
                             help="Verify optional _project/pdp.json pin against presets_manifest.json and preset SHA-256")
            sub.add_argument("--check-ready", action="store_true",
                             help="Verify Stage 3 READY contract (--check-pdp, gate2_ready == APPROVED, and updated _project/state.md)")
            sub.add_argument("--check-plan-lock", action="store_true",
                             help="Verify W2 Plan Red-Team Gate receipt and locked plan SHA-256")
        sub.add_argument("--job", required=True)
    ready_cmd = project.add_parser("ready")
    ready_cmd.add_argument("project_id")
    ready_cmd.add_argument("--job", required=True)
    ready_cmd.add_argument("--approve-gate2", action="store_true",
                           help="Explicit Gate 2 confirmation required for atomic Stage 3 readiness")
    ready_cmd.add_argument("--summary", help="Optional Stage 3 state summary to append before ready check")
    ready_cmd.add_argument("--limitations", help="Optional accepted tool/capability limitations -> READY_WITH_LIMITATIONS")
    ready_cmd.add_argument("--receipt", help="Optional Stage 3 receipt path under <qa_runs_dir>/<project_id>/stage3/*.json")
    lock_plan_cmd = project.add_parser("lock-plan")
    lock_plan_cmd.add_argument("project_id")
    _require_write_args(lock_plan_cmd)
    lock_plan_cmd.add_argument("--plan", required=True, help="Branch-relative plan path (e.g. docs/plan.md)")
    lock_plan_cmd.add_argument("--draft-sha", required=True, help="SHA-256 of pre-critique plan draft")
    lock_plan_cmd.add_argument("--critic-provenance", required=True,
                               choices=("CROSS_MODEL", "FRESH_CONTEXT_SAME_HOST"))
    lock_plan_cmd.add_argument("--critic-model", required=True)
    lock_plan_cmd.add_argument("--critical-findings", type=int, required=True)
    lock_plan_cmd.add_argument("--resolution", action="append", default=[],
                               help="Resolution recorded for each critical critic finding")
    lock_plan_cmd.add_argument("--plan-wave", type=int, choices=(1, 2), default=1)
    lock_plan_cmd.add_argument("--approve-plan", action="store_true",
                               help="Explicit user approval locking W2 plan before W3 build")
    create = project.add_parser("create")
    create.add_argument("project_id")
    create.add_argument("--type", dest="project_type", choices=PROJECT_TYPES, required=True)
    for field in ("name", "objective", "owner", "integrator"):
        create.add_argument(f"--{field}", required=True)
    create.add_argument("--memory-ref")
    create.add_argument("--pdp", help="Optional deep PDP preset ID to pin in _project/pdp.json")
    create.add_argument(
        "--mixin",
        action="append",
        default=[],
        help="Optional cross-preset capability mixin '<preset>:<primitive>' (max 2, non-self)",
    )
    create.add_argument(
        "--comm-mode",
        help="Optional per-project communication mode ('off' or 'tech=<vibe|balanced|expert>, domain=<newcomer|familiar|expert>')",
    )
    create.add_argument("--track-registry", action="store_true",
                        help="Opt in to register this project in the tracked seed registry instead of git-ignored .local.json")
    create.add_argument("--job")
    create.add_argument("--gate")
    create.add_argument("--bootstrap", action="store_true",
                        help="Bootstrap initial project workspace and JOB contract after Gate 1 approval")
    create.add_argument("--approve-gate1", action="store_true",
                        help="Explicit Gate 1 confirmation required for --bootstrap")
    create.add_argument("--bootstrap-job-out",
                        help="Optional relative path under QA runs dir for the generated initial JOB*.json")
    lifecycle = project.add_parser("set-status")
    lifecycle.add_argument("project_id")
    lifecycle.add_argument("--to", choices=("ACTIVE", "SUSPENDED", "ARCHIVED"), required=True)
    lifecycle.add_argument("--actor", required=True)
    _require_write_args(lifecycle)
    reopen_cmd = project.add_parser("reopen")
    reopen_cmd.add_argument("project_id")
    reopen_cmd.add_argument(
        "--mode",
        choices=VALID_W5_SUBLOOP_MODES,
        default="mini_loop",
        help="W5 3-level lifecycle mode: micro_fix | mini_loop | sub_w1_recon | sub_w4_audit | full_v2_upgrade",
    )
    reopen_cmd.add_argument("--target-deliverable", default="deliverables/v2")
    reopen_cmd.add_argument("--recon-path", default="research/w5_delta_recon.md")
    reopen_cmd.add_argument("--freeze-deliverable", action="append", default=[])
    reopen_cmd.add_argument("--close", action="store_true", help="Close active W5 subloop while keeping deliverables frozen")
    reopen_cmd.add_argument("--abort", action="store_true", help="Explicitly abort an unfinished full_v2_upgrade subloop")
    reopen_cmd.add_argument(
        "--verify-receipt",
        help="Optional verify-core JSON receipt path validated fail-closed as FULL when closing",
    )
    _require_write_args(reopen_cmd)

    task = commands.add_parser("task").add_subparsers(dest="action", required=True)
    for action in ("list", "add", "ready", "transition", "integrate", "recover"):
        sub = task.add_parser(action)
        sub.add_argument("--project", dest="project_id", required=True)
        if action in {"list", "ready"}:
            sub.add_argument("--job", required=True)
        if action in {"add", "transition", "integrate", "recover"}:
            sub.add_argument("--task", dest="task_id", required=True)
            _require_write_args(sub)
        if action == "add":
            sub.add_argument("--package", help="Create a work package under --task")
            for field in ("objective", "owner", "integrator"):
                sub.add_argument(f"--{field}", required=True)
            sub.add_argument("--risk", choices=("low", "medium", "high", "critical"), default="low")
            for field in ("depends-on", "read", "write", "approval-gate"):
                sub.add_argument(f"--{field}", action="append", default=[])
            sub.add_argument("--accept", action="append", required=True)
            sub.add_argument("--require-plan-lock", action="store_true",
                             help="Enforce W2 Plan Lock verification before adding W3 build work")
        if action == "transition":
            sub.add_argument("--to", choices=sorted(set(TRANSITIONS) - {"INTEGRATED"}), required=True)
            sub.add_argument("--actor", required=True)
            sub.add_argument("--evidence", action="append", default=[], metavar="PATH")
            sub.add_argument("--lease-seconds", type=int, default=3600)
            sub.add_argument("--require-plan-lock", action="store_true",
                             help="Enforce W2 Plan Lock verification before transitioning W3 build work")
        if action == "integrate":
            sub.add_argument("--actor", required=True)
            sub.add_argument("--promote", action="append", default=[], metavar="SOURCE=DESTINATION")
        if action == "recover":
            sub.add_argument("--to", choices=("REJECTED", "CANCELLED"), required=True)
            sub.add_argument("--reason", required=True)
            sub.add_argument("--actor", required=True)

    checkpoint = commands.add_parser("checkpoint").add_subparsers(dest="action", required=True)
    for action in ("create", "resume"):
        sub = checkpoint.add_parser(action)
        sub.add_argument("--project", dest="project_id", required=True)
        sub.add_argument("--scope", required=True)
        if action == "resume":
            sub.add_argument("--checkpoint", required=True)
            sub.add_argument("--job", required=True)
        else:
            _require_write_args(sub)
            sub.add_argument("--summary", required=True)
            sub.add_argument("--task")
            sub.add_argument("--package")
            for field in ("file", "pending", "completed", "blocked", "memory-pointer"):
                sub.add_argument(f"--{field}", action="append", default=[])

def parser():
    cli = argparse.ArgumentParser(description="Offline Workbench Core")
    cli.add_argument("--json", action="store_true", help="Emit JSON (place before the command)")
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("build-registry","validate","search","route","load","workflow","ledger"):
        sub = commands.add_parser(name)
        default_reg = LAYOUT.default_registry_v2 if name in {"search","route","load","workflow","ledger"} else LAYOUT.default_registry
        sub.add_argument("--registry", default=default_reg)
        if name == "validate":
            sub.add_argument("--portable", action="store_true",
                             help="Verify tracked manifests/SHA integrity without requiring local_catalog/")
        if name == "build-registry":
            sub.add_argument("--job")
            sub.add_argument("--gate")
        if name in {"search","route","workflow"}:
            _add_routes(sub)
            sub.add_argument("--job", required=name == "workflow")
        if name == "load":
            sub.add_argument("skill_id")
            sub.add_argument("--ref", action="append", default=[])
            sub.add_argument("--host", choices=HOSTS, default=None)
            sub.add_argument("--job", required=True)
        if name == "workflow":
            sub.add_argument("--ref", action="append", default=[], metavar="ID=PATH")
            _add_evidence(sub)
        if name == "ledger":
            sub.add_argument("action", choices=("list","record","feedback"))
            sub.add_argument("path")
            sub.add_argument("--job")
            sub.add_argument("--gate")
            sub.add_argument("--host", choices=HOSTS, default=None)
            sub.add_argument("--skill")
            sub.add_argument("--evidence")
            sub.add_argument("--code", choices=sorted(CODES - {""}))
    commands.add_parser("host").add_argument("host", choices=HOSTS)
    capability = commands.add_parser("capability")
    capability.add_argument("host", choices=HOSTS)
    capability.add_argument("name")
    commands.add_parser("inventory").add_argument("kind", choices=("plugin","mcp","cli"))
    verify = commands.add_parser("verify")
    verify.add_argument("--job", required=True)
    verify.add_argument("--host", choices=HOSTS, default=None)
    _add_evidence(verify)
    commands.add_parser("eval")
    doctor_cmd = commands.add_parser("doctor")
    doctor_cmd.add_argument("--portable", action="store_true", default=None)
    doctor_cmd.add_argument("--check-update", action="store_true",
                            help="Opt-in read-only check for newer upstream GitHub releases")
    doctor_cmd.add_argument("--check-workspaces", action="store_true",
                            help="Inspect workspaces for dangling work/staging dirs, expired leases, and extra worktrees")
    evo_status_cmd = commands.add_parser("evolution-status")
    evo_status_cmd.add_argument("--portable", action="store_true")
    evo_toggle_cmd = commands.add_parser("evolution-toggle")
    evo_toggle_group = evo_toggle_cmd.add_mutually_exclusive_group()
    evo_toggle_group.add_argument("--enable", action="store_true", help="Enable Evolution Radar cadence reminders")
    evo_toggle_group.add_argument("--disable", action="store_true", help="Disable Evolution Radar cadence reminders")
    evo_toggle_cmd.add_argument("--cadence-days", type=int, help="Cadence interval in days (1..365)")
    evo_toggle_cmd.add_argument("--snooze-days", type=int, help="Snooze reminders for N days (0 clears snooze)")
    evo_diff_cmd = commands.add_parser("evolution-diff")
    evo_diff_cmd.add_argument("--project", action="append", default=[], help="Optional workspace slug to filter")
    evo_diff_cmd.add_argument("--since-last", action="store_true",
                              help="Scan deltas since last recorded watermark (default behavior)")
    evo_diff_cmd.add_argument("--include-dirty", action="store_true",
                              help="Also include uncommitted working-tree signal file changes in Git workspaces")
    evo_diff_cmd.add_argument("--ledger-dir", help="Optional custom Evolution ledger directory relative to repo root")
    evo_rec_cmd = commands.add_parser("evolution-record")
    evo_rec_cmd.add_argument("--run-id", required=True, help="Slug identifying this Evolution Radar run")
    evo_rec_cmd.add_argument("--decision", action="append", default=[],
                             help="Inline JSON object describing one ADOPTED/DEFERRED/DECLINED decision")
    evo_rec_cmd.add_argument("--decisions-file", help="Path to JSON file containing a list of decision objects")
    evo_rec_cmd.add_argument("--summary", default="", help="Concise summary stored in the immutable run snapshot")
    evo_rec_cmd.add_argument("--ledger-dir", help="Optional custom Evolution ledger directory relative to repo root")
    evo_rec_cmd.add_argument("--project", action="append", default=[],
                             help="Optional workspace slug(s) whose watermarks should be advanced")
    evo_rec_cmd.add_argument("--diff-report",
                             help="Optional saved evolution-diff JSON report binding exact reviewed watermarks")
    evo_rec_cmd.add_argument("--no-advance-watermarks", action="store_true",
                             help="Record snapshot and ledger without advancing evolution_state.local.json")
    evo_rec_cmd.add_argument("--include-dirty", action="store_true",
                             help="Match evolution-diff --include-dirty when computing updated watermarks")
    evo_rec_cmd.add_argument("--ack-truncated", action="store_true",
                             help="Explicitly acknowledge truncated diffs and advance to full workspace watermark (logged in snapshot)")
    evo_rec_cmd.add_argument("--force-projection", action="store_true",
                             help="Overwrite DECISION_LEDGER.md even if manual edits were detected")
    evo_rec_cmd.add_argument("--job", help="Optional parent JOB contract authorizing ledger writes")
    evo_rec_cmd.add_argument("--gate", help="Approved JOB gate when --job is provided")
    ablation_cmd = commands.add_parser("skill-ablation")
    ablation_cmd.add_argument("skill_id", help="Canonical skill ID to evaluate counterfactually")
    ablation_cmd.add_argument("--query", action="append", default=[],
                              help="Additional held-out query to test with vs without the skill")
    ablation_cmd.add_argument("--host", choices=HOSTS, default=None)
    ablation_cmd.add_argument("--project-scope", default="GENERAL")
    verify_core_cmd = commands.add_parser("verify-core")
    verify_core_cmd.add_argument("--portable", action="store_true")
    verify_core_cmd.add_argument("--check-bridges", action="store_true")
    verify_core_cmd.add_argument("--check-diff", action="store_true")
    verify_core_cmd.add_argument("--base-ref", help="Optional git base ref for L07 diff check")
    verify_core_cmd.add_argument("--allow-locked-job", action="store_true")
    verify_core_cmd.add_argument("--skip-tests", action="store_true")
    verify_core_cmd.add_argument(
        "--test-pattern",
        help="Optional unittest discovery glob (e.g. 'test_cli.py'); marks verification_scope=TARGETED_SUBSET (not valid for release/export certification)",
    )
    lint_cmd = commands.add_parser("lint")
    lint_cmd.add_argument("--portable", action="store_true")
    lint_cmd.add_argument("--check-bridges", action="store_true")
    lint_cmd.add_argument("--check-diff", action="store_true")
    lint_cmd.add_argument("--base-ref", help="Optional git base ref for L07 diff check")
    lint_cmd.add_argument("--allow-locked-job", action="store_true")
    sync_cmd = commands.add_parser("sync-capabilities")
    sync_cmd.add_argument("--dry-run", action="store_true")
    sync_cmd.add_argument("--include-utilities", action="store_true",
                          help="Also probe optional Non-AI domain_utility CLIs (e.g., nlm, pandoc, rg, ruff, ast-grep)")
    sync_cmd.add_argument("--job")
    sync_cmd.add_argument("--gate")
    skills_sync_cmd = commands.add_parser("skills-sync")
    skills_sync_cmd.add_argument("--list", action="store_true", help="List curated skill sources")
    skills_sync_cmd.add_argument("--source", help="Curated skill source ID to sync into local_catalog/")
    skills_sync_cmd.add_argument("--dry-run", action="store_true")
    pack_cmd = commands.add_parser("pack-context")
    pack_cmd.add_argument("--project", dest="project_id", required=True)
    pack_cmd.add_argument("--job", required=True)
    pack_cmd.add_argument("--brief", required=True, help="WEB_JOB_<track>.md brief path")
    pack_cmd.add_argument("--track", required=True)
    pack_cmd.add_argument("--file", action="append", default=[], help="Allowlisted input file to include")
    pack_cmd.add_argument("--provider", choices=sorted(ALLOWED_WEB_PROVIDERS), default="chatgpt_web")
    pack_cmd.add_argument("--purpose", default="deep-research-or-qa")
    pack_cmd.add_argument("--expires-at")
    pack_cmd.add_argument("--baseline", default="working-tree")
    pack_cmd.add_argument("--gate")
    pack_cmd.add_argument("--egress-gate", default="data_egress")
    pack_cmd.add_argument("--approved-manifest-sha", help="Optional expected manifest SHA-256 bound to user Group D consent")
    pack_cmd.add_argument("--dry-run", action="store_true")
    ingest_cmd = commands.add_parser("ingest-return")
    ingest_cmd.add_argument("--project", dest="project_id", required=True)
    ingest_cmd.add_argument("--job", required=True)
    ingest_cmd.add_argument("--track", required=True)
    ingest_cmd.add_argument("--file", required=True, help="Downloaded return .zip or merged RETURN_<track>.md")
    ingest_cmd.add_argument("--gate")
    ingest_cmd.add_argument("--pack-context")
    ingest_cmd.add_argument("--expected-context-id")
    ingest_cmd.add_argument("--expected-baseline")
    ingest_cmd.add_argument("--dry-run", action="store_true")
    _add_project_commands(commands)
    return cli

def _write_path(contract, path, gate, suffix):
    rel = _scope(path, detect_layout(ROOT).qa_runs_dir, suffix)
    if not contract.allows(rel, write=True, gate=gate) or not contract.allows(rel):
        raise ValueError("JOB scope or approval gate does not allow evidence writes")
    return rel

def _evidence_paths(args, contract):
    if args.ledger and not args.receipt:
        raise ValueError("ledger writes require a new hash-bound --receipt")
    receipt = _write_path(contract, args.receipt, args.gate, ".json") if args.receipt else None
    ledger = _write_path(contract, args.ledger, args.gate, ".jsonl") if args.ledger else None
    return receipt, ledger

def _save_receipt(path, result):
    content = json_bytes(_public(result, include_bytes=False))
    target = confined(ROOT, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with confined(ROOT, path).open("xb") as stream:
        stream.write(content)
    _, checksum = stable_read(ROOT, path, digest(content))
    return checksum

def _log(path):
    target = confined(ROOT, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return Ledger(confined(ROOT, path), root=ROOT)

def _contract_hash(contract):
    return digest(json_bytes(asdict(contract)))

def _event_args(contract, item, host, evidence, evidence_hash):
    return dict(job_id=contract.job_id, skill_id=item["id"], host=host, source=item["partition"],
                version=item["source_version"] or "unknown", content_hash=item["sha256"], evidence=evidence,
                evidence_hash=evidence_hash, contract_hash=_contract_hash(contract))

_HOST_FALLBACK_WARNING = {
    "id": "host",
    "reason": "HOST_FALLBACK_UNSPECIFIED",
    "detail": "No --host flag or ADE environment detected; fell back to 'codex'. Pass --host <ade> or set WORKBENCH_HOST explicitly.",
    "effect": "ADVISORY_ONLY",
}


def _attach_host_metadata(payload, host_source):
    if not host_source or not isinstance(payload, dict):
        return payload
    payload["host_source"] = host_source
    target = payload.get("routing") if isinstance(payload.get("routing"), dict) else payload
    if isinstance(payload.get("routing"), dict):
        payload["routing"]["host_source"] = host_source
    if host_source == "LEGACY_FALLBACK_UNSPECIFIED":
        warnings = target.setdefault("warnings", [])
        if isinstance(warnings, list) and _HOST_FALLBACK_WARNING not in warnings:
            warnings.append(dict(_HOST_FALLBACK_WARNING))
        plan = target.get("plan")
        if isinstance(plan, dict) and isinstance(plan.get("host_warnings"), list):
            if _HOST_FALLBACK_WARNING not in plan["host_warnings"]:
                plan["host_warnings"].append(dict(_HOST_FALLBACK_WARNING))
    return payload


def _workflow(args, index, contract):
    receipt, ledger = _evidence_paths(args, contract)
    refs = _mapping(args.ref, many=True)
    ctx = _routing_context()
    decision = route(index, args.query, host=args.host, secondary=args.secondary,
                     supporting=_mapping(args.support), contract=contract,
                     project_scope=args.project_scope, include_cold=args.include_cold, **ctx)
    choices = [decision["primary"], *decision["supporting"]] if decision["status"] == "SELECTED" else []
    if choices:
        original = None if detect_layout(ROOT).mode == "oss" else catalog.sums(ROOT, catalog.SUMS)
        for item in choices:
            _bind_selection(item, original)
    result = prepare(ROOT, decision, contract, references=refs, approved_roots=APPROVED_LOAD_ROOTS)
    result["contract_sha256"] = _contract_hash(contract)
    _attach_host_metadata(result, getattr(args, "_host_source", None))
    if receipt:
        checksum = _save_receipt(receipt, result)
        if ledger and choices:
            log = _log(ledger)
            loaded = {row["id"] for row in result["loaded"]}
            for item in choices:
                event = _event_args(contract, item, args.host, receipt, checksum)
                log.append("selected", outcome="RECORDED", **event)
                if item["id"] in loaded:
                    log.append("read", outcome="PASS", **event)
                if result.get("failed_skill") == item["id"] or result.get("failure") == "INPUT_FAILURE":
                    log.append("failed", outcome="FAIL", notes=result["failure"], **event)
    return result, 0 if result["status"] == "PREPARED" else 3

def _verify(args):
    contract = _job(args.job)
    receipt, ledger = _evidence_paths(args, contract)
    log = Ledger(confined(ROOT, ledger), root=ROOT) if ledger else None
    events = {}
    contract_hash = _contract_hash(contract)
    if log:
        for row in log.read():
            if (row["job_id"], row["host"], row["event"], row.get("contract_hash")) == (
                contract.job_id, args.host, "read", contract_hash
            ):
                events[(row["skill_id"], row["content_hash"])] = row
        if not events:
            host_src = getattr(args, "_host_source", "UNKNOWN")
            raise ValueError(
                f"output verification ledger requires read evidence for this exact JOB contract "
                f"(resolved host={args.host!r} via {host_src}; pass --host <ade> if recorded under another host)"
            )
        for row in events.values():
            if not row["evidence_hash"] or not contract.allows(row["evidence"]):
                raise ValueError("JOB read evidence lacks a hash or approved scope")
            stable_read(ROOT, row["evidence"], row["evidence_hash"])
    result = verify_outputs(ROOT, contract, gate=args.gate)
    result["contract_sha256"] = contract_hash
    _attach_host_metadata(result, getattr(args, "_host_source", None))
    ok = result["status"] == "VERIFIED"
    if receipt:
        checksum = _save_receipt(receipt, result)
        for row in events.values():
            fields = {key:row[key] for key in ("job_id","skill_id","host","source","version","content_hash","contract_hash")}
            if ok:
                log.append("verified", outcome="PASS", observation="output-contract", evidence=receipt,
                           evidence_hash=checksum, **fields)
            else:
                log.append("failed", outcome="FAIL", notes="VERIFICATION_FAILURE", evidence=receipt,
                           evidence_hash=checksum, **fields)
    return result, 0 if ok else 3

def _ledger(args, index_path):
    path = _scope(args.path, detect_layout(ROOT).qa_runs_dir, ".jsonl")
    if args.action == "list":
        if not args.job:
            raise ValueError("ledger list requires --job")
        if not _job(args.job).allows(path):
            raise ValueError("JOB does not allow reading this ledger")
        return {"events":Ledger(confined(ROOT, path), root=ROOT).read()}, 0
    if not args.job or not args.skill or not args.evidence:
        raise ValueError("ledger write requires --job, --skill and --evidence")
    contract = _job(args.job)
    _write_path(contract, path, args.gate, ".jsonl")
    if not contract.allows(args.evidence):
        raise ValueError("evidence outside JOB read scope")
    item = _selection(_index(index_path), args.skill, args.host)
    data, checksum = stable_read(ROOT, args.evidence)
    fields = _event_args(contract, item, args.host, args.evidence, checksum)
    if args.action == "feedback":
        if not args.code:
            raise ValueError("feedback requires --code")
        event = _log(path).append("feedback", outcome="RECORDED", notes=args.code, **fields)
    else:
        evidence = strict_json_loads(data.decode("utf-8-sig"))
        identity = {key:fields[key] for key in ("job_id","skill_id","host","content_hash","contract_hash")}
        if any(evidence.get(key) != value for key, value in identity.items()):
            raise ValueError("observation evidence identity mismatch")
        if evidence.get("event") not in {"invoked","task_tested"}:
            raise ValueError("ledger record accepts invoked or task_tested evidence only")
        event = _log(path).append(evidence["event"], observation=evidence["observation"],
                                  outcome=evidence["outcome"], **fields)
    return event, 0

def _authorize_write(contract, path, gate):
    if not contract.allows(path, write=True, gate=gate):
        raise ValueError(f"JOB scope or approval gate does not allow write: {path}")


def _authorize_read(contract, path):
    if not contract.allows(path):
        raise ValueError(f"JOB scope does not allow read: {path}")


def _work_output(item):
    return {"kind": "task" if isinstance(item, Task) else "work-package", **asdict(item)}


def _resolve_branch_factory(project_id, registry_path, local_registry_path, contract, branch_read):
    branch_read(registry_path)
    guarded_factory = ProjectFactory(ROOT, include_local=True, authorize_read=branch_read)
    local_target = ROOT / local_registry_path
    local_exists = local_target.exists() or local_target.is_symlink()
    if local_exists and contract.allows(local_registry_path):
        return guarded_factory
    tracked_entries = guarded_factory._read_registry_file(registry_path)
    if project_id in tracked_entries:
        return ProjectFactory(ROOT, include_local=False, authorize_read=branch_read)
    if local_exists:
        branch_read(local_registry_path)
    return guarded_factory


def _project_dispatch(args):
    factory = ProjectFactory(ROOT)
    projects_dir = factory.projects_dir
    templates_dir = factory.templates_dir
    registry_path = factory.registry_path
    local_registry_path = factory.local_registry_path

    def read_parent(contract, path):
        _authorize_read(contract, path)

    if args.command == "project" and args.action == "list":
        contract = _job(args.job)
        if contract.project != "PROJECT-WORKBENCH":
            raise ValueError("project list requires a parent Project Workbench JOB")
        read_parent(contract, registry_path)
        list_factory = ProjectFactory(
            ROOT,
            include_local=not args.portable,
            authorize_read=lambda path: read_parent(contract, path),
        )
        return [asdict(project) for project in list_factory.list(include_local=not args.portable)]

    if args.command == "project" and args.action == "create":
        validate_project_slug(args.project_id, factory.layout)
        if args.comm_mode is not None:
            _validate_comm_mode(args.comm_mode)
        manifest = ProjectManifest(
            args.project_id, args.project_type, args.name, args.objective, args.owner,
            integrator=args.integrator, memory_ref=args.memory_ref,
        )
        if args.bootstrap:
            if args.job or args.gate:
                raise ValueError("--bootstrap cannot be combined with --job or --gate")
            if not args.approve_gate1:
                raise ValueError("bootstrap project creation requires explicit --approve-gate1 confirmation")
            qa_branch_dir = f"{factory.layout.qa_runs_dir}/{manifest.project_id}"
            default_job_rel = f"{qa_branch_dir}/JOB_BOOTSTRAP_{manifest.project_id}.json"
            job_rel = _scope(args.bootstrap_job_out or default_job_rel, qa_branch_dir, ".json")
            if _is_stage3_receipt_path(job_rel, factory.layout):
                raise ValueError("bootstrap JOB contract must not be placed inside writable stage3 directory")
            if not re.fullmatch(r"(?i)job(?:[-_][a-z0-9_.-]+)?\.json", Path(job_rel).name):
                raise ValueError(f"bootstrap JOB contract must be stored under {qa_branch_dir} with a JOB*.json filename")
            effective_pdp = args.pdp or (manifest.project_type if args.mixin else None)
            bootstrap_dict = bootstrap_job_contract(factory.layout, manifest, job_rel, pdp_id=effective_pdp)
            Job.from_dict(bootstrap_dict)
            job_target = confined(ROOT, job_rel)
            tmp_rel = job_rel + ".tmp"
            tmp_target = confined(ROOT, tmp_rel)
            reused_existing_job = False
            with workspace_lock(ROOT, factory.registry_lock_path) as reg_lock_token:
                if manifest.project_id in factory._registry(include_local=True):
                    raise ValueError(
                        f"project '{manifest.project_id}' is already registered; refusing bootstrap ({job_rel})"
                    )
                if confined(ROOT, f"{projects_dir}/{manifest.project_id}").exists():
                    raise ValueError(
                        f"unregistered orphan workspace directory already exists for '{manifest.project_id}'; "
                        "inspect or move it manually before retrying"
                    )
                try:
                    tmp_info = tmp_target.lstat()
                except FileNotFoundError:
                    tmp_info = None
                if tmp_info is not None:
                    if (not stat.S_ISREG(tmp_info.st_mode)
                            or getattr(tmp_info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        raise ValueError(f"unsafe bootstrap temporary file: {tmp_rel}")

                if job_target.exists():
                    try:
                        existing_bytes, _ = stable_read(ROOT, job_rel)
                        existing_payload = strict_json_loads(existing_bytes.decode("utf-8-sig"))
                        Job.from_dict(existing_payload)
                    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ValueError(
                            f"bootstrap JOB file already exists and is corrupted or invalid: {job_rel} ({exc})"
                        ) from exc
                    if existing_payload != bootstrap_dict:
                        raise ValueError(f"bootstrap JOB file already exists with conflicting contract: {job_rel}")
                    if tmp_info is not None:
                        same_alias = os.path.samefile(tmp_target, job_target)
                        if not same_alias:
                            try:
                                tmp_bytes, _ = stable_read(ROOT, tmp_rel)
                                tmp_matches = strict_json_loads(tmp_bytes.decode("utf-8-sig")) == bootstrap_dict
                            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                                raise ValueError(f"conflicting bootstrap temporary file already exists: {tmp_rel}") from exc
                            if not tmp_matches:
                                raise ValueError(f"conflicting bootstrap temporary file already exists: {tmp_rel}")
                        tmp_target.unlink(missing_ok=True)
                    reused_existing_job = True
                elif tmp_info is not None:
                    try:
                        tmp_bytes, _ = stable_read(ROOT, tmp_rel)
                        tmp_payload = strict_json_loads(tmp_bytes.decode("utf-8-sig"))
                        Job.from_dict(tmp_payload)
                    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ValueError(f"conflicting bootstrap temporary file already exists: {tmp_rel}") from exc
                    if tmp_payload != bootstrap_dict:
                        raise ValueError(f"conflicting bootstrap temporary file already exists: {tmp_rel}")
                    if os.name == "nt":
                        atomic_replace_with_retry(tmp_target, job_target, replace_fn=os.rename)
                    else:
                        os.link(tmp_target, job_target)
                        tmp_target.unlink()
                    reused_existing_job = True

                if reused_existing_job:
                    created = factory.create(
                        manifest, pdp_id=args.pdp, borrowed_mixins=args.mixin, comm_mode=args.comm_mode,
                        track_registry=args.track_registry, _lock_token=reg_lock_token,
                    )
                else:
                    root_resolved = Path(ROOT).resolve(strict=True)
                    created_dirs = []
                    cursor = job_target.parent
                    while cursor != root_resolved and cursor != cursor.parent:
                        if not cursor.exists():
                            created_dirs.append(cursor)
                        cursor = cursor.parent
                    job_target.parent.mkdir(parents=True, exist_ok=True)
                    created_tmp_file = False
                    created_job_file = False
                    created_project = False
                    try:
                        with tmp_target.open("xb") as stream:
                            created_tmp_file = True
                            stream.write(json_bytes(bootstrap_dict))
                            stream.flush()
                            os.fsync(stream.fileno())
                        if os.name == "nt":
                            atomic_replace_with_retry(tmp_target, job_target, replace_fn=os.rename)
                        else:
                            os.link(tmp_target, job_target)
                            tmp_target.unlink()
                        created_tmp_file = False
                        created_job_file = True
                        created = factory.create(
                            manifest, pdp_id=args.pdp, borrowed_mixins=args.mixin, comm_mode=args.comm_mode,
                            track_registry=args.track_registry, _lock_token=reg_lock_token,
                        )
                        created_project = True
                    except Exception:
                        if created_tmp_file:
                            tmp_target.unlink(missing_ok=True)
                        if created_job_file and not created_project:
                            job_target.unlink(missing_ok=True)
                        for created_dir in created_dirs:
                            try:
                                created_dir.rmdir()
                            except OSError:
                                pass
                        raise
            payload = {
                "manifest": asdict(created),
                "bootstrap_job": job_rel,
                "gate1_approved": True,
                "gate2_status": "PENDING",
                "registry_target": registry_path if args.track_registry else local_registry_path,
            }
            if reused_existing_job:
                payload["recovered_bootstrap_job"] = True
            if args.pdp or args.mixin:
                payload["pdp_pin"] = f"{projects_dir}/{manifest.project_id}/_project/pdp.json"
            if args.mixin:
                payload["borrowed_mixins"] = list(args.mixin)
            if args.comm_mode is not None:
                payload["comm_mode"] = args.comm_mode
            return payload
        if not args.job or not args.gate:
            raise ValueError("project create requires --job and --gate (or explicit --bootstrap --approve-gate1)")
        contract = _job(args.job)
        if contract.project != "PROJECT-WORKBENCH":
            raise ValueError("project creation requires a parent Project Workbench JOB")

        def authorize(path):
            _authorize_write(contract, path, args.gate)

        target_reg = registry_path if args.track_registry else local_registry_path
        read_parent(contract, registry_path)
        local_reg_target = ROOT / local_registry_path
        if not args.track_registry or local_reg_target.exists() or local_reg_target.is_symlink():
            read_parent(contract, local_registry_path)
        authorize(f"{projects_dir}/{manifest.project_id}")
        authorize(target_reg)
        read_parent(contract, f"{templates_dir}/{manifest.project_type}/PROJECT.json")
        return asdict(factory.create(
            manifest,
            authorize=authorize,
            pdp_id=args.pdp,
            borrowed_mixins=args.mixin,
            authorize_read=lambda path: read_parent(contract, path),
            comm_mode=args.comm_mode,
            track_registry=args.track_registry,
        ))

    project_id = slug(args.project_id)
    prefix = f"{projects_dir}/{project_id}"
    contract = _job(args.job)

    def branch_read(path):
        rel = relative(path).as_posix()
        if within(rel, [projects_dir], case_insensitive=(os.name == "nt")) and not within(rel, [prefix]):
            raise ValueError("JOB cannot read another project branch")
        _authorize_read(contract, rel)

    def resolve_branch_factory():
        return _resolve_branch_factory(project_id, registry_path, local_registry_path, contract, branch_read)

    if args.command == "project":
        if contract.project != project_id:
            raise ValueError("JOB project does not match the branch")
        branch_factory = resolve_branch_factory()
        for path in (f"{prefix}/PROJECT.json", f"{prefix}/state/lifecycle.json"):
            branch_read(path)
        manifest = branch_factory.validate(project_id)
        if contract.integrator != manifest.integrator:
            raise ValueError("JOB integrator does not match the branch integrator")
        if args.action == "validate":
            result = asdict(manifest)
            result["lifecycle"] = branch_factory.lifecycle(project_id)
            if args.check_ready:
                pdp_res, ready_res = branch_factory.check_ready(project_id, contract, authorize_read=branch_read)
                result["pdp_check"] = pdp_res
                result["ready_check"] = ready_res
            elif args.check_pdp:
                result["pdp_check"] = branch_factory.check_pdp(project_id, authorize_read=branch_read)
            if args.check_plan_lock:
                result["plan_lock"] = branch_factory.verify_plan_lock(project_id, authorize_read=branch_read)
            return result
        if args.action == "ready":
            return branch_factory.mark_ready(
                project_id,
                args.job,
                approve_gate2=args.approve_gate2,
                summary=args.summary,
                limitations=args.limitations,
                receipt_rel=args.receipt,
                authorize_read=branch_read,
            )
        if args.action == "lock-plan":
            def authorize_lock(path):
                _authorize_write(contract, path, args.gate)
            return branch_factory.lock_plan(
                project_id,
                plan_path=args.plan,
                draft_sha256=args.draft_sha,
                critic_provenance=args.critic_provenance,
                critic_model=args.critic_model,
                critical_findings_count=args.critical_findings,
                resolutions=args.resolution,
                plan_wave=args.plan_wave,
                approve_plan=args.approve_plan,
                authorize=authorize_lock,
                authorize_read=branch_read,
            )
        if args.action == "status":
            return {"project_id": project_id, "status": branch_factory.lifecycle(project_id)}
        if args.action == "set-status":
            def authorize(path):
                _authorize_write(contract, path, args.gate)
            return {"project_id": project_id,
                    "status": branch_factory.set_status(project_id, args.to, args.actor, authorize=authorize)}
        if args.action == "reopen":
            def authorize_reopen(path):
                _authorize_write(contract, path, args.gate)
            if args.close:
                return branch_factory.close_w5_subloop(
                    project_id,
                    abort=args.abort,
                    verify_receipt=args.verify_receipt,
                    authorize=authorize_reopen,
                    authorize_read=branch_read,
                )
            if args.verify_receipt:
                raise ValueError("--verify-receipt is only valid with --close")
            return branch_factory.open_w5_subloop(
                project_id,
                mode=args.mode,
                target_deliverable=args.target_deliverable,
                recon_path=args.recon_path,
                frozen_deliverables=tuple(args.freeze_deliverable) or ("deliverables/v1",),
                abort_open_upgrade=args.abort,
                authorize=authorize_reopen,
                authorize_read=branch_read,
            )

    if contract.project != project_id:
        raise ValueError("JOB project does not match the branch")
    if args.command == "task" and args.action in {"list", "ready"}:
        try:
            factory = resolve_branch_factory()
            for path in (f"{prefix}/PROJECT.json", f"{prefix}/state/lifecycle.json"):
                branch_read(path)
            manifest = factory.validate(project_id)
            if contract.integrator != manifest.integrator:
                raise ValueError("JOB integrator does not match the project branch integrator")
            store = TaskStore(factory, project_id, authorize_read=branch_read)
            branch_read(store.path)
            work = store.list() if args.action == "list" else store.ready(approvals=contract.approval_gates)
        except ValueError as exc:
            if "JOB scope does not allow read:" in str(exc):
                raise ValueError(
                    f"{exc} — note: 'task {args.action}' is an Integrator branch-wide scheduling view "
                    "that verifies all historical INTEGRATED receipts, staging sources, and destinations; "
                    "run it with an Integrator branch JOB rather than a narrow worker JOB"
                ) from exc
            raise
        return [_work_output(item) for item in work]

    factory = resolve_branch_factory()
    for path in (f"{prefix}/PROJECT.json", f"{prefix}/state/lifecycle.json"):
        branch_read(path)
    manifest = factory.validate(project_id)
    if contract.integrator != manifest.integrator:
        raise ValueError("JOB integrator does not match the project branch integrator")

    if args.command == "checkpoint" and args.action == "resume":
        if contract.scope != args.scope:
            raise ValueError("JOB scope does not match the checkpoint")
        checkpoint = CheckpointStore(factory, project_id, authorize_read=branch_read)
        return checkpoint.resume(args.scope, args.checkpoint)

    def authorize(path):
        _authorize_write(contract, path, args.gate)

    if args.command == "checkpoint":
        if contract.scope != args.scope:
            raise ValueError("JOB scope does not match the checkpoint")
        for path in args.file:
            branch_read(f"{prefix}/{branch_relative(path)}")
        return CheckpointStore(factory, project_id, authorize=authorize,
                               authorize_read=branch_read).create(
            args.scope, summary=args.summary, files=args.file, task_id=args.task,
            work_package_id=args.package, pending=args.pending, completed=args.completed,
            blocked=args.blocked, memory_pointers=args.memory_pointer,
        )

    store = TaskStore(factory, project_id, authorize=authorize, authorize_read=branch_read)
    for path in (store.path, store.path + ".tmp", store.lock):
        authorize(path)
        branch_read(path)
    require_lock = bool(
        getattr(args, "require_plan_lock", False)
        or contract.intent.strip().upper() in {"W3_BUILD", "BUILD_W3"}
        or factory.is_w3_stage_active(project_id)
        or factory.requires_w5_upgrade_plan_lock(project_id)
    )
    if args.action in {"add", "transition", "integrate"} and require_lock:
        factory.verify_plan_lock(project_id, authorize_read=branch_read)
    if args.action == "add":
        if args.integrator != contract.integrator:
            raise ValueError("work integrator must match the JOB integrator")
        if any(gate not in contract.approval_gates for gate in args.approval_gate):
            raise ValueError("work approval gate is not declared by the JOB")
        for path in args.read:
            branch_read(f"{prefix}/{branch_relative(path)}")
        for path in args.write:
            authorize(f"{prefix}/{branch_relative(path)}")
        details = dict(
            project_id=project_id, task_id=args.task_id, objective=args.objective,
            owner=args.owner, integrator=args.integrator, dependencies=args.depends_on,
            allowed_reads=args.read, allowed_writes=args.write, approval_gates=args.approval_gate,
            acceptance_criteria=args.accept, risk=args.risk,
        )
        item = WorkPackage(package_id=args.package, **details) if args.package else Task(**details)
        return _work_output(store.add(item))

    item = next((record for record in store.list() if record.id == args.task_id), None)
    if item is None or item.integrator != contract.integrator:
        raise ValueError("work ID or integrator does not match the JOB")

    if args.action == "integrate":
        promotion = _mapping(args.promote)
        for source, destination in promotion.items():
            branch_read(f"{prefix}/{evidence_path(source)}")
            authorize(f"{prefix}/{branch_relative(destination)}")
        updated = store.integrate(
            args.task_id, args.actor, promotion, approvals=contract.approval_gates,
            authorize_read=branch_read,
        )
        return _work_output(updated)

    if args.action == "recover":
        updated = store.recover_accepted(
            args.task_id, args.actor, to=args.to, reason=args.reason,
            approvals=contract.approval_gates, authorize_read=branch_read,
        )
        return _work_output(updated)

    if args.to in {"CLAIMED", "IN_PROGRESS", "REVIEW", "ACCEPTED"}:
        for path in item.allowed_writes:
            authorize(f"{prefix}/{path}")
    evidence = []
    for value in args.evidence:
        path = evidence_path(value)
        branch_read(f"{prefix}/{path}")
        if not within(path, item.allowed_reads + item.allowed_writes):
            raise ValueError("evidence is outside the work allowlist")
        evidence.append(FileEvidence(path, file_hash(factory.resolve_project_path(project_id, path))))
    updated = store.transition(
        args.task_id, args.to, args.actor, approvals=contract.approval_gates,
        evidence=evidence, lease_seconds=args.lease_seconds,
        authorize_read=branch_read,
    )
    return _work_output(updated)

def dispatch(args):
    command = args.command
    if hasattr(args, "host"):
        resolved_host, host_source = resolve_host(args.host)
        args.host = resolved_host
        args._host_source = host_source
    else:
        host_source = None
    if command in {"project", "task", "checkpoint"}:
        return _project_dispatch(args), 0
    if command in {"pack-context", "ingest-return"}:
        project_id = slug(args.project_id)
        contract = _job(args.job)
        layout_now = detect_layout(ROOT)
        projects_dir = layout_now.projects_dir
        prefix = f"{projects_dir}/{project_id}"
        if contract.project != project_id:
            raise ValueError("JOB project does not match the branch")

        def branch_read_web(path):
            rel = relative(path).as_posix()
            if within(rel, [projects_dir], case_insensitive=(os.name == "nt")) and not within(rel, [prefix]):
                raise ValueError("JOB cannot read another project branch")
            _authorize_read(contract, rel)

        factory = _resolve_branch_factory(
            project_id,
            detect_layout(ROOT).branch_registry_path,
            detect_layout(ROOT).local_branch_registry_path,
            contract,
            branch_read_web,
        )
        for path in (f"{prefix}/PROJECT.json", f"{prefix}/state/lifecycle.json"):
            branch_read_web(path)
        manifest = factory.validate(project_id)
        if contract.integrator != manifest.integrator:
            raise ValueError("JOB integrator does not match the branch integrator")

        def authorize_web_write(path):
            write_gate = args.gate or ("data_egress" if command == "pack-context" else None)
            _authorize_write(contract, path, write_gate)

        if command == "pack-context":
            return pack_context(
                ROOT,
                project_id,
                contract,
                args.brief,
                track=args.track,
                files=args.file,
                target_provider=args.provider,
                purpose=args.purpose,
                expires_at=args.expires_at,
                baseline=args.baseline,
                gate=args.gate,
                egress_gate=args.egress_gate,
                approved_manifest_sha=args.approved_manifest_sha,
                dry_run=args.dry_run,
                authorize_read=branch_read_web,
                authorize_write=authorize_web_write,
            ), 0
        return ingest_return(
            ROOT,
            project_id,
            contract,
            args.track,
            args.file,
            gate=args.gate,
            pack_context_rel=args.pack_context,
            expected_context_id=args.expected_context_id,
            expected_baseline=args.expected_baseline,
            dry_run=args.dry_run,
            authorize_read=branch_read_web,
            authorize_write=authorize_web_write,
        ), 0
    if hasattr(args, "registry"):
        index_path = _registry_path(args.registry)
    if command == "build-registry":
        if LAYOUT.mode == "oss":
            return {"path": index_path, "counts": catalog.write_oss_registry(ROOT, index_path)}, 0
        if not args.job or not args.gate:
            raise ValueError("build-registry requires --job and --gate")
        contract = _job(args.job)
        if contract.project != "PROJECT-WORKBENCH":
            raise ValueError("shared Skill registry mutation requires a parent Project Workbench JOB")
        _authorize_write(contract, index_path, args.gate)
        return {"path":index_path, "counts":catalog.write_registry(ROOT,index_path)}, 0
    if command == "validate":
        if LAYOUT.mode == "oss":
            inventory(ROOT, include_local=not args.portable)
            return {
                "path": index_path,
                "mode": "oss-portable" if args.portable else "oss",
                "counts": catalog.validate_oss(ROOT, index_path),
                "status": "PASS",
            }, 0
        if args.portable:
            inventory(ROOT, include_local=False)
            return {
                "path": index_path,
                "mode": "portable",
                "counts": catalog.validate_portable(ROOT, index_path),
                "status": "PASS",
            }, 0
        inventory(ROOT)
        return {"path": index_path, "mode": "full", "counts": catalog.validate(ROOT, index_path), "status": "PASS"}, 0
    if command in {"host","capability"}:
        host = adapter(args.host, root=ROOT)
        if command == "host":
            return asdict(host), 0
        return {"host":args.host, "name":args.name, "status":host.capability(args.name), "evidence":host.evidence}, 0
    if command == "inventory":
        return inventory(ROOT)[args.kind], 0
    if command == "ledger":
        res, code = _ledger(args, index_path)
        if args.action == "list":
            return res, code
        return _attach_host_metadata(res, host_source), code
    if command == "verify":
        return _verify(args)
    if command == "eval":
        suite = unittest.defaultTestLoader.discover(str(ROOT / LAYOUT.tests_dir))
        result = unittest.TextTestRunner(stream=sys.stderr, verbosity=2).run(suite)
        ok = result.wasSuccessful() and result.testsRun > 0
        return {"tests":result.testsRun, "failures":len(result.failures), "errors":len(result.errors),
                "skipped":len(result.skipped), "status":"PASS" if ok else "FAIL"}, int(not ok)
    if command == "doctor":
        report = run_doctor(
            ROOT,
            portable=args.portable,
            check_update=args.check_update,
            check_workspaces=args.check_workspaces,
        )
        return report, 0 if report["status"] == "PASS" else 3
    if command == "evolution-status":
        return evolution_status(ROOT, portable=args.portable), 0
    if command == "evolution-toggle":
        enabled_opt = True if args.enable else (False if args.disable else None)
        return evolution_toggle(
            ROOT,
            enabled=enabled_opt,
            cadence_days=args.cadence_days,
            snooze_days=args.snooze_days,
        ), 0
    if command == "evolution-diff":
        return evolution_diff(
            ROOT,
            projects=args.project or None,
            include_dirty=args.include_dirty,
            ledger_dir=args.ledger_dir,
        ), 0
    if command == "evolution-record":
        decisions = []
        if args.decisions_file:
            raw_dec, _ = stable_read(ROOT, relative(args.decisions_file).as_posix())
            parsed_file = strict_json_loads(raw_dec.decode("utf-8-sig"))
            if not isinstance(parsed_file, list):
                raise ValueError("--decisions-file must contain a JSON list")
            decisions.extend(parsed_file)
        for raw_item in args.decision:
            decisions.append(strict_json_loads(raw_item))
        authorize_evo = None
        if args.job or args.gate:
            if not args.job or not args.gate:
                raise ValueError("evolution-record requires both --job and --gate when authorization is supplied")
            contract = _job(args.job)
            authorize_evo = lambda path: _authorize_write(contract, path, args.gate)
        diff_report_data = None
        if args.diff_report:
            raw_rep, _ = stable_read(ROOT, relative(args.diff_report).as_posix())
            diff_report_data = strict_json_loads(raw_rep.decode("utf-8-sig"))
        return evolution_record(
            ROOT,
            run_id=args.run_id,
            decisions=decisions,
            summary=args.summary,
            ledger_dir=args.ledger_dir,
            projects=args.project or None,
            diff_report=diff_report_data,
            advance_watermarks=not args.no_advance_watermarks,
            include_dirty=args.include_dirty,
            ack_truncated=args.ack_truncated,
            force_projection=args.force_projection,
            authorize_write=authorize_evo,
        ), 0
    if command == "skill-ablation":
        report = evaluate_skill_ablation(
            ROOT,
            args.skill_id,
            queries=args.query or None,
            host=args.host,
            project_scope=args.project_scope,
        )
        return _attach_host_metadata(report, host_source), 0 if report.get("status") == "OK" else 3
    if command == "verify-core":
        report = verify_core(
            ROOT,
            portable=args.portable,
            check_bridges=args.check_bridges,
            check_diff=args.check_diff,
            allow_locked_job=args.allow_locked_job,
            skip_tests=args.skip_tests,
            base_ref=args.base_ref,
            test_pattern=args.test_pattern,
        )
        return report, 0 if report["status"] == "PASS" else 3
    if command == "lint":
        report = lint(
            ROOT,
            check_bridges=args.check_bridges,
            check_diff=args.check_diff,
            allow_locked_job=args.allow_locked_job,
            portable=args.portable,
            base_ref=args.base_ref,
        )
        return report, 0 if report["status"] == "PASS" else 3
    if command == "skills-sync":
        if args.list or not args.source:
            return list_curated_sources(ROOT), 0
        return sync_curated_source(ROOT, args.source, dry_run=args.dry_run), 0
    if command == "sync-capabilities":
        if not args.dry_run:
            if not args.job or not args.gate:
                raise ValueError("sync-capabilities write mode requires --job and --gate (or pass --dry-run)")
            contract = _job(args.job)
            if contract.project != "PROJECT-WORKBENCH":
                raise ValueError("capability registry mutation requires a parent Project Workbench JOB")
            _authorize_write(contract, f"{LAYOUT.config_dir}/mcp_registry.local.json", args.gate)
            _authorize_write(contract, f"{LAYOUT.config_dir}/cli_registry.local.json", args.gate)
        return sync_capabilities(
            ROOT, dry_run=args.dry_run, target="local", include_utilities=args.include_utilities
        ), 0
    index = _index(index_path)
    contract = _job(args.job) if args.job else None
    if command == "load":
        item = _selection(index, args.skill_id, args.host)
        loaded = load(ROOT, item, approved_roots=APPROVED_LOAD_ROOTS, contract=contract, references=args.ref)
        return _attach_host_metadata(loaded, host_source), 0
    if command == "workflow":
        return _workflow(args, index, contract)
    ctx = _routing_context()
    routed = route(index, args.query, host=args.host, secondary=args.secondary, supporting=_mapping(args.support),
                   contract=contract, project_scope=args.project_scope, include_cold=args.include_cold, **ctx)
    return _attach_host_metadata(routed, host_source), 0

def main():
    args = parser().parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        result, code = dispatch(args)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"workbench_core: {exc}", file=sys.stderr)
        return 2
    view = _public(result, include_bytes=args.json)
    if args.json:
        sys.stdout.write(json_bytes(view).decode("utf-8"))
    else:
        pprint(view, sort_dicts=False)
    return code

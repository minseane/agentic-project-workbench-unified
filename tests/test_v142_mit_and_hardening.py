"""APWU v1.4.2 regression suite: MIT relicense, Zero-Orphan MCP-Skill, and engine/security hardening."""
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2] if (Path(__file__).resolve().parents[2] / "03_CAPABILITY_ROUTING").is_dir() else Path(__file__).resolve().parents[1]
SRC = ROOT / ("03_CAPABILITY_ROUTING/src" if (ROOT / "03_CAPABILITY_ROUTING/src").is_dir() else "src")
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import (  # noqa: E402
    catalog,
    checkpoints,
    evolution,
    frontmatter,
    layout,
    ledger,
    linter,
    orchestration,
    paths,
    projects,
    retrieval,
    router,
    runtimes,
    skills_sync,
    sync_capabilities,
    web_bridge,
    workflow,
)
from workbench_core.models import Job  # noqa: E402

LAYOUT = layout.detect_layout(ROOT)
MIT_LICENSE_TEXT = (
    "MIT License\n\nCopyright (c) 2026 Example\n\n"
    "Permission is hereby granted, free of charge, to any person obtaining a copy.\n"
    'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.\n'
)


def _make_oss_base(root: Path):
    for rel in (
        "src/workbench_core",
        "config",
        "docs/assets",
        "skills/core/demo",
        "skills/third-party",
        "skills/registry",
        "templates/software-tool",
        "presets",
        "workspaces",
        "tests",
    ):
        (root / rel).mkdir(parents=True, exist_ok=True)
    (root / "LICENSE").write_text(MIT_LICENSE_TEXT, encoding="utf-8")
    (root / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    (root / "README.md").write_text("# README\n" + ("line\n" * 150), encoding="utf-8")
    (root / "docs/architecture.md").write_text("# Arch\n", encoding="utf-8")
    (root / "config/project_registry.json").write_bytes(paths.json_bytes({"schema_version": 1, "projects": []}))
    (root / "config/routing_rules.json").write_bytes(paths.json_bytes({}))
    (root / "config/harness_surfaces.json").write_bytes(paths.json_bytes({
        "schema_version": 1,
        "surfaces": {
            "LOCKED": ["LICENSE"],
            "EDITABLE": ["docs/**", "tests/**"],
            "APPEND_ONLY": [],
            "HUMAN_CONTROLLED": [],
        },
    }))
    for cname in ("plugin_registry", "mcp_registry", "cli_registry"):
        (root / f"config/{cname}.json").write_bytes(paths.json_bytes({
            "schema_version": 2 if cname == "mcp_registry" else 1,
            "totals": {},
            "entries": [],
        }))
    (root / "config/runtime_profiles.json").write_bytes(paths.json_bytes({
        "schema_version": 1,
        "qa_fallback_order": ["codex"],
        "forbidden_opaque_aliases": [],
        "model_effort_caps": {},
        "runtimes": {"codex": {"executable_nt": "codex.cmd", "executable_posix": "codex", "timeout": 10}},
    }))
    tpl_src = ROOT / LAYOUT.templates_dir / "software-tool/PROJECT.json"
    (root / "templates/software-tool/PROJECT.json").write_bytes(tpl_src.read_bytes())
    schema_src = (
        ROOT / "04_PROJECT_FACTORY/schemas/project-manifest.schema.json"
        if LAYOUT.mode == "core"
        else ROOT / "templates/project-manifest.schema.json"
    )
    (root / "templates/project-manifest.schema.json").write_bytes(schema_src.read_bytes())
    (root / "skills/core/demo/SKILL.md").write_text(
        "---\nname: demo\ndescription: Demo MIT skill\nlicense: MIT\n---\nBody\n",
        encoding="utf-8",
    )
    (root / "skills/curated_skill_sources.json").write_bytes(paths.json_bytes({
        "schema_version": 1,
        "sources": [{
            "id": "demo-pack",
            "repo": "example/demo-pack",
            "url": "https://github.com/example/demo-pack",
            "ref": "main",
            "license": "MIT",
            "vendored": False,
        }],
    }))


class V142MitAndHardeningTests(unittest.TestCase):
    def test_m1_m2_mit_permissive_only_and_zero_orphan_mcp_gate(self):
        with tempfile.TemporaryDirectory(prefix=".v142-mit-") as td:
            root = Path(td)
            _make_oss_base(root)

            # Valid MIT baseline succeeds
            payload = catalog.build_oss(root)
            self.assertEqual(payload["counts"]["canonical"], 1)

            # Root AGPL-3.0 rejected
            (root / "LICENSE").write_text(
                "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3, 19 November 2007\nTERMS AND CONDITIONS\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "disallowed copyleft"):
                catalog.build_oss(root)
            (root / "LICENSE").write_text(MIT_LICENSE_TEXT, encoding="utf-8")

            # Core skill AGPL-3.0 rejected
            (root / "skills/core/demo/SKILL.md").write_text(
                "---\nname: demo\ndescription: Demo\nlicense: AGPL-3.0\n---\nBody\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "approved OSS license"):
                catalog.build_oss(root)
            (root / "skills/core/demo/SKILL.md").write_text(
                "---\nname: demo\ndescription: Demo\nlicense: MIT\n---\nBody\n",
                encoding="utf-8",
            )

            # Zero-Orphan MCP-Skill gate rejects mcp:* dependency in Public build_oss
            (root / "config/routing_rules.json").write_bytes(paths.json_bytes({
                "demo": {"dependencies": ["mcp:firecrawl"]},
            }))
            with self.assertRaisesRegex(ValueError, "Zero-Orphan MCP-Skill"):
                catalog.build_oss(root)

            # R08-F01: routing_rules rejects non-list[str] entry values
            (root / "config/routing_rules.json").write_bytes(paths.json_bytes({
                "demo": {"dependencies": "mcp:firecrawl"},
            }))
            with self.assertRaisesRegex(ValueError, "list of non-empty strings"):
                catalog.build_oss(root)

        if LAYOUT.mode == "oss":
            lic = (ROOT / "LICENSE").read_text(encoding="utf-8-sig")
            self.assertIn("MIT License", lic)
            self.assertIn("Copyright (c) 2026 Minsea", lic)
            for doc_rel in ("README.md", "docs/readme.vi.md"):
                txt = (ROOT / doc_rel).read_text(encoding="utf-8")
                self.assertIn("Output Ownership", txt, doc_rel)
                self.assertIn("deliverables/", txt, doc_rel)
            idx = json.loads((ROOT / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))
            self.assertEqual(len(idx["canonical"]), 86)
            for item in idx["canonical"]:
                for dep in item.get("dependencies", []):
                    self.assertFalse(str(dep).casefold().startswith("mcp:"), (item["id"], dep))
            ids = {item["id"] for item in idx["canonical"]}
            for removed in ("bm-checkpoint", "security-audit", "deep-research"):
                self.assertNotIn(removed, ids)

    def test_orchestration_path_case_insensitive_dest_and_shared_writer_guard(self):
        with tempfile.TemporaryDirectory(prefix=".v142-orch-") as td:
            root = Path(td)
            _make_oss_base(root)
            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest("alpha", "software-tool", "Alpha", "Test", "worker", integrator="lead")
            factory.create(manifest)
            store = orchestration.TaskStore(factory, "alpha")

            # Shared lock token cannot be used in write_data
            with projects.workspace_lock(root, "workspaces/alpha/state/.lifecycle.lock", shared=True) as sh_tok:
                self.assertTrue(sh_tok.shared)
                with self.assertRaisesRegex(ValueError, "workspace_lock token"):
                    projects.write_data(
                        root, "workspaces/alpha/state/lifecycle.json", {"bad": True}, lock_token=sh_tok
                    )

            # Parallel TaskStoreWriterGuard on disjoint tasks runs concurrently without starvation
            t1 = orchestration.Task(
                "alpha", "t1", "Task 1", "worker", "lead",
                allowed_reads=("work/staging/t1",), allowed_writes=("work/staging/t1/a.txt",),
                acceptance_criteria=("ok",),
            )
            t2 = orchestration.Task(
                "alpha", "t2", "Task 2", "worker2", "lead",
                allowed_reads=("work/staging/t2",), allowed_writes=("work/staging/t2/b.txt",),
                acceptance_criteria=("ok",),
            )
            store.add(t1)
            store.add(t2)
            for tid, owner in (("t1", "worker"), ("t2", "worker2")):
                for st in ("READY", "CLAIMED", "IN_PROGRESS"):
                    store.transition(tid, st, owner)

            with store.writer("t1", "worker"):
                # Second worker enters writer guard concurrently while first holds shared lifecycle_lock
                with store.writer("t2", "worker2"):
                    factory.resolve_project_path("alpha", "work/staging/t1/a.txt").write_text("1", encoding="utf-8")
                    factory.resolve_project_path("alpha", "work/staging/t2/b.txt").write_text("2", encoding="utf-8")

            # Post-flight detects lease revocation during protected block
            with self.assertRaisesRegex(ValueError, "expired or was revoked"):
                with store.writer("t1", "worker"):
                    store.transition("t1", "BLOCKED", "lead")

            # Case-insensitive destination check rejects _Project/state.md
            with self.assertRaisesRegex(ValueError, "protected Workbench state"):
                store._validate_integration_destinations({"work/staging/t2/b.txt": "_Project/state.md"})

            # Expired lease directory check in _read() does not raise NameError for Path
            work_path = factory.resolve_project_path("alpha", "tasks/WORK.json")
            wdata = json.loads(work_path.read_text(encoding="utf-8"))
            for claim in wdata.get("claims", []):
                claim["expires_at"] = 1.0
            work_path.write_bytes(paths.json_bytes(wdata))
            (factory.resolve_project_path("alpha", "work/staging/t2")).mkdir(parents=True, exist_ok=True)
            work_map, _, _, _ = store._read()
            self.assertIn("t2", work_map)

            # workflow.verify reports explicit reason when no outputs are declared
            empty_job = Job(
                job_id="J-EMPTY", objective="Empty outputs", intent="CHECK", project="alpha", scope="s",
                inputs=[], outputs=[], allowed_reads=[], allowed_writes=[], forbidden_side_effects=[],
                risk="low", constraints=[], acceptance_criteria=["ok"], required_capabilities=[],
                approval_gates={}, integrator="lead",
            )
            ver = workflow.verify_outputs(root, empty_job)
            self.assertEqual(ver["reason"], "no outputs declared in JOB")

    def test_projects_ready_deadlock_free_recon_evidence_w3_mixins_and_w5_close(self):
        with tempfile.TemporaryDirectory(prefix=".v142-proj-") as td:
            root = Path(td)
            _make_oss_base(root)
            shutil.copytree(ROOT / LAYOUT.presets_dir, root / "presets", dirs_exist_ok=True)
            factory = projects.ProjectFactory(root)

            # ProjectManifest.from_dict works when memory_ref is omitted and integrator is None
            pm = projects.ProjectManifest.from_dict({
                "schema_version": 1,
                "parent_workbench_id": "PROJECT-WORKBENCH",
                "project_id": "opt-mem",
                "project_type": "software-tool",
                "name": "Opt Mem",
                "objective": "Optional memory_ref",
                "owner": "worker",
                "integrator": None,
            })
            self.assertIsNone(pm.memory_ref)
            self.assertEqual(pm.integrator, "worker")

            # Schema accepts integrator=null
            schema = json.loads((root / "templates/project-manifest.schema.json").read_text(encoding="utf-8"))
            self.assertEqual(schema["properties"]["integrator"]["type"], ["string", "null"])

            # Closed 7-mixin catalog rejects unknown primitive
            with self.assertRaisesRegex(ValueError, "unknown borrowed mixin"):
                projects.normalize_borrowed_mixins(["automation:dry_run"], primary_type="software-tool")
            self.assertEqual(
                projects.normalize_borrowed_mixins(["automation:dry_run_idempotency"], primary_type="software-tool"),
                ["automation:dry_run_idempotency"],
            )

            # Refined evidence_path allows src/auth & design/tokens.md, blocks ssh/npmrc/p12/kdbx/secrets
            self.assertEqual(projects.evidence_path("src/auth/login.py"), "src/auth/login.py")
            self.assertEqual(projects.evidence_path("design/tokens.md"), "design/tokens.md")
            for bad in (
                "keys/id_ed25519", ".npmrc", ".netrc", "certs/app.p12", "certs/app.pfx",
                "db/vault.kdbx", "certs/store.jks", "config/secrets.json", "config/password.txt",
            ):
                with self.assertRaisesRegex(ValueError, "credentials", msg=bad):
                    projects.evidence_path(bad)

            # Bootstrap project & verify missing recon blocks mark_ready & check_ready
            manifest = projects.ProjectManifest("p1", "software-tool", "P1", "Test", "worker", integrator="lead")
            factory.create(manifest, pdp_id="software-tool")
            job_rel = "workspaces/qa/runs/p1/JOB_BOOTSTRAP_p1.json"
            (root / job_rel).parent.mkdir(parents=True, exist_ok=True)
            job_obj = projects.bootstrap_job_contract(
                factory.layout, manifest, job_rel, pdp_id="software-tool",
            )
            (root / job_rel).write_bytes(paths.json_bytes(job_obj))

            recon_p = root / "workspaces/p1/research/00_onboarding_recon.md"
            recon_backup = recon_p.read_text(encoding="utf-8")
            recon_p.unlink()
            with self.assertRaisesRegex(ValueError, "00_onboarding_recon.md"):
                factory.mark_ready("p1", job_rel, approve_gate2=True, summary="Ready")
            recon_p.write_text(
                recon_backup + "\n## Recorded Stage 2 Findings\n- Verified local Python 3.13 toolchain.\n",
                encoding="utf-8",
            )

            # mark_ready succeeds without deadlock and surfaces receipt_status in check_ready
            res = factory.mark_ready(
                "p1", job_rel, approve_gate2=True, summary="Verified", limitations="Optional tool offline"
            )
            self.assertEqual(res["status"], "READY_WITH_LIMITATIONS")
            _, ready_info = factory.check_ready("p1", Job.from_dict(json.loads((root / job_rel).read_text(encoding="utf-8"))))
            self.assertEqual(ready_info["status"], "READY")
            self.assertEqual(ready_info["receipt_status"], "READY_WITH_LIMITATIONS")
            self.assertIn("Optional tool offline", ready_info["limitations"])

            # is_w3_stage_active ignores fences & history, detects active W3
            state_p = root / "workspaces/p1/_project/state.md"
            state_p.write_text(
                "# State\nCurrent Stage: W2\n```md\nStage: W3\n```\nPrevious Stage: W3\n",
                encoding="utf-8",
            )
            self.assertFalse(factory.is_w3_stage_active("p1"))
            state_p.write_text("# State\nCurrent Stage: W3 (Build)\n", encoding="utf-8")
            self.assertTrue(factory.is_w3_stage_active("p1"))

            # close_w5_subloop(abort=False) requires target_deliverable on disk after Sub-W1 recon + Sub-W2 lock-plan
            (root / "workspaces/p1/deliverables/v1").mkdir(parents=True, exist_ok=True)
            (root / "workspaces/p1/deliverables/v1/app.py").write_text("print(1)\n", encoding="utf-8")
            factory.open_w5_subloop("p1", mode="full_v2_upgrade", target_deliverable="deliverables/v2")
            (root / "workspaces/p1/research/w5_delta_recon.md").write_text("# Delta recon v2\n- Added feature.\n", encoding="utf-8")
            plan_v2 = root / "workspaces/p1/docs/plan_v2.md"
            plan_v2.parent.mkdir(parents=True, exist_ok=True)
            plan_v2.write_text("# Plan v2\n- Step 1\n", encoding="utf-8")
            factory.lock_plan(
                "p1", plan_path="docs/plan_v2.md", draft_sha256="a" * 64,
                critic_provenance="FRESH_CONTEXT_SAME_HOST", critic_model="blind-critic",
                critical_findings_count=0, resolutions=[], plan_wave=1, approve_plan=True,
            )
            with self.assertRaisesRegex(ValueError, "target_deliverable"):
                factory.close_w5_subloop("p1", abort=False)
            (root / "workspaces/p1/deliverables/v2").mkdir(parents=True, exist_ok=True)
            (root / "workspaces/p1/deliverables/v2/app.py").write_text("print(2)\n", encoding="utf-8")
            closed = factory.close_w5_subloop("p1", abort=False)
            self.assertEqual(closed["status"], "CLOSED")

    def test_evolution_lock_order_watermark_monotonicity_snapshot_and_table_cap(self):
        with tempfile.TemporaryDirectory(prefix=".v142-evo-") as td:
            root = Path(td)
            _make_oss_base(root)
            catalog.write_oss_registry(root)
            factory = projects.ProjectFactory(root)
            factory.create(projects.ProjectManifest("evo-ws", "software-tool", "Evo WS", "Test", "worker", integrator="lead"))
            (root / "workspaces/evo-ws/_project/registers/lessons.md").write_text("# Lessons\n- L1\n", encoding="utf-8")

            # Concurrent toggle + record runs cleanly without lock-order deadlock
            def do_toggle():
                return evolution.evolution_toggle(root, enabled=True, cadence_days=14)

            def do_record(idx):
                return evolution.evolution_record(
                    root,
                    run_id=f"run-{idx}",
                    decisions=[{
                        "canonical_slug": f"idea-{idx}",
                        "source_id": f"src-{idx}",
                        "decision": "DEFERRED",
                        "reason": "Test concurrency",
                    }],
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                futs = [pool.submit(do_toggle), pool.submit(do_record, 1), pool.submit(do_record, 2)]
                for f in futs:
                    f.result(timeout=10)

            # Concurrent mkdir + open + safe_path must never falsely raise path escapes workspace
            def _race_safe_path(_i):
                p = paths.safe_path(root, "workspaces/qa/runs/race_dir/lock.local.lock")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.open("a+b").close()
                return p

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(_race_safe_path, range(12)))

            # Replay of older run-1 after newer run-2 must NOT regress watermark_cycle_seq
            (root / "workspaces/evo-ws/_project/registers/lessons.md").write_text("# Lessons\n- L1\n- L2\n", encoding="utf-8")
            rec_latest = evolution.evolution_record(
                root,
                run_id="run-latest",
                decisions=[{"canonical_slug": "s-latest", "source_id": "src", "decision": "DEFERRED", "reason": "r2"}],
                projects=["evo-ws"],
            )
            state_after_latest = json.loads((root / "config/evolution_state.local.json").read_text(encoding="utf-8"))
            latest_seq = state_after_latest["workspaces"]["evo-ws"]["watermark_cycle_seq"]
            latest_capsule = state_after_latest["workspaces"]["evo-ws"]["capsule_sha256"]
            self.assertEqual(latest_seq, rec_latest["cycle_seq"])

            # Replaying older run-1 must not regress evo-ws watermark
            replay_res = evolution.evolution_record(
                root,
                run_id="run-1",
                decisions=[{
                    "canonical_slug": "idea-1",
                    "source_id": "src-1",
                    "decision": "DEFERRED",
                    "reason": "Test concurrency",
                }],
            )
            self.assertEqual(replay_res["watermarks_updated"], 0)
            state_after_replay = json.loads((root / "config/evolution_state.local.json").read_text(encoding="utf-8"))
            self.assertEqual(state_after_replay["workspaces"]["evo-ws"]["watermark_cycle_seq"], latest_seq)
            self.assertEqual(state_after_replay["workspaces"]["evo-ws"]["capsule_sha256"], latest_capsule)

            # Truncated snapshot without valid completion marker is NOT reused
            evo_rel = evolution._resolve_evo_dir_rel(layout.detect_layout(root))
            runs_dir = root / evo_rel / "runs"
            runs_dir.mkdir(parents=True, exist_ok=True)
            fake_sha = "a" * 64
            trunc_snap = runs_dir / "2026-12-06T000000Z_run-trunc.md"
            trunc_snap.write_text(f"<!-- decisions_sha256={fake_sha} -->\n# Truncated\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "incomplete or truncated snapshot"):
                evolution._find_existing_run_snapshot(root, evo_rel, "run-trunc", fake_sha)

            # Clean row-based Markdown table cap (<= 150 lines, intact Markdown table rows)
            many = [
                {
                    "canonical_slug": f"row-{i}",
                    "source_id": "s",
                    "decision": "DEFERRED",
                    "reason": "x",
                    "cycle_seq": 1,
                    "run_id": "r",
                    "recorded_at": "2026-12-06T00:00:00Z",
                }
                for i in range(180)
            ]
            rendered, _ = evolution._project_ledger_markdown(
                {"schema_version": 1, "cycle_seq": 1, "entries": many, "archived_adopted": []},
                "0" * 64,
            )
            lines = rendered.splitlines()
            self.assertLessEqual(len(lines), 150)
            for ln in lines:
                if ln.startswith("|"):
                    self.assertTrue(ln.endswith("|"), ln)

    def test_runtimes_grandchild_timeout_proxy_filter_lazy_root_and_sync_parsers(self):
        # Early-exit parent leaving sleeping grandchild holding stdout pipe times out cleanly (< 2.5s)
        child_script = (
            "import subprocess, sys; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)']); "
            "print('parent-done', flush=True)"
        )
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            runtimes._run_bounded_subprocess(
                [sys.executable, "-B", "-c", child_script],
                cwd=ROOT,
                stdin="",
                env=runtimes._safe_runtime_environment(),
                timeout=0.4,
            )
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 3.0, f"timeout cleanup hung for {elapsed:.2f}s")

        # Proxy credential filtering preserves clean proxy and drops user:pass@ proxy
        with patch.dict(os.environ, {
            "HTTP_PROXY": "http://user:secret@proxy.internal:8080",
            "HTTPS_PROXY": "http://proxy.internal:8080",
            "NO_PROXY": "localhost,127.0.0.1",
        }):
            env = runtimes._safe_runtime_environment()
            self.assertNotIn("HTTP_PROXY", env)
            self.assertEqual(env.get("HTTPS_PROXY"), "http://proxy.internal:8080")
            self.assertEqual(env.get("NO_PROXY"), "localhost,127.0.0.1")

        # Lazy _default_core_root resolves cleanly
        self.assertTrue(runtimes._default_core_root().is_dir())

        # AntigravityCLIAdapter rejects .cmd on Windows upfront
        with patch.object(runtimes, "_is_windows", return_value=True):
            with self.assertRaisesRegex(ValueError, "native .exe"):
                runtimes.AntigravityCLIAdapter(ROOT, executable="agy.cmd")

        # sync_capabilities parser hardening
        with self.assertRaisesRegex(ValueError, "command|args|cwd"):
            sync_capabilities.parse_codex_mcp_list_json(json.dumps([
                {"name": "bad", "enabled": True, "transport": {"type": "stdio", "command": ["not", "str"], "args": "bad"}}
            ]))
        parsed_claude = sync_capabilities.parse_claude_mcp_list(
            "my-srv: https://example.com:8443/mcp - ✓ Connected\n"
            "space srv: node server.js - Failed to connect\n"
        )
        self.assertEqual(parsed_claude[0]["name"], "my-srv")
        self.assertEqual(parsed_claude[0]["handshake"], "PROTOCOL_OK")
        self.assertEqual(parsed_claude[1]["name"], "space srv")
        self.assertEqual(parsed_claude[1]["handshake"], "FAILED")
        self.assertNotIn("secret", sync_capabilities._sanitize_mcp_url("user:secret@example.com/api?k=1"))

    def test_web_bridge_skills_sync_linter_and_retrieval_router_hardening(self):
        with tempfile.TemporaryDirectory(prefix=".v142-sec-") as td:
            root = Path(td)
            _make_oss_base(root)
            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest("wb1", "software-tool", "WB1", "Web bridge", "worker", integrator="lead")
            factory.create(manifest)
            brief_rel = "workspaces/wb1/research/brief.md"
            (root / brief_rel).write_text("# Brief\nCheck architecture.\n", encoding="utf-8")

            # Blocked pack_context in dry_run exposes unified block_reason & consent_binding_mode
            blocked_job = Job(
                job_id="J-WB", objective="Pack", intent="RESEARCH", project="wb1", scope="s",
                inputs=[], outputs=[], allowed_reads=["workspaces/wb1"], allowed_writes=["workspaces/wb1"],
                forbidden_side_effects=["external_data_egress"], risk="low", constraints=[],
                acceptance_criteria=["ok"], required_capabilities=[], approval_gates={"data_egress": "PENDING"},
                integrator="lead",
            )
            dry_blocked = web_bridge.pack_context(
                root, "wb1", blocked_job, brief_rel, track="t1",
                files=(), target_provider="chatgpt_web", dry_run=True,
            )
            self.assertFalse(dry_blocked["egress_permitted_if_executed"])
            self.assertIn("block_reason", dry_blocked)
            self.assertIn("consent_binding_mode", dry_blocked)

            # ingest_return exposes context_binding_status and fails closed if work/web_packs is unreadable
            ret_md = root / "workspaces/wb1/research/RETURN_t1.md"
            ret_md.write_text(
                "JOB_ID: J-ING\nTRACK: t1\nCONTEXT_ID: ctx-0123456789abcdef\nBASELINE: working-tree\n# Findings\nAll good.\n",
                encoding="utf-8",
            )
            ret_md2 = root / "workspaces/wb1/research/RETURN_t2.md"
            ret_md2.write_text(
                "JOB_ID: J-ING\nTRACK: t2\nCONTEXT_ID: ctx-0123456789abcdef\nBASELINE: working-tree\n# Findings\nAll good.\n",
                encoding="utf-8",
            )
            ing_job = Job(
                job_id="J-ING", objective="Ingest", intent="RESEARCH", project="wb1", scope="s",
                inputs=[], outputs=[], allowed_reads=["workspaces/wb1"], allowed_writes=["workspaces/wb1"],
                forbidden_side_effects=["external_data_egress"], risk="low", constraints=[],
                acceptance_criteria=["ok"], required_capabilities=[], approval_gates={"ingest": "APPROVED"},
                integrator="lead",
            )
            ing_res = web_bridge.ingest_return(
                root, "wb1", ing_job, "t1", str(ret_md), gate="ingest",
            )
            self.assertEqual(ing_res["context_binding_status"], "UNBOUND_QUARANTINE_ONLY")
            # When local web_packs exist but JOB lacks read access to work/web_packs, ingest_return fails closed
            pack_dir = root / "workspaces/wb1/work/web_packs/t2-aaaaaaaaaaaa"
            pack_dir.mkdir(parents=True, exist_ok=True)
            (pack_dir / "CONTEXT.json").write_bytes(paths.json_bytes({"context_id": "ctx-1", "track": "t2", "job_id": "J-ING", "manifest_sha256": "a" * 64}))
            (pack_dir / "WEB_PACK_RECEIPT.json").write_bytes(paths.json_bytes({"manifest_sha256": "a" * 64}))
            narrow_ing_job = Job(
                job_id="J-ING", objective="Ingest narrow", intent="RESEARCH", project="wb1", scope="s",
                inputs=[], outputs=[], allowed_reads=["workspaces/wb1/research"], allowed_writes=["workspaces/wb1/work/web_returns", "workspaces/wb1/state"],
                forbidden_side_effects=["external_data_egress"], risk="low", constraints=[],
                acceptance_criteria=["ok"], required_capabilities=[], approval_gates={"ingest": "APPROVED"},
                integrator="lead",
            )
            with self.assertRaisesRegex(ValueError, "web_packs"):
                web_bridge.ingest_return(root, "wb1", narrow_ing_job, "t2", str(ret_md2), gate="ingest")

            # Conflicting duplicate metadata rejected, fenced blocks ignored
            with self.assertRaisesRegex(ValueError, "conflicting"):
                web_bridge._extract_return_metadata("TRACK: a\nTRACK: b\n")
            meta = web_bridge._extract_return_metadata("```md\nTRACK: fake\n```\nTRACK: real\n")
            self.assertEqual(meta.get("track"), "real")

            # skills_sync rejects userinfo and repo mismatch, strips query, rejects corrupt ZIP64 locator
            (root / "skills/curated_skill_sources.json").write_bytes(paths.json_bytes({
                "schema_version": 1,
                "sources": [{
                    "id": "bad-repo", "repo": "owner/repo", "url": "https://github.com/owner/repo",
                    "archive_url": "https://github.com/evil/other/archive/main.zip",
                    "ref": "main", "license": "MIT", "vendored": False,
                }],
            }))
            with self.assertRaisesRegex(ValueError, "does not match curated repo"):
                skills_sync.load_curated_sources(root)

            (root / "skills/curated_skill_sources.json").write_bytes(paths.json_bytes({
                "schema_version": 1,
                "sources": [{
                    "id": "bad-user", "repo": "owner/repo", "url": "https://github.com/owner/repo",
                    "archive_url": "https://u:p@github.com/owner/repo/archive/main.zip",
                    "ref": "main", "license": "MIT", "vendored": False,
                }],
            }))
            with self.assertRaisesRegex(ValueError, "credentials/userinfo"):
                skills_sync.load_curated_sources(root)

            # Corrupt ZIP64 locator rejected fail-closed
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("ok.txt", "hello")
            corrupt_zip = zbuf.getvalue() + b"PK\x06\x07" + (b"\x00" * 16)
            with self.assertRaisesRegex(ValueError, "ZIP64|zip"):
                skills_sync.extract_safe_zip(corrupt_zip, max_files=100, max_total_bytes=1024 * 1024)

            # L08 catches leaks in SVG and tests/*.py
            synthetic_tok = "sk-" + ("z" * 24)
            (root / "docs/assets/bad.svg").write_text(f"<svg>{synthetic_tok}</svg>\n", encoding="utf-8")
            (root / "tests/bad_test.py").write_text(f"KEY = '{synthetic_tok}'\n", encoding="utf-8")
            findings = linter._check_secret_pii_and_portability(root)
            self.assertTrue(any("bad.svg" in f for f in findings), findings)
            self.assertTrue(any("bad_test.py" in f for f in findings), findings)

        # Retrieval NFKC + comma-noun break + 4-letter plural stem + list negation preserved
        self.assertEqual(retrieval.words(retrieval.positive_query("skip code review, unit tests and release notes")), [])
        pos_noun = retrieval.words(retrieval.positive_query("without external dependencies, python unittest suite should run fast"))
        self.assertIn("python", pos_noun)
        self.assertIn("unittest", pos_noun)
        self.assertEqual(retrieval._stem("bugs"), "bug")
        self.assertEqual(retrieval._stem("logs"), "log")
        self.assertEqual(retrieval._stem("cookies"), "cookie")
        self.assertEqual(retrieval._stem("series"), "series")

        # Router ordered multi-canonical_owner tie-breaking
        mechs = {
            "clusters": [{
                "cluster_id": "security",
                "canonical_owner": ["security-review", "security-and-hardening"],
                "siblings_or_aliases": ["security-audit"],
            }]
        }
        viable1 = [{"item": {"id": "security-and-hardening"}, "score": 10.0}, {"item": {"id": "security-review"}, "score": 10.0}]
        winner1, reason1, _ = router._resolve_mechanism_tie(viable1, "security", mechs, viable1[0])
        self.assertEqual(winner1["item"]["id"], "security-review")
        self.assertEqual(reason1, "MECHANISM_OWNER:security")
        viable2 = [{"item": {"id": "security-audit"}, "score": 10.0}, {"item": {"id": "security-and-hardening"}, "score": 10.0}]
        winner2, reason2, _ = router._resolve_mechanism_tie(viable2, "security", mechs, viable2[0])
        self.assertEqual(winner2["item"]["id"], "security-and-hardening")
        self.assertEqual(reason2, "MECHANISM_OWNER:security")

    def test_astra_fixloop1_locks_claims_checkpoint_and_runtimes(self):
        with tempfile.TemporaryDirectory(prefix=".v142-fl1-lock-") as td:
            root = Path(td)
            _make_oss_base(root)
            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest("beta", "software-tool", "Beta", "Test", "worker", integrator="lead")
            factory.create(manifest)

            # A5: Ledger.read() uses shared lock (nested/concurrent reads do not self-deadlock or block)
            led_path = root / "workspaces/beta/state/ledger.jsonl"
            led = ledger.Ledger(led_path, root=root)
            led.append(
                "selected", job_id="J1", skill_id="demo-skill", host="antigravity",
                source="local", version="1.0.0", content_hash="a" * 64,
                evidence="workspaces/beta/_project/state.md", outcome="OBSERVED", notes="",
            )
            with led_path.open("rb", buffering=0) as s1, ledger._lock(s1, shared=True):
                rows = led.read()
                self.assertEqual(len(rows), 1)

            # A4: CheckpointStore.create rejects forged or shared lifecycle lock tokens, accepts genuine exclusive token
            cp = checkpoints.CheckpointStore(factory, "beta")
            forged = projects.WorkspaceLockToken(
                root.resolve(strict=True), "workspaces/beta/state/.lifecycle.lock", os.getpid(), True, object()
            )
            with self.assertRaisesRegex(ValueError, "active lifecycle lock token required"):
                cp.create("scope1", summary="Bad token", _lifecycle_lock_token=forged)
            with projects.workspace_lock(root, "workspaces/beta/state/.lifecycle.lock", shared=True) as sh_tok:
                with self.assertRaisesRegex(ValueError, "active lifecycle lock token required"):
                    cp.create("scope1", summary="Shared token", _lifecycle_lock_token=sh_tok)
            with projects.workspace_lock(root, "workspaces/beta/state/.lifecycle.lock") as ex_tok:
                rec = cp.create("scope1", summary="Genuine token checkpoint", _lifecycle_lock_token=ex_tok)
                self.assertEqual(rec["scope_id"], "scope1")

            # A1 & A2: TaskStoreWriterGuard creates per-task writer lock; FileClaimRegistry protects ACCEPTED evidence
            store = orchestration.TaskStore(factory, "beta")
            task = orchestration.Task(
                "beta", "t1", "Task 1", "worker", "lead",
                allowed_reads=("work/staging/t1",), allowed_writes=("work/staging/t1/out.txt",),
                acceptance_criteria=("ok",),
            )
            store.add(task)
            for st in ("READY", "CLAIMED", "IN_PROGRESS"):
                store.transition("t1", st, "worker")
            out_file = factory.resolve_project_path("beta", "work/staging/t1/out.txt")
            with store.writer("t1", "worker"):
                self.assertTrue((root / "workspaces/beta/state/.writer-t1.lock").is_file())
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("evidence payload\n", encoding="utf-8")
            ev = orchestration.FileEvidence("work/staging/t1/out.txt", projects.file_hash(out_file))
            store.transition("t1", "REVIEW", "worker", evidence=[ev])
            store.transition("t1", "ACCEPTED", "lead")
            claims = orchestration.FileClaimRegistry(factory, "beta")
            with self.assertRaisesRegex(ValueError, "overlap|claimed|reserved|conflict"):
                claims.acquire("other-worker", ["work/staging/t1/out.txt"])

        # A2-06: Credential-free proxy rejects query/fragment/non-root paths
        self.assertFalse(runtimes._is_credential_free_proxy("HTTPS_PROXY", "https://proxy.example/?token=secret"))
        self.assertFalse(runtimes._is_credential_free_proxy("HTTPS_PROXY", "https://proxy.example/path#frag"))
        self.assertTrue(runtimes._is_credential_free_proxy("HTTPS_PROXY", "https://proxy.example:8080/"))

        # A2-04 & A2-07: URL auth fingerprint rotates identity_hash; Claude disabled status mapped cleanly
        c1 = sync_capabilities.parse_codex_mcp_list_json(json.dumps([{
            "name": "srv", "enabled": True, "transport": {"type": "http", "url": "https://api.example/mcp?token=AAA"},
        }]))
        c2 = sync_capabilities.parse_codex_mcp_list_json(json.dumps([{
            "name": "srv", "enabled": True, "transport": {"type": "http", "url": "https://api.example/mcp?token=BBB"},
        }]))
        self.assertNotEqual(c1[0]["identity_hash"], c2[0]["identity_hash"])
        self.assertNotIn("AAA", json.dumps(c1))
        self.assertNotIn("BBB", json.dumps(c2))

        cl = sync_capabilities.parse_claude_mcp_list("demo: npx -y demo-mcp - disabled\n", observed_date="2026-12-06")
        self.assertEqual(len(cl), 1)
        self.assertFalse(cl[0]["enabled"])
        self.assertEqual(cl[0]["handshake"], "DISABLED")
        self.assertIsNone(cl[0]["verified_at"])

    def test_astra_fixloop1_projects_evolution_web_skills_frontmatter_linter(self):
        with tempfile.TemporaryDirectory(prefix=".v142-fl1-core-") as td:
            root = Path(td)
            _make_oss_base(root)
            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest("gamma", "software-tool", "Gamma", "Test", "worker", integrator="lead")
            factory.create(manifest)

            # P01: check_ready() rejects untouched bootstrap 00_onboarding_recon.md
            (root / "workspaces/gamma/_project/state.md").write_text(
                "# State — Gamma\n\nCommunication Mode: tech=balanced, domain=familiar\n\n"
                "Stage 3 READY: scope locked and verified.\n",
                encoding="utf-8",
            )
            ready_job = Job(
                job_id="J-GAMMA", objective="Ready", intent="CHECK", project="gamma", scope="s",
                inputs=[], outputs=[], allowed_reads=["workspaces/gamma"], allowed_writes=["workspaces/gamma"],
                forbidden_side_effects=[], risk="low", constraints=[], acceptance_criteria=["ok"],
                required_capabilities=[], approval_gates={"gate2_ready": "APPROVED"}, integrator="lead",
            )
            with self.assertRaisesRegex(ValueError, "untouched bootstrap skeleton"):
                factory.check_ready("gamma", ready_job)

            # P02: open_w5_subloop always keeps deliverables/v1 frozen even with custom frozen_deliverables
            with self.assertRaisesRegex(ValueError, "deliverables/v1"):
                factory.open_w5_subloop(
                    "gamma", mode="full_v2_upgrade",
                    target_deliverable="deliverables/v1",
                    frozen_deliverables=("deliverables/archive",),
                )

            # P04: 4-backtick fence containing 3-backtick line does not prematurely close W3 detector
            (root / "workspaces/gamma/_project/state.md").write_text(
                "# State\n\n````markdown\n```\nStage: W3\n````\nStage: W2\n",
                encoding="utf-8",
            )
            self.assertFalse(factory.is_w3_stage_active("gamma"))

            # P05: Standalone .pub public key allowed while private key & .ssh/ stay blocked
            self.assertEqual(projects.evidence_path("docs/id_ed25519.pub"), "docs/id_ed25519.pub")
            with self.assertRaisesRegex(ValueError, "credentials"):
                projects.evidence_path("docs/id_ed25519")
            with self.assertRaisesRegex(ValueError, "credentials"):
                projects.evidence_path(".ssh/id_ed25519.pub")

            # E01 & E04: invalid next_watermark fails BEFORE writing snapshot/ledger; replay keeps snooze_until
            bad_diff = {"workspaces": {"gamma": {"status": "CHANGED", "next_watermark": {"mode": "invalid"}}}}
            with self.assertRaisesRegex(ValueError, "invalid evolution_state mode"):
                evolution.evolution_record(
                    root, run_id="evo-bad", decisions=[], diff_report=bad_diff,
                    now="2026-12-06T00:00:00Z",
                )
            self.assertFalse((root / "workspaces/qa/runs/evolution_radar/DECISION_LEDGER.json").exists())

            good_diff = {
                "workspaces": {
                    "gamma": {
                        "status": "CHANGED",
                        "next_watermark": {"mode": "non_git", "capsule_sha256": "b" * 64, "files": {}},
                    }
                }
            }
            evolution.evolution_record(
                root, run_id="evo-ok", decisions=[], diff_report=good_diff,
                now="2026-12-06T01:00:00Z",
            )
            evolution.evolution_toggle(root, snooze_days=7, now="2026-12-06T02:00:00Z")
            before_prefs, _ = evolution.load_user_preferences(root)
            self.assertIsNotNone(before_prefs["evolution_radar"]["snooze_until"])
            evolution.evolution_record(
                root, run_id="evo-ok", decisions=[], diff_report=good_diff,
                now="2026-12-06T03:00:00Z",
            )
            after_prefs, _ = evolution.load_user_preferences(root)
            self.assertEqual(
                after_prefs["evolution_radar"]["snooze_until"],
                before_prefs["evolution_radar"]["snooze_until"],
            )
            self.assertEqual(after_prefs["evolution_radar"]["last_scan_at"], "2026-12-06T01:00:00Z")

            # S4-01 & S4-08: length-prefixed sync sweep isolates source "a" from "a-b" and user dirs; exact repo URL check
            cat_dir = root / "skills/local_catalog"
            cat_dir.mkdir(parents=True, exist_ok=True)
            stale_a = cat_dir / ".sync-1-a-deadbeef1234"
            stale_a.mkdir()
            (stale_a / ".apwu_sync_staging").write_bytes(b"")
            live_ab = cat_dir / ".sync-3-a-b-abcdef123456"
            live_ab.mkdir()
            (live_ab / "keep.txt").write_text("live", encoding="utf-8")
            user_notes = cat_dir / ".sync-a-notes"
            user_notes.mkdir()
            (user_notes / "note.txt").write_text("keep", encoding="utf-8")
            skills_sync._sweep_orphaned_sync_dirs(cat_dir, "a")
            self.assertFalse(stale_a.exists())
            self.assertTrue((live_ab / "keep.txt").is_file())
            self.assertTrue((user_notes / "note.txt").is_file())

            (root / "skills/curated_skill_sources.json").write_bytes(paths.json_bytes({
                "schema_version": 1,
                "sources": [{
                    "id": "prefix-mismatch", "repo": "org/tool", "url": "https://github.com/org/toolbox",
                    "ref": "main", "license": "MIT", "vendored": False,
                }],
            }))
            with self.assertRaisesRegex(ValueError, "does not match repo"):
                skills_sync.load_curated_sources(root)

            # S4-02, S4-06 & S4-07: empty expected_context_id rejected; {} receipt not trusted; 4-backtick fence respected
            ret_md = root / "workspaces/gamma/RETURN_r1.md"
            ret_md.write_text(
                "job_id: J-GAMMA\ntrack: r1\ncontext_id: ctx-1234567890abcdef\nbaseline: main\n\n"
                "````markdown\n```\njob_id: FAKE\n````\n",
                encoding="utf-8",
            )
            meta = web_bridge._extract_return_metadata(ret_md.read_text(encoding="utf-8"))
            self.assertEqual(meta["job_id"], "J-GAMMA")
            with self.assertRaisesRegex(ValueError, "expected_context_id must be a non-empty string"):
                web_bridge.ingest_return(root, "gamma", ready_job, "r1", str(ret_md), expected_context_id="", dry_run=True)

            bad_pack = root / "workspaces/gamma/work/web_packs/r1-bad"
            bad_pack.mkdir(parents=True, exist_ok=True)
            (bad_pack / "CONTEXT.json").write_bytes(paths.json_bytes({
                "job_id": "J-GAMMA", "project_id": "gamma", "track": "r1", "context_id": "ctx-1234567890abcdef",
            }))
            (bad_pack / "WEB_PACK_RECEIPT.json").write_text("{}", encoding="utf-8")
            dry_ing = web_bridge.ingest_return(root, "gamma", ready_job, "r1", str(ret_md), dry_run=True)
            self.assertEqual(dry_ing["context_binding_status"], "UNBOUND_QUARANTINE_ONLY")

        # S4-09: frontmatter.parse handles multibyte UTF-8 split at byte 65536 in body
        fm_header = b"---\nname: utf8-split\ndescription: Valid frontmatter\n---\n"
        pad_len = frontmatter._MAX_FRONTMATTER_BYTES - len(fm_header) - 1
        body_payload = fm_header + (b"a" * pad_len) + "ệ".encode("utf-8") + b"\n"
        parsed_fm = frontmatter.parse(body_payload)
        self.assertEqual(parsed_fm["name"], "utf8-split")
        self.assertFalse(any(not iss.startswith("missing:") for iss in parsed_fm["issues"]))

        # S4-10: deeply nested JSON triggers RecursionError finding rather than crashing linter
        deep_json = ("[" * 5000) + ("]" * 5000)
        deep_hits = linter.scan_text_for_leaks(deep_json, is_json=True)
        self.assertTrue(any("JSON_RECURSION_LIMIT" in h for h in deep_hits), deep_hits)

    def test_astra_fixloop1_licenses_and_retrieval(self):
        with tempfile.TemporaryDirectory(prefix=".v142-fl1-lic-") as td:
            root = Path(td)
            _make_oss_base(root)
            (root / "LICENSE").write_text(MIT_LICENSE_TEXT, encoding="utf-8")

            # S5-03: MIT pack with GPL-3.0-only or AGPL-3.0-only in NOTICE rejected
            for bad_spdx in ("GPL-3.0-only", "AGPL-3.0-only"):
                pack = root / f"skills/third-party/notice-{bad_spdx.lower()}"
                pack.mkdir(parents=True)
                (pack / "LICENSE").write_text(MIT_LICENSE_TEXT, encoding="utf-8")
                (pack / "NOTICE").write_text(f"Bundled dep: SPDX-License-Identifier: {bad_spdx}\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "disallowed license notice"):
                    catalog.verify_upstream_license(pack)
                shutil.rmtree(pack)

            # S5-02: third-party SKILL.md declaring AGPL-3.0 inside MIT pack rejected; LICENSE.txt pointer in Apache-2.0 passes
            bad_tp = root / "skills/third-party/tp-bad/bad-skill"
            bad_tp.mkdir(parents=True)
            (bad_tp.parent / "LICENSE").write_text(MIT_LICENSE_TEXT, encoding="utf-8")
            (bad_tp / "SKILL.md").write_text(
                "---\nname: bad-skill\ndescription: Bad\nlicense: AGPL-3.0\n---\nBody\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "disallowed skill frontmatter license"):
                catalog.build_oss(root)
            shutil.rmtree(bad_tp.parent)

            ok_ap = root / "skills/third-party/tp-apache/good-skill"
            ok_ap.mkdir(parents=True)
            (ok_ap.parent / "LICENSE.txt").write_text(
                "Apache License\nVersion 2.0, January 2004\n"
                "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION\n",
                encoding="utf-8",
            )
            (ok_ap / "SKILL.md").write_text(
                "---\nname: good-skill\ndescription: Good\nlicense: Complete terms in LICENSE.txt\n---\nBody\n",
                encoding="utf-8",
            )
            built = catalog.build_oss(root)
            self.assertIn("good-skill", [r["id"] for r in built["canonical"]])

        # S5-05 & S5-06: acronym plural + news preservation + finite-verb comma clause break
        self.assertEqual(retrieval.words("APIs API news"), ["api", "api", "news"])
        pos_words = retrieval.words(retrieval.positive_query("without dependencies, Python builds and tests pass"))
        for expected in ("python", "build", "test", "pass"):
            self.assertIn(expected, pos_words)
        self.assertEqual(retrieval.words(retrieval.positive_query("skip code review, unit tests and release notes")), [])


if __name__ == "__main__":
    unittest.main()

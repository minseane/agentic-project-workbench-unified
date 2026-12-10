"""Starter verification suite for the clean OSS Agent Workbench layout."""
from dataclasses import asdict
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import catalog, doctor, host, ledger, linter, loader, orchestration, paths, projects, router, runtimes, skills_sync, sync_capabilities  # noqa: E402
from workbench_core.doctor import run_doctor, verify_core  # noqa: E402
from workbench_core.layout import OSS_LAYOUT, detect_layout, discover_repo_root  # noqa: E402
from workbench_core.linter import lint  # noqa: E402
from workbench_core.loader import load  # noqa: E402
from workbench_core.models import Job  # noqa: E402
from workbench_core.paths import digest, json_bytes  # noqa: E402
from workbench_core.projects import ProjectFactory, ProjectManifest  # noqa: E402
from workbench_core.router import route  # noqa: E402
from workbench_core.skills_sync import list_curated_sources, sync_curated_source  # noqa: E402


class AgentWorkbenchStarterTests(unittest.TestCase):
    def test_oss_layout_doctor_and_linter_pass(self):
        self.assertEqual(detect_layout(ROOT).mode, OSS_LAYOUT.mode)
        self.assertEqual(discover_repo_root(SRC / "workbench_core/cli.py"), ROOT)
        portable = os.environ.get("WORKBENCH_PORTABLE_CI") == "1"
        report = lint(ROOT, portable=portable)
        self.assertEqual(report["status"], "PASS", report["errors"])
        doc = run_doctor(ROOT, portable=portable)
        self.assertEqual(doc["status"], "PASS", doc["lint"]["errors"])
        self.assertEqual(doc["layout"], "oss")
        self.assertIn(doc["catalog_mode"], {"OSS_STARTER_SKILLS", "OSS_WITH_LOCAL_CATALOG"})

    def test_oss_skill_catalog_counts_and_permissive_licenses(self):
        counts = catalog.validate_oss(ROOT)
        self.assertEqual(counts["core"], 3)
        self.assertEqual(counts["third_party"], 86)
        self.assertEqual(counts["canonical"], 89)
        self.assertEqual(counts["active"], counts["canonical"])

        root_lic = (ROOT / "LICENSE").read_text(encoding="utf-8-sig")
        self.assertIn("MIT License", root_lic)
        self.assertIn("Copyright (c) 2026 Minsea", root_lic)

        compact = ROOT / catalog.OSS_COMPACT_REGISTRY
        self.assertTrue(compact.is_file())
        self.assertLess(compact.stat().st_size, 48 * 1024)

        expected_packs = {
            "obra-superpowers": ("MIT", 15),
            "mattpocock-skills": ("MIT", 15),
            "everything-claude-code": ("MIT", 20),
            "context-engineering-skills": ("MIT", 11),
            "gstack": ("MIT", 2),
            "tronghieu-agent-skills": ("MIT", 4),
            "addyosmani-agent-skills": ("MIT", 4),
            "awesome-copilot": ("MIT", 1),
            "osipchuk-agent-skills": ("MIT", 2),
            "poka-yoke": ("MIT", 1),
            "inanna-malick-agent-skills": ("MIT", 3),
            "jurgendn-agent-skills": ("MIT", 1),
            "magnus919-agent-skills": ("MIT", 1),
            "radarist-analytic-skills": ("MIT", 2),
            "anthropic-skills": ("Apache-2.0", 3),
            "openai-skills": ("Apache-2.0", 1),
        }
        tp_dir = ROOT / "skills/third-party"
        packs = [p for p in sorted(tp_dir.iterdir()) if p.is_dir()]
        self.assertEqual({p.name for p in packs}, set(expected_packs))
        for upstream in packs:
            spdx, _ = catalog.verify_upstream_license(upstream)
            self.assertEqual(spdx, expected_packs[upstream.name][0])
            skill_count = len(list(upstream.glob("*/SKILL.md")))
            self.assertEqual(skill_count, expected_packs[upstream.name][1], upstream.name)

        with tempfile.TemporaryDirectory(prefix=".aw-lic-") as td:
            tmp = Path(td)
            bsd_dir = tmp / "bsd-pack"
            bsd_dir.mkdir()
            (bsd_dir / "LICENSE").write_text(
                "Redistribution and use in source and binary forms, with or without modification.\n"
                "THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS.",
                encoding="utf-8",
            )
            self.assertEqual(catalog.verify_upstream_license(bsd_dir)[0], "BSD")

            gpl_dir = tmp / "gpl-pack"
            gpl_dir.mkdir()
            (gpl_dir / "LICENSE").write_text(
                "GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\nTERMS AND CONDITIONS", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "disallowed copyleft"):
                catalog.verify_upstream_license(gpl_dir)

            agpl_dir = tmp / "agpl-pack"
            agpl_dir.mkdir()
            (agpl_dir / "LICENSE").write_text(
                "GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3, 19 November 2007\nTERMS AND CONDITIONS", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "disallowed copyleft"):
                catalog.verify_upstream_license(agpl_dir)

            stub_mit = tmp / "stub-mit"
            stub_mit.mkdir()
            (stub_mit / "LICENSE").write_text("MIT License", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing approved OSS permissive license"):
                catalog.verify_upstream_license(stub_mit)

            nested_conflict = tmp / "nested-conflict"
            (nested_conflict / "sub").mkdir(parents=True)
            (nested_conflict / "LICENSE").write_text(
                "MIT License\nPermission is hereby granted, free of charge.\nTHE SOFTWARE IS PROVIDED \"AS IS\".",
                encoding="utf-8",
            )
            (nested_conflict / "sub/LICENSE").write_text(
                "Redistribution and use in source and binary forms, with or without modification.\n"
                "THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS.",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "conflicting nested license"):
                catalog.verify_upstream_license(nested_conflict)

            bad_notice = tmp / "bad-notice"
            (bad_notice / "sub").mkdir(parents=True)
            (bad_notice / "LICENSE").write_text(
                "MIT License\nPermission is hereby granted, free of charge.\nTHE SOFTWARE IS PROVIDED \"AS IS\".",
                encoding="utf-8",
            )
            (bad_notice / "sub/NOTICE").write_text("Includes LGPL component", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disallowed license notice"):
                catalog.verify_upstream_license(bad_notice)

            ccnc_dir = tmp / "ccnc-pack"
            ccnc_dir.mkdir()
            (ccnc_dir / "LICENSE").write_text("Creative Commons Attribution-NonCommercial 4.0 (CC-BY-NC)", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disallowed"):
                catalog.verify_upstream_license(ccnc_dir)

            empty_dir = tmp / "no-lic-pack"
            empty_dir.mkdir()
            with self.assertRaisesRegex(ValueError, "missing LICENSE"):
                catalog.verify_upstream_license(empty_dir)

        curated = list_curated_sources(ROOT)
        vendored_ids = {row["id"] for row in curated["sources"] if row["vendored"]}
        optin_ids = {row["id"] for row in curated["sources"] if not row["vendored"]}
        self.assertEqual(vendored_ids, set(expected_packs))
        self.assertEqual(optin_ids, {"anthropic-knowledge-work-plugins", "anthropic-claude-plugins", "k-dense-scientific-skills"})

    def test_route_and_hash_checked_load_core_and_third_party(self):
        index = json.loads((ROOT / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))
        for sid, scope in (("workbench-router", "CORE"), ("systematic-debugging", "GENERAL")):
            decision = route(index, sid, host="codex", project_scope=scope)
            self.assertEqual(decision["status"], "SELECTED", sid)
            loaded = load(
                ROOT,
                decision["primary"],
                approved_roots=["skills/core", "skills/third-party", "skills/local_catalog"],
            )
            self.assertEqual(loaded["status"], "read")
            self.assertEqual(loaded["sha256"], decision["primary"]["sha256"])

        for left, right in (
            ("writing-plans", "plan-canvas"),
            ("plan-canvas", "writing-plans"),
            ("writing-plans", "to-spec"),
            ("executing-plans", "plan-orchestrate"),
            ("plan-orchestrate", "executing-plans"),
            ("implement-spec", "executing-plans"),
        ):
            conflict_decision = route(
                index,
                left,
                host="codex",
                supporting={right: "competing lane"},
            )
            conflict_reasons = {row["id"]: row["reason"] for row in conflict_decision["rejected"]}
            self.assertEqual(conflict_reasons.get(right), "SKILL_CONFLICT", (left, right))

    def test_curated_skills_sync_extracts_cleanly_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory(prefix=".aw-sync-") as td:
            tmp = Path(td)
            (tmp / "src/workbench_core").mkdir(parents=True)
            (tmp / "config").mkdir(parents=True)
            (tmp / "skills").mkdir(parents=True)
            (tmp / "skills/curated_skill_sources.json").write_bytes(json_bytes({
                "schema_version": 1,
                "sources": [{
                    "id": "demo-ext",
                    "repo": "example/demo-ext",
                    "url": "https://github.com/example/demo-ext",
                    "ref": "main",
                    "license": "MIT",
                    "vendored": False,
                }],
            }))

            class FakeResp:
                def __init__(self, payload):
                    self._payload = payload

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def read(self, n=-1):
                    return self._payload[:n] if n >= 0 else self._payload

            good_zip = io.BytesIO()
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr(
                    "demo-ext-main/LICENSE",
                    'MIT License\nPermission is hereby granted, free of charge.\nTHE SOFTWARE IS PROVIDED "AS IS".\n',
                )
                zf.writestr("demo-ext-main/skills/hello/SKILL.md", "---\nname: hello\ndescription: Hi\n---\n")
            res = sync_curated_source(tmp, "demo-ext", urlopen_fn=lambda *_a, **_kw: FakeResp(good_zip.getvalue()))
            self.assertEqual(res["status"], "SYNCED")
            self.assertEqual(res["activation"], "STAGED_ONLY_NOT_AUTO_ROUTED")
            self.assertTrue((tmp / "skills/local_catalog/demo-ext/LOCAL_SYNC_MANIFEST.json").is_file())

            bad_zip = io.BytesIO()
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("demo-ext-main/../../etc/passwd", "x")
            with self.assertRaisesRegex(ValueError, "unsafe relative path"):
                sync_curated_source(tmp, "demo-ext", urlopen_fn=lambda *_a, **_kw: FakeResp(bad_zip.getvalue()))

    def test_project_factory_oss_lifecycle_in_temp_workspace(self):
        with tempfile.TemporaryDirectory(prefix=".aw-proj-") as td:
            tmp = Path(td)
            (tmp / "src/workbench_core").mkdir(parents=True)
            (tmp / "config").mkdir(parents=True)
            (tmp / "skills").mkdir(parents=True)
            (tmp / "templates").mkdir(parents=True)
            (tmp / "config/project_registry.json").write_bytes(json_bytes({"schema_version": 1, "projects": []}))
            (tmp / "templates/software-tool").mkdir(parents=True)
            (tmp / "templates/software-tool/PROJECT.json").write_bytes(
                (ROOT / "templates/software-tool/PROJECT.json").read_bytes()
            )
            factory = ProjectFactory(tmp)
            self.assertEqual(factory.projects_dir, "workspaces")
            manifest = ProjectManifest(
                project_id="demo-tool",
                project_type="software-tool",
                name="Demo Tool",
                objective="Test isolated OSS project scaffolding.",
                owner="maintainer",
                integrator="maintainer",
            )
            created = factory.create(manifest)
            self.assertEqual(created.project_id, "demo-tool")
            self.assertEqual(factory.lifecycle("demo-tool"), "ACTIVE")
            self.assertTrue((tmp / "workspaces/demo-tool/PROJECT.json").is_file())

    def test_cli_subprocess_smoke(self):
        with tempfile.TemporaryDirectory(prefix=".aw-ext-") as ext_cwd:
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "workbench_core", "--json", "skills-sync", "--list"],
                cwd=ext_cwd,
                env={"PYTHONPATH": str(SRC), "PATH": ""},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            parsed = json.loads(proc.stdout)
            self.assertEqual(parsed["status"], "OK")

            fake_pkg = Path(ext_cwd) / "workbench_core"
            fake_pkg.mkdir()
            (fake_pkg / "cli.py").write_text("def main(): raise RuntimeError('shadowed!')\n", encoding="utf-8")
            wb_proc = subprocess.run(
                [sys.executable, "-B", str(ROOT / "wb.py"), "--json", "doctor"],
                cwd=ext_cwd,
                env={**os.environ, "PYTHONPATH": ext_cwd},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(wb_proc.returncode, 0, wb_proc.stderr)
            doc = json.loads(wb_proc.stdout)
            self.assertEqual(doc["status"], "PASS")
            self.assertEqual(doc["layout"], "oss")

    def test_zero_secrets_and_home_paths_across_repository(self):
        secret_pat = re.compile(
            r"gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
            "\x2d----BEGIN [A-Z ]*PRIVATE KEY\x2d----"
        )
        home_pat = re.compile(r"(?:[A-Za-z]:[/\\]Users[/\\][^/\\\s\"'`<>]+|/(?:Users|home)/[^/\s\"'`<>]+)")
        known_bins = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".pdf"}
        prune_dirs = {".git", "__pycache__", ".venv", "venv", "node_modules", "workspaces", "local_catalog"}

        def real_home_hits(content):
            hits = []
            for m in home_pat.findall(content):
                seg = re.split(r"[/\\]", m)[-1].rstrip(",;:)")
                if seg == "..." or seg.startswith(("<", "$", "%")):
                    continue
                hits.append(m)
            return hits

        hits = []
        for dirpath, dirnames, filenames in os.walk(ROOT, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = [
                d for d in sorted(dirnames)
                if d not in prune_dirs and not (d == "local_catalog" and current.name == "skills")
            ]
            for fname in sorted(filenames):
                path = current / fname
                if path.is_symlink() or paths.is_junction(path):
                    continue
                rel = path.relative_to(ROOT).as_posix()
                if path.name.endswith(".local.json"):
                    continue
                try:
                    text = path.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    if path.suffix.lower() not in known_bins:
                        hits.append(f"unexpected-encoding:{rel}")
                    continue
                if secret_pat.search(text) or real_home_hits(text):
                    hits.append(rel)
        self.assertEqual(hits, [], f"Leaks detected: {hits}")

    def test_v120_hardening_c01_c03_and_m01_m17_and_injection_non_exec(self):
        with tempfile.TemporaryDirectory(prefix=".aw-v120-") as td:
            oss = Path(td)
            for rel in (
                "src/workbench_core", "config", "templates/software-tool",
                "skills/core/inj", "skills/registry", "workspaces",
            ):
                (oss / rel).mkdir(parents=True, exist_ok=True)
            (oss / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            (oss / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
            (oss / "README.md").write_text("# Demo\n", encoding="utf-8")
            (oss / "docs").mkdir(exist_ok=True)
            (oss / "docs/architecture.md").write_text("# Arch\n", encoding="utf-8")
            (oss / "config/harness_surfaces.json").write_bytes(json_bytes({
                "schema_version": 1,
                "surfaces": {"LOCKED": ["src/workbench_core/**"], "EDITABLE": ["docs/**"], "APPEND_ONLY": ["workspaces/**"], "HUMAN_CONTROLLED": ["AGENTS.md"]},
            }))
            (oss / "config/project_registry.json").write_bytes(json_bytes({
                "schema_version": 1,
                "projects": [],
            }))
            for cname in ("plugin_registry", "mcp_registry", "cli_registry"):
                (oss / f"config/{cname}.json").write_bytes(json_bytes({
                    "schema_version": 2 if cname == "mcp_registry" else 1,
                    "totals": {},
                    "entries": [],
                }))
            (oss / "config/runtime_profiles.json").write_bytes(json_bytes({
                "schema_version": 1,
                "qa_fallback_order": ["codex"],
                "runtimes": {"codex": {"executable_nt": "codex.cmd", "executable_posix": "codex", "timeout": 10}},
            }))
            (oss / "config/private_leak_rules.json").write_bytes(json_bytes({
                "schema_version": 1,
                "domain_terms": ["forbidden-domain-marker"],
                "oss_private_terms": ["forbidden-private-marker"],
                "protected_branches": [],
            }))
            (oss / "templates/software-tool/PROJECT.json").write_bytes(
                (ROOT / "templates/software-tool/PROJECT.json").read_bytes()
            )
            (oss / "templates/project-manifest.schema.json").write_bytes(
                (ROOT / "templates/project-manifest.schema.json").read_bytes()
            )
            (oss / "skills/curated_skill_sources.json").write_bytes(
                (ROOT / "skills/curated_skill_sources.json").read_bytes()
            )
            inj_payload = (
                "---\nname: inj\ndescription: Injection non-execution check\nlicense: MIT\n---\n"
                "$(echo pwned > evil.txt)\n"
            )
            (oss / "skills/core/inj/SKILL.md").write_bytes(inj_payload.encode("utf-8"))

            # M06: build_oss keeps CORE/GENERAL static scopes even with projects in project_registry
            catalog.write_oss_registry(oss)
            idx_data = json.loads((oss / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))
            self.assertEqual(idx_data["canonical"][0]["project_scopes"], ["CORE", "GENERAL"])

            # C01 + M02: runtime authorize under workspaces/ in OSS + unified _run_streaming deadline
            stage_rel = "workspaces/custom-rt/work/staging/t1"
            (oss / stage_rel).mkdir(parents=True, exist_ok=True)
            ws_job = Job(
                job_id="oss-ws", objective="Authorize OSS runtime", intent="BUILD",
                project="custom-rt", scope="oss", inputs=[], outputs=[],
                allowed_reads=[stage_rel], allowed_writes=[stage_rel],
                forbidden_side_effects=[], risk="low", constraints=[],
                acceptance_criteria=["ok"], required_capabilities=[],
                approval_gates={"edit": "APPROVED"}, integrator="lead",
            )
            rt = runtimes.CodexCLIAdapter(oss)
            self.assertIn("workspace-write", rt.build_command(
                write=True, approved=True, contract=ws_job, gate="edit", workspace_rel=stage_rel
            ))
            bounded_rt = runtimes.CodexCLIAdapter(oss, timeout=0.3)
            started_t = time.monotonic()
            with self.assertRaises(TimeoutError):
                bounded_rt._run_streaming([sys.executable, "-c", "import time; time.sleep(5)"], oss, "", None, None)
            self.assertLess(time.monotonic() - started_t, 3.0)

            # C02 + M08 + M12: exclusive mkstemp, local overlay, and endpoint identity_hash invalidation
            (oss / "config/mcp_registry.local.json.tmp").mkdir()
            parsed_a = sync_capabilities.parse_codex_mcp_list_json(json.dumps([{
                "name": "srv", "enabled": True,
                "transport": {"type": "http", "url": "https://user:pass@mcp.example.com/v1?key=1"},
            }]))
            parsed_b = sync_capabilities.parse_codex_mcp_list_json(json.dumps([{
                "name": "srv", "enabled": True,
                "transport": {"type": "http", "url": "https://changed.example.com/v1"},
            }]))
            self.assertNotEqual(parsed_a[0]["identity_hash"], parsed_b[0]["identity_hash"])
            prior = [{**parsed_a[0], "handshake": "VERIFIED", "verified_at": "2026-12-03", "evidence": "ok"}]
            self.assertEqual(sync_capabilities._merge_mcp_entries(prior, {"codex": parsed_b})[0][0]["handshake"], "UNTESTED")
            sync_capabilities._atomic_write_bytes(oss / "config/mcp_registry.local.json", json_bytes({
                "schema_version": 2,
                "totals": {"codex": {"configured": 1, "enabled": 1, "disabled": 0}},
                "entries": prior,
            }))
            self.assertEqual(host.adapter("codex", root=oss).capability("mcp:handshake"), "AVAILABLE")

            # M11 + custom private_leak_rules.json: .venv ignored, custom leak flagged cleanly
            (oss / ".venv/lib").mkdir(parents=True)
            (oss / ".venv/lib/x.py").write_text("raise NotImplementedError\n", encoding="utf-8")
            self.assertEqual(lint(oss)["status"], "PASS")
            (oss / "docs/bad.md").write_text("Contains forbidden-domain-marker\n", encoding="utf-8")
            self.assertEqual(lint(oss)["status"], "FAIL")
            (oss / "docs/bad.md").unlink()

            # M17: unregistered orphan dir error
            (oss / "workspaces/orphan-ws").mkdir(parents=True)
            factory = ProjectFactory(oss)
            with self.assertRaisesRegex(ValueError, "unregistered orphan workspace directory"):
                factory.create(ProjectManifest(
                    project_id="orphan-ws", project_type="software-tool",
                    name="Orphan", objective="Test", owner="me", integrator="me",
                ))

            # C03 + M09: integrate collision & non-matching temp preservation via real OSS ProjectFactory + TaskStore
            factory.create(ProjectManifest(
                project_id="demo-app", project_type="software-tool",
                name="Demo App", objective="Obj", owner="worker", integrator="lead",
            ))
            # Re-verify M06 after demo-app is registered in config/project_registry.json
            catalog.write_oss_registry(oss)
            idx_after = json.loads((oss / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))
            self.assertEqual(idx_after["canonical"][0]["project_scopes"], ["CORE", "GENERAL"])

            from hashlib import sha256
            store = orchestration.TaskStore(factory, "demo-app")
            src_rel = "work/staging/t1/result.md"
            store.add(orchestration.Task(
                project_id="demo-app", task_id="t1", objective="Obj",
                owner="worker", integrator="lead",
                acceptance_criteria=("ok",), allowed_writes=(src_rel,),
            ))
            for st in ("READY", "CLAIMED", "IN_PROGRESS"):
                store.transition("t1", st, "worker")
            with store.writer("t1", "worker"):
                store.factory.resolve_project_path("demo-app", src_rel).write_bytes(b"ok")
            ev = orchestration.FileEvidence(src_rel, sha256(b"ok").hexdigest())
            store.transition("t1", "REVIEW", "worker", evidence=(ev,))
            store.transition("t1", "ACCEPTED", "lead")
            dest_dir = store.factory.resolve_project_path("demo-app", "deliverables")
            dest_dir.mkdir(parents=True, exist_ok=True)
            (dest_dir / "dest.txt.integrating").write_text("keep-me", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected non-matching integration temporary file"):
                store.integrate("t1", "lead", {src_rel: "deliverables/dest.txt"})
            self.assertEqual((dest_dir / "dest.txt.integrating").read_text(encoding="utf-8"), "keep-me")

            # M15: SENSITIVE allows prose and blocks secrets
            self.assertIsNone(ledger.SENSITIVE.search("password policy and bearer token guide"))
            self.assertIsNotNone(ledger.SENSITIVE.search("api_key=synthetic-secret"))

            # M01 + M13 + v1.5.1: verify-core calls lint() once, emits verification_scope, fails on 0 tests & rejects non-FULL
            with patch("workbench_core.doctor.lint", wraps=doctor.lint) as oss_lint_spy:
                vc = verify_core(oss, portable=True, test_runner=lambda *_a, **_kw: {"status": "PASS", "tests_ran": 1})
                self.assertEqual(oss_lint_spy.call_count, 1)
            self.assertEqual(vc["status"], "PASS")
            self.assertEqual(vc["verification_scope"], "FULL")
            self.assertIs(vc["tests_skipped"], False)
            self.assertEqual(vc["skipped_stages"], [])
            self.assertEqual(vc["stages"]["doctor"]["qa_evidence_status"], "PLANNED_FROM_EXECUTABLE_PRESENCE")
            self.assertIn("L07_LOCKED_SURFACE_GUARD", vc["stages"]["lint"]["skipped_checks"])
            self.assertIs(doctor.require_full_verification(vc), vc)
            vc_skip = verify_core(oss, portable=True, skip_tests=True)
            self.assertEqual(vc_skip["verification_scope"], "PARTIAL_SKIP_TESTS")
            self.assertIs(vc_skip["tests_skipped"], True)
            self.assertEqual(vc_skip["skipped_stages"], ["unittest"])
            with self.assertRaises(ValueError):
                doctor.require_full_verification(vc_skip)
            vc_sub = verify_core(
                oss, portable=True, test_pattern="test_starter.py",
                test_runner=lambda *_a, **_kw: {"status": "PASS", "tests_ran": 1},
            )
            self.assertEqual(vc_sub["verification_scope"], "TARGETED_SUBSET")
            self.assertEqual(vc_sub["test_pattern"], "test_starter.py")
            with self.assertRaises(ValueError):
                doctor.require_full_verification(vc_sub)
            with self.assertRaises(ValueError):
                verify_core(oss, portable=True, skip_tests=True, test_pattern="test_starter.py")
            spoof_nested = dict(
                vc,
                stages=dict(vc["stages"], unittest={"status": "PASS", "tests_ran": 1, "test_pattern": "test_starter.py"}),
            )
            with self.assertRaises(ValueError):
                doctor.require_full_verification(spoof_nested)
            spoof_rc = dict(
                vc,
                stages=dict(vc["stages"], unittest={"status": "PASS", "returncode": 1, "tests_ran": 1}),
            )
            with self.assertRaises(ValueError):
                doctor.require_full_verification(spoof_rc)
            with patch.object(doctor.subprocess, "run") as mrun:
                mrun.return_value = subprocess.CompletedProcess([], 0, "", "Ran 0 tests in 0.000s\n\nOK")
                self.assertEqual(doctor._default_test_runner(oss)["status"], "FAIL")

            # RS-C04: injection payload is loaded strictly as raw bytes without execution
            dec = route(idx_data, "inj", host="codex", project_scope="CORE")
            self.assertFalse(dec["plan"]["executes_skills"])
            load_job = Job(
                job_id="load-inj", objective="Read only", intent="READ",
                project="demo-app", scope="oss", inputs=[], outputs=[],
                allowed_reads=["skills/core/inj/SKILL.md"], allowed_writes=[],
                forbidden_side_effects=[], risk="low", constraints=[],
                acceptance_criteria=["ok"], required_capabilities=[],
                approval_gates={}, integrator="lead",
            )
            loaded = load(oss, dec["primary"], approved_roots=["skills/core"], contract=load_job)
            self.assertEqual(loaded["bytes"].decode("utf-8"), inj_payload)
            self.assertFalse((oss / "evil.txt").exists())

            # V12-03 (M02): default stream=False ALSO enforces unified deadline with descendant-held pipe
            with tempfile.TemporaryDirectory(prefix=".aw-pipe-", ignore_cleanup_errors=True) as ptd:
                p_root = Path(ptd)
                (p_root / "src/workbench_core").mkdir(parents=True)
                (p_root / "config").mkdir()
                (p_root / "skills").mkdir()
                (p_root / "config/runtime_profiles.json").write_bytes((oss / "config/runtime_profiles.json").read_bytes())
                (p_root / "docs").mkdir()

                class ChildPipeFixture(runtimes.CodexCLIAdapter):
                    script = ""

                    def build_command(self, **kw):
                        self._authorize(kw["write"], kw["approved"], contract=kw["contract"],
                                        gate=kw["gate"], workspace_rel=kw["workspace_rel"])
                        return [sys.executable, "-c", self.script]

                    def _binary(self):
                        return sys.executable

                    def _prompt(self, cmd, prompt):
                        return cmd, prompt

                read_job = Job(
                    job_id="pipe-j", objective="Read", intent="READ", project="demo-app",
                    scope="oss", inputs=[], outputs=[], allowed_reads=["docs"], allowed_writes=[],
                    forbidden_side_effects=[], risk="low", constraints=[], acceptance_criteria=["ok"],
                    required_capabilities=[], approval_gates={}, integrator="lead",
                )
                timeout_rt = ChildPipeFixture(p_root, timeout=3.0)
                for stream_flag in (False, True):
                    started = p_root / f"descendant-started-{stream_flag}"
                    descendant_script = (
                        "from pathlib import Path; import time; "
                        f"Path({str(started)!r}).touch(); time.sleep(7)"
                    )
                    timeout_rt.script = (
                        "import subprocess, sys, time; "
                        f"subprocess.Popen([sys.executable, '-c', {descendant_script!r}], "
                        f"cwd={str(p_root.parent)!r}); time.sleep(9)"
                    )
                    t0 = time.monotonic()
                    with self.assertRaises(TimeoutError):
                        timeout_rt.run("ping", cwd=p_root / "docs", contract=read_job,
                                       workspace_rel="docs", stream=stream_flag)
                    self.assertLess(time.monotonic() - t0, 5.0, f"stream={stream_flag}")
                    self.assertTrue(started.is_file(), f"descendant missed startup before timeout, stream={stream_flag}")

                capture_rt = ChildPipeFixture(p_root, timeout=5.0)
                capture_rt.script = (
                    "import sys; sys.stdin.reconfigure(encoding='utf-8'); sys.stdout.reconfigure(encoding='utf-8'); "
                    "print('OK:' + sys.stdin.read() + ':✓'); sys.stderr.write('ERR\\n')"
                )
                for stream_flag in (False, True):
                    ok_res = capture_rt.run("xin chào", cwd=p_root / "docs", contract=read_job,
                                            workspace_rel="docs", stream=stream_flag)
                    self.assertEqual(ok_res.returncode, 0)
                    self.assertIn("OK:xin chào:✓", ok_res.stdout)
                    self.assertIn("ERR", ok_res.stderr)

            # V12-01 (M11): all 4 malformed *.local.json overrides must pass portable verify_core (with real child test) and fail full
            (oss / "tests").mkdir(exist_ok=True)
            (oss / "tests/test_portable_child.py").write_text(
                "import os, pathlib, sys, unittest\n"
                "ROOT = pathlib.Path(__file__).resolve().parents[1]\n"
                "sys.path.insert(0, str(ROOT / 'src'))\n"
                "from workbench_core.doctor import run_doctor\n"
                "class T(unittest.TestCase):\n"
                "    def test_doc(self):\n"
                "        self.assertEqual(run_doctor(ROOT, portable=os.environ.get('WORKBENCH_PORTABLE_CI')=='1')['status'], 'PASS')\n",
                encoding="utf-8",
            )
            (oss / "tests/test_router_min.py").write_text("", encoding="utf-8")
            (oss / "src/workbench_core").mkdir(parents=True, exist_ok=True)
            for mod_name in os.listdir(SRC / "workbench_core"):
                if mod_name.endswith(".py"):
                    (oss / "src/workbench_core" / mod_name).write_bytes((SRC / "workbench_core" / mod_name).read_bytes())
            for bad_name in ("cli_registry.local.json", "mcp_registry.local.json", "plugin_registry.local.json", "runtime_profiles.local.json"):
                bad_p = oss / "config" / bad_name
                bad_p.write_text("{broken", encoding="utf-8")
                self.assertEqual(verify_core(oss, portable=True)["status"], "PASS", bad_name)
                self.assertEqual(verify_core(oss, portable=False, skip_tests=True)["status"], "FAIL", bad_name)
                bad_p.unlink()

            # Valid runtime_profiles.local.json affects full doctor only
            (oss / "config/runtime_profiles.local.json").write_bytes(json_bytes({
                "schema_version": 1, "runtimes": {"codex": {"executable_nt": "local-codex.cmd", "executable_posix": "local-codex"}},
            }))
            clean_env = {
                k: v for k, v in os.environ.items()
                if not any(
                    tok in k.upper()
                    for tok in ("ANTIGRAVITY", "AGY", "CODEX", "CLAUDE", "OPENCODE", "CURSOR", "VSCODE", "WORKBENCH_HOST", "TERM_PROGRAM")
                )
            }
            with patch.dict(os.environ, clean_env, clear=True):
                p_doc = run_doctor(oss, portable=True, which_fn=lambda e: "/bin/" + e if "local-" in e else None)
                f_doc = run_doctor(oss, portable=False, which_fn=lambda e: "/bin/" + e if "local-" in e else None)
            self.assertEqual(p_doc["qa_fallback"]["selected"], "manual-fresh-session-review")
            self.assertEqual(f_doc["qa_fallback"]["selected"], "codex")
            with patch.dict(os.environ, {**clean_env, "WORKBENCH_HOST": "antigravity"}, clear=True):
                p_doc_agy = run_doctor(oss, portable=True, which_fn=lambda e: "/bin/" + e if "local-" in e else None)
            self.assertEqual(p_doc_agy["qa_fallback"]["selected"], "antigravity-blind-subagent")
            (oss / "config/runtime_profiles.local.json").unlink()

            # M08 + M12: failed local CLI does not falsely prove native-invoke; missing stdio identity resets to UNTESTED
            (oss / "config/cli_registry.local.json").write_bytes(json_bytes({
                "schema_version": 1,
                "entries": [{"host": "antigravity", "executable": "agy", "version": None, "version_status": "NOT_FOUND_OR_FAILED", "evidence": "missing"}],
            }))
            (oss / "config/mcp_registry.local.json").unlink(missing_ok=True)
            agy = host.adapter("antigravity", root=oss)
            self.assertIsNone(agy.version)
            self.assertEqual(agy.evidence_provenance, "LOCAL_INVENTORY_OVERLAY")
            self.assertEqual(agy.capability("skill:native-invoke"), "DECLARED")
            gated = route(
                idx_data, "inj", host="antigravity", root=oss,
                contract=Job(
                    job_id="j1", objective="o", intent="R", project="demo-app", scope="s",
                    inputs=[], outputs=[], allowed_reads=[], allowed_writes=[],
                    forbidden_side_effects=[], risk="low", constraints=[],
                    acceptance_criteria=["ok"], required_capabilities=["skill:native-invoke"],
                    approval_gates={}, integrator="lead",
                ),
            )
            self.assertEqual(gated["status"], "NEEDS_REVIEW")
            self.assertEqual(route(idx_data, "inj", host="antigravity", root=oss)["status"], "SELECTED")
            agy_stdio_prior = [{
                "host": "antigravity", "name": "gh", "type": "stdio", "source": "user_config",
                "enabled": True, "auth_kind": "gh_cli_dynamic", "handshake": "VERIFIED",
                "verified_at": "2026-12-01", "evidence": "old", "identity_hash": None,
            }]
            agy_stdio_fresh = sync_capabilities.parse_agy_mcp_list("NAME TYPE STATUS\ngh stdio Enabled\n")
            self.assertEqual(sync_capabilities._merge_mcp_entries(agy_stdio_prior, {"antigravity": agy_stdio_fresh})[0][0]["handshake"], "UNTESTED")

            # M14: real repo git-ignores both rule filenames; local rule file catches marker in tracked text
            if (ROOT / ".git").exists():
                for rname in ("config/private_leak_rules.json", "config/private_leak_rules.local.json"):
                    chk = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", rname], check=False)
                    self.assertEqual(chk.returncode, 0, rname)
            local_rule = oss / "config/private_leak_rules.local.json"
            local_rule.write_bytes(json_bytes({
                "schema_version": 1, "oss_private_terms": ["synthetic-local-marker"], "protected_branches": [],
            }))
            tracked_doc = oss / "docs/local-marker-check.md"
            tracked_doc.write_text("Synthetic marker: synthetic-local-marker\n", encoding="utf-8")
            self.assertEqual(lint(oss, portable=False)["status"], "FAIL")
            self.assertEqual(lint(oss, portable=True)["status"], "PASS")
            tracked_doc.unlink()
            local_rule.write_text("[]", encoding="utf-8")
            self.assertEqual(lint(oss, portable=False)["status"], "FAIL")
            for key in ("domain_terms", "oss_private_terms", "protected_branches"):
                local_rule.write_bytes(json_bytes({"schema_version": 1, key: None}))
                self.assertEqual(lint(oss, portable=False)["status"], "FAIL", key)
            local_rule.unlink()

            # RS-C04: atomic pair rollback failure preserves .bak + interrupted post-intent integration resumes cleanly
            pa, pb = oss / "config/pa.json", oss / "config/pb.json"
            pa.write_bytes(b"old1")
            pb.write_bytes(b"old2")
            orig_replace = catalog.os.replace

            def fail_rb(src_p, dst_p):
                if Path(dst_p) == pb or (Path(dst_p) == pa and Path(src_p).name.endswith(".bak")):
                    raise OSError("disk error")
                return orig_replace(src_p, dst_p)

            with patch.object(catalog.os, "replace", side_effect=fail_rb):
                with self.assertRaisesRegex(RuntimeError, "registry rollback failed"):
                    catalog._atomic_pair_write(pa, b"new1", pb, b"new2")
            self.assertEqual(len(list((oss / "config").glob(".pa.json.*.bak"))), 1)

            store2 = orchestration.TaskStore(factory, "demo-app")
            src2 = "work/staging/t2/res.txt"
            store2.add(orchestration.Task(
                project_id="demo-app", task_id="t2", objective="Obj",
                owner="worker", integrator="lead", acceptance_criteria=("ok",), allowed_writes=(src2,),
            ))
            for st in ("READY", "CLAIMED", "IN_PROGRESS"):
                store2.transition("t2", st, "worker")
            with store2.writer("t2", "worker"):
                store2.factory.resolve_project_path("demo-app", src2).write_bytes(b"ok2")
            ev2 = orchestration.FileEvidence(src2, sha256(b"ok2").hexdigest())
            store2.transition("t2", "REVIEW", "worker", evidence=(ev2,))
            store2.transition("t2", "ACCEPTED", "lead")
            with patch.object(orchestration.shutil, "copyfileobj", side_effect=OSError("crash")):
                with self.assertRaises(OSError):
                    store2.integrate("t2", "lead", {src2: "deliverables/final2.txt"})
            with self.assertRaisesRegex(ValueError, "differs from this promotion"):
                store2.integrate("t2", "lead", {src2: "deliverables/wrong.txt"})
            self.assertEqual(store2.integrate("t2", "lead", {src2: "deliverables/final2.txt"}).state, "INTEGRATED")

    def test_v152_wb_class0_bootstrap_guard_and_doctor_incidents(self):
        # 1. wb.py Class 0 guard catches missing src/workbench_core cleanly (exit 2, JSON & plain text, no traceback)
        with tempfile.TemporaryDirectory(prefix=".aw-wb-c0-") as td:
            isolated = Path(td)
            wb_copy = isolated / "wb.py"
            wb_copy.write_bytes((ROOT / "wb.py").read_bytes())
            proc_json = subprocess.run(
                [sys.executable, "-B", str(wb_copy), "--json", "doctor"],
                cwd=isolated,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(proc_json.returncode, 2)
            self.assertNotIn("Traceback", proc_json.stderr)
            err_doc = json.loads(proc_json.stdout)
            self.assertEqual(err_doc["incident_class"], "CLASS_0_BOOTSTRAP_ENV")
            self.assertEqual(err_doc["code"], "MISSING_OR_UNSAFE_CORE_SRC")
            self.assertEqual(err_doc["resolution_authority"], "LOCAL_OWNER_ACTION")
            self.assertTrue(err_doc["preserves_progress"])

            # Broken cli.py inside src/workbench_core -> CORE_IMPORT_FAILED without traceback
            (isolated / "src/workbench_core").mkdir(parents=True)
            # Missing __init__.py with shadowed PYTHONPATH must STILL fail closed as MISSING_OR_UNSAFE_CORE_SRC
            ext_shadow = isolated / "ext_shadow"
            (ext_shadow / "workbench_core").mkdir(parents=True)
            (ext_shadow / "workbench_core/__init__.py").write_text("", encoding="utf-8")
            (ext_shadow / "workbench_core/cli.py").write_text("def main(): raise RuntimeError('shadowed')\n", encoding="utf-8")
            proc_noinit = subprocess.run(
                [sys.executable, "-B", str(wb_copy), "--j", "doctor"],
                cwd=isolated,
                env={**os.environ, "PYTHONPATH": str(ext_shadow)},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(proc_noinit.returncode, 2)
            self.assertEqual(json.loads(proc_noinit.stdout)["code"], "MISSING_OR_UNSAFE_CORE_SRC")

            (isolated / "src/workbench_core/__init__.py").write_text("", encoding="utf-8")
            (isolated / "src/workbench_core/cli.py").write_text("def broken(:\n", encoding="utf-8")
            proc_imp = subprocess.run(
                [sys.executable, "-B", str(wb_copy), "--json", "doctor"],
                cwd=isolated,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(proc_imp.returncode, 2)
            self.assertNotIn("Traceback", proc_imp.stderr)
            imp_doc = json.loads(proc_imp.stdout)
            self.assertEqual(imp_doc["incident_class"], "CLASS_0_BOOTSTRAP_ENV")
            self.assertEqual(imp_doc["code"], "CORE_IMPORT_FAILED")

            # Missing layout markers (ValueError during cli import) & RuntimeError -> CORE_IMPORT_FAILED without traceback
            for exc_line in ("raise ValueError('missing repo markers')\n", "raise RuntimeError('broken module init')\n"):
                (isolated / "src/workbench_core/cli.py").write_text(exc_line, encoding="utf-8")
                proc_val = subprocess.run(
                    [sys.executable, "-I", "-B", str(wb_copy), "--json", "doctor"],
                    cwd=isolated,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                    check=False,
                )
                self.assertEqual(proc_val.returncode, 2)
                self.assertNotIn("Traceback", proc_val.stderr)
                self.assertEqual(json.loads(proc_val.stdout)["code"], "CORE_IMPORT_FAILED")

            # T2-P1-1: Rogue cli/ package directory inside src/workbench_core rejected BEFORE execution
            (isolated / "src/workbench_core/cli").mkdir()
            (isolated / "src/workbench_core/cli/__init__.py").write_text("raise SystemExit(99)\n", encoding="utf-8")
            proc_rogue = subprocess.run(
                [sys.executable, "-I", "-B", str(wb_copy), "--json", "doctor"],
                cwd=isolated,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(proc_rogue.returncode, 2)
            self.assertEqual(json.loads(proc_rogue.stdout)["code"], "MISSING_OR_UNSAFE_CORE_SRC")

            # T2-P1-2: Isolated cold-start `python -I -B wb.py --json doctor` passes on real checkout
            proc_iso = subprocess.run(
                [sys.executable, "-I", "-B", str(ROOT / "wb.py"), "--json", "doctor"],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(proc_iso.returncode, 0, proc_iso.stderr)
            self.assertEqual(json.loads(proc_iso.stdout)["status"], "PASS")

            # wb.py uses zero f-strings (JoinedStr) so Python <3.6 parses and emits UNSUPPORTED_PYTHON_VERSION cleanly
            import ast
            wb_ast = ast.parse((ROOT / "wb.py").read_text(encoding="utf-8"))
            self.assertFalse(any(isinstance(node, ast.JoinedStr) for node in ast.walk(wb_ast)))

        # 2. doctor.run_doctor emits structured incidents & recovery_summary
        live = run_doctor(ROOT, portable=True)
        self.assertIsInstance(live.get("incidents"), list)
        self.assertIsInstance(live.get("recovery_summary"), dict)
        self.assertIn(
            live["recovery_summary"]["recommended_mode"],
            {"HEALTHY", "AUTO_RESOLVE_FIRST", "OWNER_DECISION_NEEDED", "STOP_AND_REPORT_UPSTREAM"},
        )
        inc_bug, sum_bug = doctor.classify_doctor_incidents({
            "layout": "oss",
            "python_version": "3.13.14",
            "path_warnings": [],
            "lint": {"status": "FAIL", "errors": ["INTERNAL_ERROR: synthetic engine defect"], "warnings": []},
            "qa_fallback": {"selected": "codex", "provenance": "EXTERNAL_CLI_CANDIDATE"},
        })
        self.assertEqual(sum_bug["recommended_mode"], "STOP_AND_REPORT_UPSTREAM")
        self.assertEqual(inc_bug[0]["incident_class"], "CLASS_4_CORE_BUG")

"""Cycle 03 (v1.4.1) regression & adversarial suite: Evolution Radar, W5 Nested Regression, Mixins & Hardening."""
import hashlib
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
from unittest.mock import MagicMock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[2] if (Path(__file__).resolve().parents[2] / "03_CAPABILITY_ROUTING/src").is_dir() else Path(__file__).resolve().parents[1]
SRC = ROOT / ("03_CAPABILITY_ROUTING/src" if (ROOT / "03_CAPABILITY_ROUTING/src").is_dir() else "src")
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import (  # noqa: E402
    catalog,
    cli,
    doctor,
    evolution,
    host,
    layout as layout_mod,
    linter,
    loader,
    orchestration,
    paths,
    projects,
    retrieval,
    router,
    skills_sync,
    sync_capabilities,
    web_bridge,
)
from workbench_core.models import Job  # noqa: E402

LAYOUT = layout_mod.detect_layout(ROOT)
MIT_TEXT = (
    "MIT License\n\n"
    "Permission is hereby granted, free of charge, to any person obtaining a copy.\n"
    'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.\n'
)


def _make_minimal_oss(root: Path):
    for rel in (
        "src/workbench_core",
        "config",
        "templates/software-tool",
        "presets",
        "skills/core/demo",
        "skills/third-party/demo-pack/demo-tp",
        "skills/registry",
        "workspaces/qa/runs",
        "docs",
    ):
        (root / rel).mkdir(parents=True, exist_ok=True)
    (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    (root / "docs/architecture.md").write_text("# Architecture\n", encoding="utf-8")
    (root / "config/harness_surfaces.json").write_bytes(paths.json_bytes({
        "schema_version": 1,
        "surfaces": {
            "LOCKED": ["src/workbench_core/**"],
            "EDITABLE": ["docs/**"],
            "APPEND_ONLY": ["workspaces/**"],
            "HUMAN_CONTROLLED": ["AGENTS.md"],
        },
    }))
    (root / "config/project_registry.json").write_bytes(paths.json_bytes({"schema_version": 1, "projects": []}))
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
    (root / "skills/core/demo/SKILL.md").write_text(
        "---\nname: demo\ndescription: Demo core skill\nlicense: MIT\n---\nBody\n",
        encoding="utf-8",
    )
    (root / "skills/third-party/demo-pack/LICENSE").write_text(MIT_TEXT, encoding="utf-8")
    (root / "skills/third-party/demo-pack/demo-tp/SKILL.md").write_text(
        "---\nname: demo-tp\ndescription: Demo third party skill\n---\nBody\n",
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
            "vendored": True,
        }],
    }))
    catalog.write_oss_registry(root)


def _git(cwd: Path, *args):
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        shell=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {args} failed: {proc.stderr or proc.stdout}")
    return proc.stdout.strip()


class Cycle03EvolutionAndHardeningTests(unittest.TestCase):
    def test_evolution_status_toggle_zero_network_and_mock_safety(self):
        with tempfile.TemporaryDirectory(prefix=".c03-evo-st-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            prefs_file = root / "config/user_preferences.local.json"
            self.assertFalse(prefs_file.exists())

            import socket
            import urllib.request

            with patch.object(socket, "create_connection", side_effect=AssertionError("unexpected network call")), \
                    patch.object(urllib.request, "urlopen", side_effect=AssertionError("unexpected urlopen call")):
                st0 = evolution.evolution_status(root, now="2026-12-05T12:00:00Z")
            self.assertEqual(st0["status"], "DUE")
            self.assertEqual(st0["network_calls"], 0)
            self.assertIsNotNone(st0["reminder"])
            self.assertFalse(prefs_file.exists())

            # Preserve unrelated keys in user_preferences.local.json
            prefs_file.write_bytes(paths.json_bytes({
                "schema_version": 1,
                "chat_language": "vi",
                "adaptive_level_enabled": True,
            }))
            st_dis = evolution.evolution_toggle(root, enabled=False, now="2026-12-05T12:00:00Z")
            self.assertEqual(st_dis["status"], "DISABLED")
            self.assertIsNone(st_dis["reminder"])
            saved = json.loads(prefs_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["chat_language"], "vi")
            self.assertTrue(saved["adaptive_level_enabled"])

            st_snz = evolution.evolution_toggle(
                root, enabled=True, cadence_days=14, snooze_days=7, now="2026-12-05T12:00:00Z"
            )
            self.assertEqual(st_snz["status"], "SNOOZED")
            self.assertEqual(st_snz["cadence_days"], 14)

            st_unsnz = evolution.evolution_toggle(root, snooze_days=0, now="2026-12-05T12:00:00Z")
            self.assertEqual(st_unsnz["status"], "DUE")
            self.assertIsNone(st_unsnz["snooze_until"])

            with self.assertRaises(ValueError):
                evolution.evolution_toggle(root, cadence_days=0)
            with self.assertRaises(ValueError):
                evolution.evolution_toggle(root, cadence_days=True)

            # Mock layout with non-existent path must not crash
            fake_layout = MagicMock()
            fake_layout.mode = "oss"
            fake_layout.config_dir = "config"
            st_mock = evolution.evolution_status(Path(td) / "nonexistent-long-path", layout=fake_layout, portable=False)
            self.assertEqual(st_mock["status"], "DUE")

    def test_evolution_diff_git_committed_vs_dirty_and_rebase_reset(self):
        with tempfile.TemporaryDirectory(prefix=".c03-evo-git-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            ws = root / "workspaces/git-app"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ws / "_project/state.md").write_text("# State\nStage: W1\n", encoding="utf-8")
            (ws / "_project/registers/lessons.md").write_text("# Lessons\n- L1\n", encoding="utf-8")

            _git(ws, "init")
            _git(ws, "config", "user.email", "test@example.com")
            _git(ws, "config", "user.name", "Test User")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "initial")

            import socket
            import urllib.request

            with patch.object(socket, "create_connection", side_effect=AssertionError("unexpected network call")), \
                    patch.object(urllib.request, "urlopen", side_effect=AssertionError("unexpected urlopen call")):
                d0 = evolution.evolution_diff(root)
                self.assertEqual(d0["network_calls"], 0)
                self.assertFalse(d0["state_mutated"])
                self.assertEqual(d0["workspaces"]["git-app"]["status"], "INITIAL_BASELINE")

                # Advance watermark via evolution_record
                rec = evolution.evolution_record(
                    root,
                    run_id="cycle-init",
                    decisions=[],
                    summary="Initial baseline",
                    now="2026-12-05T12:00:00Z",
                )
                self.assertEqual(rec["write_order"], ["snapshot", "ledger", "watermark"])

                # Unchanged committed HEAD
                d1 = evolution.evolution_diff(root)
                self.assertEqual(d1["workspaces"]["git-app"]["status"], "UNCHANGED")

                # Uncommitted edit ignored by default (CEO Q1), visible with --include-dirty
                (ws / "_project/state.md").write_text("# State\nStage: W2 dirty edit\n", encoding="utf-8")
                d_clean = evolution.evolution_diff(root, include_dirty=False)
                self.assertEqual(d_clean["workspaces"]["git-app"]["status"], "UNCHANGED")
                d_dirty = evolution.evolution_diff(root, include_dirty=True)
                self.assertEqual(d_dirty["workspaces"]["git-app"]["status"], "CHANGED")
                self.assertTrue(any("W2 dirty edit" in f["diff"] for f in d_dirty["workspaces"]["git-app"]["files"]))

                # Commit edit -> default scan picks up <last_sha>..HEAD
                _git(ws, "add", "_project/state.md")
                _git(ws, "commit", "-m", "advance stage")
                d_committed = evolution.evolution_diff(root, include_dirty=False)
                self.assertEqual(d_committed["workspaces"]["git-app"]["status"], "CHANGED")
                self.assertEqual(d_committed["workspaces"]["git-app"]["watermark_status"], "ADVANCE_CLEAN")

                # Rebased / unreachable SHA resets cleanly instead of crashing
                st_path = root / "config/evolution_state.local.json"
                st_data = json.loads(st_path.read_text(encoding="utf-8"))
                st_data["workspaces"]["git-app"]["last_git_head"] = "0" * 40
                st_path.write_bytes(paths.json_bytes(st_data))
                d_reb = evolution.evolution_diff(root)
                self.assertEqual(d_reb["workspaces"]["git-app"]["watermark_status"], "WATERMARK_RESET_REBASED")

    def test_evolution_diff_non_git_caps_redaction_and_pruned_skips(self):
        with tempfile.TemporaryDirectory(prefix=".c03-evo-zip-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            (root / "config/private_leak_rules.local.json").write_bytes(paths.json_bytes({
                "schema_version": 1,
                "domain_terms": [],
                "oss_private_terms": [],
                "protected_branches": ["secret-branch"],
            }))
            (root / "workspaces/secret-branch/_project").mkdir(parents=True)
            (root / "workspaces/secret-branch/_project/state.md").write_text("TOP SECRET", encoding="utf-8")
            (root / "workspaces/unregistered-junk").mkdir(parents=True)

            ws = root / "workspaces/zip-app"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ws / "_project/state.md").write_text("Token: ghp_" + ("A" * 24) + "\nPath: C:/Us" + "ers/alice/x\n", encoding="utf-8")
            (ws / "_project/registers/lessons.md").write_text("Line 0\n", encoding="utf-8")

            d0 = evolution.evolution_diff(root)
            self.assertNotIn("secret-branch", d0["workspaces"])
            self.assertNotIn("unregistered-junk", d0["workspaces"])
            self.assertEqual(d0["pruned_skip_summary"]["skipped_count"], 2)
            state_diff = next(f for f in d0["workspaces"]["zip-app"]["files"] if f["path"] == "_project/state.md")
            self.assertTrue(state_diff["redacted"])
            self.assertNotIn("ghp_", state_diff["diff"])
            self.assertNotIn("alice", state_diff["diff"])

            evolution.evolution_record(root, run_id="zip-r1", decisions=[], now="2026-12-05T12:00:00Z")
            self.assertEqual(evolution.evolution_diff(root)["workspaces"]["zip-app"]["status"], "UNCHANGED")

            # Append > 12 KiB -> APPENDED_TAIL capped <= 8192 UTF-8 bytes including marker
            with (ws / "_project/registers/lessons.md").open("a", encoding="utf-8") as stream:
                stream.write(("Lesson detail line.\n") * 700)
            d_tail = evolution.evolution_diff(root)
            lf = next(f for f in d_tail["workspaces"]["zip-app"]["files"] if f["path"] == "_project/registers/lessons.md")
            self.assertEqual(lf["strategy"], "APPENDED_TAIL")
            self.assertTrue(lf["truncated"])
            self.assertLessEqual(len(lf["diff"].encode("utf-8")), evolution.MAX_FILE_DIFF_BYTES)
            self.assertLessEqual(d_tail["workspaces"]["zip-app"]["total_diff_bytes"], evolution.MAX_WORKSPACE_DIFF_BYTES)

    def test_evolution_record_declined_filter_rollover_projection_guard_and_crash_order(self):
        with tempfile.TemporaryDirectory(prefix=".c03-evo-rec-") as td:
            root = Path(td)
            _make_minimal_oss(root)

            # Cycle 1: record DECLINED + 5 ADOPTED
            decs1 = [
                {
                    "canonical_slug": "shadow-git-daemon",
                    "source_id": "src-shadow-git",
                    "decision": "DECLINED",
                    "reason": "Violates zero-daemon rule",
                    "tags": ["git", "daemon", "performance"],
                    "reconsider_only_if": "host natively isolates background sync",
                },
                *[
                    {
                        "canonical_slug": f"adopt-item-{idx}",
                        "decision": "ADOPTED",
                        "reason": f"Adopted improvement {idx}",
                        "target_projects": ["core"],
                    }
                    for idx in range(5)
                ],
            ]
            r1 = evolution.evolution_record(root, run_id="r1", decisions=decs1, now="2026-12-05T10:00:00Z")
            self.assertLessEqual(r1["ledger_md_lines"], 150)

            # Layer-1 DECLINED filter: exact slug & source_id suppressed, loose tag NOT suppressed, reconsider_triggered kept
            ledger_data = evolution.load_decision_ledger(root)
            filtered = evolution.filter_declined_candidates([
                {"canonical_slug": "SHADOW-GIT-DAEMON", "tags": []},
                {"canonical_slug": "renamed-tool", "source_id": "SRC-SHADOW-GIT", "tags": []},
                {"canonical_slug": "unrelated-git-helper", "tags": ["git", "performance"]},
                {"canonical_slug": "shadow-git-daemon", "reconsider_triggered": True},
            ], ledger_data)
            self.assertEqual(len(filtered["suppressed"]), 2)
            self.assertEqual(len(filtered["active"]), 2)
            self.assertEqual(filtered["active"][0]["canonical_slug"], "unrelated-git-helper")
            self.assertTrue(filtered["active"][1]["re_evaluate_triggered"])

            # Cycle 2 & Cycle 3 (rollover cycle!) -> simulate crash on r3 ledger write, then retry r3 idempotently
            evolution.evolution_record(root, run_id="r2", decisions=[], now="2026-12-05T11:00:00Z")
            state_path = root / "config/evolution_state.local.json"
            before_state = state_path.read_bytes()
            orig_atomic = evolution._atomic_write_bytes

            def fail_on_ledger(rp, rel, data):
                if rel.endswith("DECISION_LEDGER.json"):
                    raise OSError("simulated crash writing ledger")
                return orig_atomic(rp, rel, data)

            with patch.object(evolution, "_atomic_write_bytes", side_effect=fail_on_ledger):
                with self.assertRaises(OSError):
                    evolution.evolution_record(root, run_id="r3", decisions=[], now="2026-12-05T12:00:00Z")
            self.assertEqual(state_path.read_bytes(), before_state)

            r3 = evolution.evolution_record(root, run_id="r3", decisions=[], now="2026-12-05T12:01:00Z")
            self.assertEqual(r3["cycle_seq"], 3)
            self.assertEqual(r3["rolled_over_adopted"], 5)
            self.assertLessEqual(r3["ledger_md_lines"], 150)
            r3_dup = evolution.evolution_record(root, run_id="r3", decisions=[], now="2026-12-05T12:02:00Z")
            self.assertEqual(r3_dup["cycle_seq"], 3)
            archive_file = root / "workspaces/qa/runs/evolution_radar/archive/ADOPTED_HISTORY.md"
            self.assertTrue(archive_file.is_file())
            archive_text = archive_file.read_text(encoding="utf-8")
            for idx in range(5):
                self.assertEqual(archive_text.count(f"`adopt-item-{idx}`"), 1, archive_text)

            # Manual edit to DECISION_LEDGER.md body blocks overwrite until --force-projection
            md_path = root / r3["ledger_md_path"]
            md_path.write_text(md_path.read_text(encoding="utf-8") + "\nHand edited note\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "manually edited"):
                evolution.evolution_record(root, run_id="r4", decisions=[], now="2026-12-05T13:00:00Z")
            r4 = evolution.evolution_record(
                root, run_id="r4", decisions=[], force_projection=True, now="2026-12-05T13:00:00Z"
            )
            self.assertEqual(r4["status"], "RECORDED")

    def test_doctor_overrides_case_insensitive_url_and_check_workspaces(self):
        with tempfile.TemporaryDirectory(prefix=".c03-doc-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            (root / "pyproject.toml").write_text(
                '[project]\nname = "demo"\nversion = "1.4.0"\n[project.urls]\nRepository = "https://github.com/example/demo-app"\n',
                encoding="utf-8",
            )
            # Case-insensitive owner/repo validation in check_upstream_update
            upd = doctor.check_upstream_update(
                root,
                fetch_fn=lambda _u, timeout=5: {
                    "tag_name": "v1.5.0",
                    "html_url": "https://github.com/Example/Demo-App/releases/tag/v1.5.0",
                },
            )
            self.assertEqual(upd["release_url"], "https://github.com/Example/Demo-App/releases/tag/v1.5.0")

            # Workspace hygiene: dangling staging dir, expired lease, cold cache state.md
            ws = root / "workspaces/hyg-app"
            (ws / "work/staging/old-task").mkdir(parents=True)
            (ws / "work/staging/old-task/leftover.txt").write_text("x", encoding="utf-8")
            (ws / "tasks").mkdir(parents=True)
            (ws / "tasks/WORK.json").write_bytes(paths.json_bytes({
                "project_id": "hyg-app",
                "work": [],
                "claims": [{
                    "lease_id": "lease1",
                    "owner": "worker",
                    "paths": ["work/staging/old-task/out.txt"],
                    "expires_at": time.time() - 120,
                }],
                "links": {},
                "events": [],
            }))
            (ws / "_project").mkdir(parents=True)
            state_md = ws / "_project/state.md"
            state_md.write_text("# State\n", encoding="utf-8")
            old_ts = time.time() - 7200
            os.utime(state_md, (old_ts, old_ts))

            rep = doctor.run_doctor(root, which_fn=lambda _e: None, portable=False, check_workspaces=True)
            self.assertIn("evolution_radar", rep)
            for key in (
                "runtime_profiles", "cli_registry", "mcp_registry", "plugin_registry",
                "project_registry", "user_preferences", "private_leak_rules", "evolution_state",
            ):
                self.assertIn(key, rep["local_overrides"])
            hyg = rep["workspace_hygiene"]
            self.assertEqual(len(hyg["dangling_staging_dirs"]), 1)
            self.assertEqual(len(hyg["expired_leases"]), 1)
            self.assertEqual(len(hyg["cold_cache_branches"]), 1)

    def test_linter_regex_escaping_fail_closed_and_expanded_surfaces(self):
        with tempfile.TemporaryDirectory(prefix=".c03-lint-") as td:
            root = Path(td)
            _make_minimal_oss(root)

            # Regex metacharacters in domain_terms compile safely and match accurately
            (root / "config/private_leak_rules.local.json").write_bytes(paths.json_bytes({
                "schema_version": 1,
                "domain_terms": ["c++", ".internal", "[unclosed"],
                "oss_private_terms": ["secret-org.corp"],
                "protected_branches": [],
            }))
            dom_re, priv_re, _ = linter._load_leak_rules(root, include_local=True)
            self.assertIsNotNone(dom_re.search("Built in c++ code"))
            self.assertIsNotNone(dom_re.search("host api.internal ready"))
            self.assertIsNotNone(dom_re.search("literal [unclosed token"))
            self.assertIsNotNone(priv_re.search("https://secret-org.corp/repo"))

            # Expanded OSS surfaces: presets/, .agents/, .opencode/, skills/**/*.py
            (root / "presets/leak.md").write_text("secret-org.corp\n", encoding="utf-8")
            (root / ".agents/skills/x").mkdir(parents=True)
            (root / ".agents/skills/x/SKILL.md").write_text("C:/Us" + "ers/bob/file\n", encoding="utf-8")
            (root / "skills/third-party/demo-pack/demo-tp/run.py").write_text("token = 'ghp_" + ("B" * 24) + "'\n", encoding="utf-8")
            rep_leak = linter.lint(root, portable=False)
            self.assertEqual(rep_leak["status"], "FAIL")
            errs = "\n".join(rep_leak["errors"])
            self.assertIn("presets/leak.md", errs)
            self.assertIn(".agents/skills/x/SKILL.md", errs)
            self.assertIn("run.py", errs)

            # Corrupt private_leak_rules.local.json fails CLOSED in both L03 and L08
            (root / "config/private_leak_rules.local.json").write_text("{corrupt json", encoding="utf-8")
            rep_bad = linter.lint(root, portable=False)
            l03 = next(c for c in rep_bad["checks"] if c["id"] == "L03_REGISTRY_INVARIANTS")
            l08 = next(c for c in rep_bad["checks"] if c["id"] == "L08_SECRET_PII_AND_PORTABILITY_GUARD")
            self.assertEqual(l03["status"], "FAIL")
            self.assertEqual(l08["status"], "FAIL")

    def test_engine_hardening_regressions(self):
        # 1. discover_repo_root negative outside repo without WORKBENCH_ROOT
        with tempfile.TemporaryDirectory(prefix=".c03-noroot-") as td:
            fake_mod = Path(td) / "site-packages/workbench_core/cli.py"
            fake_mod.parent.mkdir(parents=True)
            fake_mod.write_text("", encoding="utf-8")
            old_cwd = os.getcwd()
            try:
                os.chdir(td)
                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("WORKBENCH_ROOT", None)
                    with self.assertRaisesRegex(ValueError, "unable to locate (?:ArborGraft/)?APWU repository root"):
                        layout_mod.discover_repo_root(fake_mod)
            finally:
                os.chdir(old_cwd)

        # 2. loader._link_paths preserves nested 4-space list links & wrapped continuations, skips 4-space code blocks
        md_bytes = (
            "1. Parent item\n"
            "    wrapped continuation [Wrapped](refs/wrapped.md)\n"
            "    - Nested ref: [Nested](refs/nested.md)\n"
            "\n"
            "    plain indented code [Ignored](refs/ignored.md)\n"
            "    - [CodeBullet](refs/codebullet.md)\n"
        ).encode("utf-8")
        found_links = loader._link_paths(md_bytes)
        self.assertIn("refs/wrapped.md", found_links)
        self.assertIn("refs/nested.md", found_links)
        self.assertNotIn("refs/ignored.md", found_links)
        self.assertNotIn("refs/codebullet.md", found_links)

        # 3. retrieval silent-e stemmer & unified comma-negation
        self.assertEqual(retrieval._stem("routing"), retrieval._stem("route"))
        self.assertEqual(retrieval._stem("creating"), retrieval._stem("create"))
        self.assertEqual(retrieval._stem("saving"), retrieval._stem("save"))
        self.assertNotEqual(retrieval._stem("paste"), retrieval._stem("past"))
        self.assertIn("check", retrieval.words(retrieval.positive_query("audit security without slow mocks, check auth")))
        self.assertEqual(retrieval.words(retrieval.positive_query("skip code review, unit tests and release notes")), [])
        self.assertEqual(
            retrieval.words(retrieval.positive_query("without OCR, translation, or cleanup; audit files")),
            ["audit", "file"],
        )
        self.assertIn("summarize", retrieval.words(retrieval.positive_query("skip OCR, summarize the report")))
        self.assertIn("dịch", retrieval.words(retrieval.positive_query("không dùng OCR, dịch tài liệu")))

        # 4. router ambiguous_candidates only on actual tie
        reg_tie = {
            "schema_version": 2,
            "exclusions": [],
            "candidates": [],
            "variants": [],
            "canonical": [
                {
                    "id": "alpha-audit",
                    "name": "alpha-audit",
                    "description": "Audit API security endpoints",
                    "partition": "third-party",
                    "status": "canonical",
                    "route_enabled": True,
                    "lifecycle_tier": "ACTIVE",
                    "project_scopes": ["GENERAL"],
                },
                {
                    "id": "beta-audit",
                    "name": "beta-audit",
                    "description": "Audit API security endpoints",
                    "partition": "third-party",
                    "status": "canonical",
                    "route_enabled": True,
                    "lifecycle_tier": "ACTIVE",
                    "project_scopes": ["GENERAL"],
                },
            ],
        }
        tie_res = router.route(reg_tie, "audit API security endpoints")
        self.assertEqual(tie_res["status"], "NEEDS_REVIEW")
        self.assertEqual(tie_res["ambiguous_candidates"], ["alpha-audit", "beta-audit"])

        # 5. sync_capabilities ANSI strip + status-suffix split (including ' - ' inside status parens)
        out = (
            "\x1b[32mdemo\x1b[0m: npx -y my-server - extra-arg - \x1b[32m✓ Connected\x1b[0m\n"
            "http-srv: https://localhost:8080/mcp - Connected (HTTP - healthy)\n"
        )
        parsed = sync_capabilities.parse_claude_mcp_list(out, observed_date="2026-12-05")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["name"], "demo")
        self.assertEqual(parsed[0]["handshake"], "PROTOCOL_OK")
        self.assertEqual(parsed[1]["name"], "http-srv")
        self.assertEqual(parsed[1]["handshake"], "PROTOCOL_OK")
        self.assertEqual(parsed[1]["type"], "http")

        # 6. host detection for Windsurf, Roo Code, Cline + falsy flag rejection + dot-prefix _match_surface
        self.assertEqual(host.resolve_host(None, env={"WINDSURF_PID": "123"}), ("vscode", "DETECTED_ENV"))
        self.assertEqual(host.resolve_host(None, env={"TERM_PROGRAM": "Windsurf"}), ("vscode", "DETECTED_ENV"))
        self.assertEqual(host.resolve_host(None, env={"ROO_CODE_IPC_SOCKET": "/tmp/roo"}), ("vscode", "DETECTED_ENV"))
        self.assertEqual(host.resolve_host(None, env={"CLINE_ACTIVE": "1"}), ("vscode", "DETECTED_ENV"))
        self.assertEqual(
            host.resolve_host(None, env={"CLINE_ACTIVE": "false", "VSCODE_ROO_CODE": "0"}),
            ("codex", "LEGACY_FALLBACK_UNSPECIFIED"),
        )
        self.assertTrue(linter._match_surface(".agents/skills/apwu-new/SKILL.md", [".agents/**"]))

        # 7. atomic_replace_with_retry on transient Windows PermissionError
        calls = {"n": 0}
        def flaky_replace(src, dst):
            calls["n"] += 1
            if calls["n"] < 3:
                err = PermissionError(13, "locked")
                err.winerror = 32
                raise err
        with patch.object(paths.time, "sleep"):
            paths.atomic_replace_with_retry(
                "a", "b", replace_fn=flaky_replace, retries=4, delay_s=0.001, os_name="nt"
            )
        self.assertEqual(calls["n"], 3)

    def test_skills_sync_license_gate_web_bridge_pack_context_and_taskstore_review_planlock(self):
        with tempfile.TemporaryDirectory(prefix=".c03-int-") as td:
            root = Path(td)
            _make_minimal_oss(root)

            # A. skills_sync rejects missing LICENSE, CC-BY-NC, and SPDX mismatch BEFORE os.replace
            class FakeResp:
                def __init__(self, data):
                    self._data = data
                def __enter__(self):
                    return self
                def __exit__(self, *_a):
                    return False
                def read(self, n=-1):
                    return self._data[:n] if n >= 0 else self._data

            def make_zip(entries):
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as zf:
                    for k, v in entries.items():
                        zf.writestr(k, v)
                return buf.getvalue()

            no_lic = make_zip({"demo-pack-main/SKILL.md": "---\nname: x\ndescription: x\n---\n"})
            with self.assertRaisesRegex(ValueError, "missing LICENSE"):
                skills_sync.sync_curated_source(root, "demo-pack", urlopen_fn=lambda *_a, **_kw: FakeResp(no_lic))
            ccnc = make_zip({
                "demo-pack-main/LICENSE": "Creative Commons CC-BY-NC Non-Commercial",
                "demo-pack-main/SKILL.md": "---\nname: x\ndescription: x\n---\n",
            })
            with self.assertRaisesRegex(ValueError, "disallowed"):
                skills_sync.sync_curated_source(root, "demo-pack", urlopen_fn=lambda *_a, **_kw: FakeResp(ccnc))
            bsd_mismatch = make_zip({
                "demo-pack-main/LICENSE": "Redistribution and use in source and binary forms.\nTHIS SOFTWARE IS PROVIDED.",
                "demo-pack-main/SKILL.md": "---\nname: x\ndescription: x\n---\n",
            })
            with self.assertRaisesRegex(ValueError, "license mismatch"):
                skills_sync.sync_curated_source(root, "demo-pack", urlopen_fn=lambda *_a, **_kw: FakeResp(bsd_mismatch))
            self.assertFalse((root / "skills/local_catalog/demo-pack").exists())

            # B. TaskStore REVIEW path reservation + expired-lease REVIEW -> ACCEPTED + W3 state plan-lock
            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest("ts-app", "software-tool", "TS App", "Test", "worker", integrator="lead")
            factory.create(manifest)
            store = orchestration.TaskStore(factory, "ts-app")
            t1 = orchestration.Task(
                project_id="ts-app", task_id="t1", objective="Write out",
                owner="worker", integrator="lead",
                allowed_writes=("work/staging/t1/out.txt",),
                acceptance_criteria=("ok",),
            )
            store.add(t1)
            store.transition("t1", "READY", "lead")
            store.transition("t1", "CLAIMED", "worker", lease_seconds=1)
            store.transition("t1", "IN_PROGRESS", "worker")
            out_file = root / "workspaces/ts-app/work/staging/t1/out.txt"
            out_file.write_text("verified output", encoding="utf-8")
            ev = orchestration.FileEvidence("work/staging/t1/out.txt", paths.digest(b"verified output"))
            store.transition("t1", "REVIEW", "worker", evidence=(ev,))

            # Expire lease artificially in WORK.json
            wpath = root / "workspaces/ts-app/tasks/WORK.json"
            wdata = json.loads(wpath.read_text(encoding="utf-8"))
            wdata["claims"][0]["expires_at"] = time.time() - 3600
            wpath.write_bytes(paths.json_bytes(wdata))

            # Another worker CANNOT claim overlapping path while t1 is in REVIEW
            fcr = orchestration.FileClaimRegistry(factory, "ts-app")
            with self.assertRaisesRegex(ValueError, "overlapping writer lease"):
                fcr.acquire("worker2", ("work/staging/t1/out.txt",))

            # Integrator CAN still accept REVIEW -> ACCEPTED after lease expiry with matching SHA-256
            accepted = store.transition("t1", "ACCEPTED", "lead")
            self.assertEqual(accepted.state, "ACCEPTED")

            # Active W3 in _project/state.md enforces verify_plan_lock; W1 does NOT even with stale plan_lock.json
            state_md = root / "workspaces/ts-app/_project/state.md"
            state_md.write_text("# State\nStage: W3\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "W2 Plan Lock BLOCKED"):
                store.add(orchestration.Task(
                    project_id="ts-app", task_id="t2", objective="Blocked",
                    owner="worker", integrator="lead", acceptance_criteria=("ok",),
                ))
            # Switch back to W1 with stale invalid plan_lock.json -> W1 is NOT blocked
            (root / "workspaces/ts-app/_project/plan_lock.json").write_text("{stale", encoding="utf-8")
            state_md.write_text("# State\n- **Current stage:** W2\n- **Stage target:** W3\n", encoding="utf-8")
            self.assertFalse(factory.is_w3_stage_active("ts-app"))
            state_md.write_text("# State\n- **Current stage:** W3\n", encoding="utf-8")
            self.assertTrue(factory.is_w3_stage_active("ts-app"))
            state_md.write_text("# State\nStage: W1\n", encoding="utf-8")
            store.add(orchestration.Task(
                project_id="ts-app", task_id="t2", objective="Allowed in W1",
                owner="worker", integrator="lead", acceptance_criteria=("ok",),
            ))

            # C. web_bridge._resolve_pack_context_rel accepts both branch-relative and workspace-prefixed paths
            b_rel, r_rel = web_bridge._resolve_pack_context_rel(
                factory.layout, "ts-app", "work/web_packs/t1-abc/CONTEXT.json"
            )
            self.assertEqual(b_rel, "work/web_packs/t1-abc/CONTEXT.json")
            self.assertEqual(r_rel, "workspaces/ts-app/work/web_packs/t1-abc/CONTEXT.json")
            b_rel2, r_rel2 = web_bridge._resolve_pack_context_rel(
                factory.layout, "ts-app", "workspaces/ts-app/work/web_packs/t1-abc/CONTEXT.json"
            )
            self.assertEqual((b_rel2, r_rel2), (b_rel, r_rel))

    def test_reverse_skill_cross_check_and_markdown_link_integrity(self):
        # 1. Verify zero ghost skills & zero tools/lint_harness.py in templates and presets
        if LAYOUT.mode == "oss":
            idx = json.loads((ROOT / catalog.OSS_REGISTRY).read_text(encoding="utf-8-sig"))
            valid_ids = {row["id"] for row in idx["canonical"]}
            presets_dir = ROOT / "presets"
            tpl_dir = ROOT / "templates"
        else:
            idx = json.loads((ROOT / catalog.REGISTRY_V2).read_text(encoding="utf-8-sig"))
            valid_ids = {row["id"] for row in idx["canonical"]}
            presets_dir = ROOT / "04_PROJECT_FACTORY/presets"
            tpl_dir = ROOT / "04_PROJECT_FACTORY/templates"

        ghost_ids = {"grill-me", "a11y-debugging", "debug-optimize-lcp", "cookie-debugging"}
        for tpl in sorted(tpl_dir.glob("*/PROJECT.json")):
            text = tpl.read_text(encoding="utf-8-sig")
            self.assertNotIn("tools/lint_harness.py", text, f"ghost path in {tpl}")
            for g in ghost_ids:
                self.assertNotRegex(text, rf"(?<![A-Za-z0-9_-]){re.escape(g)}(?![A-Za-z0-9_-])", f"ghost skill {g} in {tpl}")

        # Extract backticked skill IDs from Bundled Skills rows/lines in presets/*.md and INDEX.md
        for pfile in sorted(presets_dir.glob("*.md")):
            text = pfile.read_text(encoding="utf-8-sig")
            for g in ghost_ids:
                self.assertNotRegex(text, rf"(?<![A-Za-z0-9_-]){re.escape(g)}(?![A-Za-z0-9_-])", f"ghost skill {g} in {pfile}")
            for line in text.splitlines():
                if "Bundled" in line or "Core engineering set:" in line or (pfile.name == "INDEX.md" and line.startswith("| `") and line.count("|") >= 5):
                    if pfile.name == "INDEX.md" and line.startswith("| `"):
                        cells = [c.strip() for c in line.strip("|").split("|")]
                        if len(cells) == 4 and "Bundled" not in cells[2]:
                            target_segment = cells[2]
                        else:
                            continue
                    elif "Bundled Skills" in line and line.startswith("|"):
                        cells = [c.strip() for c in line.strip("|").split("|")]
                        target_segment = cells[1] if len(cells) >= 2 else ""
                        if "Optional MCP" in cells[0]:
                            target_segment = target_segment.split(";", 1)[0]
                    elif "Core engineering set:" in line:
                        target_segment = line.split("Core engineering set:", 1)[1]
                    else:
                        continue
                    for sid in re.findall(r"`([a-z0-9][a-z0-9-]+)`", target_segment):
                        self.assertIn(sid, valid_ids, f"unknown bundled skill {sid!r} in {pfile.name}")

        # 2. Verify all relative Markdown links resolve to real files on disk
        link_re = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^)\s]+)\)")
        if LAYOUT.mode == "oss":
            md_files = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md")), *sorted((ROOT / "presets").rglob("*.md"))]
        else:
            md_files = [*sorted((ROOT / "04_PROJECT_FACTORY/presets").rglob("*.md"))]
        broken = []
        for md in md_files:
            if not md.is_file():
                continue
            visible = re.sub(r"```[\s\S]*?```", "", md.read_text(encoding="utf-8-sig"))
            for target in link_re.findall(visible):
                if target.startswith(("http://", "https://", "mailto:", "#", "file://")):
                    continue
                rel_part = target.split("#", 1)[0]
                if not rel_part or "<" in rel_part or ">" in rel_part:
                    continue
                resolved = (md.parent / rel_part).resolve()
                if not resolved.exists():
                    broken.append(f"{md.relative_to(ROOT).as_posix()} -> {target}")
        self.assertEqual(broken, [], f"broken relative Markdown links: {broken}")

    def test_w5_nested_regression_causal_locks_and_cross_preset_mixins(self):
        with tempfile.TemporaryDirectory(prefix=".c03-w5-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            # Copy real templates + presets into temp OSS root so PDP pinning & TaskStore work cleanly
            src_tpl = ROOT / ("templates" if LAYOUT.mode == "oss" else "04_PROJECT_FACTORY/templates")
            src_pre = ROOT / ("presets" if LAYOUT.mode == "oss" else "04_PROJECT_FACTORY/presets")
            import shutil
            shutil.copytree(src_tpl, root / "templates", dirs_exist_ok=True)
            shutil.copytree(src_pre, root / "presets", dirs_exist_ok=True)
            (root / "config/project_registry.json").write_bytes(paths.json_bytes({"schema_version": 1, "projects": []}))

            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest(
                project_id="hybrid-app",
                project_type="software-tool",
                name="Hybrid App",
                objective="Test W5 causal locks and cross-preset mixins",
                owner="worker",
                integrator="lead",
            )
            # Anti-Frankenstein Guard: >2 mixins or self-borrowing rejected
            with self.assertRaisesRegex(ValueError, "Anti-Frankenstein Guard"):
                factory.create(
                    manifest,
                    pdp_id="software-tool",
                    borrowed_mixins=["research:source_inventory", "automation:dry_run_idempotency", "desktop-web-app:ui_state_matrix"],
                )
            with self.assertRaisesRegex(ValueError, "cannot borrow from its own primary"):
                factory.create(
                    manifest,
                    pdp_id="software-tool",
                    borrowed_mixins=["software-tool:tdd_seam"],
                )

            # Valid 1 Primary + 2 Scoped Mixins passes create + check_pdp
            factory.create(
                manifest,
                pdp_id="software-tool",
                borrowed_mixins=["research:source_inventory", "automation:dry_run_idempotency"],
            )
            pdp_res = factory.check_pdp("hybrid-app")
            self.assertEqual(pdp_res["status"], "VERIFIED")
            self.assertEqual(
                pdp_res["borrowed_mixins"],
                ["research:source_inventory", "automation:dry_run_idempotency"],
            )

            # Lock v1 plan first
            plan_v1 = root / "workspaces/hybrid-app/docs/plan_v1.md"
            plan_v1.parent.mkdir(parents=True, exist_ok=True)
            plan_v1.write_text("# Plan v1\nBuild v1.\n", encoding="utf-8")
            factory.lock_plan(
                "hybrid-app",
                plan_path="docs/plan_v1.md",
                draft_sha256=paths.digest(b"draft-v1"),
                critic_provenance="FRESH_CONTEXT_SAME_HOST",
                critic_model="test-critic",
                critical_findings_count=0,
                approve_plan=True,
            )

            store = orchestration.TaskStore(factory, "hybrid-app")

            def run_stage_to_accepted(tid, rel_file, content):
                stage_rel = f"work/staging/{tid}/{rel_file}"
                store.add(orchestration.Task(
                    project_id="hybrid-app",
                    task_id=tid,
                    objective=f"Run {tid}",
                    owner="worker",
                    integrator="lead",
                    allowed_writes=(stage_rel,),
                    acceptance_criteria=("ok",),
                ))
                store.transition(tid, "READY", "lead")
                store.transition(tid, "CLAIMED", "worker")
                store.transition(tid, "IN_PROGRESS", "worker")
                target_file = root / f"workspaces/hybrid-app/{stage_rel}"
                target_file.parent.mkdir(parents=True, exist_ok=True)
                target_file.write_bytes(content)
                ev = orchestration.FileEvidence(stage_rel, paths.digest(content))
                store.transition(tid, "REVIEW", "worker", evidence=(ev,))
                store.transition(tid, "ACCEPTED", "lead")
                return stage_rel

            # 1. Standalone Sub-W1 Recon from W5: allows research/ without new plan_lock, blocks src/
            factory.open_w5_subloop("hybrid-app", mode="sub_w1_recon")
            s_recon = run_stage_to_accepted("w1-recon", "delta.md", b"# Delta Recon\nNew requirements.\n")
            with self.assertRaisesRegex(ValueError, "sub_w1_recon"):
                store.integrate("w1-recon", "lead", {s_recon: "src/app.py"})
            store.integrate("w1-recon", "lead", {s_recon: "research/delta.md"})

            # 2. Standalone Sub-W4 Audit from W5: allows qa/ without new plan_lock, blocks src/
            factory.open_w5_subloop("hybrid-app", mode="sub_w4_audit")
            s_aud = run_stage_to_accepted("w4-audit", "audit.md", b"# Audit PASS\n")
            with self.assertRaisesRegex(ValueError, "sub_w4_audit"):
                store.integrate("w4-audit", "lead", {s_aud: "src/app.py"})
            store.integrate("w4-audit", "lead", {s_aud: "qa/audit.md"})

            # 3. Full v2 Upgrade causal lock:
            #    - Case-insensitive overlap against frozen deliverables/v1 rejected upfront
            #    - Cannot lock Sub-W2 plan_v2 without Sub-W1 recon_path
            #    - Cannot even add/run Sub-W3 build task before Sub-W2 lock_plan
            #    - Cannot silently downgrade/close unfinished full_v2_upgrade without --abort
            #    - Cumulative frozen_deliverables survives subsequent reopen calls
            with self.assertRaisesRegex(ValueError, "immutable deliverable guard"):
                factory.open_w5_subloop(
                    "hybrid-app",
                    mode="full_v2_upgrade",
                    target_deliverable="Deliverables/V1",
                    recon_path="research/v2_delta_recon.md",
                    frozen_deliverables=("deliverables/v1",),
                )
            opened = factory.open_w5_subloop(
                "hybrid-app",
                mode="full_v2_upgrade",
                target_deliverable="deliverables/v2",
                recon_path="research/v2_delta_recon.md",
                frozen_deliverables=("deliverables/v1",),
            )
            self.assertTrue(opened["cycle_id"])
            plan_v2 = root / "workspaces/hybrid-app/docs/plan_v2.md"
            plan_v2.write_text("# Plan v2\nUpgrade v2.\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "complete Sub-W1 delta recon"):
                factory.lock_plan(
                    "hybrid-app",
                    plan_path="docs/plan_v2.md",
                    draft_sha256=paths.digest(b"draft-v2"),
                    critic_provenance="FRESH_CONTEXT_SAME_HOST",
                    critic_model="test-critic",
                    critical_findings_count=0,
                    approve_plan=True,
                )

            # Build task add is blocked BEFORE Sub-W1 recon + Sub-W2 lock_plan even when state.md is not W3
            with self.assertRaisesRegex(ValueError, "stale v1 plan_lock.json"):
                run_stage_to_accepted("v2-build", "out.txt", b"v2 release payload\n")
            # Cannot silently downgrade or close unfinished full_v2_upgrade without abort=True
            with self.assertRaisesRegex(ValueError, "cannot be replaced or downgraded"):
                factory.open_w5_subloop("hybrid-app", mode="micro_fix")
            with self.assertRaisesRegex(ValueError, "cannot close unfinished full_v2_upgrade"):
                factory.close_w5_subloop("hybrid-app")

            # Complete Sub-W1 recon -> lock Sub-W2 plan_v2 -> tamper recon check -> re-lock -> v2 succeeds!
            recon_v2 = root / "workspaces/hybrid-app/research/v2_delta_recon.md"
            recon_v2.write_text("# Sub-W1 Recon\nReady.\n", encoding="utf-8")
            v2_lock = factory.lock_plan(
                "hybrid-app",
                plan_path="docs/plan_v2.md",
                draft_sha256=paths.digest(b"draft-v2"),
                critic_provenance="FRESH_CONTEXT_SAME_HOST",
                critic_model="test-critic",
                critical_findings_count=0,
                approve_plan=True,
            )
            self.assertEqual(v2_lock["w5_cycle_id"], opened["cycle_id"])
            # Mutating Sub-W1 recon after Sub-W2 lock invalidates verification until re-locked
            recon_v2.write_text("# Sub-W1 Recon\nDrifted after lock.\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed after Sub-W2 lock-plan"):
                factory.verify_plan_lock("hybrid-app")
            factory.lock_plan(
                "hybrid-app",
                plan_path="docs/plan_v2.md",
                draft_sha256=paths.digest(b"draft-v2"),
                critic_provenance="FRESH_CONTEXT_SAME_HOST",
                critic_model="test-critic",
                critical_findings_count=0,
                approve_plan=True,
            )
            s_v2 = run_stage_to_accepted("v2-build", "out.txt", b"v2 release payload\n")
            with self.assertRaisesRegex(ValueError, "immutable deliverable guard"):
                store.integrate("v2-build", "lead", {s_v2: "deliverables/v1/out.txt"})
            store.integrate("v2-build", "lead", {s_v2: "deliverables/v2/out.txt"})
            self.assertEqual(
                (root / "workspaces/hybrid-app/deliverables/v2/out.txt").read_bytes(),
                b"v2 release payload\n",
            )
            closed = factory.close_w5_subloop("hybrid-app")
            self.assertEqual(closed["status"], "CLOSED")
            # Subsequent reopen with a new freeze target preserves deliverables/v1 cumulatively
            reopened_v3 = factory.open_w5_subloop(
                "hybrid-app",
                mode="full_v2_upgrade",
                target_deliverable="deliverables/v3",
                recon_path="research/v3_delta_recon.md",
                frozen_deliverables=("deliverables/v2",),
            )
            self.assertEqual(reopened_v3["frozen_deliverables"], ["deliverables/v1", "deliverables/v2"])
            # Explicit abort=True cleanly closes an unfinished upgrade while preserving frozen deliverables
            aborted = factory.close_w5_subloop("hybrid-app", abort=True)
            self.assertEqual(aborted["status"], "CLOSED")
            self.assertEqual(aborted["frozen_deliverables"], ["deliverables/v1", "deliverables/v2"])


if __name__ == "__main__":
    unittest.main()

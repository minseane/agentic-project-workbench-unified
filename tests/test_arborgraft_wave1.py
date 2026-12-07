"""ArborGraft v1.5.0 Wave 1 suite: lossless Evolution Radar cursors, provenance merge, Self-Pruning & ablation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = (
    Path(__file__).resolve().parents[2]
    if (Path(__file__).resolve().parents[2] / "03_CAPABILITY_ROUTING/src").is_dir()
    else Path(__file__).resolve().parents[1]
)
SRC = ROOT / ("03_CAPABILITY_ROUTING/src" if (ROOT / "03_CAPABILITY_ROUTING/src").is_dir() else "src")
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import catalog, cli, evolution, layout as layout_mod, paths, skills_sync  # noqa: E402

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
        "---\nname: demo-tp\ndescription: Demo third party skill\nlicense: MIT\n---\nBody\n",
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


def _strip_trunc_marker(text: str) -> str:
    if text.endswith(evolution._TRUNCATION_MARKER):
        return text[:-len(evolution._TRUNCATION_MARKER)]
    return text


class ArborGraftWave1Tests(unittest.TestCase):
    def test_non_git_multipage_utf8_scrub_continuation_zero_loss(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-ng-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            ws = root / "workspaces/non-git-proj"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ws / "_project/state.md").write_text("# State\nStage: W1\n", encoding="utf-8")
            lessons = ws / "_project/registers/lessons.md"
            lessons.write_text("# Lessons\n", encoding="utf-8")

            # Initial baseline recorded cleanly
            evolution.evolution_record(root, run_id="init", decisions=[], now="2026-12-07T08:00:00Z")
            self.assertEqual(evolution.evolution_diff(root)["workspaces"]["non-git-proj"]["status"], "UNCHANGED")

            # Append ~24 KiB containing multi-byte UTF-8 (Vietnamese + CJK + emoji) AND short home paths
            # that expand when scrubbed to [REDACTED_HOME_PATH].
            fake_home = "C:/Us" + "ers/a/f"
            expected_lines = [
                f"L{idx:04d} Bài học tiến hóa {idx} 進化 🚀 path={fake_home} ok.\n"
                for idx in range(360)
            ]
            with lessons.open("a", encoding="utf-8") as stream:
                stream.writelines(expected_lines)

            collected_lines = []
            pages = 0
            while True:
                pages += 1
                self.assertLessEqual(pages, 10, "pagination failed to converge")
                diff = evolution.evolution_diff(root)
                row = diff["workspaces"]["non-git-proj"]
                self.assertLessEqual(row["total_diff_bytes"], evolution.MAX_WORKSPACE_DIFF_BYTES)
                lf = next(f for f in row["files"] if f["path"] == "_project/registers/lessons.md")
                self.assertLessEqual(len(lf["diff"].encode("utf-8")), evolution.MAX_FILE_DIFF_BYTES)
                self.assertTrue(lf["redacted"])
                self.assertNotIn(fake_home, lf["diff"])
                self.assertIn("[REDACTED_HOME_PATH]", lf["diff"])

                chunk_lines = [ln for ln in _strip_trunc_marker(lf["diff"]).splitlines() if ln.strip()]
                collected_lines.extend(chunk_lines)

                rec = evolution.evolution_record(
                    root,
                    run_id=f"page-{pages}",
                    decisions=[],
                    diff_report=diff,
                    now=f"2026-12-07T08:0{pages}:00Z",
                )
                st = evolution.evolution_status(root, now=f"2026-12-07T08:0{pages}:30Z")
                if row["has_more"]:
                    self.assertEqual(row["watermark_status"], "PARTIAL_CURSOR")
                    self.assertIn("non-git-proj", rec["pending_partial_workspaces"])
                    self.assertEqual(st["status"], "DUE")
                    self.assertIn("non-git-proj", st["pending_partial_workspaces"])
                else:
                    self.assertEqual(rec["pending_partial_workspaces"], [])
                    self.assertEqual(st["status"], "FRESH")
                    break

            self.assertGreaterEqual(pages, 3)
            expected_scrubbed = [
                ln.strip().replace("C:/Us" + "ers/a", "[REDACTED_HOME_PATH]") for ln in expected_lines
            ]
            self.assertEqual(collected_lines, expected_scrubbed)
            self.assertEqual(evolution.evolution_diff(root)["workspaces"]["non-git-proj"]["status"], "UNCHANGED")

    def test_non_git_workspace_budget_exhaustion_top_insert_and_mid_page_append(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-cap-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            ws = root / "workspaces/multi-file"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ws / "_project/state.md").write_text("S0\n", encoding="utf-8")
            (ws / "_project/registers/lessons.md").write_text("L0\n", encoding="utf-8")
            (ws / "_project/registers/changes.md").write_text("C0\n", encoding="utf-8")
            (ws / "CHANGELOG.md").write_text("## [1.0.0]\nOld release\n", encoding="utf-8")
            evolution.evolution_record(root, run_id="base", decisions=[], now="2026-12-07T08:00:00Z")

            # Make all 4 files exceed 8 KiB each so total > 32 KiB, with CHANGELOG top-inserted > 10 KiB.
            with (ws / "_project/state.md").open("a", encoding="utf-8") as f:
                f.writelines(f"STATE_LINE_{i:04d} " + ("x" * 40) + "\n" for i in range(180))
            with (ws / "_project/registers/lessons.md").open("a", encoding="utf-8") as f:
                f.writelines(f"LESSON_LINE_{i:04d} " + ("y" * 40) + "\n" for i in range(180))
            with (ws / "_project/registers/changes.md").open("a", encoding="utf-8") as f:
                f.writelines(f"CHANGE_LINE_{i:04d} " + ("z" * 40) + "\n" for i in range(180))
            old_cl = (ws / "CHANGELOG.md").read_text(encoding="utf-8")
            top_lines = [f"- CHG_{i:04d} Top changelog update entry text.\n" for i in range(280)]
            (ws / "CHANGELOG.md").write_text("".join(top_lines) + old_cl, encoding="utf-8")

            # Shrink workspace budget temporarily to 12 KiB so files 3 & 4 get deferred completely in Page 1.
            seen_by_file = {rel: [] for rel in evolution.SIGNAL_FILES}
            with patch.object(evolution, "MAX_WORKSPACE_DIFF_BYTES", 12288):
                d1 = evolution.evolution_diff(root)
                row1 = d1["workspaces"]["multi-file"]
                self.assertTrue(row1["has_more"])
                self.assertEqual(row1["watermark_status"], "PARTIAL_CURSOR")
                emitted_p1 = {f["path"] for f in row1["files"]}
                self.assertNotIn("CHANGELOG.md", emitted_p1)
                for f in row1["files"]:
                    seen_by_file[f["path"]].extend(ln for ln in _strip_trunc_marker(f["diff"]).splitlines() if ln.strip())
                evolution.evolution_record(root, run_id="cap-p1", decisions=[], diff_report=d1, now="2026-12-07T08:01:00Z")

                # Append extra lines to lessons.md mid-pagination -> must continue seamlessly without losing old or new lines!
                with (ws / "_project/registers/lessons.md").open("a", encoding="utf-8") as f:
                    f.write("LESSON_MID_APPEND_EXTRA\n")

                step = 1
                checked_stale = False
                while True:
                    step += 1
                    self.assertLessEqual(step, 15)
                    dn = evolution.evolution_diff(root)
                    rn = dn["workspaces"]["multi-file"]
                    for f in rn["files"]:
                        seen_by_file[f["path"]].extend(ln for ln in _strip_trunc_marker(f["diff"]).splitlines() if ln.strip())
                    evolution.evolution_record(root, run_id=f"cap-p{step}", decisions=[], diff_report=dn, now=f"2026-12-07T08:{step:02d}:00Z")
                    if not checked_stale:
                        # Replaying old Page 1 diff_report after Page 2 advanced cursor MUST fail closed (no cursor regression!)
                        with self.assertRaisesRegex(ValueError, "stale diff_report"):
                            evolution.evolution_record(root, run_id="cap-stale", decisions=[], diff_report=d1, now="2026-12-07T08:02:30Z")
                        checked_stale = True
                    if not rn["has_more"]:
                        break

            self.assertIn("STATE_LINE_0179 " + ("x" * 40), seen_by_file["_project/state.md"])
            self.assertIn("LESSON_LINE_0179 " + ("y" * 40), seen_by_file["_project/registers/lessons.md"])
            self.assertIn("LESSON_MID_APPEND_EXTRA", seen_by_file["_project/registers/lessons.md"])
            self.assertIn("CHANGE_LINE_0179 " + ("z" * 40), seen_by_file["_project/registers/changes.md"])
            self.assertEqual(seen_by_file["CHANGELOG.md"], [ln.strip() for ln in top_lines])
            self.assertNotIn("Old release", "\n".join(seen_by_file["CHANGELOG.md"]))

    def test_git_multipage_dirty_mid_commit_and_ack_truncated(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-git-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            ws = root / "workspaces/git-big"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ws / "_project/state.md").write_text("# State\nStage: W1\n", encoding="utf-8")
            (ws / "_project/registers/lessons.md").write_text("# Lessons\n", encoding="utf-8")

            _git(ws, "init")
            _git(ws, "config", "user.email", "test@example.com")
            _git(ws, "config", "user.name", "Test User")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "initial")
            base_sha = _git(ws, "rev-parse", "HEAD")

            evolution.evolution_record(root, run_id="git-init", decisions=[], now="2026-12-07T08:00:00Z")

            # Single commit > 18 KiB diff on lessons.md + small edit on state.md
            (ws / "_project/state.md").write_text("# State\nStage: W2\n", encoding="utf-8")
            added = [f"GIT_LESSON_{i:04d} Detailed architectural discovery record.\n" for i in range(360)]
            (ws / "_project/registers/lessons.md").write_text("# Lessons\n" + "".join(added), encoding="utf-8")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "big lessons commit")
            head_sha_1 = _git(ws, "rev-parse", "HEAD")

            # Page 1: state.md completes, lessons.md truncates -> last_git_head stays at base_sha!
            d1 = evolution.evolution_diff(root)
            r1 = d1["workspaces"]["git-big"]
            self.assertTrue(r1["has_more"])
            self.assertEqual(r1["watermark_status"], "PARTIAL_CURSOR")
            self.assertEqual(r1["next_watermark"]["last_git_head"], base_sha)
            collected = []
            lf1 = next(f for f in r1["files"] if f["path"] == "_project/registers/lessons.md")
            collected.append(_strip_trunc_marker(lf1["diff"]))
            evolution.evolution_record(root, run_id="git-p1", decisions=[], diff_report=d1, now="2026-12-07T08:01:00Z")

            # Land a new commit touching state.md while lessons.md is still mid-page!
            (ws / "_project/state.md").write_text("# State\nStage: W3 mid-page\n", encoding="utf-8")
            _git(ws, "add", "_project/state.md")
            _git(ws, "commit", "-m", "advance to W3")
            head_sha_2 = _git(ws, "rev-parse", "HEAD")
            self.assertNotEqual(head_sha_1, head_sha_2)

            saw_w3_state = False
            page_no = 1
            while True:
                page_no += 1
                self.assertLessEqual(page_no, 10)
                dn = evolution.evolution_diff(root)
                rn = dn["workspaces"]["git-big"]
                for f in rn["files"]:
                    if f["path"] == "_project/state.md" and "W3 mid-page" in f["diff"]:
                        saw_w3_state = True
                    if f["path"] == "_project/registers/lessons.md":
                        collected.append(_strip_trunc_marker(f["diff"]))
                evolution.evolution_record(root, run_id=f"git-p{page_no}", decisions=[], diff_report=dn, now=f"2026-12-07T08:{page_no:02d}:00Z")
                if not rn["has_more"]:
                    break

            self.assertTrue(saw_w3_state)
            joined = "".join(collected)
            for i in (0, 150, 359):
                self.assertIn(f"GIT_LESSON_{i:04d}", joined)
            st_saved = json.loads((root / "config/evolution_state.local.json").read_text(encoding="utf-8"))
            self.assertEqual(st_saved["workspaces"]["git-big"]["last_git_head"], head_sha_2)
            self.assertIsNone(st_saved["workspaces"]["git-big"].get("pending_cursor"))

            # Dirty working tree > 12 KiB + explicit --ack-truncated fast-forward
            with (ws / "_project/registers/lessons.md").open("a", encoding="utf-8") as f:
                f.writelines(f"DIRTY_BIG_{i:04d} " + ("d" * 50) + "\n" for i in range(250))
            d_dirty = evolution.evolution_diff(root, include_dirty=True)
            self.assertTrue(d_dirty["workspaces"]["git-big"]["has_more"])
            rec_ack = evolution.evolution_record(
                root,
                run_id="git-ack-dirty",
                decisions=[],
                diff_report=d_dirty,
                include_dirty=True,
                ack_truncated=True,
                now="2026-12-07T08:30:00Z",
            )
            self.assertEqual(rec_ack["truncation_acknowledged"], ["git-big"])
            self.assertEqual(rec_ack["pending_partial_workspaces"], [])
            snap_text = (root / rec_ack["snapshot_path"]).read_text(encoding="utf-8")
            self.assertIn("Truncation Acknowledged (`--ack-truncated`)", snap_text)

    def test_provenance_merge_self_pruning_guards_and_projection_ledger_sha(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-prune-") as td:
            root = Path(td)
            _make_minimal_oss(root)

            # 1. Legacy schema_version=1 evolution_state.local.json (no pending_cursor) loads cleanly
            legacy_state = {
                "schema_version": 1,
                "workspaces": {
                    "old-ws": {"mode": "non_git", "last_git_head": None, "capsule_sha256": "a" * 64, "files": {}}
                },
            }
            (root / "config/evolution_state.local.json").write_bytes(paths.json_bytes(legacy_state))
            self.assertEqual(evolution.evolution_status(root, now="2026-12-07T08:00:00Z")["pending_partial_workspaces"], [])

            # 2. Protected safety/fallback PRUNE fails closed without replacement + verified equivalence
            with self.assertRaisesRegex(ValueError, "protected safety/fallback category"):
                evolution.evolution_record(
                    root,
                    run_id="bad-safety-prune",
                    decisions=[{
                        "canonical_slug": "group-d-egress-lock",
                        "decision": "ADOPTED",
                        "lifecycle_action": "PRUNE",
                        "category": "data_egress_lock",
                        "reason": "Rarely triggered",
                        "evaluation": {"no_loss_consumer": "RETIRED: unused", "regression_check": "none"},
                    }],
                    now="2026-12-07T08:01:00Z",
                )

            # 3. Adopted PRUNE/SIMPLIFY without full 4-axis evaluation fails closed
            with self.assertRaisesRegex(ValueError, "requires evaluation fields"):
                evolution.evolution_record(
                    root,
                    run_id="bad-noloss",
                    decisions=[{
                        "canonical_slug": "legacy-adapter",
                        "decision": "ADOPTED",
                        "lifecycle_action": "SIMPLIFY",
                        "reason": "Drop duplicate flags",
                        "evaluation": {"no_loss_consumer": "core", "regression_check": "PASS"},
                    }],
                    now="2026-12-07T08:02:00Z",
                )

            # 3b. Updating an existing protected security_gate entry to PRUNE while omitting or changing category MUST fail closed!
            evolution.evolution_record(
                root,
                run_id="add-sec-gate",
                decisions=[{
                    "canonical_slug": "path-confinement-guard",
                    "decision": "ADOPTED",
                    "lifecycle_action": "ADD",
                    "category": "security_gate",
                    "reason": "Block symlink escapes",
                }],
                now="2026-12-07T08:02:15Z",
            )
            for bad_cat in (None, "documentation"):
                payload_prune = {
                    "canonical_slug": "path-confinement-guard",
                    "decision": "ADOPTED",
                    "lifecycle_action": "PRUNE",
                    "reason": "Attempt silent category drop/downgrade",
                    "evaluation": {
                        "no_loss_consumer": "RETIRED: test",
                        "regression_check": "PASS",
                        "quality_impact": "none",
                        "cost_impact": "saves 10L",
                    },
                }
                if bad_cat is not None:
                    payload_prune["category"] = bad_cat
                with self.assertRaisesRegex(ValueError, "protected safety/fallback category"):
                    evolution.evolution_record(
                        root,
                        run_id="bypass-sec-prune",
                        decisions=[payload_prune],
                        now="2026-12-07T08:02:30Z",
                    )

            # 3c. REPLACE/MERGE/SIMPLIFY on protected safety category also requires safety_equivalence_verified=true
            for prot_action in ("REPLACE", "MERGE", "SIMPLIFY"):
                with self.assertRaisesRegex(ValueError, "protected safety/fallback category"):
                    evolution.evolution_record(
                        root,
                        run_id=f"bypass-sec-{prot_action.lower()}",
                        decisions=[{
                            "canonical_slug": "path-confinement-guard",
                            "decision": "ADOPTED",
                            "lifecycle_action": prot_action,
                            "replaced_by": "alt-guard" if prot_action != "SIMPLIFY" else None,
                            "reason": "Missing safety equivalence proof",
                            "evaluation": {
                                "no_loss_consumer": "alt-guard",
                                "regression_check": "PASS",
                                "quality_impact": "neutral",
                                "cost_impact": "saves 5L",
                            },
                        }],
                        now="2026-12-07T08:02:45Z",
                    )

            # 4. Multi-source provenance preservation across cycles (DEFERRED -> DECLINED -> multi source_id suppression)
            evolution.evolution_record(
                root,
                run_id="prov-1",
                decisions=[{
                    "canonical_slug": "telemetry-daemon",
                    "source_id": "src-alpha",
                    "decision": "DEFERRED",
                    "reason": "Need cross-IDE check",
                    "target_projects": ["proj-a"],
                    "ref": "research/alpha.md",
                }],
                now="2026-12-07T08:03:00Z",
            )
            r_prov2 = evolution.evolution_record(
                root,
                run_id="prov-2",
                decisions=[
                    {
                        "canonical_slug": "telemetry-daemon",
                        "source_id": "src-beta",
                        "decision": "DECLINED",
                        "lifecycle_action": "REJECT_PROPOSAL",
                        "reason": "Fragile vendor transcript paths outside JOB",
                        "target_projects": ["proj-b"],
                        "ref": "research/beta.md",
                        "reconsider_only_if": "standardized ADE telemetry env exists",
                    },
                    {
                        "canonical_slug": "redundant-hook-wrapper",
                        "source_id": "src-prune-1",
                        "decision": "ADOPTED",
                        "lifecycle_action": "PRUNE",
                        "category": "documentation",
                        "replaced_by": "native-adapter-guide",
                        "reason": "Superseded by native ADE adapter guide",
                        "evaluation": {
                            "trigger_collision": "zero collisions",
                            "quality_impact": "neutral-to-positive",
                            "cost_impact": "saves 180 lines",
                            "regression_check": "verify-core PASS 151/151",
                            "no_loss_consumer": "docs/adapters/antigravity.md",
                        },
                    },
                ],
                now="2026-12-07T08:04:00Z",
            )
            self.assertLessEqual(r_prov2["ledger_md_lines"], 150)
            md_text = (root / r_prov2["ledger_md_path"]).read_text(encoding="utf-8")
            self.assertIn("[PRUNE]", md_text)

            ledger = evolution.load_decision_ledger(root)
            td_entry = next(e for e in ledger["entries"] if e["canonical_slug"] == "telemetry-daemon")
            self.assertEqual(td_entry["source_ids"], ["src-alpha", "src-beta"])
            self.assertEqual(td_entry["refs"], ["research/alpha.md", "research/beta.md"])
            self.assertEqual(td_entry["target_projects"], ["proj-a", "proj-b"])
            self.assertEqual(len(td_entry["history"]), 1)
            self.assertEqual(td_entry["history"][0]["decision"], "DEFERRED")

            # Layer-1 DECLINED filter suppresses BOTH old src-alpha AND new src-beta!
            flt = evolution.filter_declined_candidates([
                {"canonical_slug": "renamed-one", "source_id": "src-alpha"},
                {"canonical_slug": "renamed-two", "source_id": "SRC-BETA"},
                {"canonical_slug": "brand-new", "source_id": "src-gamma"},
            ], ledger)
            self.assertEqual(len(flt["suppressed"]), 2)
            self.assertEqual([c["canonical_slug"] for c in flt["active"]], ["brand-new"])

            # 5. Direct edit to DECISION_LEDGER.json without regenerating MD is caught by ledger_sha guard!
            json_path = root / r_prov2["ledger_json_path"]
            mutated = json.loads(json_path.read_text(encoding="utf-8"))
            mutated["entries"][0]["reason"] = "Direct manual edit to JSON"
            json_path.write_bytes(paths.json_bytes(mutated))
            with self.assertRaisesRegex(ValueError, "out of sync with"):
                evolution.evolution_record(root, run_id="prov-3", decisions=[], now="2026-12-07T08:05:00Z")
            r_fixed = evolution.evolution_record(
                root, run_id="prov-3", decisions=[], force_projection=True, now="2026-12-07T08:05:00Z"
            )
            self.assertEqual(r_fixed["status"], "RECORDED")

    def test_skill_ablation_and_curated_sources_parity(self):
        has_local_catalog = (
            layout_mod.detect_layout(ROOT).mode == "oss"
            or (paths.resolve_library_root(ROOT) / "02_SKILL_LIBRARY/local_catalog").is_dir()
        )
        ablation_skill = "systematic-debugging" if has_local_catalog else "root-and-branch"
        ablation_queries = ["debug bug test failure"] if has_local_catalog else ["trace defects upslope sibling paths"]
        rep = evolution.evaluate_skill_ablation(
            ROOT,
            ablation_skill,
            queries=ablation_queries,
            host="codex",
            project_scope="GENERAL",
        )
        self.assertEqual(rep["status"], "OK")
        self.assertTrue(rep["present"])
        self.assertGreater(rep["routing_ablation"]["queries_tested"], 0)
        self.assertGreater(rep["footprint_cost"]["skill_md_bytes"], 0)
        self.assertEqual(
            rep["pruning_rubric"]["mandatory_human_checks"],
            ["behavioral_output_quality_vs_baseline", "downstream_consumer_trace", "regression_suite_pass"],
        )
        if not has_local_catalog:
            rep_missing = evolution.evaluate_skill_ablation(ROOT, "systematic-debugging", host="codex", project_scope="GENERAL")
            self.assertEqual(rep_missing["status"], "MISSING_FILE")

        # CLI dispatch for skill-ablation
        payload, rc = cli.dispatch(
            cli.parser().parse_args(["--json", "skill-ablation", ablation_skill, "--host", "codex"])
        )
        self.assertEqual(rc, 0)
        self.assertEqual(payload["status"], "OK")
        payload_nf, rc_nf = cli.dispatch(
            cli.parser().parse_args(["--json", "skill-ablation", "nonexistent-skill-xyz", "--host", "codex"])
        )
        self.assertEqual(rc_nf, 3)
        self.assertEqual(payload_nf["status"], "NOT_FOUND")

        # Curated skill sources parity in BOTH Core and OSS layouts
        curated = skills_sync.list_curated_sources(ROOT)
        self.assertEqual(curated["status"], "OK")
        by_id = {row["id"]: row for row in curated["sources"]}
        self.assertIn("anthropic-knowledge-work-plugins", by_id)
        self.assertIn("anthropic-claude-plugins", by_id)
        self.assertFalse(by_id["anthropic-knowledge-work-plugins"]["vendored"])
        self.assertEqual(by_id["anthropic-knowledge-work-plugins"]["license"], "Apache-2.0")
        self.assertFalse(by_id["anthropic-claude-plugins"]["vendored"])
        self.assertEqual(by_id["anthropic-claude-plugins"]["license"], "Apache-2.0")

    def test_cross_page_pem_redaction_and_missing_skill_ablation_fail_closed(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-sec-") as td:
            root = Path(td)
            _make_minimal_oss(root)

            # 1. Multi-page PEM private key spanning >20 KiB across 3 pages must redact EVERY page (incl. middle page!)
            ws = root / "workspaces/pem-proj"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            pem_begin = "-----BEGIN " + "PRIVATE KEY-----\n"
            pem_end = "-----END " + "PRIVATE KEY-----\n"
            pem_body_lines = [f"MIIEvgIBADANBgkqhkiG9w0BAQEFAASC{i:04d}ABCDEFGH12345678\n" for i in range(420)]
            (ws / "_project/registers/lessons.md").write_text(
                "Safe header\n" + pem_begin + "".join(pem_body_lines) + pem_end + "Safe footer\n",
                encoding="utf-8",
            )
            with patch.object(evolution, "MAX_FILE_DIFF_BYTES", 2048):
                pages = 0
                seen_footer = False
                while True:
                    pages += 1
                    self.assertLessEqual(pages, 15)
                    d = evolution.evolution_diff(root)
                    row = d["workspaces"]["pem-proj"]
                    lf = next(f for f in row["files"] if f["path"] == "_project/registers/lessons.md")
                    self.assertTrue(lf["redacted"])
                    self.assertNotIn("MIIEvgIBADANBgkqhkiG", lf["diff"])
                    if "Safe footer" in lf["diff"]:
                        seen_footer = True
                    evolution.evolution_record(root, run_id=f"pem-p{pages}", decisions=[], diff_report=d, now=f"2026-12-07T09:{pages:02d}:00Z")
                    if not row["has_more"]:
                        break
                self.assertGreaterEqual(pages, 3)
                self.assertTrue(seen_footer)

            # 2. Monstrous >10 KiB single unbroken line with repeated short home paths + UTF-8 chars:
            # exact segment paging must have 0 split [REDACTED_HOME_PATH] markers and 0 dropped/duplicated chars!
            fake_h = "C:/Us" + "ers/a"
            single_line = "".join(f"[SEG{i:03d}:tiến-{fake_h}/x]" for i in range(420))
            expected_single = single_line.replace(fake_h, "[REDACTED_HOME_PATH]")
            raw_single = single_line.encode("utf-8")
            off = 0
            reconstructed = []
            chunks = 0
            while off < len(raw_single):
                chunks += 1
                self.assertLessEqual(chunks, 30)
                chunk, next_off, has_more, _red = evolution._slice_raw_utf8_chunk(raw_single, off, 1024)
                self.assertLessEqual(len(chunk.encode("utf-8")), 1024)
                self.assertGreater(next_off, off)
                body = _strip_trunc_marker(chunk)
                # Ensure no partial/split [REDACTED_HOME_PATH] token inside any chunk
                self.assertEqual(body.count("[REDACTED_HOME_PATH]"), body.count("REDACTED_HOME_PATH"))
                reconstructed.append(body)
                off = next_off
                if not has_more:
                    break
            self.assertGreaterEqual(chunks, 10)
            self.assertEqual("".join(reconstructed), expected_single)

            # 3. Missing skill file on disk must NOT report status=OK with 0-byte footprint
            (root / "skills/core/demo/SKILL.md").unlink()
            ab = evolution.evaluate_skill_ablation(root, "demo", host="codex", project_scope="CORE")
            self.assertEqual(ab["status"], "MISSING_FILE")
            self.assertFalse(ab["present"])

    def test_tier2_astra_redaction_utf8_and_single_read(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-a2a-") as td:
            root = Path(td)
            _make_minimal_oss(root)

            # A2-01: Git 1-line edit deep in the middle of a long PEM block (both committed and dirty)
            ws = root / "workspaces/git-pem"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            pem_begin = "-----BEGIN " + "PRIVATE KEY-----\n"
            pem_end = "-----END " + "PRIVATE KEY-----\n"
            body = [f"MIIEvgIBADANBgkqhkiG9w0BAQEFAASC{i:04d}OLDKEYDATA12345678\n" for i in range(30)]
            lessons = ws / "_project/registers/lessons.md"
            lessons.write_text("# Lessons\n" + pem_begin + "".join(body) + pem_end + "Tail ok\n", encoding="utf-8")
            _git(ws, "init")
            _git(ws, "config", "user.email", "test@example.com")
            _git(ws, "config", "user.name", "Test User")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "init pem")
            evolution.evolution_record(root, run_id="gp-init", decisions=[], now="2026-12-07T08:00:00Z")

            body_mod = list(body)
            body_mod[15] = "MIIEvgIBADANBgkqhkiG9w0BAQEFAASC0015NEWKEYDATA99999999\n"
            lessons.write_text("# Lessons\n" + pem_begin + "".join(body_mod) + pem_end + "Tail ok\n", encoding="utf-8")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "edit middle pem line")

            d_commit = evolution.evolution_diff(root)
            lf_c = next(f for f in d_commit["workspaces"]["git-pem"]["files"] if f["path"] == "_project/registers/lessons.md")
            self.assertTrue(lf_c["redacted"])
            self.assertNotIn("OLDKEYDATA", lf_c["diff"])
            self.assertNotIn("NEWKEYDATA", lf_c["diff"])
            self.assertIn("[REDACTED_SECRET]", lf_c["diff"])
            evolution.evolution_record(root, run_id="gp-c1", decisions=[], diff_report=d_commit, now="2026-12-07T08:01:00Z")

            # Dirty mid-PEM edit must also redact cleanly
            body_dirty = list(body_mod)
            body_dirty[15] = "MIIEvgIBADANBgkqhkiG9w0BAQEFAASC0015DIRTYKEY7777777777\n"
            lessons.write_text("# Lessons\n" + pem_begin + "".join(body_dirty) + pem_end + "Tail ok\n", encoding="utf-8")
            d_dirty = evolution.evolution_diff(root, include_dirty=True)
            lf_d = next(f for f in d_dirty["workspaces"]["git-pem"]["files"] if f["path"] == "_project/registers/lessons.md")
            self.assertTrue(lf_d["redacted"])
            self.assertNotIn("NEWKEYDATA", lf_d["diff"])
            self.assertNotIn("DIRTYKEY", lf_d["diff"])
            self.assertIn("[REDACTED_SECRET]", lf_d["diff"])

            # Short (<16 char) base64 lines inside a PEM block must also redact cleanly on mid-block edit
            short_body = [f"SHORTKEY{i:04d}\n" for i in range(12)]
            lessons.write_text("# Lessons\n" + pem_begin + "".join(short_body) + pem_end + "End\n", encoding="utf-8")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "short pem init")
            evolution.evolution_record(root, run_id="gp-s0", decisions=[], now="2026-12-07T08:02:00Z")
            short_mod = list(short_body)
            short_mod[6] = "CHANGED12345\n"
            lessons.write_text("# Lessons\n" + pem_begin + "".join(short_mod) + pem_end + "End\n", encoding="utf-8")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "short pem mid edit")
            d_short = evolution.evolution_diff(root)
            lf_s = next(f for f in d_short["workspaces"]["git-pem"]["files"] if f["path"] == "_project/registers/lessons.md")
            self.assertTrue(lf_s["redacted"])
            self.assertNotIn("SHORTKEY0006", lf_s["diff"])
            self.assertNotIn("CHANGED12345", lf_s["diff"])

            # A2-04: >10 KiB single line with invalid UTF-8 bytes (\xff, truncated \xe2\x82) + home path never drops tail
            fake_h = "C:/Us" + "ers/a"
            raw_parts = []
            for i in range(360):
                raw_parts.append(f"[N{i:03d}:v-{fake_h}/q]".encode("utf-8"))
                if i in (10, 120, 260):
                    raw_parts.append(b"\xff")
                if i == 180:
                    raw_parts.append(b"\xe2\x82")
            raw_parts.append(b"TAIL_END_MARKER")
            raw_bad = b"".join(raw_parts)
            expected_bad = raw_bad.decode("utf-8", errors="replace").replace(fake_h, "[REDACTED_HOME_PATH]")
            off = 0
            chunks_out = []
            iters = 0
            while off < len(raw_bad):
                iters += 1
                self.assertLessEqual(iters, 40)
                ch, next_off, has_more, _red = evolution._slice_raw_utf8_chunk(raw_bad, off, 1024)
                self.assertLessEqual(len(ch.encode("utf-8")), 1024)
                self.assertGreater(next_off, off)
                chunks_out.append(_strip_trunc_marker(ch))
                off = next_off
                if not has_more:
                    break
            self.assertGreaterEqual(iters, 10)
            joined_bad = "".join(chunks_out)
            self.assertIn("TAIL_END_MARKER", joined_bad)
            self.assertEqual(joined_bad, expected_bad)
            # Single-pass O(N) decoder parity on all-invalid & multi-byte boundary sequences
            probe_bytes = (b"\xff" * 2048) + b"\xe0\x80\x80\xed\xa0\x80\xf0\x9f\x9a\x80\xf0\x9f\x9a"
            dec_txt, dec_spans, _ = evolution._decode_utf8_with_spans(probe_bytes, 0)
            self.assertEqual(dec_txt, probe_bytes.decode("utf-8", errors="replace"))
            self.assertEqual(dec_spans[-1][1], len(probe_bytes))

            # A2-05: Non-Git extraction reads each signal file at most once (zero TOCTOU between meta & diff)
            ng = root / "workspaces/ng-once"
            (ng / "_project/registers").mkdir(parents=True)
            (ng / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ng / "_project/registers/lessons.md").write_text("First line\nSecond line\n", encoding="utf-8")
            read_counts = {}
            orig_stable_read = evolution.stable_read

            def counting_read(base, rel, *args, **kwargs):
                if Path(base).resolve() == ng.resolve():
                    read_counts[rel] = read_counts.get(rel, 0) + 1
                return orig_stable_read(base, rel, *args, **kwargs)

            with patch.object(evolution, "stable_read", side_effect=counting_read):
                evolution.evolution_diff(root, projects=["ng-once"])
            self.assertEqual(read_counts.get("_project/registers/lessons.md"), 1)

    def test_tier2_astra_guards_replay_and_mixed_ablation(self):
        with tempfile.TemporaryDirectory(prefix=".ag-w1-a2b-") as td:
            root = Path(td)
            _make_minimal_oss(root)
            full_eval = {
                "no_loss_consumer": "RETIRED: test",
                "regression_check": "PASS",
                "quality_impact": "neutral",
                "cost_impact": "saves 5L",
            }

            # A2-03: Protected safety tag without category fails closed on PRUNE
            with self.assertRaisesRegex(ValueError, "protected safety/fallback category"):
                evolution.evolution_record(
                    root,
                    run_id="tag-sec-prune",
                    decisions=[{
                        "canonical_slug": "tag-only-guard",
                        "decision": "ADOPTED",
                        "lifecycle_action": "PRUNE",
                        "tags": ["security_gate"],
                        "reason": "Tagged only",
                        "evaluation": full_eval,
                    }],
                    now="2026-12-07T08:00:00Z",
                )

            # A2-02: Archived security_gate resurrected as PRUNE without category still fails closed
            evolution.evolution_record(
                root,
                run_id="arch-c1",
                decisions=[{
                    "canonical_slug": "archived-sec-guard",
                    "decision": "ADOPTED",
                    "lifecycle_action": "ADD",
                    "category": "security_gate",
                    "reason": "Core guard",
                }],
                now="2026-12-07T08:01:00Z",
            )
            evolution.evolution_record(root, run_id="arch-c2", decisions=[], now="2026-12-07T08:02:00Z")
            r_c3 = evolution.evolution_record(root, run_id="arch-c3", decisions=[], now="2026-12-07T08:03:00Z")
            self.assertEqual(r_c3["rolled_over_adopted"], 1)
            with self.assertRaisesRegex(ValueError, "protected safety/fallback category"):
                evolution.evolution_record(
                    root,
                    run_id="arch-prune-bypass",
                    decisions=[{
                        "canonical_slug": "archived-sec-guard",
                        "decision": "ADOPTED",
                        "lifecycle_action": "PRUNE",
                        "reason": "Try bypass after rollover",
                        "evaluation": full_eval,
                    }],
                    now="2026-12-07T08:04:00Z",
                )

            # A2-06: Direct JSON edit + replay fails closed, whereas real crash between JSON and MD replays cleanly
            dec_r4 = [{
                "canonical_slug": "keep-item",
                "decision": "DEFERRED",
                "reason": "Original reason",
                "reconsider_only_if": "next quarter",
            }]
            orig_atomic = evolution._atomic_write_bytes

            def fail_on_md(rp, rel, data):
                if rel.endswith("DECISION_LEDGER.md"):
                    raise OSError("simulated crash before MD projection")
                return orig_atomic(rp, rel, data)

            with patch.object(evolution, "_atomic_write_bytes", side_effect=fail_on_md):
                with self.assertRaises(OSError):
                    evolution.evolution_record(root, run_id="crash-md", decisions=dec_r4, now="2026-12-07T08:05:00Z")
            r_rec = evolution.evolution_record(root, run_id="crash-md", decisions=dec_r4, now="2026-12-07T08:05:10Z")
            self.assertEqual(r_rec["status"], "RECORDED")

            json_path = root / r_rec["ledger_json_path"]
            tampered = json.loads(json_path.read_text(encoding="utf-8"))
            tampered["entries"][0]["reason"] = "Hand tampered reason"
            json_path.write_bytes(paths.json_bytes(tampered))
            with self.assertRaisesRegex(ValueError, "out of sync with"):
                evolution.evolution_record(root, run_id="crash-md", decisions=dec_r4, now="2026-12-07T08:05:20Z")
            evolution.evolution_record(
                root, run_id="crash-md", decisions=dec_r4, force_projection=True, now="2026-12-07T08:05:30Z"
            )
            # A2R-02: Extra injected top-level JSON field must also fail closed on replay
            extra_top = json.loads(json_path.read_text(encoding="utf-8"))
            extra_top["unexpected_extra_key"] = "tampered"
            json_path.write_bytes(paths.json_bytes(extra_top))
            with self.assertRaisesRegex(ValueError, "out of sync with"):
                evolution.evolution_record(root, run_id="crash-md", decisions=dec_r4, now="2026-12-07T08:05:35Z")
            extra_top.pop("unexpected_extra_key")
            json_path.write_bytes(paths.json_bytes(extra_top))
            # A2R-03: Replaying a run recorded with advance_watermarks=True using False fails closed
            with self.assertRaisesRegex(ValueError, "advance_watermarks"):
                evolution.evolution_record(
                    root, run_id="crash-md", decisions=dec_r4, advance_watermarks=False, now="2026-12-07T08:05:40Z"
                )

            # A2-07: Missing DECISION_LEDGER.json while DECISION_LEDGER.md still exists fails closed
            json_backup = json_path.read_bytes()
            json_path.unlink()
            with self.assertRaisesRegex(ValueError, "without source"):
                evolution.evolution_record(root, run_id="after-del-json", decisions=[], now="2026-12-07T08:06:00Z")
            json_path.write_bytes(json_backup)

            # A2-08 & A2-09: Active pending cursor rejects diff_report lacking prev_pending_cursor;
            # snapshot mismatch on flipped --ack-truncated fails closed both pre-commit and post-commit.
            ws = root / "workspaces/cursor-ws"
            (ws / "_project/registers").mkdir(parents=True)
            (ws / "PROJECT.json").write_text("{}", encoding="utf-8")
            (ws / "_project/registers/lessons.md").write_text(
                "".join(f"ROW_{i:04d} " + ("k" * 40) + "\n" for i in range(240)),
                encoding="utf-8",
            )
            d1 = evolution.evolution_diff(root, projects=["cursor-ws"])
            self.assertTrue(d1["workspaces"]["cursor-ws"]["has_more"])
            evolution.evolution_record(root, run_id="cur-p1", decisions=[], diff_report=d1, now="2026-12-07T08:07:00Z")

            d2 = evolution.evolution_diff(root, projects=["cursor-ws"])
            legacy_crafted = json.loads(json.dumps(d2))
            legacy_crafted["workspaces"]["cursor-ws"].pop("prev_pending_cursor", None)
            with self.assertRaisesRegex(ValueError, "missing prev_pending_cursor"):
                evolution.evolution_record(
                    root, run_id="cur-bad-legacy", decisions=[], diff_report=legacy_crafted, now="2026-12-07T08:08:00Z"
                )

            def fail_on_json(rp, rel, data):
                if rel.endswith("DECISION_LEDGER.json"):
                    raise OSError("simulated crash after snapshot")
                return orig_atomic(rp, rel, data)

            with patch.object(evolution, "_atomic_write_bytes", side_effect=fail_on_json):
                with self.assertRaises(OSError):
                    evolution.evolution_record(
                        root,
                        run_id="cur-ack-flip",
                        decisions=[],
                        diff_report=d2,
                        ack_truncated=True,
                        now="2026-12-07T08:09:00Z",
                    )
            with self.assertRaisesRegex(ValueError, "watermark plan or --ack-truncated"):
                evolution.evolution_record(
                    root,
                    run_id="cur-ack-flip",
                    decisions=[],
                    diff_report=d2,
                    ack_truncated=False,
                    now="2026-12-07T08:09:10Z",
                )
            evolution.evolution_record(
                root,
                run_id="cur-ack-flip",
                decisions=[],
                diff_report=d2,
                ack_truncated=True,
                now="2026-12-07T08:09:20Z",
            )
            with self.assertRaisesRegex(ValueError, "--ack-truncated"):
                evolution.evolution_record(
                    root,
                    run_id="cur-ack-flip",
                    decisions=[],
                    ack_truncated=False,
                    now="2026-12-07T08:09:30Z",
                )

            # A2-10: Crash after writing state but before writing user_preferences completes on replay once
            evolution.evolution_toggle(root, snooze_days=14, now="2026-12-07T08:10:00Z")

            def fail_on_prefs(rp, rel, data):
                if rel.endswith(evolution.USER_PREFERENCES_NAME):
                    raise OSError("simulated crash writing prefs")
                return orig_atomic(rp, rel, data)

            with patch.object(evolution, "_atomic_write_bytes", side_effect=fail_on_prefs):
                with self.assertRaises(OSError):
                    evolution.evolution_record(root, run_id="prefs-crash", decisions=[], now="2026-12-07T09:00:00Z")
            prefs_mid, _ = evolution.load_user_preferences(root, portable=False)
            self.assertIsNotNone(prefs_mid["evolution_radar"]["snooze_until"])
            self.assertNotEqual(prefs_mid["evolution_radar"]["last_scan_at"], "2026-12-07T09:00:00Z")

            evolution.evolution_record(root, run_id="prefs-crash", decisions=[], now="2026-12-07T09:01:00Z")
            prefs_done, _ = evolution.load_user_preferences(root, portable=False)
            self.assertEqual(prefs_done["evolution_radar"]["last_scan_at"], "2026-12-07T09:00:00Z")
            self.assertIsNone(prefs_done["evolution_radar"]["snooze_until"])
            self.assertEqual(prefs_done["evolution_radar"]["last_recorded_run_id"], "prefs-crash")

            # A subsequent snooze MUST NOT be wiped by replaying the already-finalized run
            evolution.evolution_toggle(root, snooze_days=7, now="2026-12-07T09:05:00Z")
            evolution.evolution_record(root, run_id="prefs-crash", decisions=[], now="2026-12-07T09:06:00Z")
            prefs_after, _ = evolution.load_user_preferences(root, portable=False)
            self.assertIsNotNone(prefs_after["evolution_radar"]["snooze_until"])

            # A2R-05: Stale replay of older run when last_scan_at is null + snooze active must NOT overwrite prefs
            evolution.evolution_record(root, run_id="newer-run-b", decisions=[], now="2026-12-07T09:10:00Z")
            prefs_file = root / "config" / evolution.USER_PREFERENCES_NAME
            p_raw = json.loads(prefs_file.read_text(encoding="utf-8"))
            p_raw["evolution_radar"]["last_scan_at"] = None
            p_raw["evolution_radar"]["snooze_until"] = "2026-12-20T00:00:00Z"
            prefs_file.write_bytes(paths.json_bytes(p_raw))
            evolution.evolution_record(root, run_id="prefs-crash", decisions=[], now="2026-12-07T09:11:00Z")
            prefs_stale_chk, _ = evolution.load_user_preferences(root, portable=False)
            self.assertIsNone(prefs_stale_chk["evolution_radar"]["last_scan_at"])
            self.assertEqual(prefs_stale_chk["evolution_radar"]["snooze_until"], "2026-12-20T00:00:00Z")

            # A2-12: Non-core skill with both unique_wins AND potential_shadowing_or_ties returns MIXED signal
            from workbench_core import router as router_mod

            def fake_route(index, query, **_kwargs):
                has_tp = any(row.get("id") == "demo-tp" for row in (index.get("canonical") or []))
                if query == "q-unique":
                    return {"status": "SELECTED", "primary": {"id": "demo-tp"}} if has_tp else {"status": "NO_MATCH", "primary": None}
                if query == "q-tie":
                    return {"status": "NEEDS_REVIEW", "primary": None} if has_tp else {"status": "SELECTED", "primary": {"id": "demo"}}
                return {"status": "NO_MATCH", "primary": None}

            with patch.object(router_mod, "route", side_effect=fake_route):
                ab_mix = evolution.evaluate_skill_ablation(
                    root, "demo-tp", queries=["q-unique", "q-tie"], host="codex", project_scope="GENERAL"
                )
            self.assertEqual(ab_mix["status"], "OK")
            self.assertEqual(len(ab_mix["routing_ablation"]["unique_wins"]), 1)
            self.assertEqual(len(ab_mix["routing_ablation"]["potential_shadowing_or_ties"]), 1)
            self.assertEqual(ab_mix["pruning_rubric"]["automated_signal"], "MIXED_UNIQUE_VALUE_WITH_TIES")


if __name__ == "__main__":
    unittest.main()

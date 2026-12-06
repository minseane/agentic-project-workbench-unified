"""APWU Cycle 01 BUILD1 hardening tests mirrored for Public Starter (OSS layout)."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import (  # noqa: E402
    catalog,
    checkpoints,
    cli,
    host,
    linter,
    loader,
    orchestration,
    paths,
    projects,
    router,
    runtimes,
)


def _make_oss_tmp(root: Path):
    for rel in ("config", "skills/registry", "workspaces", "docs", ".agents/skills/apwu-new", ".opencode/commands"):
        (root / rel).mkdir(parents=True, exist_ok=True)
    (root / "config/project_registry.json").write_bytes(paths.json_bytes({"schema_version": 1, "projects": []}))
    for cname in ("plugin_registry", "mcp_registry", "cli_registry", "runtime_profiles", "harness_surfaces"):
        shutil.copy2(ROOT / f"config/{cname}.json", root / f"config/{cname}.json")
    shutil.copytree(ROOT / "templates", root / "templates", dirs_exist_ok=True)
    shutil.copytree(ROOT / "presets", root / "presets", dirs_exist_ok=True)


class PublicCycle01HardeningTests(unittest.TestCase):
    def test_q01_q03_q04_q05_q18_oss_bootstrap_local_registry_ready_and_stage3(self):
        with tempfile.TemporaryDirectory(prefix=".aw-c01-w1-") as td:
            root = Path(td)
            _make_oss_tmp(root)

            def run_cli(*args):
                with patch.object(cli, "ROOT", root):
                    return cli.dispatch(cli.parser().parse_args(args))

            # Q04: reserved slugs rejected with zero writes
            for bad in ("qa", "config", "skills", "presets", "templates", "src", "tests", "docs", "local_catalog"):
                with self.assertRaisesRegex(ValueError, "reserved project slug"):
                    run_cli(
                        "project", "create", bad, "--type", "software-tool",
                        "--name", "Bad", "--objective", "Reject", "--owner", "me", "--integrator", "me",
                        "--bootstrap", "--approve-gate1",
                    )
                self.assertFalse((root / "workspaces" / bad).exists())

            # Q01: interrupted bootstrap JOB-only recovery
            factory = projects.ProjectFactory(root)
            manifest = projects.ProjectManifest("oss-rec", "software-tool", "OSS Rec", "Recover", "owner", integrator="lead")
            job_rel = "workspaces/qa/runs/oss-rec/JOB_BOOTSTRAP_oss-rec.json"
            (root / job_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / job_rel).write_bytes(
                paths.json_bytes(projects.bootstrap_job_contract(factory.layout, manifest, job_rel, pdp_id="software-tool"))
            )
            seed_before = (root / "config/project_registry.json").read_bytes()
            res, code = run_cli(
                "project", "create", "oss-rec", "--type", "software-tool",
                "--name", "OSS Rec", "--objective", "Recover", "--owner", "owner", "--integrator", "lead",
                "--bootstrap", "--approve-gate1", "--pdp", "software-tool",
            )
            self.assertEqual(code, 0)
            self.assertTrue(res.get("recovered_bootstrap_job"))
            # Q03: tracked seed untouched; local registry holds new project
            self.assertEqual((root / "config/project_registry.json").read_bytes(), seed_before)
            self.assertTrue((root / "config/project_registry.local.json").is_file())

            # Q05 + Codex defect #2: --check-ready fails before gate2_ready APPROVED and state update
            with self.assertRaisesRegex(ValueError, "gate2_ready"):
                run_cli("project", "validate", "oss-rec", "--check-ready", "--job", job_rel)
            job_obj = json.loads((root / job_rel).read_text(encoding="utf-8"))
            job_obj["approval_gates"]["gate2_ready"] = "APPROVED"
            (root / job_rel).write_bytes(paths.json_bytes(job_obj))
            with self.assertRaisesRegex(ValueError, "untouched initial template stub"):
                run_cli("project", "validate", "oss-rec", "--check-ready", "--job", job_rel)

            state_rel = "workspaces/oss-rec/_project/state.md"
            (root / state_rel).write_text(
                "# State — OSS Rec\n\nCommunication Mode: tech=balanced, domain=familiar\n\n"
                "Stage 3 READY: verified setup and initial registers; ready for W1.\n",
                encoding="utf-8",
            )
            (root / "workspaces/oss-rec/research/00_onboarding_recon.md").write_text(
                "# Onboarding Recon — oss-rec\n\n- Baseline: verified\n- Tooling: Python stdlib\n- Layer-2 Contract: locked\n",
                encoding="utf-8",
            )
            ready_out, rcode = run_cli("project", "validate", "oss-rec", "--check-ready", "--job", job_rel)
            self.assertEqual(rcode, 0)
            self.assertEqual(ready_out["pdp_check"]["status"], "VERIFIED")
            self.assertEqual(ready_out["ready_check"]["status"], "READY")

            # Q18: Stage 3 receipt read+write works after gate2_ready APPROVED
            job_obj["outputs"] = [{"path": state_rel, "sha256": paths.digest((root / state_rel).read_bytes())}]
            (root / job_rel).write_bytes(paths.json_bytes(job_obj))
            receipt_rel = "workspaces/qa/runs/oss-rec/stage3/STAGE3.json"
            v_out, v_code = run_cli("verify", "--job", job_rel, "--receipt", receipt_rel, "--gate", "gate2_ready")
            self.assertEqual(v_code, 0)
            self.assertEqual(v_out["status"], "VERIFIED")
            self.assertTrue((root / receipt_rel).is_file())

    def test_q07_q14_q15_confinement_duplicate_keys_and_malformed_local_configs(self):
        with tempfile.TemporaryDirectory(prefix=".aw-c01-sec-") as td:
            base = Path(td)
            root = base / "repo"
            root.mkdir()
            _make_oss_tmp(root)

            # Q15 duplicate JSON keys rejected
            (root / "config/dup.json").write_text('{"a": 1, "a": 2}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
                paths.read_json(root, "config/dup.json")

            # Q07 malformed local override raises ValueError with path and no AttributeError
            (root / "config/runtime_profiles.local.json").write_text('{"schema_version": 1, "runtimes": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "config/runtime_profiles.local.json:"):
                runtimes.load_runtime_profiles(root, include_local=True)
            (root / "config/plugin_registry.local.json").write_text('{"schema_version": 1, "entries": "bad"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "config/plugin_registry.local.json:"):
                host.inventory(root, include_local=True)

            # Q14 external hardlink rejected by safe_path / stable_read
            outside = base / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            linked = root / "workspaces/linked.txt"
            try:
                os.link(outside, linked)
            except OSError as exc:
                self.skipTest(f"hardlinks unavailable: {exc}")
            with self.assertRaisesRegex(ValueError, "hard-link"):
                paths.stable_read(root, "workspaces/linked.txt")

    def test_q13_q16_q10_q11_task_store_lifecycle_and_recovery(self):
        with tempfile.TemporaryDirectory(prefix=".aw-c01-tasks-") as td:
            root = Path(td)
            _make_oss_tmp(root)
            factory = projects.ProjectFactory(root)
            factory.create(projects.ProjectManifest("tapp", "software-tool", "TApp", "Tasks", "owner", integrator="lead"))
            store = orchestration.TaskStore(factory, "tapp")
            branch = root / "workspaces/tapp"

            # Q16: invalid dependency creates no staging directory
            with self.assertRaisesRegex(ValueError, "dependency is missing"):
                store.add(orchestration.Task(
                    project_id="tapp", task_id="bad", objective="Missing", owner="worker", integrator="lead",
                    dependencies=("nope",), allowed_writes=("work/staging/bad/out.txt",), acceptance_criteria=("ok",),
                ))
            self.assertFalse((branch / "work/staging/bad").exists())

            # Q10: full v1 -> src edit under BUILD JOB -> v2 -> W5 evolution keeping v1 receipt & hash intact
            store.add(orchestration.Task(
                project_id="tapp", task_id="release-v1", objective="Release v1", owner="worker", integrator="lead",
                allowed_writes=("work/staging/release-v1/out.txt",), acceptance_criteria=("v1 ok",),
            ))
            store.transition("release-v1", "READY", "lead")
            store.transition("release-v1", "CLAIMED", "worker")
            store.transition("release-v1", "IN_PROGRESS", "worker")
            (branch / "src").mkdir(parents=True, exist_ok=True)
            (branch / "src/app.py").write_text("VERSION = 1\n", encoding="utf-8")
            v1_stage = branch / "work/staging/release-v1/out.txt"
            v1_stage.write_text("release v1 artifact\n", encoding="utf-8")
            v1_sha = projects.file_hash(v1_stage)
            store.transition(
                "release-v1", "REVIEW", "worker",
                evidence=[orchestration.FileEvidence("work/staging/release-v1/out.txt", v1_sha)],
            )
            store.transition("release-v1", "ACCEPTED", "lead")
            self.assertEqual(
                store.integrate("release-v1", "lead", {"work/staging/release-v1/out.txt": "deliverables/v1/out.txt"}).state,
                "INTEGRATED",
            )
            # Mutate src/ for v2 while deliverables/v1/ stays immutable; integrate v2 and create W5 checkpoint
            (branch / "src/app.py").write_text("VERSION = 2\n", encoding="utf-8")
            store.add(orchestration.Task(
                project_id="tapp", task_id="release-v2", objective="Release v2", owner="worker", integrator="lead",
                dependencies=("release-v1",),
                allowed_writes=("work/staging/release-v2/out.txt",), acceptance_criteria=("v2 ok",),
            ))
            store.transition("release-v2", "READY", "lead")
            store.transition("release-v2", "CLAIMED", "worker")
            store.transition("release-v2", "IN_PROGRESS", "worker")
            v2_stage = branch / "work/staging/release-v2/out.txt"
            v2_stage.write_text("release v2 artifact\n", encoding="utf-8")
            store.transition(
                "release-v2", "REVIEW", "worker",
                evidence=[orchestration.FileEvidence("work/staging/release-v2/out.txt", projects.file_hash(v2_stage))],
            )
            store.transition("release-v2", "ACCEPTED", "lead")
            self.assertEqual(
                store.integrate("release-v2", "lead", {"work/staging/release-v2/out.txt": "deliverables/v2/out.txt"}).state,
                "INTEGRATED",
            )
            cp_store = checkpoints.CheckpointStore(factory, "tapp")
            cp_w5 = cp_store.create(
                "w5-release-v2",
                summary="W5 v2 released; v1 immutable",
                files=("deliverables/v1/out.txt", "deliverables/v2/out.txt", "src/app.py"),
            )
            self.assertEqual(cp_store.resume("w5-release-v2", cp_w5["checkpoint_id"])["checkpoint_id"], cp_w5["checkpoint_id"])
            # Verify v1 receipt and hash remain intact after v2 + W5
            self.assertEqual(projects.file_hash(branch / "deliverables/v1/out.txt"), v1_sha)
            self.assertEqual(len([t for t in store.list() if t.state == "INTEGRATED"]), 2)

            # Q13: recover_accepted on irrecoverable ACCEPTED task
            store.add(orchestration.Task(
                project_id="tapp", task_id="t1", objective="Build", owner="worker", integrator="lead",
                allowed_writes=("work/staging/t1/out.txt",), acceptance_criteria=("ok",),
            ))
            store.transition("t1", "READY", "lead")
            store.transition("t1", "CLAIMED", "worker")
            store.transition("t1", "IN_PROGRESS", "worker")
            sfile = branch / "work/staging/t1/out.txt"
            sfile.write_text("accepted", encoding="utf-8")
            store.transition("t1", "REVIEW", "worker",
                             evidence=[orchestration.FileEvidence("work/staging/t1/out.txt", projects.file_hash(sfile))])
            store.transition("t1", "ACCEPTED", "lead")
            sfile.write_text("mutated", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed after acceptance"):
                store.integrate("t1", "lead", {"work/staging/t1/out.txt": "deliverables/v1.txt"})
            rec = store.recover_accepted("t1", "lead", to="REJECTED", reason="staging lost")
            self.assertEqual(rec.state, "REJECTED")
            self.assertEqual(store.events()[-1]["kind"], "recovery")

    def test_q08_q12_q17_q19_q02_l03_public_repo_invariants(self):
        # Q02 & L03 in Public AGENTS.md
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("if present, load its pinned preset in `presets/`", agents)
        self.assertIn("Authority precedence (`L03`)", agents)

        # Q12: opencode removed from read-only Tier 2 recommendation
        qa_skill = (ROOT / "skills/core/qa-funnel/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("write-only and intentionally unsupported for read-only Tier 2", qa_skill)

        # Q19: always-on onboarding projection guard passes on live Public repo & catches stale SHA + body drift
        self.assertEqual(linter._check_onboarding_projections(ROOT), [])
        with tempfile.TemporaryDirectory(prefix=".aw-q19-") as td_q19:
            q19_root = Path(td_q19)
            _make_oss_tmp(q19_root)
            spec_bytes = (ROOT / "docs/new-onboarding.md").read_bytes().replace(b"\r\n", b"\n")
            (q19_root / "docs/new-onboarding.md").write_bytes(spec_bytes)
            for proj_rel in (".agents/skills/apwu-new/SKILL.md", ".opencode/commands/apwu-new.md"):
                (q19_root / proj_rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / proj_rel, q19_root / proj_rel)
            self.assertEqual(linter._check_onboarding_projections(q19_root), [])
            # Stale SHA detected
            (q19_root / "docs/new-onboarding.md").write_bytes(spec_bytes + b"\nDrift\n")
            self.assertTrue(any("ONBOARDING_PROJECTION_SHA_DRIFT" in f for f in linter._check_onboarding_projections(q19_root)))
            # Valid SHA header but stripped guardrail body term detected
            (q19_root / "docs/new-onboarding.md").write_bytes(spec_bytes)
            stripped = (q19_root / ".agents/skills/apwu-new/SKILL.md").read_text(encoding="utf-8").replace("Data-Egress", "removed")
            (q19_root / ".agents/skills/apwu-new/SKILL.md").write_text(stripped, encoding="utf-8")
            self.assertTrue(any("ONBOARDING_PROJECTION_BODY_DRIFT" in f for f in linter._check_onboarding_projections(q19_root)))

        # Cross-ADE trigger table verified per host-trigger row across all 6 Public docs
        def _has_cross_ade_matrix(text):
            lines = text.splitlines()
            has_slash = any(
                ("Antigravity" in ln and "OpenCode" in ln and "Claude" in ln and "/apwu-new" in ln)
                for ln in lines
            )
            has_codex = any(
                (
                    "Codex" in ln
                    and "$apwu-new" in ln
                    and not re.search(r"(?<![A-Za-z0-9._-])/apwu-new\b", ln)
                    and "never use $apwu-new" not in ln.casefold()
                )
                for ln in lines
            )
            has_cursor = any(("Cursor" in ln and "@apwu-new" in ln and "@docs/new-onboarding.md" in ln) for ln in lines)
            has_universal = any(
                any(tag in ln.casefold() for tag in ("universal", "mọi ade", "every ade", "phổ quát"))
                and any(phrase in ln.casefold() for phrase in ("natural chat", "chat tự nhiên"))
                for ln in lines
            )
            return has_slash and has_codex and has_cursor and has_universal

        for rel in ("README.md", "docs/readme.vi.md", "docs/user-guide.md", "docs/user-guide.vi.md", "docs/new-onboarding.md", ".agents/skills/apwu-new/SKILL.md"):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertTrue(_has_cross_ade_matrix(txt), rel)
        # Negative self-checks: swapped Codex/Cursor triggers or inverted Codex rule fail
        swapped_sample = (
            "| Antigravity / OpenCode / Claude | `/apwu-new` |\n"
            "| Codex CLI | `@apwu-new` |\n"
            "| Cursor | `$apwu-new` |\n"
            "| Universal | Natural chat |\n"
        )
        inverted_codex = (
            "| Antigravity / OpenCode / Claude | `/apwu-new` |\n"
            "| **Codex CLI** | Use `/apwu-new`. Never use `$apwu-new`. |\n"
            "| Cursor | `@apwu-new` / `@docs/new-onboarding.md` |\n"
            "| Universal | Natural chat |\n"
        )
        self.assertFalse(_has_cross_ade_matrix(swapped_sample))
        self.assertFalse(_has_cross_ade_matrix(inverted_codex))

        # Q08: skills_index.json carries accurate reference_hashes while compact catalog does not, and tamper fails closed
        idx = json.loads((ROOT / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))
        compact = json.loads((ROOT / catalog.OSS_COMPACT_REGISTRY).read_text(encoding="utf-8"))
        pinned_rows = [row for row in idx["canonical"] if row.get("reference_hashes")]
        self.assertTrue(pinned_rows)
        self.assertTrue(all("reference_hashes" not in row for row in compact["skills"]))
        sample_row = pinned_rows[0]
        sample_ref, sample_sha = next(iter(sample_row["reference_hashes"].items()))
        sample_skill_path = Path(sample_row["path"])
        actual_ref_sha = paths.digest((ROOT / sample_skill_path.parent / sample_ref).read_bytes())
        self.assertEqual(sample_sha, actual_ref_sha)
        with tempfile.TemporaryDirectory(prefix=".aw-q08-") as td_q08:
            q08_root = Path(td_q08)
            src_dir = ROOT / sample_skill_path.parent
            dst_dir = q08_root / sample_skill_path.parent
            shutil.copytree(src_dir, dst_dir)
            dec = router.route(idx, sample_row["id"], host="codex")
            loaded_ok = loader.load(
                q08_root, dec["primary"],
                approved_roots=["skills/core", "skills/third-party"],
                references=[sample_ref],
            )
            self.assertEqual(loaded_ok["references"][0]["integrity"], "PINNED_SHA256")
            (dst_dir / sample_ref).write_text("# Tampered Reference\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                loader.load(
                    q08_root, dec["primary"],
                    approved_roots=["skills/core", "skills/third-party"],
                    references=[sample_ref],
                )

        # Q17: 86/86 exact IDs + negation abstention
        self.assertEqual(len(idx["canonical"]), 86)
        for item in idx["canonical"]:
            dec = router.route(idx, item["id"], host="codex")
            self.assertEqual(dec["status"], "SELECTED", item["id"])
            self.assertEqual(dec["primary"]["id"], item["id"])
        for neg in ("what is three minus one", "no need to review code just say yes", "just say hello there"):
            self.assertEqual(router.route(idx, neg, host="codex")["status"], "NO_MATCH", neg)


if __name__ == "__main__":
    unittest.main()

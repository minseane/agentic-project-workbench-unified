"""APWU Wave 2 verification tests for Public Starter presets, EN/VI user guides, --pdp pinning, and Layer-1 branding."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from workbench_core import cli, paths, sync_capabilities
from workbench_core.models import Job
from workbench_core.projects import ProjectManifest

ROOT = Path(__file__).resolve().parents[1]


class PublicStarterApwuWave2Tests(unittest.TestCase):
    def test_public_presets_and_manifest_integrity(self):
        presets_dir = ROOT / "presets"
        for fname in (
            "INDEX.md",
            "presets_manifest.json",
            "domain-workflow.md",
            "research.md",
            "software-tool.md",
            "desktop-web-app.md",
            "automation.md",
        ):
            self.assertTrue((presets_dir / fname).is_file(), fname)

        manifest = json.loads((presets_dir / "presets_manifest.json").read_text(encoding="utf-8-sig"))
        by_id = {row["pdp_id"]: row for row in manifest["presets"]}
        self.assertEqual(
            set(by_id),
            {"domain-workflow", "research", "software-tool", "desktop-web-app", "automation", "build-project"},
        )
        for pid in ("domain-workflow", "research", "software-tool", "desktop-web-app", "automation"):
            row = by_id[pid]
            self.assertEqual(row["tier"], "DEEP")
            self.assertEqual(row["path"], f"presets/{pid}.md")
            actual_sha = hashlib.sha256((presets_dir / f"{pid}.md").read_bytes()).hexdigest()
            self.assertEqual(row["sha256"], actual_sha, pid)
        self.assertEqual(by_id["build-project"]["tier"], "THIN_INDEX")
        self.assertIsNone(by_id["build-project"]["path"])

    def test_layer1_apwu_branding_and_bilingual_guides_keep_layer2_intact(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(readme.splitlines()), 360)
        for token in (
            "Agentic Project Workbench Unified",
            "APWU",
            "workbench_core",
            "wb.py",
            "Roadmap",
            "Planned",
            "docs/user-guide.md",
            "docs/user-guide.vi.md",
            "docs/new-onboarding.md",
            "docs/execution-rhythm.md",
            "presets/INDEX.md",
            "verify-core --portable",
            "Community & Contributing",
            "CSE",
        ):
            self.assertIn(token, readme)

        vi_readme = (ROOT / "docs/readme.vi.md").read_text(encoding="utf-8")
        self.assertIn("Agentic Project Workbench Unified", vi_readme)
        self.assertIn("user-guide.vi.md", vi_readme)
        self.assertIn("wb.py", vi_readme)
        self.assertIn("Cộng Đồng Đóng Góp", vi_readme)
        self.assertIn("CSE", vi_readme)
        self.assertIn("execution-rhythm.md", vi_readme)

        for guide_rel in ("docs/user-guide.md", "docs/user-guide.vi.md"):
            guide = (ROOT / guide_rel).read_text(encoding="utf-8")
            self.assertIn("APWU", guide)
            self.assertIn("Gate 1", guide)
            self.assertIn("Gate 2", guide)
            self.assertIn("_project/pdp.json", guide)
            self.assertIn("nlm", guide)
            self.assertIn("wb.py", guide)

        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(agents.splitlines()), 120)
        self.assertIn("Agentic Project Workbench Unified", agents)
        self.assertIn("presets/", agents)

        onboarding = (ROOT / "docs/new-onboarding.md").read_text(encoding="utf-8")
        for token in ("READY_WITH_LIMITATIONS", "explicitly disclosed and accepted", "BLOCKED", "never inherit side-effect", "--pdp"):
            self.assertIn(token, onboarding)

        vi_guide = (ROOT / "docs/user-guide.vi.md").read_text(encoding="utf-8")
        self.assertNotIn("để chặn prompt-injection", vi_guide)
        self.assertIn("giảm rủi ro prompt-injection", vi_guide)

        comm = (ROOT / "docs/communication-protocol.md").read_text(encoding="utf-8")
        self.assertIn("Agentic Project Workbench Unified", comm)
        self.assertIn("Never emit bare choice questions in `NEEDS INPUT`", comm)
        self.assertIn("BEFORE -> AFTER", comm)
        for token in ("vibe", "balanced", "expert", "adaptive_level_enabled", "user_preferences.local.json", "Project quality over pleasing"):
            self.assertIn(token, comm)

        rhythm = (ROOT / "docs/execution-rhythm.md").read_text(encoding="utf-8")
        for token in ("Session", "Wave", "KV-Cache", "Feasibility Probe", "Tried & Failed", "Quick", "Fast", "Full"):
            self.assertIn(token, rhythm)

        research_pdp = (ROOT / "presets/research.md").read_text(encoding="utf-8")
        for token in ("NotebookLM CLI", "Data-Egress Gate", "Opt-In"):
            self.assertIn(token, research_pdp)

    def test_public_starter_bootstrap_pdp_pinning_and_negative_rollback(self):
        with tempfile.TemporaryDirectory(prefix=".apwu-pub-pdp-") as td:
            root = Path(td)
            for rel in ("config", "skills/registry", "workspaces"):
                (root / rel).mkdir(parents=True, exist_ok=True)
            shutil.copytree(ROOT / "templates", root / "templates")
            shutil.copytree(ROOT / "presets", root / "presets")

            def run_cli(*args):
                with patch.object(cli, "ROOT", root):
                    return cli.dispatch(cli.parser().parse_args(args))

            res, code = run_cli(
                "project", "create", "oss-lit", "--type", "research",
                "--name", "OSS Lit", "--objective", "Verify public --pdp",
                "--owner", "owner", "--integrator", "lead",
                "--bootstrap", "--approve-gate1", "--pdp", "research",
            )
            self.assertEqual(code, 0)
            pin = json.loads((root / "workspaces/oss-lit/_project/pdp.json").read_text(encoding="utf-8"))
            self.assertEqual(pin["pdp_id"], "research")
            self.assertEqual(pin["schema_version"], 1)
            expected_pdp_sha = hashlib.sha256((root / "presets/research.md").read_bytes()).hexdigest()
            self.assertEqual(pin["pdp_sha256"], expected_pdp_sha)
            ProjectManifest.from_dict(json.loads((root / "workspaces/oss-lit/PROJECT.json").read_text(encoding="utf-8")))
            boot_job = Job.from_dict(json.loads((root / res["bootstrap_job"]).read_text(encoding="utf-8")))
            self.assertEqual(boot_job.scope, "onboarding-stage-2")
            self.assertIn("presets", boot_job.allowed_reads)
            self.assertIn("skills", boot_job.allowed_reads)
            self.assertTrue(boot_job.allows("skills/third-party/obra-superpowers/verification-before-completion/SKILL.md", write=False))
            self.assertFalse(boot_job.allows("skills/third-party/obra-superpowers/verification-before-completion/SKILL.md", write=True, gate="gate1_bootstrap"))

            cp_out, cp_code = run_cli(
                "checkpoint", "create", "--project", "oss-lit",
                "--scope", "onboarding-stage-2",
                "--summary", "Initial Stage 2 onboarding checkpoint",
                "--file", "_project/pdp.json",
                "--completed", "pinned-research-pdp",
                "--job", res["bootstrap_job"], "--gate", "gate1_bootstrap",
            )
            self.assertEqual(cp_code, 0)
            resumed, res_code = run_cli(
                "checkpoint", "resume", "--project", "oss-lit",
                "--scope", "onboarding-stage-2",
                "--checkpoint", cp_out["checkpoint_id"],
                "--job", res["bootstrap_job"],
            )
            self.assertEqual(res_code, 0)
            self.assertEqual(resumed["checkpoint_id"], cp_out["checkpoint_id"])

            with self.assertRaisesRegex(ValueError, "targets 'research'"):
                run_cli(
                    "project", "create", "bad-pdp", "--type", "software-tool",
                    "--name", "Bad PDP", "--objective", "Reject mismatch",
                    "--owner", "owner", "--integrator", "lead",
                    "--bootstrap", "--approve-gate1", "--pdp", "research",
                )
            self.assertFalse((root / "workspaces/bad-pdp").exists())
            self.assertFalse((root / "workspaces/qa/runs/bad-pdp/JOB_BOOTSTRAP_bad-pdp.json").exists())

    def test_w5_public_active_consumers_comm_mode_tooling_matrix_and_release_metadata(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(agents.splitlines()), 120)
        for token in (
            "docs/communication-protocol.md",
            "docs/execution-rhythm.md",
            "Extract-Once Coverage Checklist",
            "Consumer & Blast-Radius Trace",
            "_project/pdp.json",
            "_project/state.md",
        ):
            self.assertIn(token, agents)

        index_md = (ROOT / "presets/INDEX.md").read_text(encoding="utf-8")
        for family in ("research", "software-tool", "desktop-web-app", "automation", "domain-workflow"):
            self.assertIn(f"| `{family}` |", index_md)

        util_specs = [
            row for row in sync_capabilities.cli_probe_specs(os_name="posix", include_utilities=True)
            if row[3] == "domain_utility"
        ]
        self.assertEqual(
            {row[1] for row in util_specs},
            {"nlm", "pandoc", "rg", "uv", "ffmpeg", "yt-dlp", "graphify", "ruff", "ast-grep"},
        )

        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## [1.5.2]", changelog)
        self.assertIn("## [1.5.1]", changelog)
        self.assertIn("## [1.5.0]", changelog)
        self.assertIn("## [1.4.2]", changelog)
        self.assertIn("## [1.4.1]", changelog)
        self.assertIn("## [1.4.0]", changelog)
        self.assertIn("## [1.3.1]", changelog)
        self.assertIn("## [1.3.0]", changelog)
        self.assertIn('version = "1.5.2"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))

        for rel in ("README.md", "docs/readme.vi.md", "docs/user-guide.md", "docs/user-guide.vi.md"):
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("slug transition", content.lower(), rel)
            self.assertNotIn("chờ đổi slug", content.lower(), rel)

        with tempfile.TemporaryDirectory(prefix=".apwu-pub-comm-") as td:
            root = Path(td)
            for rel in ("config", "skills/registry", "workspaces"):
                (root / rel).mkdir(parents=True, exist_ok=True)
            shutil.copytree(ROOT / "templates", root / "templates")
            shutil.copytree(ROOT / "presets", root / "presets")

            def run_cli(*args):
                with patch.object(cli, "ROOT", root):
                    return cli.dispatch(cli.parser().parse_args(args))

            _, code = run_cli(
                "project", "create", "comm-check", "--type", "software-tool",
                "--name", "Comm Check", "--objective", "Verify template wiring",
                "--owner", "owner", "--integrator", "lead",
                "--bootstrap", "--approve-gate1", "--pdp", "software-tool",
                "--comm-mode", "tech=vibe, domain=newcomer",
            )
            self.assertEqual(code, 0)
            branch_state = (root / "workspaces/comm-check/_project/state.md").read_text(encoding="utf-8")
            branch_agents = (root / "workspaces/comm-check/AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("Communication Mode: tech=vibe, domain=newcomer", branch_state)
            self.assertIn("_project/pdp.json", branch_agents)
            self.assertIn("Communication Mode", branch_agents)


if __name__ == "__main__":
    unittest.main()

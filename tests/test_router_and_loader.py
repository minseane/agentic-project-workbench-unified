"""Unit tests for deterministic routing mutexes, SHA-256 loader, and OSS catalog validation."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import catalog  # noqa: E402
from workbench_core.loader import load  # noqa: E402
from workbench_core.paths import digest  # noqa: E402
from workbench_core.router import route  # noqa: E402


class RouterAndLoaderTests(unittest.TestCase):
    def test_route_honors_review_and_research_mutexes(self):
        index = json.loads((ROOT / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))
        for left, right in (
            ("code-review", "requesting-code-review"),
            ("requesting-code-review", "code-review"),
            ("diataxis-writer", "documentation-writer"),
            ("documentation-writer", "diataxis-writer"),
            ("security-and-hardening", "security-review"),
            ("security-review", "security-and-hardening"),
        ):
            decision = route(index, left, host="codex", supporting={right: "overlapping lane"})
            self.assertEqual(decision["status"], "SELECTED", left)
            rejected = {row["id"]: row["reason"] for row in decision["rejected"]}
            self.assertEqual(rejected.get(right), "SKILL_CONFLICT", (left, right))

        sec_decision = route(index, "security review vulnerability", host="codex", project_scope="GENERAL")
        self.assertEqual(sec_decision["status"], "SELECTED")

    def test_loader_detects_sha256_tampering(self):
        with tempfile.TemporaryDirectory(prefix=".aw-load-") as td:
            tmp = Path(td)
            skill_rel = "skills/core/demo-skill/SKILL.md"
            skill_file = tmp / skill_rel
            skill_file.parent.mkdir(parents=True)
            original = b"---\nname: demo-skill\ndescription: Demo\n---\n# Demo\n"
            skill_file.write_bytes(original)

            entry = {
                "id": "demo-skill",
                "status": "selected",
                "version": "1.0.0",
                "source": "core",
                "path": skill_rel,
                "sha256": digest(original),
            }
            loaded = load(tmp, entry, approved_roots=["skills/core"])
            self.assertEqual(loaded["status"], "read")
            self.assertEqual(loaded["sha256"], entry["sha256"])

            skill_file.write_bytes(original + b"\n# tampered\n")
            with self.assertRaises(ValueError):
                load(tmp, entry, approved_roots=["skills/core"])

    def test_validate_oss_reports_rebuild_hint_on_skill_drift(self):
        with tempfile.TemporaryDirectory(prefix=".aw-cat-") as td:
            tmp = Path(td)
            (tmp / "src/workbench_core").mkdir(parents=True)
            shutil.copytree(ROOT / "config", tmp / "config")
            (tmp / "skills/core/sample").mkdir(parents=True)
            (tmp / "skills/third-party").mkdir(parents=True)
            (tmp / "skills/registry").mkdir(parents=True)
            shutil.copy2(ROOT / "skills/curated_skill_sources.json", tmp / "skills/curated_skill_sources.json")
            skill_md = tmp / "skills/core/sample/SKILL.md"
            skill_md.write_text("---\nname: sample\ndescription: Sample skill\nlicense: MIT\n---\n", encoding="utf-8")

            # Empty rules referencing nothing so build_oss succeeds on the single sample skill.
            (tmp / "config/routing_rules.json").write_text("{}", encoding="utf-8")
            counts = catalog.write_oss_registry(tmp)
            self.assertEqual(counts["canonical"], 1)

            skill_md.write_text("---\nname: sample\ndescription: Edited sample\nlicense: MIT\n---\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "build-registry"):
                catalog.validate_oss(tmp)


if __name__ == "__main__":
    unittest.main()

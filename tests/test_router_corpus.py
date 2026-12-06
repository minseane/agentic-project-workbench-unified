"""RS-C10 labeled routing accuracy corpus benchmark across OSS Agent Workbench skills."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import catalog  # noqa: E402
from workbench_core.router import route  # noqa: E402


class OssRouterCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = json.loads((ROOT / catalog.OSS_REGISTRY).read_text(encoding="utf-8"))

    def test_labeled_routing_corpus_16_cases(self):
        cases = (
            # Exact ID lookups
            ("workbench-router", {"project_scope": "CORE"}, "SELECTED", "workbench-router", None),
            ("qa-funnel", {"project_scope": "CORE"}, "SELECTED", "qa-funnel", None),
            ("systematic-debugging", {"project_scope": "GENERAL"}, "SELECTED", "systematic-debugging", None),
            ("test-driven-development", {"project_scope": "GENERAL"}, "SELECTED", "test-driven-development", None),
            ("security-review", {"project_scope": "GENERAL"}, "SELECTED", "security-review", None),
            # Exact name lookups
            ("writing-plans", {"project_scope": "GENERAL"}, "SELECTED", "writing-plans", None),
            ("brainstorming", {"project_scope": "GENERAL"}, "SELECTED", "brainstorming", None),
            # Natural-language BM25 queries
            ("debug bug test failure", {"project_scope": "GENERAL"}, "SELECTED", "systematic-debugging", None),
            ("extract text pdf document", {"project_scope": "GENERAL"}, "SELECTED", "anthropic-pdf", None),
            ("reduce context window token", {"project_scope": "GENERAL"}, "SELECTED", "context-fundamentals", None),
            ("deep module interface design", {"project_scope": "GENERAL"}, "SELECTED", "codebase-design", None),
            # Conflict rejection
            ("writing-plans", {"project_scope": "GENERAL", "supporting": {"plan-canvas": "duplicate planning lane"}}, "SELECTED", "writing-plans", ("plan-canvas", "SKILL_CONFLICT")),
            ("executing-plans", {"project_scope": "GENERAL", "supporting": {"plan-orchestrate": "duplicate execution lane"}}, "SELECTED", "executing-plans", ("plan-orchestrate", "SKILL_CONFLICT")),
            # No-match rejection
            ("zzz-nonexistent-quantum-foobar-xyz", {"project_scope": "GENERAL"}, "NO_MATCH", None, None),
        )
        for query, kwargs, exp_status, exp_primary, exp_rejection in cases:
            decision = route(self.index, query, host="codex", **kwargs)
            self.assertEqual(decision["status"], exp_status, (query, decision))
            if exp_primary is not None:
                self.assertIsNotNone(decision["primary"], query)
                self.assertEqual(decision["primary"]["id"], exp_primary, (query, decision["primary"]))
            elif exp_status == "SELECTED":
                self.assertIsNotNone(decision["primary"], query)
            if exp_rejection is not None:
                pairs = {(row["id"], row["reason"]) for row in decision["rejected"]}
                self.assertIn(exp_rejection, pairs, (query, decision["rejected"]))

    def test_labeled_scope_anti_trigger_and_ambiguity_cases(self):
        synthetic_index = {
            "schema_version": 2,
            "exclusions": [],
            "candidates": [],
            "variants": [],
            "canonical": [
                {
                    "id": "alpha-skill", "name": "alpha", "description": "Identical deployment checklist",
                    "positive_triggers": ["deploy release"], "negative_triggers": ["do not deploy"],
                    "partition": "Core", "status": "canonical", "route_enabled": True,
                    "project_scopes": ["GENERAL"], "lifecycle_tier": "ACTIVE",
                    "source_version": "1.0", "conflicts_with": [], "path": "a/SKILL.md", "sha256": "0" * 64,
                },
                {
                    "id": "beta-skill", "name": "beta", "description": "Identical deployment checklist",
                    "positive_triggers": ["deploy release"], "negative_triggers": [],
                    "partition": "Core", "status": "canonical", "route_enabled": True,
                    "project_scopes": ["GENERAL"], "lifecycle_tier": "ACTIVE",
                    "source_version": "1.0", "conflicts_with": [], "path": "b/SKILL.md", "sha256": "1" * 64,
                },
                {
                    "id": "core-only-guard", "name": "core-only-guard", "description": "Core scope only skill",
                    "positive_triggers": ["core guard"], "negative_triggers": [],
                    "partition": "Core", "status": "canonical", "route_enabled": True,
                    "project_scopes": ["CORE"], "lifecycle_tier": "ACTIVE",
                    "source_version": "1.0", "conflicts_with": [], "path": "c/SKILL.md", "sha256": "2" * 64,
                },
            ],
        }
        # Out-of-scope rejection (#15)
        oos_res = route(synthetic_index, "core-only-guard", host="codex", project_scope="GENERAL")
        self.assertEqual(oos_res["status"], "NO_MATCH")
        self.assertIn(("core-only-guard", "OUT_OF_PROJECT_SCOPE"), {(r["id"], r["reason"]) for r in oos_res["rejected"]})

        # Anti-trigger exclusion (#16)
        anti_res = route(synthetic_index, "deploy release do not deploy", host="codex", project_scope="GENERAL")
        self.assertEqual(anti_res["status"], "SELECTED")
        self.assertEqual(anti_res["primary"]["id"], "beta-skill")
        self.assertIn(("alpha-skill", "ANTI_TRIGGER"), {(r["id"], r["reason"]) for r in anti_res["rejected"]})

        # Unbroken tie ambiguity (#17)
        ambig_res = route(synthetic_index, "deploy release", host="codex", project_scope="GENERAL")
        self.assertEqual(ambig_res["status"], "NEEDS_REVIEW")


if __name__ == "__main__":
    unittest.main()

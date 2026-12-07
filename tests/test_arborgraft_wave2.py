"""ArborGraft v1.5.0 Wave 2 suite: Leaf & Tree governance, 243-vector Volume x Risk, 7/7 BMAD, Antigravity adapter."""
import itertools
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import unittest

ROOT = (
    Path(__file__).resolve().parents[2]
    if (Path(__file__).resolve().parents[2] / "03_CAPABILITY_ROUTING/src").is_dir()
    else Path(__file__).resolve().parents[1]
)
SRC = ROOT / ("03_CAPABILITY_ROUTING/src" if (ROOT / "03_CAPABILITY_ROUTING/src").is_dir() else "src")
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import layout as layout_mod, linter, paths  # noqa: E402

LAYOUT = layout_mod.detect_layout(ROOT)


def _classify_vector(a1, a2, a3, a4, a5):
    v_score = a1 + a5
    r_score = a2 + a3 + a4
    v_band = "V1" if v_score == 0 else ("V2" if v_score <= 2 else ("V3" if v_score == 3 else "V4"))
    r_band = "R3" if (a4 == 2 or r_score >= 4) else ("R2" if r_score >= 2 else "R1")
    total = a1 + a2 + a3 + a4 + a5
    legacy = "S" if total <= 2 else ("M" if total <= 5 else ("L" if total <= 8 else "XL"))
    return v_band, r_band, legacy, total


def _onboarding_branch(v_band, r_band):
    if v_band == "V1" and r_band == "R1":
        return "LIGHT"
    if (v_band == "V1" and r_band == "R2") or (v_band == "V2" and r_band in {"R1", "R2"}):
        return "MEDIUM"
    if v_band in {"V3", "V4"} or r_band == "R3":
        return "FULL_CRITIQUE"
    return None


class ArborGraftWave2Tests(unittest.TestCase):
    def test_lossless_243_vector_volume_x_risk_and_7_of_7_bmad_reconciliation(self):
        rhythm_rel = "docs/execution-rhythm.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/PDL5W_EXECUTION_RHYTHM.md"
        text = (ROOT / rhythm_rel).read_text(encoding="utf-8-sig")

        for axis in (
            "Scope & Volume",
            "Requirement Clarity",
            "Coupling & Semantic Dependencies",
            "Blast Radius",
            "Verification Cost",
        ):
            self.assertIn(axis, text, f"missing preserved axis {axis!r} in {rhythm_rel}")

        # Verify exact threshold declarations (not just bare tokens!)
        for exact_decl in (
            "V = A1 + A5 ∈ [0..4]",
            "V1 (0)",
            "V2 (1–2)",
            "V3 (3)",
            "V4 (4)",
            "R = A2 + A3 + A4 ∈ [0..6]",
            "R1 (0–1)",
            "R2 (2–3)",
            "R3 (4–6",
            "Axis 4 == 2",
            "100% OFF",
        ):
            self.assertIn(exact_decl, text, f"missing exact threshold {exact_decl!r} in {rhythm_rel}")

        # Exhaustively verify all 3^5 = 243 vectors cover all 12 (V, R) cells and map to a unique onboarding branch
        seen_cells = set()
        for vec in itertools.product((0, 1, 2), repeat=5):
            v_band, r_band, legacy, total = _classify_vector(*vec)
            seen_cells.add((v_band, r_band))
            self.assertEqual((vec[0] + vec[4]) + (vec[1] + vec[2] + vec[3]), total)
            self.assertIsNotNone(_onboarding_branch(v_band, r_band), f"uncovered cell {(v_band, r_band)}")
            if vec[3] == 2:
                self.assertEqual(r_band, "R3")
        self.assertEqual(len(seen_cells), 12)
        # Verify counterexamples highlighted in QA: [0,0,0,2,0] is S + V1xR3 -> FULL_CRITIQUE; [2,0,0,0,2] is M + V4xR1
        self.assertEqual(_classify_vector(0, 0, 0, 2, 0)[:3], ("V1", "R3", "S"))
        self.assertEqual(_onboarding_branch("V1", "R3"), "FULL_CRITIQUE")
        self.assertEqual(_classify_vector(2, 0, 0, 0, 2)[:3], ("V4", "R1", "M"))

        for anchor in (
            "skill-ablation",
            "Goal-Blind Research",
            "INTERNAL_ASSUMPTION",
            "INDEPENDENT_EVIDENCE",
            "Adaptive Facilitation",
            "just-in-time",
            "Req ID -> Check -> Receipt",
            "volatile_as_of",
            "reverify_if",
            "Human-Guided Product Walkthrough",
            "/wrap-up",
            "runtime:bmad-project",
        ):
            self.assertIn(anchor, text, f"missing BMAD reconciliation anchor {anchor!r} in {rhythm_rel}")

    def test_leaf_and_tree_knowledge_action_separation_and_instruction_caps(self):
        agents_text = (ROOT / "AGENTS.md").read_text(encoding="utf-8-sig")
        self.assertLessEqual(len(agents_text.splitlines()), 120)
        self.assertIn("Leaf & Tree", agents_text)
        self.assertIn("Knowledge–Action Separation", agents_text)

        arch_rel = "docs/architecture.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/CORE_ARCHITECTURE_MAP.md"
        arch_text = (ROOT / arch_rel).read_text(encoding="utf-8-sig")
        limit = 120 if LAYOUT.mode == "oss" else 80
        self.assertLessEqual(len(arch_text.splitlines()), limit)
        self.assertIn("skill-ablation", arch_text)
        self.assertIn("PARTIAL_CURSOR", arch_text)

    def test_onboarding_projections_sha256_and_guardrail_sync(self):
        findings = linter._check_onboarding_projections(ROOT, LAYOUT)
        self.assertEqual(findings, [], f"onboarding projection drift: {findings}")
        spec_rel = "docs/new-onboarding.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/NEW_ONBOARDING.md"
        spec_text = (ROOT / spec_rel).read_text(encoding="utf-8-sig")
        for tok in ("Volume (V1..V4)", "Risk (R1..R3)", "V1 × R2", "V1 × R3", "unverified assumptions"):
            self.assertIn(tok, spec_text)

    def test_antigravity_adapter_links_json_schemas_and_hook_execution(self):
        adapter_rel = "docs/adapters/antigravity.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/ADAPTER_ANTIGRAVITY.md"
        adapter_path = ROOT / adapter_rel
        self.assertTrue(adapter_path.is_file(), f"missing {adapter_rel}")
        text = adapter_path.read_text(encoding="utf-8-sig")
        lines = text.splitlines()
        if LAYOUT.mode == "oss":
            self.assertTrue(lines[0].startswith("<!-- GENERATED FROM docs/adapters/antigravity.md body_sha256="))
            self.assertTrue(lines[1].startswith("# Antigravity Native Adapter"))
            for forbidden in ("01_ARCHITECTURE", "03_CAPABILITY_ROUTING", "04_PROJECT_FACTORY", "02_SKILL_LIBRARY"):
                self.assertNotIn(forbidden, text, f"Core-only path leaked into {adapter_rel}: {forbidden}")
        else:
            self.assertTrue(lines[0].startswith("# Antigravity Native Adapter"))

        # Verify at least 3 real relative Markdown links exist and resolve cleanly
        rel_links = [
            m.group(1)
            for m in re.finditer(r"\[[^\]]+\]\(([^)#\s]+)", text)
            if not m.group(1).startswith(("http://", "https://", "mailto:"))
        ]
        self.assertGreaterEqual(len(rel_links), 3, f"expected >= 3 real markdown links in {adapter_rel}, got {rel_links}")
        for href in rel_links:
            target = (adapter_path.parent / href).resolve()
            self.assertTrue(target.exists(), f"broken link {href!r} in {adapter_rel}")

        # Parse every fenced ```json block and execute the PreToolUse hook command against stdin/stdout fixtures
        json_blocks = [json.loads(m.group(1)) for m in re.finditer(r"```json\s*\n(.*?)```", text, re.DOTALL)]
        self.assertGreaterEqual(len(json_blocks), 2)
        skills_cfg = next(b for b in json_blocks if "entries" in b)
        self.assertIsInstance(skills_cfg["entries"], list)

        hook_cfg = next(b for b in json_blocks if "workbench-pretool-guard" in b)
        guard = hook_cfg["workbench-pretool-guard"]
        self.assertIs(guard["enabled"], False)
        pre = guard["PreToolUse"][0]
        self.assertEqual(pre["matcher"], "run_command")
        handler = pre["hooks"][0]
        self.assertEqual(handler["type"], "command")

        argv = shlex.split(handler["command"])
        self.assertEqual(argv[0], "python")
        argv[0] = sys.executable

        def _run_hook(payload):
            proc = subprocess.run(
                argv,
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

        # Missing/empty CommandLine MUST fail closed -> force_ask
        self.assertEqual(_run_hook({"toolCall": {"name": "run_command", "args": {}}})["decision"], "force_ask")
        self.assertEqual(_run_hook({"toolCall": {"name": "run_command", "args": {"CommandLine": "   "}}})["decision"], "force_ask")
        # Direct & git -C remote push MUST fail closed -> force_ask
        self.assertEqual(
            _run_hook({"toolCall": {"name": "run_command", "args": {"CommandLine": "git -C repo push origin main"}}})["decision"],
            "force_ask",
        )
        # Safe read-only doctor command -> allow
        self.assertEqual(
            _run_hook({"toolCall": {"name": "run_command", "args": {"CommandLine": "python -B wb.py --json doctor"}}})["decision"],
            "allow",
        )

    def test_research_preset_manifest_sha256_and_bmad_hooks(self):
        presets_dir = ROOT / LAYOUT.presets_dir
        manifest = json.loads((presets_dir / "presets_manifest.json").read_text(encoding="utf-8-sig"))
        row = next(r for r in manifest["presets"] if r["pdp_id"] == "research")
        self.assertEqual(row["version"], "1.2.0")
        research_path = presets_dir / "research.md"
        raw = research_path.read_bytes()
        self.assertEqual(paths.digest(raw), row["sha256"])
        text = raw.decode("utf-8-sig")
        for tok in ("Goal-Blind Research", "volatile_as_of", "R1 -> Quick", "R2 -> Fast", "V3..V4"):
            self.assertIn(tok, text)


if __name__ == "__main__":
    unittest.main()

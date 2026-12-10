"""ArborGraft v1.5.0 Wave 3 suite: 3-layer backward compat, PROJECT_PROFILE, selective skill evolution & helper quality."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = (
    Path(__file__).resolve().parents[2]
    if (Path(__file__).resolve().parents[2] / "03_CAPABILITY_ROUTING/src").is_dir()
    else Path(__file__).resolve().parents[1]
)
SRC = ROOT / ("03_CAPABILITY_ROUTING/src" if (ROOT / "03_CAPABILITY_ROUTING/src").is_dir() else "src")
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workbench_core import catalog, cli, doctor, evolution, layout as layout_mod, linter, loader, paths, router, skills_sync  # noqa: E402

LAYOUT = layout_mod.detect_layout(ROOT)


def _skill_script_root():
    return ROOT / ("skills/third-party" if LAYOUT.mode == "oss" else "02_SKILL_LIBRARY/third_party")


class ArborGraftWave3Tests(unittest.TestCase):
    def test_arborgraft_root_env_fallback_and_doctor_same_owner_redirect(self):
        # 1. ARBORGRAFT_ROOT works as fallback when WORKBENCH_ROOT is unset (with cwd outside repo);
        # WORKBENCH_ROOT still wins first and invalid primary env vars fail closed.
        with tempfile.TemporaryDirectory(prefix=".ag-root-") as td:
            fake_mod = Path(td) / "detached/cli.py"
            fake_mod.parent.mkdir(parents=True)
            fake_mod.write_text("# detached\n", encoding="utf-8")
            bad_root = Path(td) / "not-a-repo"
            bad_root.mkdir()
            old_cwd = Path.cwd()
            try:
                os.chdir(td)
                env_fallback = dict(os.environ)
                env_fallback.pop("WORKBENCH_ROOT", None)
                env_fallback["ARBORGRAFT_ROOT"] = str(ROOT)
                with patch.dict(os.environ, env_fallback, clear=True):
                    self.assertEqual(layout_mod.discover_repo_root(fake_mod), ROOT.resolve())

                env_precedence = dict(os.environ)
                env_precedence["WORKBENCH_ROOT"] = str(ROOT)
                env_precedence["ARBORGRAFT_ROOT"] = str(bad_root)
                with patch.dict(os.environ, env_precedence, clear=True):
                    self.assertEqual(layout_mod.discover_repo_root(fake_mod), ROOT.resolve())

                env_bad_primary = dict(os.environ)
                env_bad_primary["WORKBENCH_ROOT"] = str(bad_root)
                env_bad_primary["ARBORGRAFT_ROOT"] = str(ROOT)
                with patch.dict(os.environ, env_bad_primary, clear=True):
                    with self.assertRaisesRegex(ValueError, "invalid WORKBENCH_ROOT"):
                        layout_mod.discover_repo_root(fake_mod)
            finally:
                os.chdir(old_cwd)

        # 2. doctor --check-update accepts same-owner minseane/* redirect AND retries legacy slug on 404,
        # while rejecting cross-owner redirects cleanly.
        with tempfile.TemporaryDirectory(prefix=".ag-upd-") as td:
            tmp = Path(td)
            (tmp / "pyproject.toml").write_text(
                '[project]\nname = "arborgraft"\nversion = "1.4.2"\n'
                '[project.urls]\nRepository = "https://github.com/minseane/arborgraft"\n',
                encoding="utf-8",
            )
            calls = []

            def _fetch_404_then_legacy(url, timeout=5):
                calls.append(url)
                if "minseane/arborgraft" in url:
                    raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
                return {
                    "tag_name": "v1.5.0",
                    "html_url": "https://github.com/minseane/arborgraft/releases/tag/v1.5.0",
                }

            res = doctor.check_upstream_update(tmp, fetch_fn=_fetch_404_then_legacy)
            self.assertEqual(res["status"], "UPDATE_AVAILABLE")
            self.assertEqual(res["latest_version"], "1.5.0")
            self.assertEqual(res["release_url"], "https://github.com/minseane/arborgraft/releases/tag/v1.5.0")
            self.assertEqual(len(calls), 2)

            def _fetch_foreign_owner(url, timeout=5):
                return {
                    "tag_name": "v1.5.0",
                    "html_url": "https://github.com/evil-owner/arborgraft/releases/tag/v1.5.0",
                }

            res_foreign = doctor.check_upstream_update(tmp, fetch_fn=_fetch_foreign_owner)
            self.assertEqual(res_foreign["status"], "UNVERIFIED_RELEASE_OWNER")
            self.assertFalse(res_foreign["update_available"])
            self.assertIsNone(res_foreign["latest_version"])
            self.assertNotIn("evil-owner", res_foreign["release_url"])
            self.assertTrue(res_foreign["release_url"].startswith("https://github.com/minseane/"))

            # Owner-scoped redirect handler rejects cross-owner, non-default ports, ;params, and non-ASCII digits
            rh = doctor._SafeGitHubApiRedirectHandler(expected_owner="minseane")
            req = urllib.request.Request("https://api.github.com/repos/minseane/arborgraft/releases/latest")
            for bad_redir in (
                "https://api.github.com/repos/evil-owner/arborgraft/releases/latest",
                "https://api.github.com:8443/repos/minseane/arborgraft/releases/latest",
                "https://api.github.com/repos/minseane/arborgraft/releases/latest;evil=1",
                "https://api.github.com/repositories/²/releases/latest",
            ):
                with self.assertRaisesRegex(ValueError, "disallowed GitHub update redirect target"):
                    rh.redirect_request(req, None, 301, "Moved", {}, bad_redir)
            ok_req = rh.redirect_request(req, None, 301, "Moved", {}, "https://api.github.com/repositories/123456/releases/latest")
            self.assertTrue(rh.used_repo_id_redirect)
            self.assertIn("/repositories/123456/releases/latest", ok_req.full_url)

            # Failed legacy 404 fallback must preserve configured repo_slug in release_url (not legacy slug)
            def _fetch_all_404(url, timeout=5):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

            res_404 = doctor.check_upstream_update(tmp, fetch_fn=_fetch_all_404)
            self.assertEqual(res_404["status"], "NO_RELEASE_PUBLISHED")
            self.assertEqual(res_404["release_url"], "https://github.com/minseane/arborgraft/releases")

            # html_url containing CR/LF control chars must fail owner verification
            res_ctrl = doctor.check_upstream_update(
                tmp,
                fetch_fn=lambda url, timeout=5: {
                    "tag_name": "v1.5.0",
                    "html_url": "https://github.com/minseane/arborgraft/releases/tag/v1.5.0\r\nX-Inject: 1",
                },
            )
            self.assertEqual(res_ctrl["status"], "UNVERIFIED_RELEASE_OWNER")

        # 3. Invalid ARBORGRAFT_LIBRARY_ROOT and invalid primary WORKBENCH_LIBRARY_ROOT fail closed
        with tempfile.TemporaryDirectory(prefix=".ag-lib-") as td:
            wt = Path(td) / "wt"
            bad_lib = Path(td) / "bad_lib"
            wt.mkdir()
            bad_lib.mkdir()
            env_lib = dict(os.environ)
            env_lib.pop("WORKBENCH_LIBRARY_ROOT", None)
            env_lib["ARBORGRAFT_LIBRARY_ROOT"] = str(bad_lib)
            with patch.dict(os.environ, env_lib, clear=True):
                with self.assertRaisesRegex(ValueError, "invalid ARBORGRAFT_LIBRARY_ROOT"):
                    paths.resolve_library_root(wt)
            env_lib_bad_primary = dict(os.environ)
            env_lib_bad_primary["WORKBENCH_LIBRARY_ROOT"] = str(bad_lib)
            env_lib_bad_primary["ARBORGRAFT_LIBRARY_ROOT"] = str(ROOT)
            with patch.dict(os.environ, env_lib_bad_primary, clear=True):
                with self.assertRaisesRegex(ValueError, "invalid WORKBENCH_LIBRARY_ROOT"):
                    paths.resolve_library_root(wt)

        # 4. P0 regression: doctor --check-workspaces must not crash with NameError in a Git repo
        doc_ws = doctor.run_doctor(ROOT, portable=True, check_workspaces=True)
        self.assertIn("workspace_hygiene", doc_ws)
        self.assertIn("secondary_worktrees", doc_ws["workspace_hygiene"])

    def test_project_profile_onboarding_projections_and_release_metadata(self):
        # 1. All 4 onboarding projections (arborgraft-new + apwu-new) pass SHA-256 & guardrail sync
        self.assertEqual(linter._check_onboarding_projections(ROOT, LAYOUT), [])
        for rel in (
            ".agents/skills/arborgraft-new/SKILL.md",
            ".opencode/commands/arborgraft-new.md",
            ".agents/skills/apwu-new/SKILL.md",
            ".opencode/commands/apwu-new.md",
        ):
            self.assertTrue((ROOT / rel).is_file(), f"missing {rel}")

        # 2. PROJECT_PROFILE.md / docs/project-profile.md exists, labels [SHIPPED], and has valid links
        prof_rel = "docs/project-profile.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/PROJECT_PROFILE.md"
        prof_path = ROOT / prof_rel
        self.assertTrue(prof_path.is_file(), f"missing {prof_rel}")
        prof_text = prof_path.read_text(encoding="utf-8-sig")
        if LAYOUT.mode == "oss":
            self.assertTrue(prof_text.splitlines()[0].startswith("<!-- GENERATED FROM docs/project-profile.md body_sha256="))
            for forbidden in ("01_ARCHITECTURE", "03_CAPABILITY_ROUTING", "04_PROJECT_FACTORY", "02_SKILL_LIBRARY"):
                self.assertNotIn(forbidden, prof_text)
        for token in (
            "ArborGraft — The Governed Self-Evolving Universal Agentic Project Workbench",
            "Borrow the best. Build the missing. Prune the excess. Evolve with evidence.",
            "[SHIPPED]",
            "Leaf & Tree",
            "Knowledge–Action Separation",
        ):
            self.assertIn(token, prof_text)

        rel_links = [
            m.group(1)
            for m in re.finditer(r"\[[^\]]+\]\(([^)#\s]+)", prof_text)
            if not m.group(1).startswith(("http://", "https://", "mailto:"))
        ]
        self.assertGreaterEqual(len(rel_links), 3)
        for href in rel_links:
            self.assertTrue((prof_path.parent / href).resolve().exists(), f"broken link {href!r} in {prof_rel}")

        # 3. Public Starter pyproject.toml, release.yml, and 4 Hero SVGs
        if LAYOUT.mode == "oss":
            pyproj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8-sig"))
            self.assertEqual(pyproj["project"]["name"], "arborgraft")
            self.assertEqual(pyproj["project"]["version"], "1.5.2")
            self.assertEqual(pyproj["project"]["dependencies"], [])
            scripts = pyproj["project"]["scripts"]
            self.assertEqual(scripts.get("arborgraft"), "workbench_core.cli:main")
            self.assertEqual(scripts.get("workbench-core"), "workbench_core.cli:main")

            rel_yml = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8-sig")
            self.assertIn('ZIP_NAME="arborgraft-${TAG_NAME}.zip"', rel_yml)
            self.assertIn("ArborGraft", rel_yml)

            svg_dir = ROOT / "docs/assets"
            svgs = sorted(svg_dir.glob("workflow-hero*.svg"))
            self.assertEqual(len(svgs), 4)
            for svg in svgs:
                raw_svg = svg.read_text(encoding="utf-8-sig")
                ET.fromstring(raw_svg)
                self.assertIn("ArborGraft", raw_svg, svg.name)
                self.assertIn("/arborgraft-new", raw_svg, svg.name)

    def test_bundled_skill_scripts_real_execution_and_adversarial_rejection(self):
        tp = _skill_script_root()
        sanity_py = tp / "radarist-analytic-skills/quantitative-sanity-check/scripts/sanity.py"
        ach_py = tp / "radarist-analytic-skills/analysis-of-competing-hypotheses/scripts/ach.py"
        ach_example = tp / "radarist-analytic-skills/analysis-of-competing-hypotheses/examples/adoption-stall.json"
        profile_py = tp / "magnus919-agent-skills/data-cleaning/scripts/profile_dataset.py"
        reconcile_py = tp / "magnus919-agent-skills/data-cleaning/scripts/reconcile_dataset.py"

        for p in (sanity_py, ach_py, ach_example, profile_py, reconcile_py):
            self.assertTrue(p.is_file(), f"missing bundled skill artifact: {p}")

        # 1. sanity.py selftest + inconsistent CAGR + pp unit confusion + NaN/Inf rejection
        self.assertEqual(subprocess.run([sys.executable, "-B", str(sanity_py), "--selftest"], capture_output=True, text=True).returncode, 0)
        p_cagr = subprocess.run(
            [sys.executable, "-B", str(sanity_py), "cagr", "--start", "6.25", "--end", "50", "--years", "8", "--claim", "24.8"],
            capture_output=True, text=True,
        )
        self.assertEqual(p_cagr.returncode, 1)
        self.assertIn("INCONSISTENT", p_cagr.stdout)

        p_pp = subprocess.run(
            [sys.executable, "-B", str(sanity_py), "pp", "--before", "10", "--after", "15", "--claim-pct", "5"],
            capture_output=True, text=True,
        )
        self.assertEqual(p_pp.returncode, 1)
        self.assertIn("UNIT CONFUSION", p_pp.stdout)

        # sanity.py pp without claim must exit 0 cleanly (Tier 2 Astra fix #9)
        p_pp_noclaim = subprocess.run(
            [sys.executable, "-B", str(sanity_py), "pp", "--before", "10", "--after", "12"],
            capture_output=True, text=True,
        )
        self.assertEqual(p_pp_noclaim.returncode, 0, p_pp_noclaim.stderr)
        self.assertIn("+2 percentage points", p_pp_noclaim.stdout)
        self.assertIn("20.0000%", p_pp_noclaim.stdout)

        for bad_num in ("nan", "inf", "-inf"):
            p_bad = subprocess.run(
                [sys.executable, "-B", str(sanity_py), "cagr", "--start", bad_num, "--end", "50", "--years", "8"],
                capture_output=True, text=True,
            )
            self.assertEqual(p_bad.returncode, 2, (bad_num, p_bad.stdout, p_bad.stderr))

        # sanity.py Final QA edge cases: explicit 30.0 vs 30 tolerance, sci notation 1e-5, complex claim, overflows, exclusive share
        p_cagr_30 = subprocess.run(
            [sys.executable, "-B", str(sanity_py), "cagr", "--start", "6.25", "--end", "50", "--years", "8", "--claim", "30"],
            capture_output=True, text=True,
        )
        self.assertEqual(p_cagr_30.returncode, 0, p_cagr_30.stdout)
        p_cagr_30_0 = subprocess.run(
            [sys.executable, "-B", str(sanity_py), "cagr", "--start", "6.25", "--end", "50", "--years", "8", "--claim", "30.0"],
            capture_output=True, text=True,
        )
        self.assertEqual(p_cagr_30_0.returncode, 1, p_cagr_30_0.stdout)
        p_cagr_sci = subprocess.run(
            [sys.executable, "-B", str(sanity_py), "cagr", "--start", "100", "--end", "100.3", "--years", "1", "--claim", "1e-5"],
            capture_output=True, text=True,
        )
        self.assertEqual(p_cagr_sci.returncode, 1, p_cagr_sci.stdout)
        for bad_cmd in (
            ["cagr", "--start", "100", "--end", "200", "--years", "2.5", "--claim", "-150"],
            ["cagr", "--start", "100", "--end", "200", "--years", "2000", "--claim", "50"],
            ["cagr", "--start", "1e-300", "--end", "1e300", "--years", "1"],
            ["unit-econ", "--price=1e308", "--cost=-1e308", "--volume=10"],
            ["share", "--part", "1", "--whole-from-share", "5e-324"],
            ["share", "--part", "10", "--whole", "100", "--whole-from-share", "50"],
        ):
            p_edge = subprocess.run([sys.executable, "-B", str(sanity_py), *bad_cmd], capture_output=True, text=True)
            self.assertEqual(p_edge.returncode, 2, (bad_cmd, p_edge.stdout, p_edge.stderr))

        # 2. ach.py selftest + adoption-stall ranking + NaN/Inf & duplicate evidence ID rejection
        self.assertEqual(subprocess.run([sys.executable, "-B", str(ach_py), "--selftest"], capture_output=True, text=True).returncode, 0)
        p_ach = subprocess.run(
            [sys.executable, "-B", str(ach_py), "score", "--file", str(ach_example)],
            capture_output=True, text=True,
        )
        self.assertEqual(p_ach.returncode, 0, p_ach.stderr)
        self.assertIn("1. H2", p_ach.stdout)

        with tempfile.TemporaryDirectory(prefix=".ag-ach-") as td:
            bad_nan = Path(td) / "nan.json"
            bad_nan.write_text(
                '{"hypotheses": ["H1: A", "H2: B"], "evidence": [{"id": "E1", "weight": NaN, "marks": {"H1": "C", "H2": "I"}}]}',
                encoding="utf-8",
            )
            self.assertNotEqual(
                subprocess.run([sys.executable, "-B", str(ach_py), "score", "--file", str(bad_nan)], capture_output=True, text=True).returncode,
                0,
            )
            bad_dup = Path(td) / "dup.json"
            bad_dup.write_text(
                json.dumps({
                    "hypotheses": ["H1: A", "H2: B"],
                    "evidence": [
                        {"id": "E1", "marks": {"H1": "C", "H2": "I"}},
                        {"id": "E1", "marks": {"H1": "I", "H2": "C"}},
                    ],
                }),
                encoding="utf-8",
            )
            self.assertNotEqual(
                subprocess.run([sys.executable, "-B", str(ach_py), "score", "--file", str(bad_dup)], capture_output=True, text=True).returncode,
                0,
            )
            # Overflow weight 1e308 * II -> inf must fail closed (Tier 2 Astra fix #10)
            bad_ovf = Path(td) / "ovf.json"
            bad_ovf.write_text(
                json.dumps({
                    "hypotheses": ["H1: A", "H2: B"],
                    "evidence": [{"id": "E1", "weight": 1e308, "marks": {"H1": "II", "H2": "C"}}],
                }),
                encoding="utf-8",
            )
            p_ovf = subprocess.run([sys.executable, "-B", str(ach_py), "score", "--file", str(bad_ovf)], capture_output=True, text=True)
            self.assertNotEqual(p_ovf.returncode, 0)
            self.assertIn("E1", p_ovf.stderr)
            self.assertIn("H1", p_ovf.stderr)

            # Huge integer weight 10**400 & null evidence id fail closed; BOM JSON & uniform diagnosticity pass cleanly
            bad_huge = Path(td) / "huge.json"
            bad_huge.write_text(
                '{"hypotheses": ["H1: A", "H2: B"], "evidence": [{"id": "E1", "weight": ' + ("1" + "0" * 400) + ', "marks": {"H1": "I", "H2": "C"}}]}',
                encoding="utf-8",
            )
            self.assertNotEqual(
                subprocess.run([sys.executable, "-B", str(ach_py), "score", "--file", str(bad_huge)], capture_output=True, text=True).returncode,
                0,
            )
            bad_null_id = Path(td) / "null_id.json"
            bad_null_id.write_text(
                json.dumps({"hypotheses": ["H1: A", "H2: B"], "evidence": [{"id": None, "marks": {"H1": "C", "H2": "I"}}]}),
                encoding="utf-8",
            )
            self.assertNotEqual(
                subprocess.run([sys.executable, "-B", str(ach_py), "score", "--file", str(bad_null_id)], capture_output=True, text=True).returncode,
                0,
            )
            bom_uniform = Path(td) / "bom_uniform.json"
            bom_uniform.write_text(
                json.dumps({
                    "hypotheses": ["H1: A", "H2: B"],
                    "evidence": [
                        {"id": "E1", "marks": {"H1": "C", "H2": "C"}},
                        {"id": "E2", "marks": {"H1": "I", "H2": "NA"}},
                    ],
                }),
                encoding="utf-8-sig",
            )
            p_diag = subprocess.run([sys.executable, "-B", str(ach_py), "diagnosticity", "--file", str(bom_uniform)], capture_output=True, text=True)
            self.assertEqual(p_diag.returncode, 0, p_diag.stderr)
            self.assertNotIn("spread -1", p_diag.stdout)
            self.assertIn("none (no discriminating evidence rows)", p_diag.stdout)
            self.assertIn("only one applicable hypothesis", p_diag.stdout)

        # 3. data-cleaning profile_dataset.py & reconcile_dataset.py on messy CSV fixture (raw untouched!)
        with tempfile.TemporaryDirectory(prefix=".ag-clean-") as td:
            raw_csv = Path(td) / "raw.csv"
            clean_csv = Path(td) / "clean.csv"
            prof_json = Path(td) / "profile.json"
            rec_json = Path(td) / "reconcile.json"
            raw_bytes = b"id,amount,region\n1,100,north\n1,100,north\n2,,south\n3,50,west\n"
            raw_csv.write_bytes(raw_bytes)
            clean_csv.write_bytes(b"id,amount,region\n1,100,north\n2,0,south\n3,50,west\n")

            p_prof = subprocess.run(
                [sys.executable, "-B", str(profile_py), str(raw_csv), "--output", str(prof_json)],
                capture_output=True, text=True,
            )
            self.assertEqual(p_prof.returncode, 0, p_prof.stderr)
            self.assertEqual(raw_csv.read_bytes(), raw_bytes)
            prof_data = json.loads(prof_json.read_text(encoding="utf-8"))
            self.assertEqual(prof_data["rows_profiled"], 4)
            self.assertEqual(prof_data["duplicate_rows_in_profile"], 1)
            self.assertEqual(prof_data["fields"]["amount"]["missing"], 1)

            # Reject self-overwrite on --output
            p_self = subprocess.run(
                [sys.executable, "-B", str(profile_py), str(raw_csv), "--output", str(raw_csv)],
                capture_output=True, text=True,
            )
            self.assertEqual(p_self.returncode, 2)
            self.assertEqual(raw_csv.read_bytes(), raw_bytes)

            p_rec = subprocess.run(
                [sys.executable, "-B", str(reconcile_py), str(raw_csv), str(clean_csv), "--key", "id", "--sum", "amount", "--output", str(rec_json)],
                capture_output=True, text=True,
            )
            self.assertEqual(p_rec.returncode, 0, p_rec.stderr)
            rec_data = json.loads(rec_json.read_text(encoding="utf-8"))
            self.assertEqual(rec_data["before"]["rows"], 4)
            self.assertEqual(rec_data["before"]["duplicate_keys"], 1)
            self.assertEqual(rec_data["after"]["rows"], 3)
            self.assertEqual(rec_data["sums"]["amount"]["before"], 250.0)
            self.assertEqual(rec_data["sums"]["amount"]["after"], 150.0)

            # Reject NaN in --sum
            nan_csv = Path(td) / "nan.csv"
            nan_csv.write_bytes(b"id,amount\n1,nan\n")
            p_rec_nan = subprocess.run(
                [sys.executable, "-B", str(reconcile_py), str(raw_csv), str(nan_csv), "--key", "id", "--sum", "amount"],
                capture_output=True, text=True,
            )
            self.assertEqual(p_rec_nan.returncode, 2)

            # Reject missing --key or --sum column instead of matching (None,) (Tier 2 Astra fix #6)
            p_rec_badcol = subprocess.run(
                [sys.executable, "-B", str(reconcile_py), str(raw_csv), str(clean_csv), "--key", "typo_col"],
                capture_output=True, text=True,
            )
            self.assertEqual(p_rec_badcol.returncode, 2)
            self.assertIn("typo_col", p_rec_badcol.stderr)

            # Profile nested JSONL with list/dict values without TypeError (Tier 2 Astra fix #8)
            nested_jsonl = Path(td) / "nested.jsonl"
            nested_jsonl.write_text(
                '{"id": 1, "tags": ["a", "b"], "meta": {"k": 1}}\n'
                '{"id": 1, "tags": ["a", "b"], "meta": {"k": 1}}\n'
                '{"id": 2, "tags": ["c"], "meta": {"k": 2}}\n',
                encoding="utf-8",
            )
            p_nest = subprocess.run(
                [sys.executable, "-B", str(profile_py), str(nested_jsonl), "--include-values"],
                capture_output=True, text=True,
            )
            self.assertEqual(p_nest.returncode, 0, p_nest.stderr)
            nest_data = json.loads(p_nest.stdout)
            self.assertEqual(nest_data["rows_profiled"], 3)
            self.assertEqual(nest_data["duplicate_rows_in_profile"], 1)

            # Final QA script hardening: duplicate CSV headers, ragged overflow cols, multi-char delimiter, sum overflow, 1 vs "1"
            dup_hdr_csv = Path(td) / "dup_hdr.csv"
            dup_hdr_csv.write_bytes(b"id,id\n1,2\n")
            self.assertEqual(
                subprocess.run([sys.executable, "-B", str(profile_py), str(dup_hdr_csv)], capture_output=True, text=True).returncode, 2
            )
            self.assertEqual(
                subprocess.run([sys.executable, "-B", str(reconcile_py), str(dup_hdr_csv), str(dup_hdr_csv), "--key", "id"], capture_output=True, text=True).returncode, 2
            )
            ragged_csv = Path(td) / "ragged.csv"
            ragged_csv.write_bytes(b"a,b\n1,2,extra\n")
            self.assertEqual(
                subprocess.run([sys.executable, "-B", str(profile_py), str(ragged_csv)], capture_output=True, text=True).returncode, 2
            )
            self.assertEqual(
                subprocess.run([sys.executable, "-B", str(profile_py), str(raw_csv), "--delimiter", "ab"], capture_output=True, text=True).returncode, 2
            )
            self.assertEqual(
                subprocess.run([sys.executable, "-B", str(reconcile_py), str(raw_csv), str(clean_csv), "--key", "id", "--delimiter", "ab"], capture_output=True, text=True).returncode, 2
            )
            ovf_csv = Path(td) / "ovf.csv"
            ovf_csv.write_bytes(b"id,amount\n1,1e308\n2,1e308\n")
            p_rec_ovf = subprocess.run(
                [sys.executable, "-B", str(reconcile_py), str(ovf_csv), str(ovf_csv), "--key", "id", "--sum", "amount"],
                capture_output=True, text=True,
            )
            self.assertEqual(p_rec_ovf.returncode, 2)
            self.assertIn("cannot sum amount", p_rec_ovf.stderr)
            typed_jsonl = Path(td) / "typed.jsonl"
            typed_jsonl.write_text('{"k": 1}\n{"k": "1"}\n', encoding="utf-8")
            p_typed = subprocess.run([sys.executable, "-B", str(profile_py), str(typed_jsonl), "--include-values"], capture_output=True, text=True)
            self.assertEqual(p_typed.returncode, 0, p_typed.stderr)
            top_vals = json.loads(p_typed.stdout)["fields"]["k"]["top_values"]
            self.assertEqual(len(top_vals), 2)
            self.assertEqual({type(item[0]).__name__ for item in top_vals}, {"int", "str"})

    def test_selective_skill_evolution_routing_no_loss_and_curated_sources(self):
        curated = skills_sync.list_curated_sources(ROOT)["sources"]
        src_ids = {s["id"] for s in curated}
        self.assertEqual(len(curated), 19)
        for required_src in (
            "inanna-malick-agent-skills",
            "jurgendn-agent-skills",
            "magnus919-agent-skills",
            "radarist-analytic-skills",
            "k-dense-scientific-skills",
            "anthropic-knowledge-work-plugins",
            "anthropic-claude-plugins",
        ):
            self.assertIn(required_src, src_ids)

        reg_path = catalog.OSS_REGISTRY if LAYOUT.mode == "oss" else catalog.REGISTRY_V2
        mech_path = catalog.OSS_MECHANISMS if LAYOUT.mode == "oss" else catalog.MECHANISMS
        registry = paths.read_json(ROOT, reg_path)
        mechanisms = paths.read_json(ROOT, mech_path)

        # Positive routing for all 8 newly active/vendored skills
        positive_queries = {
            "benchmark-optimization-loop": "benchmark optimization loop keep-or-revert one hypothesis per variant",
            "proptest-praxis": "stateful property-based testing refinement mapping bounded-exhaustive",
            "mutation-challenger": "mutation adequacy surviving mutants semantic edits in a scratch copy",
            "root-and-branch": "trace defects upslope sibling paths whole bug classes verb panning",
            "cross-domain-analogy-finder": "structural twin distant field borrow a solution cross-domain analogy",
            "data-cleaning": "clean messy tabular csv profile dataset reconcile dataset ai-repair ledger",
            "quantitative-sanity-check": "quantitative sanity check cagr unit economics percentage point fermi",
            "analysis-of-competing-hypotheses": "analysis of competing hypotheses fewest inconsistencies ach matrix",
        }
        for expected_id, query in positive_queries.items():
            res = router.route(registry, query, host="antigravity", mechanisms=mechanisms, root=ROOT)
            self.assertEqual(res["status"], "SELECTED", (expected_id, res))
            self.assertEqual(res["primary"]["id"], expected_id, (expected_id, res["primary"]))

        # Verify ablation reports OK across all tracked skills (and all 8 when local_catalog is present or in OSS)
        has_local_catalog = (
            LAYOUT.mode == "oss"
            or (paths.resolve_library_root(ROOT) / "02_SKILL_LIBRARY/local_catalog").is_dir()
        )
        for sid in positive_queries:
            ab = evolution.evaluate_skill_ablation(ROOT, sid)
            if sid == "benchmark-optimization-loop" and not has_local_catalog:
                self.assertEqual(ab["status"], "MISSING_FILE", (sid, ab))
                continue
            self.assertEqual(ab["status"], "OK", (sid, ab))
            self.assertTrue(ab["present"])
            if sid == "proptest-praxis":
                self.assertEqual(ab["footprint_cost"]["linked_ref_count"], 6)
            elif sid == "data-cleaning":
                self.assertEqual(ab["footprint_cost"]["linked_ref_count"], 10)

        # In Public OSS: verify pruned 5 skills are absent while replacement consumers route cleanly
        if LAYOUT.mode == "oss":
            ids = {row["id"] for row in registry["canonical"]}
            for pruned in ("documentation-writer", "living-docs-governance", "autoplan", "plan-ceo-review", "plan-eng-review"):
                self.assertNotIn(pruned, ids)
            # Replacement consumers still resolve cleanly
            r_docs = router.route(registry, "diataxis tutorials how-to guides reference explanation", host="antigravity", mechanisms=mechanisms, root=ROOT)
            self.assertEqual(r_docs["primary"]["id"], "diataxis-writer")
            r_gov = router.route(registry, "docs-governance documentation drift audit", host="antigravity", mechanisms=mechanisms, root=ROOT)
            self.assertIn(r_gov["primary"]["id"], {"docs-governance", "docs-sync-audit"})
            # writing-skills tie resolved (0 ties)
            ws_ab = evolution.evaluate_skill_ablation(ROOT, "writing-skills")
            self.assertEqual(ws_ab["status"], "OK")
            self.assertEqual(len(ws_ab["routing_ablation"]["potential_shadowing_or_ties"]), 0, ws_ab)

    def test_tier2_astra_core_manifest_pin_export_dir_collision_and_l08_coverage(self):
        if LAYOUT.mode != "core":
            return
        import shutil
        # 1. Core third-party loader & cli._bind_selection reject mutated index+file when manifest is untouched (Astra #1)
        with tempfile.TemporaryDirectory(prefix=".ag-tp-pin-") as td:
            fake = Path(td)
            skill_rel = "02_SKILL_LIBRARY/third_party/inanna-malick-agent-skills/root-and-branch/SKILL.md"
            ref_rel = "02_SKILL_LIBRARY/third_party/inanna-malick-agent-skills/root-and-branch/references/methods.md"
            man_rel = "02_SKILL_LIBRARY/registry/THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json"
            for r in (skill_rel, ref_rel, man_rel):
                dst = fake / r
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((ROOT / r).read_bytes())
            # Tamper both SKILL.md and selection sha256 together while manifest stays pinned
            tampered_bytes = (fake / skill_rel).read_bytes() + b"\n<!-- tampered -->\n"
            (fake / skill_rel).write_bytes(tampered_bytes)
            tampered_sha = paths.digest(tampered_bytes)
            tampered_sel = {
                "id": "root-and-branch",
                "status": "selected",
                "partition": "third-party",
                "route_enabled": True,
                "path": skill_rel,
                "sha256": tampered_sha,
            }
            with self.assertRaisesRegex(ValueError, "disagrees with manifest"):
                loader.load(fake, tampered_sel, approved_roots=["02_SKILL_LIBRARY/third_party"])
            with patch.object(cli, "ROOT", fake):
                with self.assertRaisesRegex(ValueError, "third-party manifest"):
                    cli._bind_selection(tampered_sel, {})

            # Also verify L08 scans .csv/.yml files in 02_SKILL_LIBRARY/third_party (Astra #5)
            (fake / "03_CAPABILITY_ROUTING/config").mkdir(parents=True, exist_ok=True)
            (fake / "03_CAPABILITY_ROUTING/config/private_leak_rules.json").write_bytes(
                (ROOT / "03_CAPABILITY_ROUTING/config/private_leak_rules.json").read_bytes()
            )
            bad_csv = fake / "02_SKILL_LIBRARY/third_party/magnus919-agent-skills/data-cleaning/templates/bad.csv"
            bad_csv.parent.mkdir(parents=True, exist_ok=True)
            bad_csv.write_text("col,val\n1,C:\\Us" + "ers\\alice\\secret.txt\n", encoding="utf-8")
            l08_hits = linter._check_secret_pii_and_portability(fake, layout_mod.CORE_LAYOUT, include_local=False)
            self.assertTrue(any("bad.csv" in h for h in l08_hits), l08_hits)

            # L08 handles non-dict third-party manifest cleanly without AttributeError
            (fake / man_rel).write_text("[]", encoding="utf-8")
            l08_bad_man = linter._check_secret_pii_and_portability(fake, layout_mod.CORE_LAYOUT, include_local=False)
            self.assertTrue(any("THIRD_PARTY_MANIFEST_INVALID" in h for h in l08_bad_man), l08_bad_man)

            # Core third-party linked reference loading: valid ref passes, tampered ref fails closed
            valid_sel = {
                "id": "root-and-branch",
                "status": "selected",
                "partition": "third-party",
                "route_enabled": True,
                "path": skill_rel,
                "sha256": paths.digest((ROOT / skill_rel).read_bytes()),
            }
            loaded = loader.load(ROOT, valid_sel, approved_roots=["02_SKILL_LIBRARY/third_party"], references=("references/methods.md",))
            self.assertEqual(len(loaded["references"]), 1)
            self.assertEqual(loaded["references"][0]["integrity"], "PINNED_SHA256")
            (fake / skill_rel).write_bytes((ROOT / skill_rel).read_bytes())
            (fake / man_rel).write_bytes((ROOT / man_rel).read_bytes())
            (fake / ref_rel).write_bytes((ROOT / ref_rel).read_bytes() + b"\n<!-- bad -->\n")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                loader.load(fake, valid_sel, approved_roots=["02_SKILL_LIBRARY/third_party"], references=("references/methods.md",))

        # 2. Exporter rejects directory collision at docs/project-profile.md & skills/curated_skill_sources.json,
        # and rejects file collision at .agents/skills/arborgraft-new without data loss
        import importlib.util
        spec = importlib.util.spec_from_file_location("export_public_starter", ROOT / "03_CAPABILITY_ROUTING/tools/export_public_starter.py")
        exp_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(exp_mod)
        with tempfile.TemporaryDirectory(prefix=".ag-exp-dir-") as td:
            dest = Path(td)
            (dest / "docs/project-profile.md").mkdir(parents=True)
            sentinel = dest / "docs/project-profile.md/keep.txt"
            sentinel.write_text("precious user data\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-regular target at docs/project-profile.md"):
                exp_mod.export_public_starter(ROOT, dest, verify=False)
            self.assertTrue(sentinel.is_file())

        with tempfile.TemporaryDirectory(prefix=".ag-exp-cur-") as td:
            dest = Path(td)
            (dest / "skills/curated_skill_sources.json").mkdir(parents=True)
            sentinel = dest / "skills/curated_skill_sources.json/keep.txt"
            sentinel.write_text("user dir\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-regular target at skills/curated_skill_sources.json"):
                exp_mod.export_public_starter(ROOT, dest, verify=False)
            self.assertTrue(sentinel.is_file())

        with tempfile.TemporaryDirectory(prefix=".ag-exp-file-") as td:
            dest = Path(td)
            (dest / ".agents/skills").mkdir(parents=True)
            (dest / ".agents/skills/arborgraft-new").write_text("not a dir\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "non-directory target at .agents/skills/arborgraft-new"):
                exp_mod.export_public_starter(ROOT, dest, verify=False)

    def test_final_qa_license_notice_gate_pruning_and_resume_first_anchors(self):
        # 1. THIRD-PARTY-NOTICES.md disallowed license/proprietary content is blocked by verify_upstream_license (Track B P1)
        with tempfile.TemporaryDirectory(prefix=".ag-notice-") as td:
            pack = Path(td) / "demo-pack"
            pack.mkdir()
            (pack / "LICENSE").write_bytes((_skill_script_root() / "inanna-malick-agent-skills/LICENSE").read_bytes())
            (pack / "THIRD-PARTY-NOTICES.md").write_text("Bundled asset is licensed under CC-BY-SA-4.0.\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disallowed license notice"):
                catalog.verify_upstream_license(pack)
            (pack / "THIRD-PARTY-NOTICES.md").write_text("Component X is proprietary software.\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "disallowed license notice"):
                catalog.verify_upstream_license(pack)

        # 2. loader._read_manifest_hashes rejects duplicate paths and directory targets
        with tempfile.TemporaryDirectory(prefix=".ag-man-") as td:
            tmp = Path(td)
            man_rel = "02_SKILL_LIBRARY/registry/THIRD_PARTY_SKILL_FILES_SHA256_MANIFEST_V0.1.json"
            (tmp / man_rel).parent.mkdir(parents=True)
            (tmp / man_rel).write_text(
                json.dumps({
                    "schema_version": 1,
                    "files": [
                        {"path": "02_SKILL_LIBRARY/third_party/a/SKILL.md", "sha256": "0" * 64},
                        {"path": "02_SKILL_LIBRARY/third_party/a/SKILL.md", "sha256": "1" * 64},
                    ],
                }),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate path"):
                loader._core_third_party_reference_hashes(tmp)
            (tmp / man_rel).unlink()
            (tmp / man_rel).mkdir()
            with self.assertRaises(ValueError):
                loader._core_third_party_reference_hashes(tmp)

        # 3. Controlled Self-Pruning rejects self-referencing replaced_by / no_loss_consumer
        with self.assertRaisesRegex(ValueError, "cannot self-reference"):
            evolution._validate_pruning_invariants(
                {
                    "canonical_slug": "dup-skill",
                    "decision": "ADOPTED",
                    "lifecycle_action": "REPLACE",
                    "replaced_by": "dup-skill",
                    "no_loss_consumer": "other",
                    "regression_check": "PASS",
                    "quality_impact": "improved",
                    "cost_impact": "saved 2k tokens",
                }
            )

        # 4. skill-ablation CLI returns exit code 3 on NOT_FOUND & csv.excel.delimiter stays unmutated after profile_dataset.load
        rc_nf = subprocess.run(
            [sys.executable, "-B", str(ROOT / "wb.py") if LAYOUT.mode == "oss" else "-m", *(["--json", "skill-ablation", "nonexistent-skill-xyz"] if LAYOUT.mode == "oss" else ["workbench_core", "--json", "skill-ablation", "nonexistent-skill-xyz"])],
            cwd=str(ROOT),
            env={**os.environ, "PYTHONPATH": str(SRC)},
            capture_output=True,
            text=True,
        )
        self.assertEqual(rc_nf.returncode, 3, (rc_nf.stdout, rc_nf.stderr))

        import csv
        import importlib.util
        prof_path = _skill_script_root() / "magnus919-agent-skills/data-cleaning/scripts/profile_dataset.py"
        pspec = importlib.util.spec_from_file_location("profile_dataset_mod", prof_path)
        pmod = importlib.util.module_from_spec(pspec)
        pspec.loader.exec_module(pmod)
        before_delim = csv.excel.delimiter
        with tempfile.TemporaryDirectory(prefix=".ag-tsv-") as td:
            tsv = Path(td) / "sample.tsv"
            tsv.write_text("a\tb\n1\t2\n", encoding="utf-8")
            pmod.load(tsv)
        self.assertEqual(csv.excel.delimiter, before_delim)

        # 5. RESUME FIRST — RE-DISPATCH LAST anchors exist in Core & Public parity
        rhythm_rel = "docs/execution-rhythm.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/PDL5W_EXECUTION_RHYTHM.md"
        adapter_rel = "docs/adapters/antigravity.md" if LAYOUT.mode == "oss" else "01_ARCHITECTURE/ADAPTER_ANTIGRAVITY.md"
        for rel in ("AGENTS.md", rhythm_rel, adapter_rel):
            text = (ROOT / rel).read_text(encoding="utf-8-sig")
            self.assertIn("RESUME FIRST — RE-DISPATCH LAST", text, rel)


if __name__ == "__main__":
    unittest.main()

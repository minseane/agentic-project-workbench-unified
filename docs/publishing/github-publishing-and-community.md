# GitHub Publishing, Releases & Two-Way Exchange Playbook

> Practical maintainer and contributor workflow for **APWU** projects shipped on GitHub — covering repo settings, Human-First presentation, SemVer ZIP releases, and **bidirectional `main <-> Users` synchronization**.

---

## 1. Repository Settings & Front-Page Setup

Before announcing a public repository or cutting a release:
1. **About & Topics (`Tags`):** Set a concise user-facing description (< 200 chars), homepage/docs URL if applicable, and **8–15 accurate lowercase Topics** covering architecture, language, AI tools, QA, and license (e.g., `ai-agents`, `agentic-workflow`, `python`, `zero-dependencies`, `qa-automation`, `claude-code`, `codex`, `cursor`, `mit`).
2. **Governance & Community Files:** Keep root `LICENSE`, `THIRD_PARTY_LICENSES.md`, `SECURITY.md`, `CONTRIBUTING.md`, `UPGRADE.md`, and `.github/ISSUE_TEMPLATE/` current.
3. **Human-First README Discipline (3-Surface Rule):**
   - Root `README.md` (and optional `docs/readme.vi.md`) speaks strictly to **GitHub visitors**: core pain solved, 5-phase workflow overview (`PDL-5W`), `< 60s` Quick Start, presets, CLI summary, two-way upgrade/contribute paths, and FAQ.
   - **Zero internal sprint telemetry** (`Cycle`, `Wave`, internal Q/R tags, raw handoff/QA paths) belongs in `README.md`; detailed operational mechanics live in `docs/`.
4. **Front-Page Visual Craft & First-Impression Standard (3-Second Rule):**
   - **3-Second Above-the-Fold Clarity:** Every GitHub repo front page must communicate *what it solves*, *how it works visually*, and *engineering polish* within 3 seconds without scrolling or zooming (clean centered header, restrained badges, high-contrast hero visual, and concrete terminal/UI proof — never a wall of text).
   - **Bespoke 0-Bloat Hero Visuals & Light/Dark Parity:** Prefer lightweight pure-XML `.svg` architecture diagrams (`0` embedded bitmaps, `0` external fonts, safe system font stacks, semantic color coding, spacious layout readable at GitHub's `~880px` column width) — or crisp real UI screenshots/GIFs for GUI apps — over wide horizontal `mermaid` diagrams that GitHub shrinks and covers with pan/zoom buttons. Always support both GitHub Light & Dark themes via `<picture>` (`prefers-color-scheme: dark/light`) paired with internal SVG `@media (prefers-color-scheme: dark)`.
   - **Scannable Rhythm & Restraint:** Use generous whitespace, scannable comparison tables, concrete `Before -> After` or real workspace/output showcases, consistent visual hierarchy, and restrained iconography.
   - **Mandatory Live-Width Visual Verification (`W4` Gate):** Never ship hero SVGs or screenshots blind from code — render at GitHub reading width (`~880px`) on BOTH Light (`#FFFFFF`) and Dark (`#0D1117`) backgrounds and visually inspect for text overflow, clipped diacritics (`EN`/`VI`/i18n), overlapping labels, and contrast before pushing or tagging.
5. **Clean Branch & Ignore Rules:** Protect `main`, require green CI checks before merge, and ensure local workspaces (`workspaces/`) and machine overrides (`config/*.local.json`, `skills/local_catalog/`) stay git-ignored.

---

## 2. Releases, SemVer Tags, Clean ZIPs & SHA-256

Follow **Epoch-Locked Pragmatic SemVer** (`vX.Y.Z`) to prevent version inflation on fast-iterating repos:
- **Default (`95%` of upgrades) -> Bump `Z` (`PATCH`: `v1.4.0 -> v1.4.1 -> v1.4.2`):** Use `Z` for all backwards-compatible upgrades (bugfixes, security hardening, UX/docs refreshes, Python version support, preset mixins, and additive non-breaking CLI helpers); batch local commits into one verified GitHub tag rather than tagging every turn.
- **Rare (`Y` `MINOR`: `v1.5.0`):** Reserve for intentional architectural era/generation shifts.
- **Strict (`X` `MAJOR`: `v2.0.0`):** Bump ONLY on breaking workspace/schema changes requiring user migration.
1. **Pre-Release Verification Gate:**
   - Bump `pyproject.toml` version and add a dated section in `CHANGELOG.md` without removing earlier release entries.
   - Confirm docs match CLI/presets (`docs-sync-audit`) and run full portable clean-env checks:
     ```bash
     python -B wb.py --json verify-core --portable
     ```
2. **Push Commit & Create Annotated SemVer Tag:**
   ```bash
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin main --follow-tags
   ```
3. **Generate Clean Deterministic Release ZIP + SHA-256:**
   Never zip `.git/`, `__pycache__/`, `workspaces/`, `*.local.json`, or raw temporary directories. Build from `git archive` (or allowlisted filtered copy):
   ```bash
   git archive --format=zip --prefix=agentic-project-workbench-unified-vX.Y.Z/ -o agentic-project-workbench-unified-vX.Y.Z.zip vX.Y.Z
   ```
   Compute and record the archive SHA-256 (`sha256sum` / `Get-FileHash -Algorithm SHA256`), then attach both the `.zip` and `.sha256` to the GitHub Release (`gh release create vX.Y.Z agentic-project-workbench-unified-vX.Y.Z.zip ...`, or let `.github/workflows/release.yml` publish them automatically on tag push) with plain `BEFORE -> AFTER` release notes.

---

## 3. Two-Way Maintainer <-> User Exchange (`main <-> Users`)

APWU is designed so upstream improvements flow smoothly **down to users** without clobbering their work, while real fixes and presets flow **back upstream**.

### 3.1 Downstream: Upstream `main` -> Users (Update Notice + Non-Destructive Upgrades)
1. **Opt-In Update Check & AI Notice (`0` Silent Network Calls):** Run `python -B wb.py --json doctor --check-update` (or ask your AI assistant *"Check for APWU updates"*). APWU checks `https://api.github.com/repos/<owner>/<repo>/releases/latest` read-only, detects `git_clone` vs `zip_extract`, tells you calmly if a newer SemVer release exists, and **never** auto-overwrites local files (`"auto_applied": false`).
2. **Isolated User State:** Personal projects live under git-ignored `workspaces/<id>/`; machine runtime policies, UI preferences, tool snapshots, and custom leak rules stay in `config/*.local.json` and optional `config/private_leak_rules.json`; external synced skills stay in `skills/local_catalog/`.
3. **Option A — Git Clone Upgrade:** Run `git checkout main && git pull --ff-only origin main` (never pull `origin main` while checked out on a feature branch), then run `python -B wb.py --json doctor` and `python -B wb.py --json verify-core --portable`.
4. **Option B — Downloaded Release ZIP Upgrade (No Git Needed):** Verify the `.sha256` checksum, extract the new ZIP into a **new sibling folder** (never overwrite an active folder in place), copy **only** `workspaces/`, `config/*.local.json`, optional `config/private_leak_rules.json`, and optional `skills/local_catalog/` from the old folder (merge `config/project_registry.json` entries only if `--track-registry` was used), verify the copy with `doctor` & `verify-core --portable`, then archive the old folder.
5. **Preset 2-Way Update Preview (`_project/pdp.json`):** When a new release updates `presets/*.md` in `presets/presets_manifest.json`, compare pinned `pdp_sha256` against the manifest and diff changes **before** adopting — keeping Layer-3 `local_overlay_paths` intact.

### 3.2 Upstream: Users -> Maintainer (`CSE` -> Issues / PRs)
1. **Structured Capture (`CSE`):** Capture real bugs, OS quirks, or missing workflows inside `_project/registers/lessons.md` (`Issue -> Lesson -> Candidate -> Verified Fix`).
2. **Two-Way Community Intake:** Use `.github/ISSUE_TEMPLATE/` (`bug_report.md`, `feature_or_preset.md`) and `.github/pull_request_template.md` with exact reproduction steps, anonymized logs, and `python -B wb.py --json doctor` output (never include secrets or personal home paths).
3. **PR Acceptance Bar:**
   - Pure Python `3.11–3.15` standard library (`dependencies = []`) for engine changes.
   - `>= 1` concrete regression test + clean `python -B wb.py --json verify-core --portable` pass.
   - Any vendored skills carry verified permissive compatible licenses (`MIT`, `Apache-2.0`, or `BSD`) with `0` mandatory `mcp:*` dependencies (**Zero-Orphan MCP-Skill Rule**), rebuilt via `build-registry`.

---

## 4. Dual-Track Repository Boundary (Maintainer Internal vs Public OSS)

- Maintain **one clean outward direction** from a private maintainer workspace to the Public OSS repository using an allowlisted exporter (`0` private project data, `0` house-only model/effort bans; Public `config/runtime_profiles.json` ships neutral `[]` / `{}`).
- Promote community PRs or field lessons back upstream **selectively** only when generally reusable (`>= 2` project families, zero bloat, verified tests). For Vietnamese instructions, see [two-way-exchange-guide.vi.md](two-way-exchange-guide.vi.md).

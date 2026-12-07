# AGENTS.md — Agentic Project Workbench Unified (`APWU`)

## 1. Purpose & Engineering Standard
**Agentic Project Workbench Unified (`APWU`)** (`src/workbench_core/`, launcher `wb.py` — Layer-2 identifiers kept stable) is a lightweight, zero-dependency Python 3.11–3.15 starter harness for multi-project AI agent workflows.
- **Principle (`Leaf & Tree` + `Knowledge–Action Separation`):** Practical, maintainable, deterministic control over agent routing, skill integrity, workspaces, and QA verification — diagnose leaf issues to tree root causes, keep read-only knowledge (recon, skill catalogs, ledgers) strictly separated from `JOB`/gate-bounded mutations, and evolve via 3-gate promotion + 4-axis No-Loss self-pruning.
- **Zero-dependency core:** Everything in `src/workbench_core/` runs strictly on the Python standard library (`dependencies = []`). Optional scripts under `skills/third-party/*/scripts/` belong to their upstream skill ecosystems.
- **Four-Surface Discipline (`config/harness_surfaces.json`):** Keep `LOCKED`, `EDITABLE`, `APPEND_ONLY`, and `HUMAN_CONTROLLED` boundaries intact. Never modify `LOCKED` surfaces without explicit job authorization.

## 2. Repository Map
- `wb.py`: Zero-`PYTHONPATH` CLI launcher for Windows, macOS, and Linux (`python -B wb.py ...`).
- `src/workbench_core/`: Deterministic CLI, skill router (`mechanisms.json` tie-breaking), hash-checked loader, ledger, linter (`L01–L08` + README hygiene), Living Evolution Radar (`evolution.py`: lossless `PARTIAL_CURSOR` diffs, Controlled Self-Pruning, `skill-ablation`), doctor (`--check-update`, `--check-workspaces`), project factory, runtime adapters, and optional Web-AI context bridge (`web_bridge.py`).
- `config/`: Neutral host/MCP/CLI registries (`*.local.json` overrides are git-ignored), runtime profiles, and surface rules.
- `skills/core/` & `skills/third-party/`: MIT core skills + verified permissive open-source packs (`MIT`, `Apache-2.0`, `BSD` with explicit `LICENSE` files and `0` mandatory `mcp:*` dependencies — **Zero-Orphan MCP-Skill Rule**; `AGPL-3.0`, `GPL-3.0`, `CC-BY-NC`, and unlicensed repos blocked).
- `skills/curated_skill_sources.json`: Manifest for syncing optional external skill packs into `skills/local_catalog/` via `python -B wb.py skills-sync`.
- `templates/`, `presets/`, & `workspaces/`: 5 structural templates, 3-layer `PDP` lifecycle presets (`presets/INDEX.md`), and isolated workspaces (`workspaces/` is git-ignored except `.gitkeep`).
- `.agents/skills/apwu-new/SKILL.md` & `.opencode/commands/apwu-new.md`: Thin `/apwu-new` onboarding projections generated from `docs/new-onboarding.md`.
- `docs/`: [New Onboarding](docs/new-onboarding.md), [User Guide (EN)](docs/user-guide.md), [User Guide (VI)](docs/user-guide.vi.md), [Execution Rhythm](docs/execution-rhythm.md), [Evolution Radar](docs/evolution-radar.md), [Architecture](docs/architecture.md), [Communication Protocol](docs/communication-protocol.md), [Antigravity Adapter](docs/adapters/antigravity.md), [Publishing & Platform Guide](docs/publishing/INDEX.md), [Extension Guide](docs/extension-guide.md), [QA Funnel](docs/qa-funnel.md), and [Vietnamese README](docs/readme.vi.md).

## 3. Operating Rules for AI Agents
1. Read `AGENTS.md` and `docs/architecture.md` before changing engine code or config registries; read `docs/new-onboarding.md` before running `/new` or `/apwu-new`.
2. **Communication, Rhythm, Sizing, Mid-Project Triage & Anti-Shallow Guard (Always Active):** Follow [docs/communication-protocol.md](docs/communication-protocol.md) (`Project quality over pleasing`, `Communication Mode` 2-layer adaptation + `/level`, 7-Intent turn outputs) and [docs/execution-rhythm.md](docs/execution-rhythm.md) (`Session/Wave/Stop`, `Quick/Fast/Full`, lossless 5-Axis -> `Volume (V1..V4) × Risk (R1..R3)` sizing + opt-in milestones, **4-Axis Mid-Project / Mid-Wave User Input Triage**, `KV-Cache` static-top discipline). When reading long user prompts, multi-file research, or planning changes, apply (a) **Extract-Once Coverage Checklist**, (b) **Consumer & Blast-Radius Trace** (including README/User Guides sync), and (c) **Plan Red-Team Gate (`project lock-plan`)** before build execution. For delegated workers, enforce `CANDIDATE_IDEAS` Gates `I1–I3` (zero scope bloat).
3. **Branch Context & Readiness:** Inside any project branch (`workspaces/<id>/`), read `<branch>/_project/state.md`, `<branch>/_project/pdp.json` (if present, load its pinned preset in `presets/`), and `research/00_onboarding_recon.md` before acting (inspect `docs/publishing/INDEX.md` in `W1` whenever a project ships to external users or GitHub). Finalize Stage 3 readiness via `project ready` and respect Dual Group `D` Data-Egress locks (`pack-context` / `ingest-return` -> `UNTRUSTED_EXTERNAL_RETURN`).
4. Never `Read` the full `skills/registry/skills_index.json` directly into context; browse `skills/registry/skills_catalog_compact.json` or query via `python -B wb.py --json route "<query>"`.
5. **Non-English query normalization:** `route` uses zero-dependency lexical BM25 scoring over English skill metadata. Normalize/translate non-English intent into concise English technical keywords before calling `route`.
6. Keep `*.local.json` machine snapshots and credentials out of tracked files (`L08` rejects secrets and home paths).
7. Enforce a single active planning/execution or review/research lane per task (mutually exclusive lanes via `conflicts_with` in `config/routing_rules.json`).
8. Respect `0-Symlink` / `Zero-Shadowing` inside workspaces (`paths.py`, `projects.py`) and explicit `JOB` read/write allowlists.
9. **Authority precedence (`L03`):** APWU `AGENTS.md`, active `JOB`, `Gate 1/2`, and `Stop` always supersede conflicting vendored `SKILL.md` instructions.
10. Never install external tools, push remotes, or mutate credentials without explicit user approval. On user request to check for updates (never silently), run `python -B wb.py --json doctor --check-update` and guide the user through `UPGRADE.md` (`git pull` vs sibling-folder ZIP migration preserving `workspaces/` and `config/*.local.json`).

## 4. Verification Before Completion
Run the single-command ACI gate before declaring work ready:
```bash
python -B wb.py --json verify-core --portable
```
*(Or via module path: `PYTHONPATH=src python3 -B -m workbench_core --json verify-core --portable` on POSIX / `$env:PYTHONPATH="src"; python -B -m workbench_core --json verify-core --portable` on Windows PowerShell.)*
Always report the exact command, exit status, and test counts (`DONE / UNTESTED / NEEDS INPUT`). At `W4`/`W5` closeouts adding features, CLI commands, or presets, verify all 3 documentation surfaces (`README.md`/`docs/readme.vi.md`, `docs/user-guide*.md` + `CHANGELOG.md`, `AGENTS.md`/`docs/architecture.md`) and run `docs-sync-audit`.

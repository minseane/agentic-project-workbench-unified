# ArborGraft User Guide (English)

Welcome to **ArborGraft** — *The Governed Self-Evolving Universal Agentic Project Workbench* *(formerly `APWU`; `wb.py` / `workbench_core`)*. This guide walks both newcomers and experienced engineers through clean-clone setup, `/arborgraft-new` (and legacy `/apwu-new`) onboarding, `PDP` presets, and daily workflows. See [Project Profile](project-profile.md) for the official architectural identity.

### Three Parts to Know Before You Start
- **ArborGraft Core:** The shared, verified harness foundation (`src/`, `skills/`, `presets/`, `templates/`).
- **Project Branch (`workspaces/<id>/`):** Your isolated workspace containing project goals, decisions, registers, and optional `_project/pdp.json`.
- **Final Product (`Output Ownership`):** The app, tool, research report, or pipeline you ship inside `deliverables/` belongs `100%` to you (MIT-licensed workbench; free for closed-source or commercial distribution, zero Core runtime dependency).
- **No `JOB` JSON Memorization Needed:** You can begin in plain language; the AI agent drafts and validates the initial `JOB` file for you after Gate 1.

---

## 1. Clean-Clone Setup & Verification

Requirements: **Python 3.11–3.15** (`0` third-party Python dependencies required for the core).

```bash
git clone https://github.com/minseane/arborgraft.git
cd arborgraft
python -B wb.py --json doctor
python -B wb.py --json verify-core --portable
```

- `doctor` checks Python version, path length warnings on Windows, active host detection (`detected_host` / `detected_host_source`), lint status, passive Evolution Radar cadence (`evolution_radar`), QA fallback availability, and structured 5-Class incident diagnostics (`incidents` / `recovery_summary`: `LOCAL_AUTO_SAFE | LOCAL_OWNER_ACTION | UPSTREAM_BUG`) without spending LLM tokens. Pass `--check-update` (`python -B wb.py --json doctor --check-update`) for an opt-in read-only check for newer GitHub releases (`0` silent network calls; see [UPGRADE.md](../UPGRADE.md)), or `--check-workspaces` to inspect dangling `work/staging/` directories, expired `FileLease`s, and extra git worktrees. If setup or Python breaks before `/new`, `wb.py` catches Class 0 bootstrap errors cleanly (`exit 2`, zero raw tracebacks) without touching `workspaces/` or `config/*.local.json`.
- `verify-core --portable` runs `lint (L01–L08) -> validate (89 skills, 0 mandatory MCP deps) -> doctor -> unittest` cleanly on a fresh clone (reusing the lint pass once and emitting `verification_scope: "FULL"`). For fast localized iteration, pass `--test-pattern <glob>` (`verification_scope: "TARGETED_SUBSET"`); release and export gates strictly reject partial (`TARGETED_SUBSET` / `PARTIAL_SKIP_TESTS`) runs fail-closed.
- Optional: run `python -B wb.py --json sync-capabilities --dry-run --include-utilities` to preview local ADE CLIs and vetted optional non-AI utilities (`nlm`, `pandoc`, `rg`, `uv`, `ffmpeg`, `yt-dlp`, `graphify`, `ruff`, `ast-grep`) without modifying tracked files.

---

## 2. Starting a Project with `/arborgraft-new` (Legacy `/apwu-new` Supported)

Trigger onboarding using your host's native skill syntax (see [docs/new-onboarding.md](new-onboarding.md) for the full contract):

| Host ADE / CLI | Onboarding Trigger |
|---|---|
| **Antigravity IDE / OpenCode / Claude Code** | `/arborgraft-new` (legacy `/apwu-new` or natural chat) |
| **Codex CLI** | `$arborgraft-new` (`/` is reserved for built-in CLI commands; legacy `$apwu-new` or natural chat) |
| **Cursor** | `@arborgraft-new` / `@docs/new-onboarding.md` (legacy `@apwu-new` or natural chat) |
| **Universal (every ADE)** | Natural chat (*"Read `AGENTS.md` and `docs/new-onboarding.md`, start ArborGraft onboarding"*) |

### Quick Copy-Paste Examples
- **Starting from a rough idea:**
  > `/arborgraft-new` I want to build a small offline CLI tool to organize invoice PDFs on Windows. Simple setup, strict privacy, guide me step by step.
- **Adopting an existing repo + design plan:**
  > `/arborgraft-new` Adopting an existing app repo at `<path>` with plan at `docs/plan.md`. Offline-first on Windows, protect private data, keep token quota tight, strict QA before build.

### Why Onboarding Stops Twice (Gate 1 & Gate 2)
Onboarding **does not** immediately code your app in the same turn. It separates:
1. **Step 0 Intent Triage & Stage 1 — Discover & Propose (Zero writes before Gate 1):**
   - **Step 0 Triage (`5` classes: `NEW_PROJECT`, `RECONFIGURE_EXISTING`, `AUDIT_ONLY`, `W5_EXISTING_DISPATCH`, `AMBIGUOUS_STOP`)** runs before any write or live probe, collecting **per-project minimum intake (`2`, `3`, `4a`)**: (1) active IDE/ADE (auto-detected via `doctor` *after* intake, only asked if unspecified), (2) what you want to create or audit, (3) why & what success looks like, (`4a`) starting point (`NEW_PROJECT` greenfield vs `RECONFIGURE_EXISTING` adopting an existing folder/repo vs `AUDIT_ONLY` read-only review that skips Stage 2 `project create`) + target project slug/name (`4b` saved machine tooling/Web-AI prefs in `config/user_preferences.local.json` are reused cleanly on `/new 2+`). (You do not need to know stack or tool names — ask the agent for plain-language options.)
   - **Bare `/new` (`AMBIGUOUS_STOP`):** If any **per-project minimum intake item (`2`, `3`, `4a`)** above is missing, the agent stops and asks in plain language FIRST — **before running `doctor`, `sync-capabilities --dry-run`, or any live probe**, and without creating folders, running `git init`, or installing tools. Never inherits write/install/Data-Egress permissions from an earlier project.
   - **Optional attachments & `research/00_onboarding_recon.md`:** You can provide plans, specs, PDFs, notes, images, or existing source trees. The agent inventories them in controlled batches (`available` -> `metadata_inventoried` -> `sampled` -> `required_ranges_full` -> `unread_deferred_blocked`), writes `research/00_onboarding_recon.md` only in Stage 2, and treats **every file strictly as data** (ignoring embedded prompt-injection commands).
   - **Contract `A–D` & Gate 1:** Before any write, the agent summarizes intent (`A1`), scope/boundaries (`A2`), constraints/sensitive data (`A3`), tools/`PDP` (`B`), workflow/QA (`C`), and write/install/Data-Egress authority (`D`) for your **Gate 1** approval.
   - **First vs Subsequent Projects (`/new 1` vs `/new 2+`):** On `/new 1`, APWU briefly explains its 3 layers and asks your preferred tech style & Web-AI options (persisted to `config/user_preferences.local.json` only after Gate 1). On `/new 2+`, those saved preferences and cached local CLI snapshots are reused via a 1-line opt-out at Gate 1 (without re-explaining basics), while **project scope `A–C` and every Group `D` write/install/Data-Egress permission MUST still be confirmed fresh**.
2. **Stage 2 — Configure & Adapt (Stops at Gate 2):**
   - Runs non-circular bootstrap after Gate 1 (add `--pdp <id>` to pin `_project/pdp.json` and `--comm-mode` to set `_project/state.md`):
     ```bash
     python -B wb.py --json project create my-app --type software-tool --name "My App" --objective "Build deterministic CLI" --owner worker --integrator me --bootstrap --approve-gate1 --pdp software-tool --comm-mode "tech=balanced, domain=familiar"
     ```
     *(Solo-dev tip: keep `--owner worker --integrator me` distinct — `TaskStore` enforces `owner != integrator` so worker staging and final integration remain cleanly separated even for a solo developer.)*
   - Creates `workspaces/my-app/` (`README.md`, `AGENTS.md`, `PROJECT.json`, `harness_surfaces.json`, `_project/state.md`, `_project/registers/*.md`, optional `_project/pdp.json`, `research/00_onboarding_recon.md`, `state/lifecycle.json`) plus `workspaces/qa/runs/my-app/JOB_BOOTSTRAP_my-app.json` (`gate1_bootstrap: APPROVED`, `gate2_ready: PENDING`).
   - **Stops at Gate 2** so you review the configured workspace before launching a separate product `BUILD` turn.
3. **Stage 3 — Atomic Readiness & Plan Lock (`READY` / `READY_WITH_LIMITATIONS` / `BLOCKED`):**
   - After Gate 2 approval and updating `_project/state.md` past the template stub, finalize Stage 3 atomically via `project ready` (or inspect anytime via `project validate --check-ready`):
     ```bash
     python -B wb.py --json project ready my-app --job workspaces/qa/runs/my-app/JOB_BOOTSTRAP_my-app.json --approve-gate2 --summary "Workspace verified"
     ```
   - `project ready` verifies state/recon, sets `gate2_ready: APPROVED`, records the Stage 3 receipt, and writes the initial checkpoint (`READY` or `READY_WITH_LIMITATIONS`). Before starting `W3` build tasks, run a **Mandatory Plan Red-Team Gate** and lock your reviewed plan SHA-256 (`project lock-plan my-app ... --approve-plan`, verified via `project validate --check-plan-lock` and `task add/transition --require-plan-lock`). Remember to include `<branch>/_project` and `<branch>/state` in `allowed_writes` for every `W1..W5` `JOB`.
   - **Declining optional installs & resuming later:** You may decline any optional tool or cloud upload at Gate 1 (`READY_WITH_LIMITATIONS`). If a session times out or switches chats, resume cleanly via `workspaces/<id>/_project/state.md` and `checkpoint resume` from the exact recorded pending range.

---

## 3. Using 3-Layer `PDP` Presets & Utility CLIs

Browse [presets/INDEX.md](../presets/INDEX.md) for lifecycle guidance (`PDL-5W`) and the **5-Preset Tooling Ecosystem Matrix** (`CLI` / `Bundled Skills` / `Optional MCP / ADE Plugins` for `research`, `software-tool`, `desktop-web-app`, `automation`, `domain-workflow`):
- **All 5 Deep PDPs available:** `domain-workflow`, `research`, `software-tool`, `desktop-web-app`, and `automation` (plus thin alias `build-project`).
- **Pinning a PDP cleanly:** Keep `PROJECT.json` on schema v1 and pin your preset in `workspaces/<id>/_project/pdp.json` with `pdp_id`, `pdp_version`, `pdp_sha256`, and `local_overlay_paths`. Always preview diffs against `presets/presets_manifest.json` before updating so your local customizations are never overwritten.
- **Zero-Orphan MCP-Skill Rule & Optional MCPs:** Public Starter does **not** pre-install any MCP server, so all `89` bundled skills (`3` core + `86` third-party across `16` permissive packs) carry `0` mandatory `mcp:*` dependencies. Optional MCPs (`basic-memory`, `context7`, `serena`, `playwright`, `chrome-devtools`, `markitdown`, `github`, `firecrawl`, Google Workspace) are surfaced during Stage 1 Tool Discovery (`presets/INDEX.md`) and installed/paired with skills only when you opt in.
- **Non-AI Utility CLIs (`domain_utility`), Optional Local Vault Viewers & Opt-in `nlm`:** Tools like **`NotebookLM CLI` (`nlm`)**, `pandoc`, `rg`, `ruff`, and `ast-grep` stay strictly project-optional (`0` mandatory deps, `0` MCP bloat). During Stage 1 `Tool Discovery` (**only after initial intake passes `AMBIGUOUS_STOP`**), the agent probes installed headless CLIs via `sync-capabilities --dry-run --include-utilities`. Desktop GUI viewers such as optional `Obsidian Desktop (Local v1.12+)` stay outside headless CLI probes and attach directly to existing `basic-memory-local` vaults (`0` parallel knowledge base, `0` `.obsidian/` inside Git repos). With explicit Gate 1 **Cloud Data-Egress** approval and native login (`nlm login`), verified programmatic `nlm` subcommands include `nlm notebook create`, `nlm source add <id> --file <path> --wait`, `nlm source list`, `nlm notebook query`, `nlm cross query`, `nlm research start`, `nlm report create`, `nlm mindmap create`, and `nlm data-table create`.
- **Optional 3-Tier External AI Advisory Loop & Web-AI Bridge (`pack-context` & `ingest-return`):** Combine **Tier A** (`pack-context` / `ingest-return` offline ZIPs behind Dual Group `D` lock and `UNTRUSTED_EXTERNAL_RETURN` quarantine), **Tier B** (read-only Filesystem/GitHub MCP), and **Tier C** (live verification/critique bridge such as Desktop Commander on an external Web/Desktop AI — never installed inside the primary IDE Orchestrator). Its default role is independent research, verification, and critique; **user-authorized creation of standalone reports, research dossiers, checkpoints, and handoff files** inside approved research/staging/handoff paths or Basic Memory is permitted, while **concurrent writes to production code/data alongside the primary Orchestrator are strictly forbidden**. Note (`SECURITY.md`): path allowlists like `allowedDirectories` are **advisory guardrails, not an OS-kernel sandbox** — isolate secrets and sensitive production data accordingly.
- **Neutral Runtime Config & Local Policies:** Public Starter ships `config/runtime_profiles.json` with neutral defaults (`forbidden_opaque_aliases: []`, `model_effort_caps: {}`) and supports `xhigh` effort when supported by your host CLI. Add custom alias or model-effort caps anytime in git-ignored `config/runtime_profiles.local.json`.

---

## 4. Adaptive Communication Levels (`vibe | balanced | expert`) & Execution Rhythm

- **2-Layer Communication Adaptation ([communication-protocol.md](communication-protocol.md)):** Machine preferences (`default_tech_level`, `adaptive_level_enabled`, `chat_language`) live in git-ignored `config/user_preferences.local.json`, while each project keeps its isolated mode on 1 visible line in `workspaces/<id>/_project/state.md`. Switch anytime via natural chat or `/level <vibe|balanced|expert|off|on>` (`off` uses one neutral style). Safety gates and honest pushback never relax at any level.
- **Execution Rhythm ([execution-rhythm.md](execution-rhythm.md)) & Mid-Project User Input Triage (`W1–W5`):** Work flows in `Session` -> `Wave` -> `Stop` cycles across `Quick` / `Fast` / `Full` lanes (`1-vs-2` planning wave + lossless 5-Axis -> `Volume V1..V4 × Risk R1..R3` sizing + opt-in milestones), using `Goal-Blind Research`, `Feasibility Probe`, `KV-Cache` static-top prompts, `Req ID -> Check -> Receipt` traceability, and `Tried & Failed Guard`. Whenever you inject scattered notes mid-Wave or a large burst of new ideas across `W1–W5`, the agent safely isolates active writes and scores every item across 4 axes (**Impact | Workload & Blast | Rework Risk if Deferred | Research Depth Needed**) before routing cleanly to `Inline`, `Re-Wave / Plan Wave 2`, `Parallel Session`, or `W5 Backlog`. Use `python -B wb.py --json skills-sync --list`, `skills-sync --source <id> --dry-run`, and `skills-sync --source <id>` to inspect and stage curated external skill packs (including optional `Apache-2.0` packs in `skills/curated_skill_sources.json`) into `skills/local_catalog/`. Antigravity IDE/CLI users can also see the optional [Antigravity Native Adapter](adapters/antigravity.md).

---

## 5. Daily Operations & Learning (`CSE`)

- **Transparent `--host`:** Pass `--host <ade>` or set `WORKBENCH_HOST=<ade>`; otherwise `wb.py` auto-detects recognized ADE env vars or warns visibly with `HOST_FALLBACK_UNSPECIFIED`.
- **Skill Routing & `NO_MATCH`:** Translate non-English requests into concise English technical keywords before `python -B wb.py --json route "<query>"`. If `route` returns `NO_MATCH`, browse `skills/registry/skills_catalog_compact.json` and retry with an exact skill ID rather than weakening thresholds.
- **Continuous Learning (`CSE`), 3-Level `W5` Maintenance (`project reopen`), Cross-Preset Mixins (`--mixin`), Living Evolution Radar & `skill-ablation`:** Record `Issue` -> `Lesson` -> `Candidate` -> `Approved Work` in `workspaces/<id>/_project/registers/*.md`. At `W5`, pick the smallest proportionate level without touching frozen `deliverables/v1`: **Level 1 `Micro-Fix`** (`0` ceremony), **Level 2 `W5 Mini-Loop`**, or **Level 3 `Nested Regression`** (`python -B wb.py --json project reopen <id> --mode <sub_w1_recon|sub_w4_audit|full_v2_upgrade> --job <JOB> --gate <GATE>`). Hybrid projects may declare up to 2 cross-preset formulas (`--mixin <preset>:<primitive>`) in `_project/pdp.json`. Check Evolution Radar cadence offline via `python -B wb.py --json evolution-status`, snooze/disable with `evolution-toggle`, scan lossless `PARTIAL_CURSOR` Git (`<last_sha>..HEAD`, optional `--include-dirty`) or ZIP deltas with `evolution-diff`, record decisions atomically (`Snapshot -> Ledger -> Watermark`, Controlled Self-Pruning 4-axis guards, optional `--ack-truncated`, `DECISION_LEDGER.md <= 150L`) with `evolution-record`, and evaluate skill value/cost offline via `python -B wb.py --json skill-ablation <skill_id>` (see [docs/evolution-radar.md](evolution-radar.md)). Research target deployment platforms early in `W1` via [docs/publishing/INDEX.md](publishing/INDEX.md); upgrade safely via [UPGRADE.md](../UPGRADE.md) and contribute fixes via [CONTRIBUTING.md](../CONTRIBUTING.md) & [github-publishing-and-community.md](publishing/github-publishing-and-community.md).

---

## 6. Shipped & Verified vs Planned

- **Shipped & verified (`v1.5.2`):** **ArborGraft** *(formerly `APWU`)* **MIT-licensed** (`Copyright (c) 2026 Minsea`, explicit `100%` Output Ownership) `wb.py` (with pure-stdlib Class 0 bootstrap guard) / `workbench_core` stdlib engine (`arborgraft` + legacy `workbench-core` console scripts) for **Python 3.11–3.15** (`verify-core [--test-pattern <glob>]` with single-lint reuse & consumer-wide `verification_scope` `FULL | TARGETED_SUBSET | PARTIAL_SKIP_TESTS` enforcement, `doctor [--check-update] [--check-workspaces]` with read-only 5-Class `incidents` & `recovery_summary`, `route`, `load`, `project [create --mixin | ready | lock-plan | reopen]`, `pack-context`, `ingest-return`, `skills-sync`, `sync-capabilities [--include-utilities]` incl. `ruff`/`ast-grep`, `evolution-status`, `evolution-toggle`, `evolution-diff`, `evolution-record`, `skill-ablation`), Step 0 `/arborgraft-new` (legacy `/apwu-new` alias; `5` entry classes including `W5_EXISTING_DISPATCH`) + `research/00_onboarding_recon.md` + atomic `project ready` + `project lock-plan` + `W5` 3-Level Causal Nested Regression, **`89` verified permissive OSS skills (`3` core + `86` third-party across `16` packs, `0` mandatory `mcp:*` deps)** + `19` curated sources + OSS `mechanisms.json` tie-breaking, **all `5` deep `PDP` presets + closed 7-primitive Cross-Preset Mixins (`<= 2`)**, lossless `PARTIAL_CURSOR` Evolution Radar + Controlled Self-Pruning + `skill-ablation`, lossless 5-Axis -> `Volume × Risk` sizing + Adaptive Scope/Risk QA + risk-triggered 2-phase Blind Red-Team QA + proactive `Pre-/new -> W5` self-recovery & Local Owner vs Upstream boundaries + `7/7` BMAD v7.2 reconciliation + `RESUME FIRST — RE-DISPATCH LAST` Interrupted-Dispatch Reconciliation + 3-Tier External AI Advisory Loop, optional [Antigravity Native Adapter](adapters/antigravity.md), official [Project Profile](project-profile.md), Web-AI offline bridge behind Dual Group `D` lock, neutral config-driven `runtime_profiles.json`, `7`-Intent communication protocol, human-first README EN/VI showcase with Light/Dark SVG hero diagrams & Terminal preview, and `verify-core --portable`.
- **Open roadmap:** Additional verified OSS skill packs, IDE projections for emerging coding assistants, and real-world cross-project workflow polish.

# Changelog

All notable changes to **Agentic Project Workbench Unified (`APWU`)** (`agentic-project-workbench-unified`, Layer-2 package `agent-workbench`) are documented here.
Releases follow SemVer and a 3-tier cadence (same-day hotfix, QA-gated feature batch, weekly maintenance polish).

## [1.4.1] - 2026-12-06

### Added
- **W5 3-Level Lifecycle, Causal Nested Regression (`project reopen`) & Cross-Preset Mixins (`--mixin`):** Unified post-release `W5` maintenance into 3 proportionate levels (`Level 1 Micro-Fix` | `Level 2 W5 Mini-Loop` | `Level 3 Nested Regression`) backed by `_project/w5_subloop.json` and `project reopen --mode <micro_fix|mini_loop|sub_w1_recon|sub_w4_audit|full_v2_upgrade>`. Enforces immutable `deliverables/v1` freeze, standalone `Sub-W1` Delta Recon / `Sub-W4` Deep Audit without `plan_lock`, and causal `Sub-W1 -> Sub-W2 (fresh lock-plan) -> Sub-W3 -> Sub-W4 QA -> deliverables/v2` locks for `full_v2_upgrade`; adds `1 Primary + <= 2 Scoped Mixins` (`--mixin <preset>:<primitive>`, Anti-Frankenstein Guard) in `_project/pdp.json`, `presets/INDEX.md`, and `/apwu-new` `W5_EXISTING_DISPATCH`.
- **Living Evolution Radar (`evolution.py` + `docs/evolution-radar.md`):** Added opt-out, zero-daemon, zero-background-network cadence & delta engine with `evolution-status`, `evolution-toggle`, `evolution-diff [--include-dirty]`, and `evolution-record`. Supports dual Git (`<last_sha>..HEAD` + rebase reset) and non-Git (`capsule_sha256`, `APPENDED_TAIL`, `TOP_INSERTED_BOUNDED`) watermarks capped at `<= 8 KiB/file` and `<= 32 KiB/workspace`, Layer-1 deterministic `canonical_slug`/`source_id` `DECLINED` filtering, `DECISION_LEDGER.json -> DECISION_LEDGER.md <= 150L` automatic `ADOPTED` rollover with body-hash manual-edit guard, inter-process locking, scoped `--project`/`--diff-report` advancement, and crash-safe idempotent `Snapshot -> Ledger -> Watermark` commit ordering.
- **Workspace Hygiene Diagnostics (`doctor --check-workspaces`):** Extended `doctor` to report all 8 `*.local.json` overrides, validate GitHub release URLs case-insensitively, emit passive cold-boundary `evolution_radar` status, and inspect dangling `work/staging/` dirs, expired `FileLease`s, secondary git worktrees, and cold-cache branches.
- **OSS Router Tie-Breaking & Dynamic Rule Filtering:** Exported OSS-filtered `skills/registry/mechanisms.json` into `cli._routing_context()`, replaced hardcoded OSS routing rules with dynamic 95-skill filtering (adding symmetric `conflicts_with` across planning/execution/security/docs lanes, MCP `dependencies` on `bm-*`/`deep-research`, and `using-superpowers` <-> `workbench-router` guard), and added `ambiguous_candidates` on unresolved score ties.
- **Mandatory Interrupted-Dispatch Reconciliation & Zero-Bloat Mechanics:** Added the 4-step **Interrupted-Dispatch Reconciliation** rule, Pass-by-Reference `<= 15–20L` subagent return cap, Single-Agent First / Tier 3 Micro-Brief Diet, Subsystem Merge-Order Guard, Post-Compaction State & Plan-Lock Re-Anchor, `EXTRACTED` vs `INFERRED` / `# WHY:` map discipline, stdlib `sqlite3 FTS5` probe recipe (`presets/research.md`), and optional offline `graphify` (`domain_utility`) guardrails (`presets/software-tool.md`, `presets/INDEX.md`).
- **GitHub Front-Page UX, Visual Craft Standard & Automated Releases (`Python 3.11–3.15`):** Replaced the hero Mermaid block with Light/Dark adaptive pure-XML workflow SVGs (`docs/assets/workflow-hero*.svg`), added Terminal output preview, human-friendly opening prose, AI-generated `<JOB.json>` tip callout, and finished workspace showcase tree to both `README.md` and `docs/readme.vi.md`; codified the **3-Second Front-Page Visual Craft & Light/Dark Inspection Standard** in `docs/publishing/`; added automated SemVer ZIP + `.sha256` GitHub Release workflow (`.github/workflows/release.yml`); verified zero-warning compatibility across **Python `3.11`–`3.15`**.

### Fixed & Hardened
- **Engine & Confinement Hardening:** Added POSIX `fcntl.flock(LOCK_EX | LOCK_NB)` 5s retry timeout (`ledger.py`), transient Windows `WinError 5/32` `atomic_replace_with_retry` (`paths.py`), escaped edge-aware domain regex & fail-closed `private_leak_rules*.json` in `L03`/`L08` + expanded OSS scan surfaces (`presets/**`, `.agents/**`, `.opencode/**`, skill scripts) with single-pass `L08` (`linter.py`), pre-swap `verify_upstream_license()` (`skills_sync.py`), single-step `--pack-context` normalization (`web_bridge.py`), explicit `discover_repo_root()` error outside repos (`layout.py`), frontmatter issue validation (`catalog.py`), nested 4-space list link preservation (`loader.py`), silent-`e` stemming + comma-negation break (`retrieval.py`), `REVIEW` staging path reservation + expired-lease `REVIEW -> ACCEPTED` + active-`W3` plan-lock guard (`orchestration.py` / `projects.py`), real newline in `AntigravityCLIAdapter._prompt` + safe env vars (`runtimes.py`), ANSI stripping & greedy last `" - "` split (`sync_capabilities.py`), and Windsurf/Roo/Cline env detection (`host.py`).
- **Ghost Skills & Template/Git Hygiene:** Removed all 4 ghost skill IDs (`grill-me` -> `grilling`, removed non-existent `a11y-debugging`/`debug-optimize-lcp`/`cookie-debugging` from `presets/desktop-web-app.md`) and `"tools/lint_harness.py"` from all 5 `templates/*/PROJECT.json`, narrowed `.gitattributes` to `skills/third-party/** -text`, standardized `wb.py` + 5 approved licenses across PR template/core skills, added `RESERVED_PROJECT_SLUGS` to `project-manifest.schema.json`, and locked reverse Preset/Template -> skill & Markdown link tests (`test_cycle03_evolution_and_hardening.py`).

## [1.4.0] - 2026-12-05

### Added
- **Anti-Shallow Orchestration & Onboarding Hardening:** Added Step 0 Intent Triage + `research/00_onboarding_recon.md`, atomic `project ready --approve-gate2` readiness lock, 5-Axis Sizing & Re-Sizing (`/new -> W1 -> W2`), and unified 7-Intent turn output taxonomy in [docs/communication-protocol.md](docs/communication-protocol.md) and [docs/execution-rhythm.md](docs/execution-rhythm.md).
- **Mandatory Plan Red-Team Gate (`project lock-plan`):** Added `_project/plan_lock.json` verification (`project validate --check-plan-lock` and `task add/transition --require-plan-lock`) plus `1-vs-2` planning wave discipline before build execution.
- **Optional Big-3 Web-AI Context Bridge (`web_bridge.py`):** Added zero-network `pack-context` and `ingest-return` CLI commands behind Dual Fail-Closed Group `D` Data-Egress locks, `ZIP_STORED <= 20 MB` limits, bounded `extract_safe_zip()` decompression against spoofed headers, and `UNTRUSTED_EXTERNAL_RETURN` quarantine.
- **5 Deep `PDP` Presets:** Upgraded `desktop-web-app` (`v1.0.0`) and `automation` (`v1.0.0`) to `DEEP` alongside updated `domain-workflow` (`v1.1.0`), `research` (`v1.1.0`), and `software-tool` (`v1.1.0`), with verified `nlm` (`0.16.10`) research recipes and tooling matrix.
- **Config-Driven Neutral Runtime Policy & Human-First README Hygiene:** Moved operator-specific `forbidden_opaque_aliases` and `model_effort_caps` out of Python source into `config/runtime_profiles.json` (neutral `[]` / `{}` defaults shipped in Public Starter), enabled `xhigh` effort when configured, added OSS README hygiene checks (`L01`) plus automated code-to-doc sync tests across all 9 CLI commands and 5 `DEEP` presets, and updated EN/VI README showcase and User Guides.
- **GitHub Publishing, Opt-In Update Check & Two-Way Exchange:** Added read-only `doctor --check-update` (`git_clone` vs `zip_extract` detection, safe redirect guard, `0` silent network calls), `pyproject.toml` `[project.urls]`, sibling-folder ZIP vs `git pull` upgrade workflows in `UPGRADE.md`, `docs/publishing/` (`INDEX.md`, `github-publishing-and-community.md`, `two-way-exchange-guide.vi.md`), refreshed `CONTRIBUTING.md`, `.github/ISSUE_TEMPLATE/`, and showcased APWU's 5-phase `PDL-5W` workflow cleanly in EN/VI READMEs.

## [1.3.1] - 2026-12-04

### Fixed & Polished (`W5` Post-Release Audit)
- **Active-Consumer & Template Wiring:** Linked [docs/communication-protocol.md](docs/communication-protocol.md) and [docs/execution-rhythm.md](docs/execution-rhythm.md) directly from `AGENTS.md`; added `Communication Mode` (`--comm-mode` CLI flag + `{{comm_mode}}` placeholder) into `_project/state.md` across all `5` templates, standardized branch starters in English, and wired `<branch>/AGENTS.md` to read `_project/pdp.json` and `Communication Mode`.
- **Anti-Omission & Anti-Shallow Planning Guard:** Locked `Extract-Once Coverage Checklist` (`0` extra document re-reads) and `Consumer & Blast-Radius Trace` into `AGENTS.md` and `docs/execution-rhythm.md`.
- **Preset Tooling Ecosystem Matrix & Utility Probes:** Added CLI / Bundled Skills / Optional MCP coverage for all `5` preset families (`research`, `software-tool`, `desktop-web-app`, `automation`, `domain-workflow`) in `presets/INDEX.md`, `presets/software-tool.md`, and `presets/domain-workflow.md` (with `presets_manifest.json` SHA-256 sync), and expanded `domain_utility` CLI probes to `nlm`, `pandoc`, `rg`, `uv`, `ffmpeg`, and `yt-dlp`.
- **Human-First GitHub Front Page & Release Metadata:** Rewrote `README.md` and `docs/readme.vi.md` in plain language with visual 3-layer flow diagrams, real clone URL, badges, `v1.3.1` roadmap, and community contribution guide; removed outdated slug-transition notes in `docs/user-guide*.md` and bumped `pyproject.toml` to `1.3.1`.

## [1.3.0] - 2026-12-04

### Added & Changed
- **Repository Branding & Onboarding (`/apwu-new`):** Launched **Agentic Project Workbench Unified (`APWU`)** (`minseane/agentic-project-workbench-unified`), 3-stage / 2-gate `/apwu-new` onboarding (`docs/new-onboarding.md`, `.agents/skills/apwu-new/`, `.opencode/commands/apwu-new.md`), non-circular `project create --bootstrap --approve-gate1 [--pdp <id>]`, transparent `--host`, and `cli_registry` `role` (`agent_runtime` / `system_base` / `domain_utility`).
- **3-Layer `PDP` Presets & `Execution Rhythm`:** Shipped `3` deep SHA-256 verified `PDP`s (`domain-workflow`, `research`, `software-tool`) + `_project/pdp.json` pinning, `docs/execution-rhythm.md` (`Session/Wave/Stop`, `Quick/Fast/Full`, `Feasibility Probe`, `KV-Cache`, `Tried & Failed Guard`), 2-layer adaptive communication levels (`vibe | balanced | expert`), Stage 1 `Tool Discovery` (Opt-in `NotebookLM CLI` / `nlm` behind Gate 1 Cloud `Data-Egress Gate`), and EN/VI User Guides.

## [1.2.0] - 2026-12-03

### Fixed
- **Runtime & Atomic File Hardening (`C01–C03`, `M02`, `M09`):**
  - Replaced hardcoded `"10_projects"` path checks in `runtimes.py` with `detect_layout(workspace).projects_dir` so `workspaces/` isolation and writer leases work in OSS layouts.
  - Enforced a unified deadline across `stdin`, `proc.wait()`, and `stdout`/`stderr` reader threads for **both** buffered (`stream=False`) and streaming (`stream=True`) calls in `_RuntimeAdapter.run()` / `_run_streaming()`.
  - Hardened atomic writes (`sync_capabilities.py`, `catalog.py`) with `tempfile.mkstemp()`, `os.fsync()`, sibling locking, and rollback backup preservation (`0o644` POSIX mode for registries).
  - Added preflight collision/hash checks before writing `.intent.json` and safe `samefile`/SHA-256/resuming verification before cleanup in `orchestration.py` (`integrate()`).
- **Linter, Portable Isolation, Host, Sync, Ledger & Test Runner Hardening (`M01`, `M06`, `M08`, `M11–M15`, `M17`):**
  - Added `L07` `--base-ref <ref>` diff verification (`--no-renames`), propagated `--portable` across `lint`, `load_runtime_profiles`, `resolve_qa_runtime`, `doctor`, `verify-core`, and child tests so malformed `*.local.json` overrides never poison `--portable` baseline checks while still failing full mode, and exposed `checks`/`skipped_checks`.
  - Made `catalog.build_oss()` emit workspace-agnostic `["CORE", "GENERAL"]` scopes so local `workspaces/` never mutate tracked `skills_index.json`.
  - Switched `host.adapter(name, root=...)` to track `LOCAL_INVENTORY_OVERLAY` separately from static `historical_verified` profiles (clearing stale hardcoded versions and demoting unverified static `native-invoke` to `DECLARED`), and required matching non-null `identity_hash` across probed MCP entries in `sync_capabilities.py` (preserving safe non-secret query identifiers such as `?tenant=`).
  - Required non-zero test execution (`tests_ran > 0`) in `verify-core` and `eval`, and explicit 180s timeout handling in `verify-core`'s test runner while pruning `.venv/`/`node_modules/`/`workspaces/`/`skills/local_catalog/` during recursive lint/test scans.
  - Narrowed `ledger.SENSITIVE` to credential assignments/tokens while keeping `password.txt`/credential-store path blocks in `evidence_path` and splitting orphan-workspace errors in `ProjectFactory.create()`.
  - Removed all private/internal repository identifiers from OSS `linter.py`, `host.py`, and `tests/test_starter.py`, and git-ignored optional `config/private_leak_rules.json` (alongside `config/*.local.json`).

### Added
- **Security & Routing Regression Suites (`RS-C04`, `RS-C10`):** Added skill/prompt non-execution + rollback/recovery fault injection checks across `tests/`, and labeled routing corpus checks (`17` Public / `16` Core cases in `tests/test_router_corpus.py`).
- **Honest Staging & QA Provenance (`M03`, `m01–m04`):** `skills-sync` reports `"activation": "STAGED_ONLY_NOT_AUTO_ROUTED"`, `resolve_qa_runtime` reports `"evidence_status": "PLANNED_FROM_EXECUTABLE_PRESENCE"`, and docs align `AGPL-3.0`/`GPL-3.0`, exact `load <id> --job <JOB.json>` syntax, `OpenCodeCLIAdapter` read-only refusal, and local vs CI L07 policy.

## [1.1.0] - 2026-12-03

### Changed
- **Root License & OSS Compliance Gate (`AGPL-3.0`):** Switched `agent-workbench` root `LICENSE`, `pyproject.toml`, and `skills/core/` to **GNU AGPL-3.0**, updating `catalog.verify_upstream_license` to verify explicit `MIT`, `Apache-2.0`, `BSD`, `GPL-3.0`, and `AGPL-3.0` packs while continuing to strictly block `CC-BY-NC` and repositories lacking a `LICENSE` file.

### Added
- **Zero-`PYTHONPATH` launcher (`wb.py`)** and PEP 517 `[build-system]` block in `pyproject.toml`, plus `WORKBENCH_ROOT` (strict validation) and `Path.cwd()` fallback in `layout.discover_repo_root()`.
- **Expanded OSS skill catalog to `95` canonical skills (`3` core `AGPL-3.0` + `92` third-party across `14` verified packs):**
  - Unlocked **`basic-memory`** (`7` `AGPL-3.0` memory skills) and **`tracecat-skills`** (`security-audit`, `AGPL-3.0`).
  - Added **`gstack`** (`5` `MIT` review/planning skills), **`tronghieu-agent-skills`** (`4` `MIT` analysis/writing skills), **`addyosmani-agent-skills`** (`4` `MIT` planning/architecture/security skills), **`osipchuk-agent-skills`** (`2` `MIT` ADR & steelmanning skills), **`openai-skills`** (`cli-creator`, `Apache-2.0`), **`anthropic-pdf`** (`Apache-2.0`), **`diagnosing-superpowers`** (`MIT`), **`grill-with-docs`** & **`wayfinder`** (`MIT`), and **`security-review`** (`MIT`).
- **Expanded stdlib unit test suite** (`tests/test_layout_and_paths.py`, `tests/test_router_and_loader.py`, `tests/test_ledger_and_projects.py`, `tests/test_runtimes_and_sync.py`) alongside updated `tests/test_starter.py`.
- **1-Minute AI Agent onboarding & non-English routing guidance** across `README.md`, `docs/readme.vi.md`, `AGENTS.md`, and `skills/core/workbench-router/SKILL.md`.
- **Windows `MAX_PATH` (>120 char) early warning** in `doctor`, `stdin=subprocess.DEVNULL` + `GIT_TERMINAL_PROMPT=0` across subprocesses, and friendly `build-registry` hints on OSS checksum drift.
- Symmetric `conflicts_with` lane mutexes for `code-review` <-> `requesting-code-review`, `research` <-> `deep-research`, and `security-audit` <-> `security-review`.
- Added `macos-latest` to the GitHub Actions CI matrix (`ubuntu-latest`, `macos-latest`, `windows-latest` x Python `3.11–3.13`).

### Removed
- Removed the 157-byte Claude-only alias stub `grill-me` (replaced cleanly by `grilling` and `grill-with-docs`).

## [1.0.0] - 2026-12-03

### Added
- Zero-dependency Python 3.11–3.13 `workbench_core` engine under `src/workbench_core/`.
- Deterministic Skills & compact catalog (`skills_catalog_compact.json` < 25 KB alongside SHA-256 `skills_index.json`) plus planning/execution lane mutex rules (`conflicts_with`).
- Clean OSS layout abstraction (`layout.py`) supporting project scaffolding (`templates/`, `workspaces/`), SHA-256 skill validation, and 4-surface enforcement (`config/harness_surfaces.json`).
- Unified ACI verification gate (`verify-core`: `lint -> validate -> doctor -> unittest`).
- Zero-token diagnostics (`doctor`) with external CLI failure classification and QA fallback chain.
- 3 original MIT core skills (`workbench-router`, `qa-funnel`, `release-hygiene`) plus 64 curated permissive third-party skills across 7 upstream repositories.
- Stdlib-only `skills-sync` CLI for optional external packs into git-ignored `skills/local_catalog/`.
- GitHub Actions CI matrix across `ubuntu-latest` and `windows-latest` on Python 3.11, 3.12, and 3.13.

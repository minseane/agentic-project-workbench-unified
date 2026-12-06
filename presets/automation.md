# PDP: `automation` (`v1.0.0`)

> **Reusable Process Definition Package (`PDP`)** for scheduled jobs, event-driven runners, ETL pipelines, and headless operational workflows under **Agentic Project Workbench Unified (`APWU`)**.
> Pin in `_project/pdp.json` (`pdp_id: "automation"`, `version: "1.0.0"`). Production job runtimes keep **zero runtime dependency** on APWU or paid external CLIs.

---

## 1. Ownership, Boundaries (`3-Layer Separation`) & Layer-2 Artifacts

- **Layer 1 — Structural Template (`automation`):** Owns workspace directories (`_project/`, `tasks/`, `state/`, `work/staging/`), `PROJECT.json` (schema v1), `harness_surfaces.json`, `research/00_onboarding_recon.md`, `_project/state.md`, and `_project/registers/*.md`.
- **Layer 2 — This `PDP`:** Owns the `PDL-5W` automation lifecycle, zero-write dry-run and idempotency gates, `Tier 1/2/3` delegation rules, and safety invariants (`pdp_id: "automation"`, `version: "1.0.0"`).
- **Layer 3 — Project-Local Overlay:** Owns job contracts, scheduler unit/XML definitions, replay fixtures, runtime environment bindings (secrets outside repo), and operator runbooks without silent upstream overwrite.
- **Branch Pinning & 2-Way Preview:** Pin `pdp_id`, `pdp_version`, `pdp_sha256`, and `local_overlay_paths` in `_project/pdp.json`; preview upstream diffs and preserve `local_overlay_paths` before applying updates.
- **Unified Gate Sequence:** `Onboarding Gate 1` -> `Onboarding Gate 2` (`project ready --approve-gate2`) -> `W1 Recon Closeout` -> `W2 Plan Lock` (`project lock-plan`, Mandatory Plan Red-Team Gate + `1-vs-2` Plan Wave) -> `W3`..`W5`.
- **Runtime & Surface Invariants:** Final runners never import APWU; `LOCKED` replay tests (`qa/replay_matrix.csv`, `tests/**`) are never relaxed to pass QA; credentials never enter repo files or checkpoints.

### Layer-2 Workspace Artifact Contract

| Path | Purpose | Owner | Stage | Surface | Acceptance |
|---|---|---|---|---|---|
| `automation/job_contract.md` | Triggers, inputs/outputs, idempotency key, SLA, retry/backoff, and blast-radius bounds | Main Orchestrator | `W1–W2` | `DATA` | Unambiguous schedule, timeout, secret, and egress bounds approved before `W2 Plan Lock` |
| `automation/dry_run_plan.md` | Zero-write `--dry-run` simulation spec, diff preview format, and rollback steps | Main Orchestrator | `W2` | `DATA` | Proves `0` external mutations and deterministic planned diff prior to live `W3` run |
| `qa/replay_matrix.csv` | Replay, backfill, duplicate-trigger, crash-recovery, and clock-skew test matrix | QA / Executor | `W2–W4` | `LOCKED` / `DATA` | `100%` deterministic pass across idempotency, partial-failure, and stale-lock recovery without duplicate side effects |
| `automation/runbook.md` | Scheduler install (`Task Scheduler`/`cron`/`systemd`), alerts, secrets wiring, recovery | Integrator | `W3–W4` | `DATA` / `MUTABLE` | Verified operator commands matching actual CLI flags, exit codes, and alert hooks |
| `docs/user-guide.md` | Operator configuration reference, environment variables, backfill & troubleshooting guide | Main Orchestrator | `W4–W5` | `DATA` | Matches live CLI flags, scheduler triggers, and error codes (`docs-sync-audit` clean) |
| `README.md` | Human-first project showcase (problem, quick start, schedule overview, safe `--dry-run`) | Main Orchestrator | `W4–W5` | `DATA` | Zero internal trackers or session telemetry; concise external quick start verified |
| `CHANGELOG.md` | Human-readable versioned release notes (`[Unreleased]` / `[x.y.z]`) & breaking changes | Main Orchestrator | `W4–W5` | `DATA` | Every released scheduler, connector, or CLI behavior change documented accurately |

---

## 2. Typical 5-Axis Sizing & Unassumable Domain Questions (`[FACTUAL INTAKE]`)

Score all 5 axes (`Scope/Volume`, `Domain Clarity`, `Coupling/Concurrency`, `Blast Radius`, `QA Cost` at `0 | 1 | 2`; `?` -> `[min..max]` band) and **re-size** at three checkpoints: (1) `/new`, (2) `W1 Recon Closeout`, and (3) `W2 Plan Lock`.

| Size | Score | Typical Automation Profile | Advisory Waves / Sessions (Post-Onboarding) |
|---|---:|---|---|
| **`S`** | `0–2` | Single local `cron`/`Task Scheduler` script with reversible local outputs | `1` Wave / `1` Session (`0` parallel) |
| **`M`** | `3–5` | Multi-step ETL/sync (`DuckDB`/`Polars`), SQLite idempotency lock, structured retries | `2–3` Waves / `1–2` Sessions (`0–1` parallel) |
| **`L / XL`** | `6–10` | Cross-OS schedulers, external webhooks/Workspace sinks, backfill/replay, multi-sink state | `4–8+` Waves / `2–6` Sessions (`0–3` disjoint parallel) |

- **Semantic Dependency Barrier:** Uncoupled extractors or formatters may research or stage in parallel, but modules sharing an unsettled idempotency key, SQLite lock schema, or sink mutation contract MUST reconcile before `W2 Plan Lock`.
- **Unassumable `[FACTUAL INTAKE]` Questions (NEVER invent `[Recommended Default]` for missing real-world facts; log `OPEN` and state the blocked step):**
  1. **Trigger Cadence & Target OS:** Exact cron/event cadence, timezone/DST rules, host OS (`Windows Task Scheduler`/`schtasks` vs `Linux cron`/`systemd` timers), and service-account privileges.
  2. **Idempotency Key & Window:** Business/natural deduplication key (e.g., `(source_id, window_ts, payload_sha256)`) and retention TTL so overlapping runs or retries never double-apply.
  3. **Retry, Backoff & Alerting:** Max retry count, exponential backoff + jitter, dead-letter queue location, and operator alert sink (exit code, webhook, email, or log monitor).
  4. **Credential Vault & Runtime Scope:** Runtime secret source (OS Credential Manager, external `.env`, cloud secret vault) — strictly excluded from repo files, checkpoints, and Web-AI packs.
  5. **Destructive vs Dry-Run Side Effects:** Which external operations (API `POST`/`PUT`/`DELETE`, file overwrites, outbound emails, DB upserts) are irreversible vs safely simulated under `--dry-run`.

---

## 3. `PDL-5W` Lifecycle, `Tier 1/2/3` Delegation & Mandatory Plan Red-Team Gate

| Stage | Focus | Required Evidence & Gate |
|---|---|---|
| **`W1` Discovery & Contract** | Inventory upstream sources, sink schemas, rate limits, failure modes, OS scheduler limits, and non-ADE tools (`research/00_onboarding_recon.md`, `automation/job_contract.md`). | Contract `A–D` -> `Onboarding Gate 1` -> `Onboarding Gate 2` (`project ready --approve-gate2`) -> **`W1 Recon Closeout`**. |
| **`W2` Architecture & Plan Lock** | Design state machine, SQLite idempotency lock, `--dry-run` plan (`automation/dry_run_plan.md`), `qa/replay_matrix.csv`, and `tasks/WORK.json` (`Tier 1/2/3` paths). Pass **Mandatory Plan Red-Team Gate** before showing Plan v1; branch via **`1-vs-2` Plan Wave** when needed. | Plan Review Receipt + locked `plan_v1`/`plan_v2` SHA -> **`W2 Plan Lock`** (`project lock-plan`). |
| **`W3` Build, Dry-Run & Integration** | Main Orchestrator builds `Tier 1` idempotency/lock/egress spine; delegate disjoint `Tier 2`/`3` tasks in `work/staging/<task_id>/`. Prove **zero-write `--dry-run`** on sample inputs BEFORE any live run. | Passing unit + zero-write dry-run proof + hash-bound `FileEvidence` -> **`TaskStore.integrate()`**. |
| **`W4` Replay QA & Release** | Run Tier 0 checks (`lint`, `unittest`, `--dry-run` invariance), execute `qa/replay_matrix.csv` (duplicate triggers, mid-run crash, backfill, timeouts), and run Tier 1/2 blind QA + `docs-sync-audit`. | Clean `replay_matrix.csv`, `QA_RECEIPT`, and synced `automation/runbook.md`, `README.md`, `CHANGELOG.md`. |
| **`W5` Operations & Evolution** | Triage schedule drift, API changes, and backfills via the **6-Step `W5` Mini-Loop**; keep `LOCKED` replay tests immutable and ship `v1 -> v2` upgrades via new tasks. | Updated `_project/registers/` (`lessons.md`, `changes.md`), `_project/state.md`, and `CSE` log. |

### Plan Red-Team Gate, Dry-Run Proof, Delegation & Idea Filter

- **Mandatory Plan Red-Team Gate & `1-vs-2` Plan Wave:**
  - Before presenting Plan v1 at `W2`, strip author rationale from the draft (`draft_sha256`) and dispatch an independent read-only Critic (`steelman-then-break`) targeting concurrency races, secret boundaries, retry storms, and rollback gaps.
  - Repair verified flaws, delta-audit altered seams, and write a Plan Review Receipt (`plan_v1_sha256`). If no valid Critic runs, `W2 Plan Lock` remains **`BLOCKED`**.
  - **1 Plan Wave:** User approves `plan_v1_sha256` with no structural defect -> `W2 Plan Lock`. **2 Plan Waves (`Plan Wave 2: Re-Plan & Lock`):** Triggered whenever user or Critic/Web-AI alters architecture, locks, or connectors — never push plan redesign into `W3`.
- **Zero-Write `--dry-run`, Idempotency & Replay Rules:**
  - Every mutating runner MUST support `--dry-run` executing **0** external writes, **0** DB/API mutations, and printing deterministic planned actions + record counts.
  - Backfills and replays MUST enforce zero duplicate side effects and clean mid-run recovery via `qa/replay_matrix.csv` — either via SQLite (`WAL` + `UNIQUE(idempotency_key)` + lease TTL/heartbeat) or an equivalent native transactional uniqueness/lock guard in the target system — before `TaskStore.integrate()` promotion.
- **`Tier 1/2/3` Criticality & Universal 3-Mode Multi-ADE Delegation:**
  - **`Tier 1 (CRITICAL_CORE)`:** Idempotency locks, lease/heartbeat recovery, secret-redaction guards, destructive-write sinks, and `TaskStore.integrate()` — Main Orchestrator authors and line-reviews (workers run blind read-only audits only).
  - **`Tier 2 (STANDARD_MODULE)`:** Disjoint source readers, `DuckDB`/`Polars` transforms, scheduler templates, and alert formatters — delegate via Native Subagents (`Mode A`), staging-scoped CLIs (`Mode B`), or `Outbound / Return` sessions (`Mode C`).
  - **`Tier 3 (SUPPORT / TEST / DOCS)`:** Replay CSV fixtures, failure-injection tests, and doc drafts (`3–5` active workers max per wave; workers NEVER spawn sub-workers).
- **`CANDIDATE_IDEAS` 3-Gate Filter (`I1–I3`):** Non-build workers separate `CANDIDATE_IDEAS (Max 1–3)` from `VERIFIED_FACTS` with `PROPOSAL_ONLY` (`0` auto-scope) status. Main Orchestrator filters via:
  - **`Gate I1` (Goal Alignment & Real Pain):** Reject speculative features; accept only ideas tied to an observed defect, race, or operational pain.
  - **`Gate I2` (Proportionality & Anti-Bloat):** Value MUST outweigh added dependencies, runtime risk, and QA cost for the project's `Size`.
  - **`Gate I3` (Stage Fit & Isolation):** Classify `FOLD_LOCAL | SURFACE_FOR_DECISION | PARK_FOR_W5 | DISCARD`, surfacing at most `1–2` survivors at a Stop.

---

## 4. ADE + Non-ADE Domain Tools, Web-AI & Data-Egress Lock

- **3-State Tool Verification (`DOCUMENTED_FIT -> INSTALLED_LOCALLY -> SMOKE_TESTED_ON_SAMPLE`):** Never assume a scheduler, CLI, or connector works from docs alone. Probe local CLIs read-only (`sync-capabilities --dry-run --include-utilities`), then smoke-test every required tool on synthetic sample data inside `work/staging/` before `W3` reliance.

| Category | Recommended Tools / Connectors | Verification & Gate Requirement | Primary Stages |
|---|---|---|---|
| **OS Schedulers & Base CLIs** | `Task Scheduler` / `schtasks` (Windows), `cron` / `systemd` timers (Linux), `python`, `uv`, `gh`, `ffmpeg`, `pandoc` | `INSTALLED_LOCALLY` + `SMOKE_TESTED_ON_SAMPLE` (non-destructive trigger/flag test) | `W1–W4` |
| **Local Analytics & Locking** | `DuckDB`, `Polars`, **SQLite idempotency locks** (`WAL` + `UNIQUE(idempotency_key)` + lease TTL) | `SMOKE_TESTED_ON_SAMPLE` proving concurrent-run exclusion & stale-lock recovery | `W2–W4` |
| **Bundled APWU Skills** | `autonomous-agent-harness`, `plan-orchestrate`, `poka-yoke`, `verification-before-completion`, `docs-sync-audit` | Route via Skill Router (`route` -> `load`); apply `poka-yoke` on destructive seams | `W1–W5` |
| **External Connectors (Opt-In)** | Google Workspace (`gdrive`, `gsheets`, `gmail`, `gcalendar`), outbound webhooks/APIs | **Dual Group `D` Data-Egress Gate** + verified **zero-write `--dry-run` proof** before live run | `W1`, `W3–W4` |

### Dual Data-Egress Lock & Optional Web-AI Audit

- **Dual Fail-Closed Group `D` `Data-Egress` Gate:** Any outbound API/webhook/Workspace sync or Web-AI upload requires BOTH `"external_data_egress" not in contract.forbidden_side_effects` AND explicit `contract.approval_gates.get("data_egress") == "APPROVED"` bound to `target`, `purpose`, `file allowlist`, `manifest_sha256`, and expiry.
- **Zero-Secret Checkpoints & Logs:** Strip tokens, passwords, and signed URLs from structured logs, SQLite lock tables, `CheckpointStore` entries, and `QA_RECEIPT` outputs.
- **Optional Web-AI Bridge (`pack-context` / `ingest-return`) for `W4` Failure-Mode Audit:**
  - Use optionally in `W1` (OS/API behavior research), `W2` (`1/1` Plan Critique on `L/XL`), or **`W4` failure-mode audit** (race conditions, partial writes, retry storms, silent data loss) with cutoff fallback `NOT_RETURNED_BY_CUTOFF` and `UNTRUSTED_EXTERNAL_RETURN` quarantine.
  - **HARD SECRET BAN:** **NEVER** pack secrets, `.env` files, API keys, OAuth tokens, authenticated webhook URLs, credential dumps, or client PII into `pack-context` bundles (run `pack-context --dry-run` leak scan first).

---

## 5. Dual-Audience Documentation, Human-First README Gate, `CSE` & 6-Step `W5` Mini-Loop

### 3-Surface Doc-Sync Gate

- **Enforced Before `W4` Release & `W5` Upgrades:**
  1. **Surface A — Human Showcase (`README.md`, plus `docs/readme.vi.md` if bilingual):** Written strictly for external users/operators (problem solved, schedule/trigger summary, safe `--dry-run` quick start, essential CLI flags, FAQ). **Anti-Degradation Ban:** NEVER leak internal milestone/wave/QA IDs or dev-session telemetry, and never collapse into a terse stub.
  2. **Surface B — Human Operational Guide (`automation/runbook.md`, `docs/user-guide.md`, `CHANGELOG.md`):** Scheduler install commands, secret-injection steps, backfill/recovery procedures, and `[Unreleased]`/`[x.y.z]` notes updated in the same wave as any CLI/schedule change.
  3. **Surface C — AI Operating Contract (`AGENTS.md`, `CLAUDE.md`):** Concise, schema-accurate agent rules aligned with `harness_surfaces.json` and real CLI behavior.
  - Route **`docs-sync-audit`** during `W4` and `W5` to verify code, schedulers, and all 3 doc surfaces align before closeout.

### CSE Admission Check & 6-Step W5 Mini-Loop

- **`CSE` Admission Check (Before proposing any branch helper/rule for shared reuse):**
  1. Record `Issue` -> `Lesson` -> `Candidate` -> `Approved Work` in `_project/registers/lessons.md`.
  2. Verify `>=1` concrete positive case plus an unseen edge variant without weakening `LOCKED` replay tests.
  3. Propose upstream Core promotion **only** when cross-project value spans `>=2` distinct project types, removes real observed pain without bloat, and passes full tests.
- **6-Step `W5` Mini-Loop:**
  1. **Intake:** Log schedule drift, API change, or backfill request in `_project/state.md`.
  2. **Boundary & Impact:** Trace affected triggers, SQLite lock keys, downstream sinks, and doc surfaces.
  3. **Minimal Fix:** Implement in `MUTABLE` staging (`v1 -> v2` deliverables via new task; never overwrite `INTEGRATED` evidence).
  4. **Regression & QA:** Re-run `--dry-run`, `qa/replay_matrix.csv`, Tier 0/1/2 QA, and `docs-sync-audit`.
  5. **Register & State Sync:** Update `_project/registers/` (`lessons.md`, `changes.md`, `evidence.md`) and `_project/state.md`.
  6. **Release & Handoff:** Update `CHANGELOG.md` / `README.md`, create checkpoint, and report closeout.
- **3-Level `W5` Escalation:** Keep shipped `deliverables/v1` frozen and use `project reopen <id> --mode <micro_fix|mini_loop|sub_w1_recon|sub_w4_audit|full_v2_upgrade>` whenever post-release scope needs Delta Recon, Deep Audit, or a causally locked `v2` upgrade.
- **Closeout Standard:** End every build/QA turn with `DONE / UNTESTED / NEEDS INPUT`, exact commands, exit codes, and observed `--dry-run` / replay counts.

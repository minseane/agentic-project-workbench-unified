# APWU Execution Rhythm (`Session` <-> `Wave` <-> `Stop`, Sizing, Delegation, Bridges & Doc-Sync)

> Thin operational companion for **Agentic Project Workbench Unified (`APWU`)** (`0` new engines, `0` background hooks, `0` Shadow Git).

---

## 1. One-Read Coverage & Anti-Shallow Planning Guard (`0` Extra Re-Reads)
1. **Extract-Once Coverage Checklist:** During single-pass intake/reading of long user inputs or multi-file research packs, extract every clause into a compact checklist tagged `[Mandatory]`, `[Open Question]`, `[Example]`, or `[Out of Scope]`. Cross-check 1-to-1 before replying or locking any plan instead of re-reading full source documents blindly.
2. **Consumer & Blast-Radius Trace:** Before locking any plan, verify 3 concrete questions on paper: (a) which active entry doc/command triggers it (`AGENTS.md`, `<branch>/AGENTS.md`, CLI flag)? (b) which downstream surfaces change (`templates/`, public starter export parity gate, `presets_manifest.json`, tests, `CHANGELOG.md`, `pyproject.toml`, `README.md` / `docs/readme.vi.md` / `docs/user-guide*.md`)? (c) does it overlap or conflict with any existing contract?
3. **Dry-Run Falsification:** Before locking a plan that touches CLIs, gates, or schemas, walk the planned command sequence end-to-end (*"Which real flag, lock, or read/write gate fails first?"*) to catch shallow assumptions early.

---

## 2. Three Operating Units (`Session` <-> `Wave` <-> `Stop`) & Adaptive `/new`
- **`Session`:** One isolated IDE/CLI chat context window (handed off via disk `checkpoint` when context reaches `~60–70%` or quota narrows). A `PDL-5W` stage (`W1`–`W5`) can fit in one `Session`, span multiple `Session`s, or share one `Session` for small tasks.
- **`Wave`:** One logical execution stage inside a `Session` — from launch through bounded subagents/CLIs and **all back-and-forth review, `grilling`, and micro-refinements at the `Stop`** until confirmed.
- **`Stop` (Turn Output Intents):** Apply the 7-Intent taxonomy (`[INFO & GUIDANCE]`, `[FACTUAL INTAKE]` exempt from `[Recommended Default]`, `[PROACTIVE PROPOSAL]`, `[DECISION GRILL]` with `Before/After` + `[Recommended Default]`, `[GATE APPROVAL]`, `[OUTBOUND / RETURN PROMPT]`, `[CONTINUE TRIGGER]`). Never dump raw internal checklists or telemetry.
- **Unified Gate Sequence:** `Onboarding Gate 1` (`gate1_bootstrap`) -> `Onboarding Gate 2` (`project ready --approve-gate2`) -> `W1 Recon Closeout` -> `W2 Plan Lock` (`project lock-plan`, before `W3` build).
- **Onboarding -> `W1` Handoff & `W1..W5` `JOB` Scope:** Only when closing as `READY` or `READY_WITH_LIMITATIONS` (`project ready` / `--check-ready` PASS, never on `BLOCKED`) + initial checkpoint, tell the user where they stand (`READY -> W1` or active adopted stage for `RECONFIGURE_EXISTING`), what comes next, and offer a ready-to-paste fresh-session prompt. Include `<branch>/_project` and `<branch>/state` in `allowed_writes` on every `W1..W5` `JOB`.

---

## 3. 5-Axis Work Sizing, Re-Sizing (`/new -> W1 -> W2`) & Semantic Barriers
Score each axis `0 | 1 | 2` (`?` unknown -> `[min..max]` band): (1) **Scope & Volume** (`0`=1–2 files, `1`=1 module/medium docs, `2`=multi-module or 50–100+ files), (2) **Requirement Clarity** (`0`=crisp spec, `1`=local assumptions, `2`=unsettled rules needing `Feasibility Probe`), (3) **Coupling & Semantic Dependencies** (`0`=independent, `1`=1 seam, `2`=cross-stage or shared unsettled domain rule), (4) **Blast Radius** (`0`=reversible leaf, `1`=checkpoint+tests, `2`=core contract/security/gates), (5) **Verification Cost** (`0`=1 check, `1`=multi-OS/path, `2`=multi-tier blind QA + pilot).
- **Advisory Schedule (Flexible — never a rigid failure if real dependencies require re-waving):**
  - **`S` (`0–2` pts, `Quick`):** `1` post-onboarding Wave, `1` main session, `0` parallel tracks.
  - **`M` (`3–5` pts, `Fast`/`Full`):** `2–3` Waves, `1–2` main sessions, `0–1` parallel tracks.
  - **`L` (`6–8` pts, `Full`):** `4–6` Waves, `2–4` main sessions, `0–2` parallel tracks.
  - **`XL` (`9–10` pts, `Full`):** `6–10+` Waves, `3–6+` main sessions, `0–3+` parallel tracks (multi-session `W1` & `W2` expected).
- **3 Re-Sizing Checkpoints & Semantic Dependency Barrier:** Re-score at **`/new` (Gate 1)**, **`W1 Recon Closeout`** (using **per-source range index** for 100+ files instead of one coarse per-file label -> lock the **`W2` Wave/Session map**), and **`W2 Plan Lock`** (lock the **`W3–W5` schedule** with `order, owner, tier, stop, checkpoint`). Two disjoint staging paths sharing an unsettled domain rule MAY run parallel research, but **design lock MUST wait for Main Orchestrator reconciliation**.

---

## 4. File Criticality (`Tier 1/2/3`), 3-Mode Multi-ADE Delegation & Controlled Ideation
- **`Tier 1 — CRITICAL_CORE`:** Gate/auth/data-egress, hash-chains, shared schemas, final integration — authored, reviewed line-by-line, and integrated by Main Orchestrator.
- **`Tier 2 — STANDARD_MODULE`:** Isolated modules/adapters/CLI/presets on disjoint `work/staging/<task_id>/` — delegated to Executors, `inherit` subagents, or authorized CLIs under `JOB` scope, then verified & integrated.
- **`Tier 3 — SUPPORT / RESEARCH / TEST / DOCS`:** Scouting, 100+ doc reading batches, tests, fixtures, docs — default parallel fan-out (`3–5` active workers max; workers never spawn sub-workers) + deterministic Python scripts.
- **Universal 3-Mode Multi-ADE Delegation & Effort Policy:**
  - **Single-Agent First & Tier 3 Self-Contained Micro-Brief Diet:** Keep sequential or `< 3` tightly coupled edits inline in 1 agent; when fanning out disjoint `Tier 3` slices, pass only target excerpts + acceptance criteria (`0` full `AGENTS.md` / history dump).
  - **Pass-by-Reference Subagent Return Cap (`<= 15–20` lines):** Workers write detailed outputs/findings to allowed staging/QA files and return only `{status, paths, sha256, 3–5 bullet summary}` (`<= 15–20L`) instead of pasting full transcripts into parent context.
  - **Subsystem Merge-Order Guard:** Integrator promotes multi-slice `W3` outputs in topological `Foundation/Schema -> Engine -> CLI/Adapters -> Docs/Tests` order (`integration_order`), running Tier 0 checks at seams.
  - **Mode A (Native Subagents):** `Static Top -> Dynamic Bottom` briefs on disjoint paths (`inherit` when split mode OFF or complex design; `high` default for weaker workers, `xhigh` allowed when supported).
  - **Mode B (External CLIs):** Read-only for `W1`/`W4` and staging-scoped for `W3` (`high`/`xhigh` when supported, omitted cleanly when unsupported; Group `D` Data-Egress gate when cloud transmission exceeds authorized runtime baselines).
  - **Mode C (Single-Agent / Custom ADE Fallback):** Sequential Waves + user-opened parallel sessions (`[OUTBOUND / RETURN PROMPT]`, supporting both `work/staging/` write tasks and `zero-diff` read-only tracks).
- **Mandatory 4-Step Interrupted-Dispatch Reconciliation:** When the Main Orchestrator is interrupted while background subagents or external CLIs are running, before resuming it MUST: (1) check live process/task status first to prevent duplicate spawning; (2) reconcile output files and `rc == 0` receipts on disk against expected slices; (3) re-dispatch **only** slices verified as `INTERRUPTED_INCOMPLETE` (never silently skip missing slices or declare `PASS`); and (4) clean partial/unverified `work/staging/` leftovers before re-dispatching.
- **`W1..W5` Main Orchestrator Playbook:** `W1` decomposes taxonomy, fans out parallel research/CLIs/`nlm`/Web-AI, and verifies contradictions -> `W2` designs core contracts, runs Plan Red-Team Gate, and locks `W2 Plan Lock` (`1-vs-2` Plan Wave) -> `W3` checks locked plan SHA, builds `Tier 1`, dispatches `Tier 2/3` staging `WORK_ORDER`s, runs `TaskStore.integrate()` -> `W4` runs Tier 0 + blind QA + doc/citation audit (`Fix-Loop Cap = 2`) -> `W5` runs **3-Level Maintenance & Causal Nested Regression** while keeping `deliverables/v1` frozen: **(L1) `Micro-Fix`** (obvious single-leaf edit -> Tier 0 verify -> `DONE`, `0` ceremony); **(L2) `W5 Mini-Loop`** (`Size S/M`, `Mini 1->4` + `CSE` -> bump PATCH on the current release line); **(L3) `Nested Regression`** (`Size L/XL`, `project reopen <id> --mode <sub_w1_recon|sub_w4_audit|full_v2_upgrade>`): standalone `Sub-W1` Delta Recon (`research/` only) and standalone `Sub-W4` Deep Audit (`qa/`/`reports/` only) may run directly from `W5`, whereas `full_v2_upgrade` enforces causal locking (`Sub-W1` non-empty delta recon -> fresh `Sub-W2` `project lock-plan` -> `Sub-W3` staging build -> `Sub-W4` QA -> `deliverables/v2`, never overwriting `deliverables/v1`).
- **Controlled Subagent / CLI / Web-AI Ideation (`CANDIDATE_IDEAS` 3-Gate Filter):**
  - Workers separate `VERIFIED_FACTS` from **`CANDIDATE_IDEAS (Max 1–3)`** (`PROPOSAL_ONLY`, zero auto-scope; `W3` build workers never freelance outside `WORK_ORDER`), recording per idea: **`evidence | mechanic | payoff_vs_cost | blast_radius | target_stage`**.
  - Main Orchestrator filters every idea through **`Gate I1` (Goal Alignment & Real Pain)** -> **`Gate I2` (Proportionality & Anti-Bloat)** -> **`Gate I3` (`FOLD_LOCAL` | `SURFACE_FOR_DECISION` | `PARK_FOR_W5` | `DISCARD`)**, surfacing at most `1–2` verified survivors at the scheduled `Stop`.

---

## 5. Mandatory Internal Plan Red-Team Gate (`1-vs-2` Plan Wave), Web-AI & `nlm` Bridges
- **Mandatory Plan Red-Team Gate (`/new` Size `L/XL` conceptual critic pre-Gate 1 & CLI `project lock-plan` at every `W2 Plan Lock`):** Before presenting Plan v1 to the user, strip author rationales, run a read-only Blind Critic (`steelman-then-break`), and fix structural defects. At `W2 Plan Lock` (once the branch & `JOB` exist), re-check altered seams and record `project lock-plan` (`_project/plan_lock.json`). **`1-Wave` vs `2-Wave` Plan Branching:** clean user sign-off locks `plan_v1_sha256` (`1` wave); any user scope/architecture change or verified structural flaw triggers **Plan Wave 2** re-critique and re-lock BEFORE `W3` Build (`W3_BUILD`/`BUILD_W3` JOBs and `--require-plan-lock` fail closed on missing/drifted `plan_lock.json`).
- **Optional Big-3 Web-AI Bridge (`chatgpt_web`, `claude_web`, `gemini_web`, pure opt-in):**
  - **Dual Fail-Closed Group `D` Lock:** `pack-context` requires BOTH `"external_data_egress" not in forbidden_side_effects` AND `approval_gates.data_egress == "APPROVED"` (bound to `manifest_sha256`, target provider, purpose, expiry; `ZIP_STORED <= 20 MB`, leak-scanned, `0` network calls).
  - **3-Line Kickoff + Bounded Convergence:** Launch `1–3` **disjoint** tracks (never duplicate identical reviews) using `fixed_turns` (`1/1`) or `bounded_auto` (`min_turns = 2`, `hard_cap_turns = 4–5`, stop early once `< 10%` new decision-changing IDs remain **AND** no critical question with an actionable verification step stays open; reaching `hard_cap_turns` emits `OPEN_UNRESOLVED`; emit `PLAN_NEXT` + `EXECUTE_PROMPT_NEXT` per unfinished turn, and 1 flat `.zip` `<= 5 MB` or merged `RETURN_<track>.md` at convergence). Ingest locally via `ingest-return` (`UNTRUSTED_EXTERNAL_RETURN` data-only quarantine) before explicit Cutoff (`W1 Recon Closeout`, `W2 Plan Lock`, `W4` release sign-off; `/new` late returns fold into `W1` and `W5` late returns feed next cycle backlog).
- **Programmatic `nlm` Lifecycle Playbook (Opt-in + Group `D` + `nlm source list` idempotency check before retries + receipt `{notebook_id, source_sha256 -> source_id, ready_status, query_notes, locators}`):** `/new` post-Gate-1 corpus overview (`nlm notebook create`, `nlm source add --file ... --wait`, `nlm mindmap/report/data-table create`), `W1` 50–300 source grounded RAG with exact `source_id` citation locators (`nlm notebook query`, `nlm cross query`, `nlm research start`), `W2` Spec-to-Source omission check, `W4` citation/compliance claim audit (NEVER use `nlm` for code concurrency/security QA).

---

## 6. Mid-Project & Mid-Wave User Input Triage (`4-Axis Protocol`, `/new` & `W1..W5`)
*(Applies whenever a user drops scattered ideas mid-Wave, reports multiple bugs, or delivers a large multi-topic burst during `/new` or across `W1..W5` — preventing both shallow ad-hoc patching and rigid stalls. **Pre-Gate-1 Guard:** Before `Onboarding Gate 1`, keep all triage tables, updated proposals, and deferred items in chat/`OPEN` with `0` disk writes; `changes.md`, `WORK.json`, and `project lock-plan` apply strictly after Gate 1/2 once the workspace and `JOB` exist.)*
1. **Safe Mid-Wave Isolation & `Extract-Once` Decomposition:** Finish or isolate the active atomic file/staging write first (never leave partial/half-promoted state); parse the entire message once into numbered atomic items tagged `[LOCKED_DECISION | DIAGNOSTIC_SIGNAL | UPGRADE_IDEA | QUESTION]`.
2. **4-Axis Triage Matrix (NOT just Impact + Effort):** Score every item on 4 axes:
   - **(1) Impact & Goal Value:** `High | Med | Low`.
   - **(2) Workload & Blast Radius:** `S / M / L / XL` + `Tier 1 / 2 / 3` + affected docs/tests (`Surface A/B/C`).
   - **(3) Rework / Coupling Risk If Deferred:** `Breaks In-Flight Work` *(must handle now)* | `Partial Rework Later` | `Cleanly Decoupled` *(safe to defer cleanly)*.
   - **(4) Research & Verification Depth Needed:** `Clear Ready` | `Repo/Doc Verify` *(check code/specs first)* | `Deep Recon` *(Leaf-to-Tree systemic trace, `Feasibility Probe`, or optional Web-AI/`nlm`)* — **never rush deep unknowns as shallow inline guesses**.
3. **Deterministic Precedence & Routing (`Critical Blocker Override / Re-Wave > Inline In-Session > Parallel Session > Deferred W5 Backlog` — applies unconditionally for `1` item or `>= 3` items):**
   - **High Rework Risk (`Breaks In-Flight Work`), Security/Contract Break, OR Alters Locked `W2` Scope/Architecture (`M/L/XL`, `Tier 1`)** -> **`Critical Blocker Override` / `Re-Wave & Plan Wave 2`** (halt conflicting `W3` promotion, run required recon/systemic trace, update design/spec; pre-Gate-1 updates stay in chat, while `W2+` runs Plan Red-Team critic on altered seams and re-locks `project lock-plan` before resuming build).
   - **`S` + Clear + Leaf (`Tier 2/3`) without Breaking In-Flight Work** -> **`Inline In-Session`** (fold into current Wave, run Tier 0 verify).
   - **Disjoint Research/Docs/QA Track** -> **`Separate Parallel Session`** (`[OUTBOUND / RETURN PROMPT]`).
   - **Valuable & Cleanly Decoupled** -> **`Separate Deferred / W5 Backlog`** (keep in chat/`OPEN` pre-Gate-1, or log in `<branch>/_project/registers/changes.md` / `tasks/WORK.json` post-Gate-1 so nothing is silently dropped). When a hybrid mid-project task needs a formula from another preset (e.g., `automation:dry_run_idempotency` or `research:claim_audit`), attach a **Task-Scoped Atomic Mixin** (`<= 2` mixins, released when that task closes) rather than merging two full presets.
4. **Structured Burst Gate (`>= 3` items):** Present ONE compact triage table (`Item | Type | 4-Axis Score | Route | Reason`) with concrete `Before/After` and `[Recommended Default]`, execute in strict priority order (`Blockers/Systemic` -> `Inline Quick Wins` -> `Re-Plan / Next Wave` -> `Deferred W5`), and confirm 1-to-1 coverage at closeout.

---

## 7. Five Adaptation Paths, `KV-Cache`, Zero-Bloat `REJECT` & 3-Surface Doc-Sync Gate
- **Five Dynamic Adaptation Paths:** `Inline In-Session / Re-Wave` | `Expand Plan / Add Session` | `Separate Parallel Session` | `Separate Deferred / After Current Session` | `Critical Blocker Override`.
- **`KV-Cache` Discipline (`Static Top -> Dynamic Bottom`):** Put fixed role briefs and sorted invariants at the top; put mutable `task_id` / file lists at the bottom.
- **Five Zero-Bloat Refinements:** `Feasibility Probe` (`VIABLE` | `NOT-VIABLE` | `BLOCKED_MISSING_SOURCE`), `Quick / Fast / Full` lanes on the same harness, `Compact Project Map` (`[EXISTING]`/`[PLANNED_TO_CREATE]`/`[NEEDS_VERIFY]`/`[OUT_OF_SCOPE]`, separating `EXTRACTED` AST/file-verified links from `INFERRED` links, preserving `# WHY:` invariant anchors on non-obvious seams, and excluding `tests/` & hub noise), `Tried & Failed Guard` (`Fix-Loop Cap = 2`, `[TRIED & FAILED]`), and `[Recommended Default]` on `[DECISION GRILL]` stops.
- **Post-Compaction State & Cold-Boundary Hygiene:** After context compaction or cold-cache resume (`> 45–60m` `_project/state.md` idle `mtime`), re-read `_project/state.md` + `_project/plan_lock.json` (`verify_plan_lock`) before any `W3` write; at `W5` closeout, surface at most 1 cold-boundary `evolution-status` reminder (`docs/evolution-radar.md`) when `DUE`.
- **3-Surface Dual-Audience Documentation Sync & Human-First README Gate (Applies to APWU & all PDP projects):**
  1. **Surface A (Human GitHub Showcase — `README.md` / `docs/readme.vi.md`):** External user value, features, `<60s` Quick Start, presets, CLI summary, FAQ (`140..360L` in Public APWU, `0` internal trackers like `Cycle 01/02`, `Wave`, `Q01`, `QA_RECEIPT`).
  2. **Surface B (Human User Guide — `docs/user-guide*.md`, `CHANGELOG.md`):** Operational recipes, CLI flags, troubleshooting, release history updated in the same wave.
  3. **Surface C (AI Operating Contract — `AGENTS.md`, `CLAUDE.md`, `docs/architecture.md`, `docs/new-onboarding.md`, projections):** Schema-accurate rules + LF SHA-256 sync + `docs-sync-audit` in `W4`/`W5`.
- **Target Platform & Two-Way Exchange Playbook (`docs/publishing/INDEX.md`):** Research real shipping surfaces early in `W1` (GitHub, Web/SaaS, Mobile Stores, Desktop/CLI, Scientific, Enterprise) and maintain bidirectional `main <-> Users` upgrades (`workspaces/`, `*.local.json`, `_project/pdp.json` preview) + `CSE -> PR` intake in `W5`.
- **Explicit Anti-Bloat `REJECT` List:** Stop-skipping Autopilot modes, 10-cycle blind repair loops, silent AI plan rewrites, background post-edit hooks, rigid 15-agent rosters, or Shadow Git stores.

# PDP: `software-tool` (`v1.2.1`)

> **Reusable Process Definition Package (`PDP`)** for CLIs, developer libraries, and standalone engineering utilities under **ArborGraft** *(formerly `APWU`)*.
> Pin this preset in `_project/pdp.json` (`pdp_id: "software-tool"`, `version: "1.2.1"`) and keep implementation, tests, and release artifacts isolated inside the branch.

---

## 1. Ownership & Boundaries (`3-Layer Separation`) + Layer-2 Artifact Contract
- **Layer 1 — Structural Template (`software-tool`):** Owns branch directories, `PROJECT.json` (schema v1), `harness_surfaces.json` (`LOCKED` / `GOVERNANCE` / `MUTABLE` / `DATA`), `_project/state.md`, and `_project/registers/*.md`.
- **Layer 2 — This `PDP`:** Owns the `PDL-5W` engineering lifecycle, `Tier 1/2/3` delegation, portability/fail-closed invariants, and release doc gates (`pdp_id: "software-tool"`, `version: "1.2.1"`).
- **Layer 3 — Project-Local Overlay:** Owns tool contracts, language runtime configs, test fixtures, and branch surface extensions (e.g., adding `docs/**`, `README.md`, `CHANGELOG.md` to `harness_surfaces.json`) without silent upstream overwrite.
- **Fail-Closed & Portability Invariants:** Validate relative paths, reject symlinks/junctions inside workspaces, wrap Windows `.cmd` invocations via `cmd.exe /d /s /c` with `shell=False` and strict character checks, and sanitize subprocess environments (`NO_STUBS`, zero silent fallbacks).

| Path | Purpose | Owner | Stage | Surface | Acceptance |
|---|---|---|---|---|---|
| `docs/tool_contract.md` | CLI/API inputs, outputs, exit codes, error contracts, and OS portability guarantees | Main Orchestrator | `W1–W2` | `DATA` / `MUTABLE` (`docs/**`) | Zero ambiguous failure modes; negative test cases mapped 1-to-1 |
| `docs/architecture.md` | Module boundaries, dependency budget, security seams, and `Compact Project Map` | Main Orchestrator | `W2` | `DATA` / `MUTABLE` (`docs/**`) | Passes Blind Critic (`steelman-then-break`) and locks at `W2 Plan Lock` |
| `deliverables/release_checks.md` | Release verification ledger recording exact Tier 0/1/2 commands, exit codes, and artifact hashes | Integrator / QA | `W4–W5` | `DATA` (`deliverables/**`) | 100% pass receipts recorded; versioned `v1 -> v2` deliverables immutable |
| `CHANGELOG.md` | Human-readable release history of added features, breaking changes, and bug fixes | Integrator | `W4–W5` | `APPEND_ONLY` / `DATA` | Updated in the same Wave as shipped code; matches tagged release checks |
| `README.md` | Human-first project showcase: problem solved, `<60s` Quick Start, CLI/API examples, FAQ | Integrator | `W4–W5` | `GOVERNANCE` / `EDITABLE` | Passes 3-Surface Doc-Sync Gate (`docs-sync-audit`); zero internal trackers |

---

## 2. Typical 5-Axis Sizing & Unassumable Domain Questions (`[FACTUAL INTAKE]`)
Score each axis `0 | 1 | 2` (`?` unknown -> `[min..max]` band) at **`Onboarding Gate 1`**, **`W1 Recon Closeout`**, and **`W2 Plan Lock`**:

| Axis | `0` (Low) | `1` (Medium) | `2` (High) |
|---|---|---|---|
| 1. **Scope & Volume** | 1–2 files / 1 CLI command | 1 module + unit/CLI tests | Multi-module SDK/CLI + packaging |
| 2. **Requirement Clarity** | Crisp CLI/API contract | Local edge assumptions | Unsettled protocol needing `Feasibility Probe` |
| 3. **Coupling & Semantic Dependencies** | Leaf helper / pure fn | 1 module seam | Cross-module schema / shared wire format |
| 4. **Blast Radius** | Reversible local helper | Checkpoint + regression tests | Security, file I/O, auth, or `LOCKED` surfaces |
| 5. **Verification Cost** | Single `pytest`/unit run | Multi-OS / subprocess matrix | Multi-tier blind QA + external fixture suite |

- **Lane & Volume Mapping (Strict Alignment with Execution Rhythm: `V = A1 + A5`, `R = A2 + A3 + A4`, `R1 -> Quick`, `R2 -> Fast`, `R3` or `Axis 4 == 2 -> Full`; Legacy Total Score `S/M/L/XL` Reported Separately):**
  - **Typical Focused / Medium Tool (`V1..V2 × R1..R2`, `Quick`/`Fast`):** Focused CLI utility or single-package library, `1–3` Waves, `1–2` main sessions, `0–1` parallel tracks (escalate to `Full` only if `R3` or `Axis 4 == 2`).
  - **Typical Multi-Module / Safety-Critical Tool (`V3..V4` or `R3` / `Axis 4 == 2`, `Full` when `R3`):** Multi-command CLI/SDK, multi-OS packaging, security/I/O/confinement paths (`Axis 4 == 2` forces `R3` `Full`), native/container/3D fixtures, `4–10+` Waves, `1–3+` parallel tracks. Enable **Opt-In Milestone Tracking** (`_project/state.md`, 4 compact lines) only when `V3`/`V4` or a user deadline exists.
- **Mandatory `[FACTUAL INTAKE]` (Explicitly EXEMPT from `[Recommended Default]`):** When any real-world fact below is missing, mark `OPEN`, state which step waits on the answer, and NEVER invent defaults:
  1. Target runtime/OS support matrix (`Windows` / `Linux` / `macOS`), language/distribution format (`uv`/`wheel`, `cargo`, `go`, `.NET`), and offline vs network constraints.
  2. Real input/output contracts, sensitive data/credential handling, and backward-compatibility guarantees for existing callers or config files.
  3. Acceptance fixtures, external tool dependencies (`Docker`, `sqlite3`, `Blender`/`FreeCAD` CLI), and release audience (internal script vs public OSS).

---

## 3. `PDL-5W` Lifecycle, `Tier 1/2/3` Delegation & Mandatory Plan Red-Team Gate
- **Unified Gate Sequence:** `Onboarding Gate 1` (`gate1_bootstrap`) -> `Onboarding Gate 2` (`project ready --approve-gate2`) -> `W1 Recon Closeout` -> `W2 Plan Lock` (`project lock-plan`, blocking `W3` until verified).
- **`W1` Discovery & Contract:**
  - Define target users, CLI/API inputs & outputs, failure modes, OS portability, and zero-bloat stdlib-first dependency budget in `docs/tool_contract.md`.
  - Enumerate CLI exit codes, JSON schemas, and negative/edge test cases alongside the contract; run a **`Feasibility Probe`** (`VIABLE` | `NOT-VIABLE` | `BLOCKED_MISSING_SOURCE`) on risky OS, FFI, or packaging assumptions before `W1 Recon Closeout`.
- **`W2` Architecture, Semantic Barrier & Mandatory Plan Red-Team Gate:**
  - Pin `_project/pdp.json` and verify host/tools via `doctor` + `route` -> `load` (on `NO_MATCH`, translate intent to concise English keywords and query compact catalog IDs without weakening thresholds).
  - Build `tasks/WORK.json` DAG and tag `Compact Project Map` (`[EXISTING]` / `[PLANNED_TO_CREATE]` / `[NEEDS_VERIFY]` / `[OUT_OF_SCOPE]`).
  - **Semantic Dependency Barrier:** Parallel `W1`/`W2` spikes on disjoint paths are allowed, but **shared contract/schema lock MUST wait for Main Orchestrator reconciliation**.
  - **Mandatory Plan Red-Team Gate (`V3..V4` or `R3` (incl. `Axis 4 == 2`) at `/new` and every `W2 Plan Lock`):** Before presenting Plan v1, strip author rationales, run a read-only Blind Critic (`steelman-then-break`), fix structural flaws, and record `project lock-plan` (`plan_lock.json`).
  - **`1-vs-2` Plan Wave Branching:** Clean approval locks `plan_v1_sha256` (**Plan Wave 1**); any user scope/architecture change or critical flaw triggers **Plan Wave 2** re-critique and re-lock before `W3`.
- **`W3` Implementation, `Tier 1/2/3` Delegation & `TaskStore.integrate()` (`Static Top -> Dynamic Bottom`):**
  - **`Tier 1` (`CRITICAL_CORE`, Main Orchestrator):** Auth, path confinement, IPC/security gates, shared schemas, and final promotion via `TaskStore.integrate()`.
  - **`Tier 2` (`STANDARD_MODULE`, Executors / `inherit` Subagents):** Isolated CLI subcommands, parsers, and adapters written strictly in `work/staging/<task_id>/` (or approved `src/` under `BUILD` `JOB`) with unit + subprocess + negative tests.
  - **`Tier 3` (`SUPPORT / TEST / DOCS`, Parallel Fan-Out `3–5` max, zero sub-spawning):** Test suites, fixtures, CAD/3D/DB sample generators, and doc updates; record `[TRIED & FAILED]` in `_project/registers/lessons.md` if hitting `Fix-Loop Cap = 2`.
  - **3-Mode Multi-ADE Delegation & Recovery:** Mode A (native subagents on disjoint staging paths), Mode B (read-only external CLIs in `W1`/`W4`, staging-scoped in `W3`), Mode C (sequential Waves + `[OUTBOUND / RETURN PROMPT]`); run `checkpoint create`/`resume` before risky refactors or session handoffs.
- **`CANDIDATE_IDEAS` 3-Gate Filter (`I1–I3`):**
  - `W3` build workers NEVER freelance outside `WORK_ORDER`; workers separate `VERIFIED_FACTS` from `CANDIDATE_IDEAS (Max 1–3)` (`PROPOSAL_ONLY`, zero auto-scope).
  - Main Orchestrator filters each idea through `Gate I1` (Goal Alignment & Real Pain) -> `Gate I2` (Proportionality & Anti-Bloat) -> `Gate I3` (`FOLD_LOCAL` | `SURFACE_FOR_DECISION` | `PARK_FOR_W5` | `DISCARD`), surfacing `<= 2` survivors at a `Stop`.
- **`W4` Assurance & `v1 -> v2` Immutable Deliverables:**
  - Run deterministic Tier 0 gates (`lint` + unit + subprocess + portability tests) first, followed by Tier 1 sweep and surgical Tier 2 blind audit on confinement/security paths (escalating selectively to risk-triggered 2-phase `INDEPENDENT` -> `REDTEAM_CHALLENGE` + primary-evidence adjudication `cap = 2` on `R2/R3` seams).
  - **Adaptive Test & State Efficiency Patterns (Apply by Project Scale & Risk, Zero Bloat):**
    - *Equivalence-First In-Process CLI Testing:* For large CLI suites bottlenecked by repeated process spawns, run bulk command tests in-process after proving `100%` stdout/stderr/exit-code equivalence on a representative matrix, while **always retaining real cold-subprocess smoke tests** for entrypoints, OS locks, crash recovery, and encoding/env boundaries.
    - *`O(1)` Canonical State Digest:* In multi-chunk or long-running pipelines, replace linearly growing per-step pin arrays with a deterministic `O(1)` SHA-256 canonical digest + count/watermark (preserving backward-compatible read support for legacy array states).
  - Record exact commands, exit codes, and artifact hashes in `deliverables/release_checks.md` and `QA_RECEIPT`.
  - For **`v1 -> v2` product evolution**, edit mutable product source under approved `BUILD` `src/` and promote versioned integration deliverables (`deliverables/v1`, `deliverables/v2`) via new tasks through `TaskStore.integrate()` so immutable `INTEGRATED` evidence hashes and historical receipts/checkpoints remain untouched.

---

## 4. ADE + Non-ADE Domain Tools, Bundled Skills & Optional Web-AI Audit
- **CLI vs MCP Selection Rule & Readiness Ladder:**
  1. Prefer **CLI + thin `SKILL.md`** for builds, test runners, packaging, and fixture generation (`4x–32x` context savings vs heavy MCP JSON-RPC schemas).
  2. Verify every build/domain tool across `DOCUMENTED_FIT -> INSTALLED_LOCALLY -> SMOKE_TESTED_ON_SAMPLE` in recon before `W3`.
  3. Use **optional MCP** only when live semantics or remote ops justify schema cost:
     - `github`: remote PRs, issues, or release tag inspections (explicitly gated).
     - `context7`: up-to-date third-party library/SDK API reference lookup.
     - `serena`: symbol-level navigation or refactoring across multi-module repositories.
- **Probe Discipline (`sync-capabilities`):**
  - `sync-capabilities --dry-run --include-utilities` previews local CLIs read-only **without** writing `cli_registry.local.json` or `mcp_registry.local.json`.
  - Pass `--job <PARENT_JOB> --gate <GATE>` without `--dry-run` only when the parent JOB/gate grants writes to both `cli_registry.local.json` and `mcp_registry.local.json`.
- **Bundled ArborGraft Skills (`route` -> `load`):**
  - Core engineering set: `test-driven-development`, `codebase-design`, `cli-creator`, `poka-yoke`, `security-review`.
  - Deep verification, optimization & `Leaf & Tree` closure set: `proptest-praxis` (executable state-machine refinement & bounded exhaustion), `mutation-challenger` (active self-falsification of all-green suites), `root-and-branch` (upslope dataflow & universal sibling closure), and `benchmark-optimization-loop` (bounded single-hypothesis variant optimization).
- **Non-ADE Build, Runtime & Fixture Stack (Project-Optional):**

| Category | Project-Optional Domain Tools | Sample Smoke-Test Expectation |
|---|---|---|
| Python Packaging & QA | `uv`, `build`, `pytest` | Build wheel/sdist in isolated env; run 1 negative subprocess test |
| Native / Systems SDKs | `Cargo` (Rust), `Go` SDK, `.NET` SDK | Compile & run 1 minimal binary `--help` / exit-code check |
| Data & Isolation | `sqlite3`, `Docker`, optional `graphify` (`>= 50`-file repos) | Run 1 deterministic query/container check; for `graphify` enforce `GRAPHIFY_BACKEND=none` + `--code-only`, `GRAPHIFY_QUERY_LOG_DISABLE=1`, output inside `<branch>/work/graphify-out/`, and forbid `graphify install` / hooks |
| CAD / 3D Fixtures | `Blender` CLI, `FreeCAD` CLI | Headless convert/validate 1 sample `.stl`/`.step`/`.blend` fixture |

- **Optional Web-AI `W4` Blind Audit Pack (`pack-context` / `ingest-return`):**
  - Strictly **Opt-In** behind **Dual Group `D` Data-Egress Lock**: `pack-context` fails closed unless BOTH `"external_data_egress" not in forbidden_side_effects` AND `approval_gates.data_egress == "APPROVED"` (bound to `manifest_sha256`, provider, purpose, expiry; `<= 20 MB`, leak-scanned, `0` network calls).
  - **3-Line Kickoff & Bounded Convergence:** Launch `1–3` disjoint review tracks (architecture seam audit, failure-mode matrix, doc-to-CLI drift) using `fixed_turns` (`1/1`) or `bounded_auto` (cap `4–5`, stop when `< 10%` new decision-changing IDs remain).
  - **Quarantine Ingestion:** Ingest external returns locally via `ingest-return` (`UNTRUSTED_EXTERNAL_RETURN` data-only quarantine) before `W4` release sign-off.

---

## 5. Dual-Audience Documentation, Human-First README Gate, `CSE` & 6-Step `W5` Mini-Loop
- **3-Surface Doc-Sync Gate (Route `docs-sync-audit` in `W4`/`W5`):**
  1. **Surface A — Human-First Showcase (`README.md`):** External user value, features, `<60s` install & Quick Start, core CLI/API examples, FAQ — **zero** internal sprint trackers (`Cycle`, `Wave`, `QA_RECEIPT`) or raw prompt dumps.
  2. **Surface B — Human Guide & History (`docs/` user guide, `CHANGELOG.md`):** Full CLI flags, exit codes, troubleshooting, and release history updated in the same Wave as code.
  3. **Surface C — AI Operating Contract (`AGENTS.md`, `docs/architecture.md`, `docs/tool_contract.md`):** Accurate schemas, `4-Surface` boundaries, and verified commands audited via `docs-sync-audit`.
- **Human-First README Release Gate:**
  - Verify a new user can install, run `--help`, and execute one real command from `README.md` alone without reading internal `_project/` files or encountering unresolved placeholders.
  - Confirm zero stale CLI flags, zero private branch leaks, and valid relative doc links across `README.md` and `CHANGELOG.md`.
- **`CSE` Admission Rules:**
  - Log `Issue` -> `Lesson` -> `Candidate` -> `Approved Work` in `_project/registers/lessons.md`.
  - Verify `>= 1` concrete positive case plus an unseen edge variant without relaxing `LOCKED` tests.
  - Escalate upstream to Core **only** when cross-project value spans `>= 2` distinct project types, eliminates real observed pain without bloat, and passes full Core `unittest`.
- **6-Step `W5` Mini-Loop (Regressions, Bugs & `v1 -> v2` Evolution):**
  1. **Intake & Triage:** Classify bug report, regression, or feature request in `_project/registers/lessons.md`.
  2. **Impact & Boundary Check:** Verify `4-Surface` (`LOCKED` / `GOVERNANCE` / `MUTABLE` / `DATA`) and `JOB` scope; never weaken `LOCKED` tests.
  3. **Minimal Surgical Fix:** Implement in `src/` / `work/staging/<task_id>/` without redoing valid product-runtime self-fixes.
  4. **Regression & QA Funnel:** Re-run Tier 0 (`lint` + `pytest`/`unittest`) + Tier 1 + surgical Tier 2 blind audit; promote versioned deliverables via `TaskStore.integrate()`.
  5. **Register & State Sync:** Update `_project/registers/` (`lessons.md`, `changes.md`, `evidence.md`), `CHANGELOG.md`, and `_project/state.md`.
  6. **Release / Handoff:** Close with `DONE / UNTESTED / NEEDS INPUT`, exact commands, exit codes, observed test counts, and `grilling` when open decisions remain.
- **3-Level `W5` Escalation:** Keep shipped `deliverables/v1` frozen and use `project reopen <id> --mode <micro_fix|mini_loop|sub_w1_recon|sub_w4_audit|full_v2_upgrade>` whenever post-release work needs Delta Recon, Deep Audit, or a causally locked `v2` upgrade.

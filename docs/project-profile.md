<!-- GENERATED FROM docs/project-profile.md body_sha256=de147e03a5b2021e45fcd5cfee2027f178e76e23453bc2bb36b77af693fa9a92 -->
# ArborGraft — Official Project Profile & Architectural Identity

> **Official Full Name:** `ArborGraft — The Governed Self-Evolving Universal Agentic Project Workbench` *(formerly Agentic Project Workbench Unified / `APWU`)*
> **Architectural Descriptor:** `Governed Self-Evolving, Domain-Agnostic Agentic Project Workbench`
> **Official Motto:** *"Borrow the best. Build the missing. Prune the excess. Evolve with evidence."*
> **Governance Principle:** `OPTIMAL – EFFECTIVE – PRACTICAL` (`TỐI ƯU – HIỆU QUẢ – THỰC TẾ`) · `Leaf & Tree` · `Zero-Bloat`

Every capability below is labeled explicitly as **`[SHIPPED]`** (implemented and verified in `v1.5.2`), **`[OPT-IN / PROJECT-SCOPED]`** (available on demand without polluting the zero-dependency default), or **`[PLANNED]`** (open future directions, not yet shipped). Nothing unimplemented is claimed as shipped.

---

## 1. Nature & Positioning `[SHIPPED]`
ArborGraft is a unified, domain-agnostic workbench for researching, designing, building, verifying, shipping, maintaining, and evolving real projects with AI coding assistants. It is **not** a chat UI, SaaS platform, or vendor-locked agent runtime:
- **Project** is the center; **Agents** are the execution force; **Harness** is the governance layer; **Standalone Product** is the end goal.
- **Output Ownership (`MIT`):** Everything produced inside a project's `deliverables/` belongs `100%` to the user with zero ArborGraft runtime lock-in, free for closed-source or commercial release.

## 2. Core – Project – Product Hierarchy `[SHIPPED]`
`Workbench Core -> Project Factory -> Structural Template -> Process Definition Package (PDP) -> Project-Local Overlay -> Standalone Product`
- **Workbench Core (`src/workbench_core/`):** Pure Python `3.11–3.15` standard-library engine (`dependencies = []`) providing deterministic routing, hash-bound skill loading, structural linting (`L01–L08`), task/checkpoint orchestration, Web-AI packaging, and Evolution Radar.
- **Project Factory & Structural Templates:** Creates isolated branches across 5 project archetypes (`domain-workflow`, `research`, `software-tool`, `desktop-web-app`, `automation` + `build-project` alias), plus up to `2` task-scoped cross-preset mixins (`--mixin`, Anti-Frankenstein Guard).
- **PDP & Project-Local Overlay:** SHA-256 pinned `PDP` workflows (`presets_manifest.json`) keep reusable engineering discipline cleanly separated from project-local rules, data, and domain artifacts (`3-Layer Separation`).

## 3. `Leaf & Tree` 4-Pillar Governance & `Knowledge–Action Separation` `[SHIPPED]`
1. **Leaf Diagnosis -> Tree Systemic Trace:** Never patch a leaf symptom without tracing upstream root causes and sibling consumers (`root-and-branch`, `change-impact`, `poka-yoke`).
2. **Tree Contracts -> Bounded Leaf Autonomy:** Freeze invariants, interfaces, and approval gates at Tree level (`JOB`, `Gate 1/2`, `W2 Plan Lock`, `Group D Data-Egress`); delegate bounded Leaf slices cleanly inside `work/staging/`.
3. **Knowledge–Action Separation:** Keep read-only epistemic recon, skill catalogs, and diagnostics (`doctor`, `route`, `skill-ablation`, `evolution-diff`) strictly separate from gated state mutations.
4. **Selective 3-Gate Promotion & 4-Axis No-Loss Self-Pruning:** Promote improvements upstream only across `>= 2` project types with observed pain and full tests; prune or consolidate only with verified `no_loss_consumer`, `quality_impact`, `cost_impact`, and `regression_check` ([docs/evolution-radar.md](evolution-radar.md)).

## 4. Lifecycle, Sizing & Independent QA `[SHIPPED]`
- **3-Stage / 2-Gate Onboarding ([docs/new-onboarding.md](new-onboarding.md)):** Primary `/arborgraft-new` (`$arborgraft-new`, `@arborgraft-new`) with full backward-compatible alias `/apwu-new`, Step 0 Intent Triage (`0` pre-Gate-1 writes), `research/00_onboarding_recon.md`, and atomic `project ready --approve-gate2`.
- **5-Phase `PDL-5W` & Lossless `Volume × Risk` Sizing ([docs/execution-rhythm.md](execution-rhythm.md)):** Orthogonal 5-axis partition `V = A1 + A5` (`V1..V4`) × `R = A2 + A3 + A4` (`R1..R3`, `Axis 4 == 2 -> R3`) alongside independent legacy `S/M/L/XL`, `Quick/Fast/Full` lanes, Opt-In Milestone/Deadline Tracking (`100% OFF` default), `7/7` BMAD v7.2 reconciliation, and `W5` 3-level maintenance (`project reopen`, frozen `deliverables/v1`).
- **3-Tier QA Funnel & Proactive 5-Class Incident Recovery:** Tier 0 zero-token deterministic Python gates (`verify-core`, reporting explicit `verification_scope`: `FULL | TARGETED_SUBSET | PARTIAL_SKIP_TESTS`, with fail-closed `FULL` enforcement on release/export gates and optional `--test-pattern` for targeted re-verification) -> Tier 1 independent surface sweep -> Tier 2 read-only blind deep audit (with risk-triggered 2-phase `INDEPENDENT` -> `REDTEAM_CHALLENGE` + primary-evidence adjudication `cap = 2` on `R2/R3` seams, or fresh-context fallback with honest provenance). Paired with `wb.py` Class 0 bootstrap protection, read-only `doctor` 5-Class incident classification (`incidents` / `recovery_summary`), proactive safe local self-recovery (`Pre-/new -> W5`), and clear **Local Installation Owner vs Upstream Maintainer** boundaries.

## 5. Governed Ecosystem Leverage & Living Evolution `[SHIPPED]`
- **Audited Permissive Skill Library:** Public Starter ships `89` verified `MIT`/`Apache-2.0` skills (`3` core + `86` third-party across `16` permissive packs, `0` mandatory `mcp:*` under the **Zero-Orphan MCP-Skill Rule**) plus `19` curated sources (`3` additional `vendored: false` domain packs syncable via `skills-sync`).
- **Deterministic Router & Hash-Bound Loader:** Local BM25 + negation + mechanism tie-break routing (`0` LLM tokens), SHA-256 verification on `SKILL.md` and linked references, and read-only `skill-ablation`.
- **Living Evolution Radar (`evolution-*`):** Zero-daemon, zero-background-network delta scanning with lossless `PARTIAL_CURSOR` raw-byte continuation (`Git` & `Non-Git`), PEM/secret scrubbing, provenance merge, Controlled Self-Pruning guards, and bounded `DECISION_LEDGER.md <= 150` lines.
- **Optional Integrations `[OPT-IN / PROJECT-SCOPED]`:** Host-specific projections such as the optional [docs/adapters/antigravity.md](adapters/antigravity.md), Dual Group `D` Web-AI bridge (`pack-context` / `ingest-return`), the 3-Tier External AI Advisory Loop, `NotebookLM CLI` (`nlm`), vetted local utility CLIs (`ruff`, `ast-grep`, `rg`, `pandoc`, `uv`), optional local GUI vault viewers (`Obsidian Desktop` over existing `basic-memory` vaults), and project-local domain CLIs/MCPs discovered at Stage 1.

## 6. Hard Invariants, Security Honesty & 3-Layer Compatibility `[SHIPPED]`
- **6 Hard Invariants:** Pure Python `3.11–3.15` stdlib (`dependencies = []`), `0` mandatory MCPs, `0` background daemons, `0` product runtime lock-in, fail-closed validation/confinement (`safe_path`, `stable_read`, `FileLease`, Dual Group `D`), and strict `MIT`/`Apache-2.0`/`BSD` permissive vendoring.
- **Honest Security Boundary:** Path checks provide **cooperative local confinement** (rejecting traversal, symlinks, junctions, unrecognized hard links, zip-bombs, and credential leaks), not an OS-kernel sandbox.
- **3-Layer Backward-Compatibility Contract (`v1.4.x -> v1.5.0`):**
  1. *Brand & Distribution:* `ArborGraft` (`minseane/arborgraft`, `arborgraft` + legacy `workbench-core` console scripts, `doctor --check-update` same-owner redirect support).
  2. *Onboarding Triggers:* Primary `/arborgraft-new` with preserved `/apwu-new` alias.
  3. *Frozen Internal Engine:* `src/workbench_core/`, `wb.py`, `WORKBENCH_ROOT` (+ `ARBORGRAFT_ROOT` fallback), `PROJECT.json`, `_project/pdp.json`, `JOB*.json`, and `evolution_state.local.json` / `DECISION_LEDGER.json` schema v1 remain unbroken.

## 7. Open Roadmap `[PLANNED]`
- Additional license-verified OSS skill packs and opt-in host projections for emerging AI coding environments, subject to the same Zero-Dependency and Zero-Orphan MCP-Skill invariants.
- Continued cross-project ergonomics polish promoted selectively from real branch usage under the 3-Gate Upstream Evolution policy.

# Three-Tier QA Funnel

Never rely solely on unisolated self-review for non-trivial changes. Run verification strictly from cheapest deterministic checks upward:

## Tier 0 — Deterministic Python Gate (Mandatory, 0 Tokens)
Run before every commit or PR:
```bash
python -B wb.py --json verify-core --portable
```
Executes in fail-fast order: `lint (L01–L08)` -> `validate` (skill SHA-256 & license checks) -> `doctor` (reusing the precomputed lint report so `lint()` runs once) -> `unittest`.

- **Explicit `verification_scope` & Fail-Closed Consumers:** `verify-core` emits top-level `verification_scope` (`FULL | TARGETED_SUBSET | PARTIAL_SKIP_TESTS`), `tests_skipped`, and `skipped_stages`. Use `--test-pattern <glob>` (e.g., `--test-pattern test_starter.py`) for fast localized re-checks (`TARGETED_SUBSET`), or `--skip-tests` (`PARTIAL_SKIP_TESTS`) for dry structural checks. Release and export gates (`require_full_verification` / `projects.validate_full_verification_receipt` / public starter export `--verify`) strictly fail closed unless `status == "PASS"`, `verification_scope == "FULL"`, `tests_skipped is False`, and `skipped_stages == []`.

## Tier 1 — Fast Surface Sweep (Read-Only)
When changes span multiple modules, docs, or skills, run a lightweight read-only sweep over changed files to catch edge cases, missing assertions, or doc drift.

## Tier 2 — Blind Deep Review (Compact Context)
Send only the exact diff/target files (without builder rationale) to an independent model/CLI (`codex` or `claude-code` in read-only mode) or a fresh-context blind subagent if external CLIs are unavailable or out of quota.

- **Adaptive Scope- & Risk-Based QA:** After localized fixes, re-verify the fixed seam and affected downstream consumers (`--test-pattern` + targeted review) and preserve valid prior receipts for untouched scopes; reserve full Tier 0/1/2 matrices for wide blast-radius / `R3` changes or final release sign-off. Adjudicate every finding (including `P2`) by real impact, risk, and fix cost rather than auto-labeling `P2` as optional polish, and stop once acceptance evidence is solid.
- **Risk-Triggered 2-Phase Blind Red-Team QA (Opt-In for High-Stakes `R2/R3` Seams):** When a change modifies safety-critical gates, schemas, or multi-stage contracts (skip for simple `R1` edits), pair Primary Blind QA (`INDEPENDENT`) with a 2-phase **Red-Team Challenge** (`REDTEAM_CHALLENGE`: Phase 2a true blind on the target seam -> Phase 2b targeted falsification of Primary QA's verdict). Main Orchestrator adjudicates strictly on primary source/code/test evidence (`cap = 2`, zero voting, zero 3rd arbiter; unresolved disputes require a live-SHA anti-waiver `adjudication_receipt` with human sign-off rather than silent override).
- **Scale- & Project-Adaptive Efficiency Patterns (Zero Bloat):**
  - *Equivalence-First In-Process CLI Testing:* When a project's test suite slows down due to hundreds of repeated CLI subprocess spawns, prove `100%` stdout/stderr/exit-code equivalence on a representative matrix, run bulk CLI cases in-process, and **always retain real cold-subprocess smoke tests** for entrypoints, OS locks, crash recovery, and encoding/env boundaries.
  - *`O(1)` Canonical State Digests:* In long-running multi-chunk pipelines, replace linearly growing pin arrays with a deterministic `O(1)` SHA-256 digest + count/watermark (preserving backward-compatible read support for legacy array states).
- **Optional 3-Tier External AI Advisory Loop:** Pair Tier A (`pack-context`/`ingest-return` behind Dual Group `D`), Tier B (read-only Filesystem/GitHub MCP), or Tier C (live verification & critique bridge such as Desktop Commander on an external Web/Desktop AI — never inside the primary IDE Orchestrator). Default role is research, verification, and critique; user-authorized creation of standalone reports, research dossiers, checkpoints, and handoffs inside approved research/staging/handoff paths or Basic Memory is permitted, while **concurrent writes to production code/data alongside the primary Orchestrator are strictly forbidden**. Disclose honestly that path allowlists such as `allowedDirectories` are **advisory guardrails, not an OS-kernel sandbox**.

- `OpenCodeCLIAdapter` intentionally refuses `write=False` read-only execution because its CLI cannot enforce a read-only sandbox flag; use `codex` or `claude-code` for read-only CLI runs.
- Tracked `config/runtime_profiles.json` ships neutral defaults (`forbidden_opaque_aliases: []`, `model_effort_caps: {}`) and supports `xhigh` effort when supported; team-specific alias bans or model-effort caps live cleanly in git-ignored `config/runtime_profiles.local.json`.
- Enforce the **Plan Red-Team Gate (`project lock-plan`)** and **Dual-Audience Doc-Sync + OSS README Hygiene (`L01`)** before shipping multi-module or release changes.
- `doctor` and `verify-core` pass the detected active host into `resolve_qa_runtime(...)`, preferring read-only external CLIs different from the active host, and label planned presence truthfully (`EXTERNAL_CLI_CANDIDATE` / `SAME_HOST_CLI_CANDIDATE` / `<active_host>-blind-subagent` / `manual-fresh-session-review` with `MANUAL_FRESH_CONTEXT_REQUIRED` on `LEGACY_FALLBACK_UNSPECIFIED`, all with `"qa_evidence_status": "PLANNED_FROM_EXECUTABLE_PRESENCE"`).
- Reserve `CROSS_MODEL` strictly for actual executed review receipts confirming distinct model identities (`CROSS_MODEL` vs `FRESH_CONTEXT_SAME_HOST` vs `MANUAL_FRESH_CONTEXT_REQUIRED`).
- **Self-attestation vs independent trace (`L02`):** Keep `selected`, `read`, `invoked`, `task_tested`, and `verified` distinct. Hash-bound ledger events attest recorded artifacts and digests inside ArborGraft (`workbench_core`), not an independently captured native ADE/LLM execution trace.

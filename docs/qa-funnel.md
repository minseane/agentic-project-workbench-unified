# Three-Tier QA Funnel

Never rely solely on unisolated self-review for non-trivial changes. Run verification strictly from cheapest deterministic checks upward:

## Tier 0 — Deterministic Python Gate (Mandatory, 0 Tokens)
Run before every commit or PR:
```bash
python -B wb.py --json verify-core --portable
```
Executes in fail-fast order: `lint (L01–L08)` -> `validate` (skill SHA-256 & license checks) -> `doctor` -> `unittest`.

## Tier 1 — Fast Surface Sweep (Read-Only)
When changes span multiple modules, docs, or skills, run a lightweight read-only sweep over changed files to catch edge cases, missing assertions, or doc drift.

## Tier 2 — Blind Deep Review (Compact Context)
Send only the exact diff/target files (without builder rationale) to an independent model/CLI (`codex` or `claude-code` in read-only mode) or a fresh-context blind subagent if external CLIs are unavailable or out of quota.

- `OpenCodeCLIAdapter` intentionally refuses `write=False` read-only execution because its CLI cannot enforce a read-only sandbox flag; use `codex` or `claude-code` for read-only CLI runs.
- Tracked `config/runtime_profiles.json` ships neutral defaults (`forbidden_opaque_aliases: []`, `model_effort_caps: {}`) and supports `xhigh` effort when supported; team-specific alias bans or model-effort caps live cleanly in git-ignored `config/runtime_profiles.local.json`.
- Enforce the **Plan Red-Team Gate (`project lock-plan`)** and **Dual-Audience Doc-Sync + OSS README Hygiene (`L01`)** before shipping multi-module or release changes.
- `doctor` and `verify-core` pass the detected active host into `resolve_qa_runtime(...)`, preferring read-only external CLIs different from the active host, and label planned presence truthfully (`EXTERNAL_CLI_CANDIDATE` / `SAME_HOST_CLI_CANDIDATE` / `<active_host>-blind-subagent` / `manual-fresh-session-review` with `MANUAL_FRESH_CONTEXT_REQUIRED` on `LEGACY_FALLBACK_UNSPECIFIED`, all with `"qa_evidence_status": "PLANNED_FROM_EXECUTABLE_PRESENCE"`).
- Reserve `CROSS_MODEL` strictly for actual executed review receipts confirming distinct model identities (`CROSS_MODEL` vs `FRESH_CONTEXT_SAME_HOST` vs `MANUAL_FRESH_CONTEXT_REQUIRED`).
- **Self-attestation vs independent trace (`L02`):** Keep `selected`, `read`, `invoked`, `task_tested`, and `verified` distinct. Hash-bound ledger events attest recorded artifacts and digests inside ArborGraft (`workbench_core`), not an independently captured native ADE/LLM execution trace.

---
name: qa-funnel
description: Execute the 3-tier verification and cross-model QA funnel (deterministic Tier 0 -> surface sweep Tier 1 -> blind deep review Tier 2) with honest provenance tracking. Use before shipping major changes, releases, or security-sensitive PRs.
license: AGPL-3.0
---

# QA Funnel

Never rely solely on unisolated self-review for non-trivial changes. Ascend the funnel in order:

1. **Tier 0 (Mandatory, 0 tokens):** Run `python -B wb.py --json verify-core --portable` (`lint -> validate -> doctor -> unittest`). Fix all failures before invoking any LLM reviewer.
2. **Tier 1 (Surface Sweep):** Run a fast read-only sweep over changed files to catch edge cases, missing tests, or doc drift (including Dual-Audience README/User Guide sync and OSS README hygiene).
3. **Tier 2 (Blind Deep Review):** Pass ONLY the exact target files/diff with zero builder rationale to a read-only-capable external CLI reviewer (`codex` or `claude-code`; `opencode` is write-only and intentionally unsupported for read-only Tier 2 runs), a host-aware fresh-context blind subagent (`<active_host>-blind-subagent`), or `manual-fresh-session-review` when no subagent host is detected. Honors operator caps/alias rules configured in `runtime_profiles.json` / `runtime_profiles.local.json`.
4. Record honest provenance (`CROSS_MODEL` only for actual executed distinct-model receipts, vs `FRESH_CONTEXT_SAME_HOST` / `MANUAL_FRESH_CONTEXT_REQUIRED`) alongside exact command outputs. Remember that self-attested hash-bound ledger events prove recorded inputs/hashes, not an independently captured native runtime trace.

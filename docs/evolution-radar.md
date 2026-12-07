# ArborGraft Living Evolution Radar (`evolution-radar`)

> **Zero daemons. Zero background network calls. Zero mid-wave interruptions.**
> Evolution Radar is ArborGraft's *(formerly `APWU`)* opt-out cadence, lossless delta-scanning, and **Controlled Self-Pruning** mechanism that keeps your harness, presets, and skills current without bloating context, silently skipping truncated deltas, or repeating rejected ideas.

---

## 1. Opt-Out Cadence & Cold-Boundary Reminders

- Local preferences live in git-ignored `config/user_preferences.local.json` (default: `enabled: true`, `cadence_days: 30`, `last_scan_at: null`, `snooze_until: null`).
- **Zero background network / zero tokens:** `python -B wb.py --json evolution-status` evaluates `DUE | FRESH | SNOOZED | DISABLED` purely from local timestamps and pending cursors in `< 10 ms`.
- **Unread Cursor Guarantee:** If any workspace still holds an unfinished `pending_cursor` from a truncated scan (`pending_partial_workspaces`), `evolution-status` stays `DUE` (unless explicitly disabled or snoozed) so unread deltas are never masked as `FRESH`.
- **Cold boundaries only:** At most a single 1-line advisory hint appears at `doctor`, `/arborgraft-new` (`/apwu-new`) intake, or `W5` closeout when status is `DUE`. It NEVER interrupts active `W1..W4` work.
- **Isolated Evolution Session:** Run evolution reviews in a separate fresh conversation so sibling branches never cross-contaminate context.
- **Instant control:**
  - Snooze: `python -B wb.py --json evolution-toggle --snooze-days 14`
  - Change cadence: `python -B wb.py --json evolution-toggle --cadence-days 14`
  - Disable reminders: `python -B wb.py --json evolution-toggle --disable`

---

## 2. Dual Watermark Delta Scanning & Lossless Cursor Continuation (`evolution-diff`)

`python -B wb.py --json evolution-diff` inspects only the 4-file core signal surface (`_project/state.md`, `_project/registers/lessons.md`, `_project/registers/changes.md`, `CHANGELOG.md`, plus `_project/pdp.json`) across non-protected workspaces:

- **Git Workspaces (default `<last_sha>..HEAD`):** Extracts committed unified diffs since `last_git_head` (add `--include-dirty` to include uncommitted working-tree edits). Rebased/force-pushed histories fall back cleanly with `WATERMARK_RESET_REBASED`.
- **Non-Git / ZIP Workspaces (`capsule_sha256`):** Unchanged projects skip in `< 10 ms`; changed files extract bounded appended tails (`APPENDED_TAIL`), top changelog inserts (`TOP_INSERTED_BOUNDED`), or bounded rewrites (`REWRITTEN_FULL_BOUNDED`).
- **Hard Byte Caps, Pre-Scrub Raw Slicing & Lossless Continuation (`PARTIAL_CURSOR`):**
  - Strictly `<= 8 KiB` per signal file and `<= 32 KiB` per workspace (including `[TRUNCATED]` markers), with automatic secret/home-path redaction and `protected_branches` skipping.
  - Slicing operates on **raw UTF-8 source bytes before secret/home-path redaction** so redaction length expansion never corrupts byte offsets or splits multi-byte characters.
  - Whenever a file or workspace hits a byte cap (`has_more: true`), `next_watermark` advances **only** to an exact `PARTIAL_CURSOR` (`pending_cursor`, keeping `last_git_head` / `capsule_sha256` unadvanced) so the next `evolution-diff` resumes seamlessly from the exact unread byte without re-reading earlier pages or dropping truncated files.
  - **Explicit Escape Hatch (`--ack-truncated`):** If a maintainer intentionally skips remaining truncated bytes (e.g., an oversized bulk log), pass `--ack-truncated` to `evolution-record`; the tool advances to `full_target_watermark` and logs `truncation_acknowledged` in the immutable run snapshot and ledger.
- **Strictly Read-Only:** `evolution-diff` never advances `config/evolution_state.local.json`; watermarks move only after `evolution-record` commits.

---

## 3. Compact Decision Ledger, Provenance Merge & Layer-1 `DECLINED` Memory (`evolution-record`)

All evolution decisions live under `workspaces/qa/runs/evolution_radar/`:

1. **Single Source of Truth (`DECISION_LEDGER.json` -> `DECISION_LEDGER.md <= 150L`):**
   - `DECISION_LEDGER.md` carries a `# GENERATED FROM DECISION_LEDGER.json sha256=... body_sha256=...` header guard that verifies **both** body integrity and JSON-to-header SHA synchronization before writing, refusing to overwrite un-reconciled edits unless `--force-projection` is passed.
   - Mature `ADOPTED` items (`>= 2` cycles old or when lines exceed `130L`) automatically roll over into `archive/ADOPTED_HISTORY.md` so the active ledger stays permanently `<= 150` lines.
2. **Multi-Source Provenance Consolidation:**
   - Updating an existing `canonical_slug` across cycles preserves prior `source_ids[]`, `refs[]`, `target_projects[]`, `tags[]`, and a bounded transition `history[]` (last `5` states) instead of overwriting prior provenance.
3. **Two-Layer `DECLINED` Filtering:**
   - **Layer 1 (Deterministic Python, `0` tokens):** Suppresses a candidate on exact normalized `canonical_slug` or **any** recorded `source_id` in `source_ids[]` unless `reconsider_triggered` is set (never loose tag suppression).
   - **Layer 2 (Semantic Review):** During the Evolution Session, the agent checks `DECISION_LEDGER.md` for renamed duplicates and surfaces an item only when its `reconsider_only_if` trigger fires.
4. **Crash-Safe Write Order (`Snapshot -> Ledger -> Watermark`):**
   - `evolution-record` runs under an inter-process lock, writes the immutable run snapshot `runs/<YYYY-MM-DDTHHMMSSZ>_<run_id>.md` first, commits `DECISION_LEDGER.json` + deterministic projections (`ADOPTED_HISTORY.md`, `DECISION_LEDGER.md`) second, and updates `evolution_state.local.json` + `last_scan_at` last — so any crash preserves unprocessed workspace deltas and retries with the same `--run-id` complete idempotently.
   - Pass `--project <slug>` or `--diff-report <path>` to `evolution-record` to advance watermarks strictly for the exact reviewed workspace snapshot(s).

---

## 4. Controlled Self-Pruning & Multi-Dimensional Ablation (`skill-ablation`)

Evolution is not only adding new capabilities — it also simplifies, merges, replaces, or retires obsolete or superseded components with evidence:

1. **Lifecycle Actions (`DECISION_LEDGER.json#lifecycle_action`):**
   - Backward-compatible optional field supporting `ADD | KEEP | SIMPLIFY | MERGE | REPLACE | PRUNE | DEFER | REJECT_PROPOSAL` (defaults by `decision` when omitted).
2. **Hard Safety & Fallback Exemption Guard (`PROTECTED_SAFETY_CATEGORIES`):**
   - Low trigger frequency is **never** grounds to delete safety rails. Components tagged `security_gate`, `job_confinement`, `crash_recovery`, `fallback_guard`, `hash_integrity`, or `data_egress_lock` fail closed on `PRUNE` unless BOTH `replaced_by` is specified AND `evaluation.safety_equivalence_verified == true`.
3. **4-Axis Pruning & Ablation Assessment:**
   - Run `python -B wb.py --json skill-ablation <skill_id> [--query "<q>"]` (`0` tokens) to measure counterfactual routing delta (`unique_wins`, `clean_fallbacks`, `potential_shadowing_or_ties`), context footprint (`bytes`, `lines`, `estimated_tokens`), and dependency portability.
   - **Routing ablation alone never authorizes `PRUNE`.** Every adopted `PRUNE`, `REPLACE`, `MERGE`, or `SIMPLIFY` decision MUST record `evaluation.no_loss_consumer` (active replacement consumer or explicit `RETIRED: <reason>`) and `evaluation.regression_check`, alongside real-task output quality (`quality_impact`) and cost (`cost_impact`) checks. Non-trivial behavioral/contract pruning always routes through `grilling` for explicit approval.

---

## 5. Selective Core Upstream Promotion Gates

A pattern discovered in a project branch may be promoted upstream only when all 3 gates pass:
1. **Cross-project generality:** Useful across `>= 2` distinct project types with `0` domain/private leakage.
2. **Real pain & anti-bloat:** Solves a verified pain point while keeping Core lean (`dependencies = []`, `L01..L08` green).
3. **Maintainer approval + full `verify-core` PASS.**

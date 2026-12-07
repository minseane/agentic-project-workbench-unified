# ArborGraft Core Architecture Map

One-page guide to `arborgraft` (formerly `APWU`) modules (`src/workbench_core/`), dependency flow, and safety invariants. See [Project Profile](project-profile.md) for the official architectural identity and `[SHIPPED]` capability contract.

## 1. Layered Module Map

```text
cli.py / doctor.py  ->  evolution.py / workflow.py / orchestration.py / projects.py / web_bridge.py / ledger.py
                    ->  router.py / loader.py / catalog.py / skills_sync.py
                    ->  host.py / runtimes.py / sync_capabilities.py / linter.py
                    ->  layout.py / paths.py / models.py / frontmatter.py
```

| Module | Responsibility |
|---|---|
| `layout.py` | Detects OSS (`config/`, `skills/`, `workspaces/`) vs Core directory layouts (`detect_layout`, `discover_repo_root` with `WORKBENCH_ROOT` / `ARBORGRAFT_ROOT`) |
| `paths.py` | Safe relative POSIX paths, cooperative local confinement (no symlinks/junctions/unrecognized hardlinks/non-regular files), SHA-256 `stable_read`, strict duplicate-key JSON rejection (`strict_json_loads`) |
| `catalog.py` & `loader.py` | Reproducible `skills_index.json` validation (`build_oss`, `validate_oss`) with pinned `reference_hashes` for linked text docs, license guard, hash-checked reads |
| `skills_sync.py` | Stdlib-only downloader staging curated GitHub archives into git-ignored `skills/local_catalog/` (`STAGED_ONLY_NOT_AUTO_ROUTED`) |
| `router.py` & `workflow.py` | Lexical + trigger skill selection bounded by `Job` read/write allowlists (`models.py`); `build_oss` keeps static `CORE`/`GENERAL` scopes |
| `projects.py`, `web_bridge.py` & `orchestration.py` | Registry-backed branch creation (`workspaces/`, `research/00_onboarding_recon.md`), atomic `project ready`, Plan Red-Team Lock (`_project/plan_lock.json`), optional offline Big-3 Web-AI bridge (`pack-context` / `ingest-return` behind Dual Group `D` lock), and hash-chained lifecycle/tasks |
| `host.py`, `runtimes.py`, `sync_capabilities.py` | Live-overlaid host inventory (`cli`/`mcp`/`plugin` + endpoint `identity_hash`), OS-aware probing, config-driven runtime policies (`runtime_profiles.json` neutral defaults + `.local.json`), and QA runtime fallback |
| `linter.py`, `evolution.py`, `doctor.py`, `cli.py` | Fast `L01–L08` checks (escaped leak rules, OSS README hygiene), opt-out Living Evolution Radar (`evolution-*` lossless `PARTIAL_CURSOR` Git/ZIP diffs, Controlled Self-Pruning, `skill-ablation`, `DECISION_LEDGER.md <= 150L`), `doctor` (`--check-update`, `--check-workspaces`), unified `verify-core` gate |

## 2. Hard Invariants

1. **Zero external runtime dependencies:** Pure Python 3.11–3.15 standard library only (`dependencies = []`).
2. **Permissive MIT-compatible vendored licenses & `0` mandatory MCP deps only:** Every pack in `skills/third-party/` must include a verified permissive `MIT`, `Apache-2.0`, or `BSD` license file (`AGPL-3.0`, `GPL-3.0`, `CC-BY-NC`, and unlicensed repos are strictly rejected), and bundled Public skills must carry `0` mandatory `mcp:*` dependencies (**Zero-Orphan MCP-Skill Rule**).
3. **Cooperative local confinement (not an OS-kernel sandbox):** `safe_path()`, `stable_read()`, and `confined()` reject path escapes, symlinks, Windows junctions, non-regular files, and unrecognized hard-link aliases (while allowing recognized `.tmp`/`.integrating` atomic aliases).
4. **Fail-safe host, inventory & local project registry separation:** Tracked `config/*.json` and `config/project_registry.json` stay neutral seeds; new user projects register in git-ignored `config/project_registry.local.json` by default (`--track-registry` opt-in for tracked seeds; shared trusted-local metadata boundary across local branches).
5. **Local vs CI locked-surface policy:** Default starter CI runs portable Tier 0 (`python -B wb.py --json verify-core --portable`, where `L07` visibly reports `SKIP`). `--check-diff --base-ref <base>` and `--allow-locked-job` are local developer/operator guardrails; independent PR enforcement requires branch protection plus trusted base policy outside the PR branch.
6. **Runtime, task scheduling, `v1 -> v2` evolution & recovery boundaries:** `TaskStore` leases serialize cooperative single-writer branch operations (holding shared `lifecycle_lock` across parallel disjoint workers while serializing exclusive `set_status()` lifecycle transitions), and runtime timeout terminates the child process group cleanly within stdlib boundaries (`CREATE_NEW_PROCESS_GROUP` + `taskkill /F /T` on Windows; `start_new_session=True` + `os.killpg` on POSIX). `INTEGRATED` evidence hashes stay immutable: evolve products (`v1 -> v2`) by editing mutable product source under approved `BUILD` `src/` and promoting versioned deliverables (`deliverables/v1`, `deliverables/v2`) via new tasks so historical receipts/checkpoints stay intact. `task list` and `task ready` are Integrator branch-wide scheduling views verifying all historical integration receipts (narrow worker JOBs are refused with an actionable hint). `task recover` provides an audited Integrator-only path for irrecoverable `ACCEPTED` tasks (reconciling forward to `INTEGRATED` if a valid `.receipt.json` already exists).
7. **Single QA gate & optional ADE adapters:** Run `python -B wb.py --json verify-core` (or `--portable` for neutral baseline checks) after any code, config, or skill change. Optional host-specific integrations (e.g., [docs/adapters/antigravity.md](adapters/antigravity.md)) remain additive with zero core lock-in.

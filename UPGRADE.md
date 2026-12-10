# Upgrade & Two-Way Sync Guide (`main -> Users`)

**ArborGraft** *(formerly `APWU`)* has no hidden background auto-updater and makes **zero silent network calls**. When you want to check for a newer release or upgrade cleanly (including from `APWU v1.4.x` to `ArborGraft v1.5.0`) without losing projects or local settings, use either path below (see also [GitHub Playbook](docs/publishing/github-publishing-and-community.md) · [Tiếng Việt](docs/publishing/two-way-exchange-guide.vi.md)).

## 1. Check for a New Version (Terminal or AI Chat)

Run read-only update detection (or ask your AI assistant *"Check for ArborGraft updates"*):
```bash
python -B wb.py --json doctor --check-update
```
- Reads local version + upstream repo from `pyproject.toml` and checks GitHub's latest release API read-only (`0` local edits, `"auto_applied": false`), seamlessly handling same-owner GitHub repository renames (`minseane/agentic-project-workbench-unified` <-> `minseane/arborgraft`).
- Automatically detects whether your folder is a **`git_clone`** or a **`zip_extract`** and outputs exact safe upgrade steps (`UPDATE_AVAILABLE`, `UP_TO_DATE`, `OFFLINE_OR_UNREACHABLE`, `NOT_CONFIGURED` if local `pyproject.toml` lacks valid version/GitHub repo metadata, or `NO_RELEASE_PUBLISHED` if GitHub returns HTTP 404).

## 2. What Stays Safe During Upgrades

- `workspaces/<id>/` (git-ignored): your active project branches, `_project/state.md`, `_project/pdp.json`, research, staging, and deliverables.
- `config/*.local.json` & optional `config/private_leak_rules.json` (git-ignored): local runtime overrides (`runtime_profiles.local.json`), UI preferences (`user_preferences.local.json`), custom leak rules, and tool snapshots.
- `skills/local_catalog/` (git-ignored): curated external skills synced via `skills-sync`.
- *(Note: if you ever opted into `--track-registry` when creating a branch, inspect and merge those entries in `config/project_registry.json` explicitly.)*

## 3. Option A — Upgrading a Git Clone

Confirm you are on `main` (never pull `origin main` onto an unrelated branch):
```bash
git checkout main
git pull --ff-only origin main
python -B wb.py --json doctor
python -B wb.py --json verify-core --portable
```

## 4. Option B — Upgrading a Downloaded Release ZIP (No Git Required)

Never extract a new release ZIP directly over your active working directory:
1. Download the new release `.zip` and verify its `.sha256` checksum.
2. Extract it into a **new sibling directory** (e.g., `arborgraft-v1.5.0/` alongside `agentic-project-workbench-unified-v1.4.2/`).
3. Copy **only** these user-owned folders/files from your old directory into the new one (verify hashes/counts before archiving the old folder — all `v1.4.x` `workspaces/`, `PROJECT.json`, `_project/pdp.json`, `JOB*.json`, and `*.local.json` files stay 100% compatible in `v1.5.0`):
   - `workspaces/` (if present)
   - `config/*.local.json` and optional `config/private_leak_rules.json` (if present; merge `config/project_registry.json` entries only if you used `--track-registry`)
   - `skills/local_catalog/` (if you synced extra external skills)
4. Inside the new directory, run:
   ```bash
   python -B wb.py --json doctor
   python -B wb.py --json verify-core --portable
   ```
5. Archive or remove the old folder once all checks report `PASS`. *(You can also ask your AI assistant in the new folder to verify migrated workspaces after explicit confirmation.)*

## 5. Preset `2-Way Update Preview` (`_project/pdp.json`)

For any active branch pinning a preset in `presets/`, compare `_project/pdp.json` (`pdp_sha256`, `pdp_version`) against the updated `presets/presets_manifest.json` and review diffs before adopting new preset guidance — preserving all Layer-3 paths listed in `local_overlay_paths`. Review [CHANGELOG.md](CHANGELOG.md) for any new CLI flags.

## 6. Local Installation Owner vs Upstream Maintainer Authority & Sanitized Bug Reports

- **Local Installation Owner (Your Autonomy — No Developer Wait Needed):** You (and your local AI assistant within approved `JOB` bounds) have full authority to configure `config/*.local.json`, manage `workspaces/`, sync `skills/local_catalog/`, run `python -B wb.py --json doctor --check-workspaces`, execute safe local recovery (`recover_accepted`, expired lease reclaim, checkpoint restore, Git/ZIP rollback), and apply local workarounds without waiting for upstream developers or learning engine internals.
- **Upstream Maintainer (`src/workbench_core/`, `presets/`, `templates/`, `skills/registry/`):** Core engine and shared preset/registry changes flow through the 3-Gate Selective Core Upstream Evolution process + full `verify-core` (`verification_scope == "FULL"`).
- **Sanitized Bug Report (for `CLASS_4_CORE_BUG`):** When `doctor` reports an upstream engine defect (`STOP_AND_REPORT_UPSTREAM`), freeze mutations to protect progress and strip all private project names, local user/home paths, proprietary files, and secrets/tokens — share only ArborGraft version, OS/Python version, `incident_class`, minimal reproduction command, and sanitized `doctor --json` output.

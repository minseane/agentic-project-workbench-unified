---
name: release-hygiene
description: Prepare clean public releases using Epoch-Locked Pragmatic SemVer, leak guards, permissive OSS license checks, and batched changelogs. Use before tagging a GitHub Release or syncing upstream starter changes.
license: MIT
---

# Release Hygiene

Keep commits frequent on the default branch while batching user-facing GitHub Releases cleanly.

## Epoch-Locked Pragmatic SemVer Cadence

- **Default (`95%` of upgrades) — `PATCH` (`vX.Y.Z+1`):** Use `Z` for all backwards-compatible upgrades (bugfixes, security hardening, UX/docs refreshes, Python version support, preset mixins, and additive non-breaking CLI helpers).
- **Rare — `MINOR` (`vX.Y+1.0`):** Reserve for intentional architectural era/generation shifts.
- **Strict — `MAJOR` (`vX+1.0.0`):** Bump ONLY on breaking CLI, workspace, or schema changes requiring user migration.

## Pre-Release Checklist

1. Verify every vendored pack under `skills/third-party/` carries an explicit approved permissive OSS `LICENSE` / `LICENSE.txt` (`MIT`, `Apache-2.0`, or `BSD` — rejecting `AGPL-3.0`, `GPL-3.0`, `CC-BY-NC`, and unlicensed repos), carries `0` mandatory `mcp:*` dependencies (**Zero-Orphan MCP-Skill Rule**), and `THIRD_PARTY_LICENSES.md` is current.
2. Confirm `L01_INSTRUCTION_BUDGET` (including OSS Human-First README length/hygiene & zero internal telemetry) and `L08_SECRET_PII_AND_PORTABILITY_GUARD` pass cleanly, and confirm `config/runtime_profiles.json` remains neutral (`[]` / `{}`).
3. Rebuild `skills/registry/skills_index.json` and `skills/registry/skills_catalog_compact.json` if skills changed and run `python -B wb.py --json verify-core --portable`.
4. Update `CHANGELOG.md`, `pyproject.toml`, GitHub About/Topics tags, clean `git archive` ZIP + `.sha256`, and create an annotated SemVer tag (`vX.Y.Z`) following `docs/publishing/github-publishing-and-community.md`.

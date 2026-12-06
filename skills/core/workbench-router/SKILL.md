---
name: workbench-router
description: Route a task to minimal verified Workbench skills and verify SHA-256 readback before execution. Use when starting structured engineering work, selecting minimal skills under a JOB contract, or verifying loaded skill integrity.
license: AGPL-3.0
---

# Workbench Router

Select only the minimal active skills needed for a task and bind every read to verified SHA-256 checksums.

## Workflow

1. Run `python -B wb.py --json doctor` to confirm `layout: "oss"`, clean `lint`, and healthy skill index.
2. Browse `skills/registry/skills_catalog_compact.json` or route skills with `python -B wb.py --json route "<english keywords>"` (never load full `skills_index.json` into context).
3. If the user request is non-English (for example Vietnamese), normalize/translate the intent into concise English technical keywords before invoking `route` so lexical BM25 matching stays accurate.
4. Load primary/supporting skills via `python -B wb.py --json load <skill_id> --job <JOB.json>` or `workflow` so `loader.py` confirms the SHA-256 digest of `SKILL.md` and every requested linked text reference (`reference_hashes`) matches `skills/registry/skills_index.json` (pass `--json` before the subcommand; scripts are never auto-executed or blanket-hashed).
5. Keep workspace paths strictly within `workspaces/<project_id>/` using relative POSIX paths without symlinks, junctions, or unrecognized hard-link aliases.

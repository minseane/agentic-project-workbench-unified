# Extension Guide

**ArborGraft** (`workbench_core`) exposes four clean extension points built purely on Python's standard library:

## 1. Add an ADE / Runtime Adapter
- Declare the new runtime under `config/runtime_profiles.json` (`executable_nt`, `executable_posix`, `timeout`, `paid_external_cli`).
- Add a `Host` subclass in `src/workbench_core/host.py` with verified/declared capabilities and compliance level (`ADAPTER_BACKED`, `INSTRUCTION_BACKED`, etc.).
- Register its CLI subprocess wrapper cleanly in `src/workbench_core/runtimes.py` using `_resolve_external_executable()` and `_safe_runtime_environment()`.
- For optional host-native workflows, hooks, or subagent mappings without adding core dependencies, document an additive adapter guide under `docs/adapters/` (see [docs/adapters/antigravity.md](adapters/antigravity.md)).

## 2. Add a Project Factory Template
- Add `templates/<project-type>/PROJECT.json` following `templates/project-manifest.schema.json` (`schema_version: 1`, required `directories` and `files`).
- Register the new project type identifier in `src/workbench_core/projects.py` (`PROJECT_TYPES`).

## 3. Add a Deterministic Linter Check
- Add a self-contained helper `_check_<rule>(root, layout)` in `src/workbench_core/linter.py` and record it in `lint()`.
- Keep runtime under `2s` with zero network calls or external packages.

## 4. Add a Curated Skill Pack
- Either vendor a permissive (`MIT`, `Apache-2.0`, or `BSD`) pack with `0` mandatory `mcp:*` dependencies into `skills/third-party/<pack-name>/` with its verbatim `LICENSE` file and rebuild `skills/registry/skills_index.json` via `python -B wb.py build-registry` (`AGPL-3.0`, `GPL-3.0`, `CC-BY-NC`, `mcp:*`-coupled, and unlicensed repos are rejected), **OR**
- Register an optional external repository (`"vendored": false`) inside `skills/curated_skill_sources.json` so users can stage it on demand via `python wb.py skills-sync --source <id>` (or `workbench-core skills-sync --source <id>`) into git-ignored `skills/local_catalog/` (`STAGED_ONLY_NOT_AUTO_ROUTED`; staged skills are not automatically indexed or routed).
- To enforce custom domain/leak guardrails locally, add an optional git-ignored `config/private_leak_rules.local.json` (or `config/private_leak_rules.json`) with `schema_version: 1` (`domain_terms`, `oss_private_terms`, `protected_branches`).

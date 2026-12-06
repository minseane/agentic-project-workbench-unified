---
name: Preset, Skill, or Workflow Proposal
about: Propose a new PDP preset, audited OSS skill pack, IDE projection, or workflow refinement
title: "[Proposal]: "
labels: enhancement
---

## Target Surface
- [ ] Process Definition Package (`presets/*.md`)
- [ ] Audited Permissive OSS Skill Pack (`MIT` / `Apache-2.0` / `BSD` with explicit `LICENSE`, `0` mandatory `mcp:*` deps)
- [ ] IDE Projection / Tool Discovery Probe
- [ ] Documentation / Localization (`docs/`, `README`)

## Real Observed Pain & Benefit
Describe the concrete workflow pain (observed across >= 2 project uses if proposing a general preset/rule change) and why it stays lean without adding runtime dependencies.

## Upstream Compatibility Check
- Zero third-party dependencies in `src/workbench_core/`?
- Verified OSS license?
- Target CLI / Preset documentation synced?

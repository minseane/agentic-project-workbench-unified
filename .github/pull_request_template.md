## Summary
- What changed and why?

## Checklist
- [ ] Pure Python 3.11–3.15 stdlib only (`dependencies = []`)
- [ ] No `*.local.json`, personal home paths, or secrets added
- [ ] Any vendored third-party skill includes a verified permissive `LICENSE` (`MIT` / `Apache-2.0` / `BSD`) and `0` mandatory `mcp:*` dependencies
- [ ] `python -B wb.py --json verify-core --portable` passes locally

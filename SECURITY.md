# Security Policy

## Reporting a Vulnerability

If you discover a path-traversal issue, symlink escape, secret leak, or unsafe command invocation bug in **ArborGraft** (`workbench_core`), please report it privately via GitHub Security Advisories (`Security -> Advisories -> Report a vulnerability`) rather than opening a public issue.

## Built-In Hardening

- Strict `paths.safe_path()` and `projects.confined()` reject symlinks, Windows junctions, and path escapes inside workspaces.
- Hash-checked skill reads (`stable_read`) verify exact SHA-256 integrity before loading skill contents.
- `skills-sync` validates archive sizes, rejects zip symlinks, and strips traversal entries before extraction.
- Linter checks `L05` and `L08` guard tracked files against accidental credential patterns and home-directory leaks.

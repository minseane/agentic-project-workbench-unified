# Target Platform & Distribution Research Guide (`W1 -> W5`)

> Shared **APWU** guide for researching target distribution platforms early in **`W1` Discovery / Recon** so **`W4` QA** and **`W5` Shipping & Living Maintenance** succeed cleanly without late rewrites.

Why prepare distribution in `W1` instead of after coding? Because deployment targets dictate permissions, packaging, security headers, store policies, user telemetry boundaries, and upgrade paths.

---

## 1. General `W1` Platform Research Rule (Principle-First)

1. Summarize the real shipping surface(s) in chat during Stage 1 **before** Gate 1 (`0` disk writes before Gate 1), then record them into `research/00_onboarding_recon.md` in Stage 2 and lock by `W1 Recon Closeout`.
2. Verify **current official requirements** from primary documentation at build time (store policies, web host limits, or CLI flags change regularly — never rely on stale memory).
3. Record concrete operational constraints in `_project/state.md` and `harness_surfaces.json`: required artifacts, credential boundaries (`*.local.json`, native CLI auth, zero repo tokens), verification checks, and rollback/post-launch bug intake rules.

---

## 2. Target Platform Families — What AI Should Check in `W1` & Verify in `W4/W5`

| Target Surface | `W1` Research & Design Focus | `W4` Verification & `W5` Maintenance Focus |
|---|---|---|
| **GitHub OSS Repo & Releases** | License compatibility (permissive `MIT`/`Apache-2.0`/`BSD` for `MIT` starters + clear Output Ownership), repo metadata (About, topics, `SECURITY.md`, `CONTRIBUTING.md`, Issue/PR templates), Human-First EN/VI README split (`README` vs `docs/`), 3-Second Front-Page Visual Craft (Light/Dark hero assets), git-ignored local user dirs | Tagged SemVer releases, live-width Light/Dark visual inspection, clean reproducible source ZIP + `.sha256`, clean-env CI, **two-way `main <-> Users` exchange** ([GitHub Playbook](github-publishing-and-community.md)) |
| **Web App / SaaS** | Hosting model (static/edge vs container/DB), DNS/TLS/CORS/CSP headers, OAuth/session boundaries, PII & secret management, accessibility (`WCAG`) & Core Web Vitals (`LCP`), staging vs prod parity | Automated E2E + smoke tests against staging URL, cookie/auth header diagnostics, error/latency monitoring, zero-downtime DB migration & rollback plan |
| **Mobile App Stores (`Google Play` / `App Store`)** | Bundle format (`AAB`/`IPA`), app signing keys kept outside git, store privacy/data-safety disclosures, minimum SDK/OS targets, permission justification, offline/low-end device behavior | Internal/closed testing tracks before production rollout, crash-free rate tracking, store review rejection playbooks, phased rollout % (`W5` hotfix turnaround) |
| **Desktop & CLI Distribution (`PyPI` / `npm` / Installers)** | Target OS matrix (`Windows`, `macOS`, `Linux`), runtime/dependency isolation, code-signing/notarization expectations, CLI `--help` / exit codes / config migration guarantees | Cross-platform clean-env tests (`windows-latest`, `ubuntu-latest`, `macos-latest`), checksummed archives/wheels, clear `UPGRADE.md` breaking-change notes |
| **Scientific / Technical Reports** | Target journal/institution rubric, citation & data-availability rules, figure resolution/accessibility, reproducible seed/environment capture | Source-anchored claim audit (`claim_audit.csv`), bibliography/link verification, errata tracking & versioned data/code supplements in `W5` |
| **Internal Enterprise / Private Ops** | Network/proxy/air-gapped constraints, SSO/RBAC boundaries, Group `D` internal data-egress prohibitions, audit logging & Windows NTFS ACL / Linux permissions | Offline clean-room acceptance checks, operator runbook, backup/restore drill, post-incident `W5` mini-loop without leaking confidential data |

---

## 3. Mandatory `W5` Post-Launch & Community Feedback Loop

Shipping `v1.0` is **not** the end of maintenance:
1. Keep a deterministic bug-triage & reproduction path ready (Issue templates, sanitized debug info, failing test first).
2. Protect user state on upgrades so fixes (`W5`) never overwrite local configurations, workspaces, or production data.
3. Feed recurring field friction back into `_project/registers/lessons.md`, `CHANGELOG.md`, and regression suites (`CSE`) while updating User Guides (`README`, `docs/`) in the same change.
4. For Vietnamese teams working on GitHub, see [two-way-exchange-guide.vi.md](two-way-exchange-guide.vi.md).

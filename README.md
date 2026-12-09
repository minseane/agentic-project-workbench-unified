<div align="center">

# ArborGraft — Governed, Self-Evolving Agentic Project Workbench

**ArborGraft — The Governed Self-Evolving Universal Agentic Project Workbench** *(formerly `APWU`)*
*"Borrow the best. Build the missing. Prune the excess. Evolve with evidence."*

*Turn any AI coding assistant into a disciplined, 5-phase project workbench — pure Python stdlib (`0` dependencies, `0` vendor lock-in), backed by 5 workflow presets, 89 audited permissive OSS skills (`0` mandatory MCP deps), lossless `Volume × Risk` sizing, independent blind QA, and zero-daemon Evolution Radar.*

[![CI](https://img.shields.io/github/actions/workflow/status/minseane/arborgraft/ci.yml?style=flat-square&label=CI)](https://github.com/minseane/arborgraft/actions/workflows/ci.yml)
![Python 3.11–3.15](https://img.shields.io/badge/Python-3.11%E2%80%933.15%20stdlib-3776AB?style=flat-square&logo=python&logoColor=white)
![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero-2EA44F?style=flat-square)
![Bundled Skills: 89](https://img.shields.io/badge/Verified%20Skills-89%20OSS-6F42C1?style=flat-square)
![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)

[Why ArborGraft](#-why-arborgraft) · [Workflow](#-the-5-phase-workflow-pdl-5w) · [Features](#-key-features) · [Quick Start](#-quick-start-under-60-seconds) · [5 Presets](#-5-deep-project-presets) · [Workspace Output](#-what-a-finished-workspace-looks-like) · [CLI](#-essential-cli-commands) · [FAQ](#-faq) · [Project Profile](docs/project-profile.md) · [Tiếng Việt](docs/readme.vi.md)

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workflow-hero-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/workflow-hero.svg" />
    <img alt="ArborGraft Tree &amp; Graft Workflow Architecture: Shared Core Governance (Approval Gates, Isolated Workspaces, Independent QA, Selective Pruning) grafting into Isolated Project Branch (Onboarding /arborgraft-new -> Gate 1 -> Gate 2 -> W1-W5), outputting a Standalone Product and opt-in Governed Self-Evolution loop" src="docs/assets/workflow-hero.svg" width="100%" />
  </picture>
</p>

```bash
$ python -B wb.py --json verify-core --portable
# Example output:
{ "status": "PASS", "mode": "portable", "verification_scope": "FULL", "tests_skipped": false, "stages": {
    "lint":     { "status": "PASS", "errors": [] },
    "validate": { "status": "PASS", "v01_canonical": 89 },
    "doctor":   { "status": "PASS", "catalog_mode": "OSS_STARTER_SKILLS" },
    "unittest": { "status": "PASS" } } }
```

---

## 💡 Why ArborGraft?

AI assistants write code fast, yet real multi-step projects tend to break in the exact same ways: the assistant edits files before agreeing on scope, guesses across large folders instead of reading systematically, rewrites plans mid-build without review, grades its own bugs, or leaves your project tangled in tool-specific glue.

**ArborGraft** *(formerly Agentic Project Workbench Unified / `APWU`)* is not a chat UI, SaaS service, or vendor agent framework. It is a **pure Python 3.11–3.15 standard-library workbench** (`wb.py` / `workbench_core`, `0` third-party packages, **MIT licensed**) that wraps whichever AI IDE or CLI you already use. You work in plain language; ArborGraft quietly enforces `Leaf & Tree` safety rails behind the scenes — isolated project workspaces, approval gates before disk writes or cloud uploads, hash-checked skills, blind QA, and **100% standalone user-owned deliverables** (**Output Ownership:** everything you create in `deliverables/` belongs `100%` to you, free for closed-source or commercial distribution).

| Common AI Project Failure | How ArborGraft Prevents It |
| :--- | :--- |
| Edits files before agreeing on goals, tools, or privacy limits | **Step 0 Triage + 2-Gate `/arborgraft-new`** (legacy `/apwu-new` supported) pauses before any disk write and locks readiness atomically (`project ready`) |
| Builds on shaky guesses instead of a reviewed architecture | **5-Phase `PDL-5W` + Lossless `Volume × Risk` + Plan Red-Team Gate (`project lock-plan`)** critiques the plan blindly and locks its SHA-256 before coding |
| Discovers store/deploy rules only after coding is finished | **Target Platform Research (`docs/publishing/INDEX.md`)** checks GitHub, Web/SaaS, Mobile, CLI, or Science rules in `W1` |
| Mixes projects or overwrites your local edits during upgrades | **Isolated `workspaces/` + `2-Way Update Preview`** keeps personal projects & `*.local.json` git-ignored and diff-previews updates |
| Grades its own code with no independent check | **3-Tier Blind QA Funnel** runs 0-token Python lint/unit gates (`Tier 0`) before independent read-only review (`Tier 1/2`) |
| Locks your finished software into the workbench | **Zero Runtime Lock-In** — shipped apps, CLIs, automations, and research briefs run standalone with no ArborGraft dependency |

---

## 🔄 The 5-Phase Workflow (`PDL-5W`)

Every project scales smoothly across `Quick`, `Fast`, and `Full` lanes using orthogonal `Volume (V1..V4) × Risk (R1..R3)` sizing (see [docs/execution-rhythm.md](docs/execution-rhythm.md)):

| Phase | Plain-Language Goal | Key Safeguards & Outputs |
| :--- | :--- | :--- |
| **W1 — Discovery & Platform Recon** | Clarify ground truth (`Goal-Blind Research`), track reading ranges across `50–300+` files, check local tools, and inspect publishing rules | `research/00_onboarding_recon.md`, `Feasibility Probe`, `W1` sign-off |
| **W2 — Architecture & Plan Red-Team** | Agree on contracts and run a blind `steelman-then-break` review before writing production code | Locked plan hash in `_project/plan_lock.json` (`project lock-plan`) |
| **W3 — Staged Build & Integration** | Build tasks cleanly inside `work/staging/` under scoped rules (`JOB.json`) and promote atomically | Verified integration receipts, checkpoints, `REVIEW` lease protection |
| **W4 — Independent QA & Doc Sync** | Run 0-token Tier 0 checks, independent read-only blind QA, and sync README, User Guides & `CHANGELOG` | Green build, `0` broken links, human-first README check |
| **W5 — Ship, Updates & Evolution** | Publish tagged releases + `.sha256` ZIPs, run 3-level maintenance (`project reopen`, frozen `deliverables/v1`), and review `evolution-diff` deltas | Release tags, `_project/w5_subloop.json`, `CSE` registers, `DECISION_LEDGER.md` |

---

## ✨ Key Features

- **🛡️ Zero-Surprise Onboarding (`/arborgraft-new`, legacy `/apwu-new`) & Atomic Readiness**
  Makes zero disk writes, zero installs, and zero cloud uploads before Gate 1 approval. Classifies requests into `NEW_PROJECT`, `RECONFIGURE_EXISTING` (wrap an existing codebase at its current stage without restarting), `AUDIT_ONLY`, `W5_EXISTING_DISPATCH`, or `AMBIGUOUS_STOP` (bare `/new` stops to ask in plain words first).
- **🎛️ Adaptive Tone (`vibe | balanced | expert`) & 7-Intent Clarity**
  Matches your preferred technical depth per project (`_project/state.md`) while remembering machine defaults (`user_preferences.local.json`), switchable anytime via `/level` ([docs/communication-protocol.md](docs/communication-protocol.md)).
- **⚙️ Pure Python 3.11–3.15 Stdlib Engine (`wb.py` / `arborgraft` / `workbench-core`)**
  Zero `pip install` across Windows, macOS, and Linux, backed by 8 structural/security checks (`L01–L08`, including secret/home-path leak scanning and README hygiene), neutral `config/runtime_profiles.json` defaults, and optional host guides such as [docs/adapters/antigravity.md](docs/adapters/antigravity.md).
- **🧭 89 Audited Permissive OSS Skills (`0` Mandatory MCP Deps) + Local Router & `skill-ablation`**
  Bundles 3 MIT core skills and 86 audited third-party skills across 16 permissive packs (`MIT`, `Apache-2.0`) under the **Zero-Orphan MCP-Skill Rule** — including property-model testing (`proptest-praxis`), mutation adequacy (`mutation-challenger`), `Leaf & Tree` root-cause closure (`root-and-branch`), bounded optimization (`benchmark-optimization-loop`), cross-domain structural transfer (`cross-domain-analogy-finder`), stdlib dataset cleaning (`data-cleaning`), quantitative sanity checks (`quantitative-sanity-check`), and Analysis of Competing Hypotheses (`analysis-of-competing-hypotheses`). `route` scores English keywords locally via BM25 + negation awareness + `mechanisms.json` tie-breaking (`0` API calls), `load` verifies SHA-256 hashes on every skill and linked reference, and `skill-ablation` audits routing value deterministically.
- **📡 Opt-Out Living Evolution Radar (`evolution-*`) & Controlled Self-Pruning**
  Zero daemons and zero background network calls. Tracks Git (`<last_sha>..HEAD`, `--include-dirty`) and non-Git (`capsule_sha256`) deltas with lossless raw-byte `PARTIAL_CURSOR` continuation (`8 KiB/file`, `32 KiB/workspace`), multi-source provenance merge, 4-axis No-Loss Self-Pruning safety guards, and bounded `DECISION_LEDGER.md <= 150` lines ([docs/evolution-radar.md](docs/evolution-radar.md)).
- **🔒 Dual Group `D` Cloud Gate, `nlm` Research & Web-AI Bridge**
  Probes local utilities first (`rg`, `uv`, `ruff`, `ast-grep`, `pandoc`, `ffmpeg`, `yt-dlp`, optional `graphify` offline) and locks any external cloud upload — Opt-in `nlm` or browser Web-AI packs (`pack-context` / `ingest-return`) — behind Dual Group `D` consent and `UNTRUSTED_EXTERNAL_RETURN` quarantine.

---

## 🚀 Quick Start (Under 60 Seconds)

### 1. Clone and verify on a clean machine (`0` LLM tokens)

```bash
git clone https://github.com/minseane/arborgraft.git
cd arborgraft
python -B wb.py --json verify-core --portable
```

### 2. Start your first project in any AI IDE or CLI

| Host ADE / CLI | Primary Trigger | Legacy Alias & Fallback |
| :--- | :--- | :--- |
| **Antigravity IDE / OpenCode / Claude Code** | `/arborgraft-new` | `/apwu-new` or natural chat |
| **Codex CLI** | `$arborgraft-new` (`/` is reserved for built-in CLI commands) | `$apwu-new` or natural chat |
| **Cursor / VS Code / Windsurf / Cline / Roo** | `@arborgraft-new` / `@docs/new-onboarding.md` | `@apwu-new` or natural chat |
| **Universal (every ADE)** | Natural chat (*"Read `AGENTS.md` and `docs/new-onboarding.md`, start ArborGraft onboarding"*) | Legacy APWU phrasing supported |

Or paste this directly into chat:

> *"Read `AGENTS.md` and `docs/new-onboarding.md`. Help me start a project with `/arborgraft-new` — ask me in plain words what I want to build, suggest safe tools, and pause for Gate 1 before writing any files."*

---

## 📦 5 Deep Project Presets

All 5 workspace templates (`templates/`) pair with SHA-256 verified Process Definition Packages ([presets/INDEX.md](presets/INDEX.md)) plus a `build-project` alias and up to **2 task-scoped cross-preset mixins** (`--mixin <preset>:<primitive>`):

| Preset ID | Best For | Built-In Guardrails & Tooling |
| :--- | :--- | :--- |
| **`domain-workflow`** | Multi-stage ops, localization, publishing, adopting existing repos | `3-Layer` separation, strict branch contracts, semantic barrier, acceptance gates |
| **`research`** | Long PDFs, surveys, book/corpus synthesis (`50–300+` files) | `Goal-Blind Research`, ACH & quantitative sanity, causal ablation, `sqlite3 FTS5`, Opt-in `nlm` & Web-AI |
| **`software-tool`** | CLIs, Python/Rust/Go/Node tools, developer libraries | `staging -> deliverables`, `proptest-praxis` / `mutation-challenger` / `root-and-branch`, `v1 -> v2`, blind QA |
| **`desktop-web-app`** | Full-stack web apps, SaaS, Tauri/Electron UIs | UI/API/schema contract locks, Playwright/`axe-core` + Chrome DevTools `LCP`/a11y/cookie gates |
| **`automation`** | Scheduled scripts, ETL jobs, office/data pipelines | SQLite idempotency locks, zero-write `--dry-run`, OS scheduler & alert checks |

---

## 📂 What a Finished Workspace Looks Like

Your final product stays completely clean inside `deliverables/` (ready to ship as a normal standalone repository or package), separated from workbench notes and receipts:

```text
workspaces/invoice-cli/
├── deliverables/              # <-- Your 100% standalone shipped product (copy or publish anywhere)
│   ├── src/invoice_cli/
│   ├── tests/
│   └── README.md
├── _project/                  # Workbench state, pinned preset (pdp.json), plan_lock.json & registers
├── research/                  # 00_onboarding_recon.md & source notes
├── work/staging/              # Temporary isolated worker outputs (promoted atomically by Integrator)
└── state/                     # Hash-chained lifecycle, checkpoints & integration receipts
```

---

## 💻 Essential CLI Commands

> [!TIP]
> **You do not need to memorize CLI flags or write `<JOB.json>` by hand.** Most users only chat (`/arborgraft-new`, approve Gate 1/2) or run `doctor` and `verify-core`. Your AI assistant automatically generates scoped `<JOB.json>` contracts and runs the commands below on your behalf.

| Command | Purpose |
| :--- | :--- |
| `python -B wb.py --json verify-core --portable [--test-pattern <glob>]` | Runs deterministic gate (`lint -> validate -> doctor -> unittest`); emits `verification_scope` (`FULL` required for release/export certification; `--test-pattern` marks `TARGETED_SUBSET`) |
| `python -B wb.py --json doctor [--check-update] [--check-workspaces]` | Checks Python, host, lint, workspace hygiene, and opt-in release updates (`0` tokens) |
| `python -B wb.py --json sync-capabilities --dry-run --include-utilities` | Previews detected AI CLIs and local utilities (`rg`, `uv`, `ruff`, `ast-grep`, `pandoc`, `ffmpeg`, `yt-dlp`, `nlm`, `graphify`) |
| `python -B wb.py --json route "<english keywords>"` | Finds matching OSS skills locally using BM25, negation awareness & tie-break clusters |
| `python -B wb.py --json load <skill_id> --job <JOB.json>` | Loads SHA-256 verified skill + reference files within `JOB` scope |
| `python -B wb.py --json skill-ablation <skill_id>` | Audits routing uniqueness, overlap ties, and token footprint deterministically (`0` writes) |
| `python -B wb.py --json project ready <id> --job <JOB.json> --approve-gate2` | Atomically approves Gate 2, checks state/recon, writes checkpoint & receipt |
| `python -B wb.py --json project lock-plan <id> ... --approve-plan` | Locks reviewed plan SHA-256 (auto-enforced in `W3` or `--require-plan-lock`) |
| `python -B wb.py --json project reopen <id> --mode <micro_fix\|mini_loop\|sub_w1_recon\|sub_w4_audit\|full_v2_upgrade>` | Opens 3-level `W5` maintenance or causal `v1 -> v2` nested regression while freezing `deliverables/v1` |
| `python -B wb.py --json pack-context --project <id> ...` / `ingest-return --project <id> ...` | Packs bounded Web-AI context ZIPs (Dual Group `D` lock) and quarantines returned findings |
| `python -B wb.py --json skills-sync --list` / `--source <id> --dry-run` | Lists 19 curated OSS skill sources or previews/stages license-verified `<id>` into `skills/local_catalog/` |
| `python -B wb.py --json evolution-status` / `evolution-toggle` | Checks zero-network Evolution Radar cadence (`DUE/FRESH/SNOOZED/DISABLED`) or snoozes/disables reminders |
| `python -B wb.py --json evolution-diff [--include-dirty]` / `evolution-record` | Scans lossless `PARTIAL_CURSOR` Git/ZIP deltas (`<= 8 KiB/file`) and records decisions to `DECISION_LEDGER.md` |

---

## 📚 Two-Way Exchange, Documentation & Roadmap

ArborGraft supports safe bidirectional updates — `git pull --ff-only` or sibling-folder Release ZIP upgrades preserve `workspaces/`, `config/*.local.json`, and `skills/local_catalog/` ([UPGRADE.md](UPGRADE.md) · [GitHub Playbook](docs/publishing/github-publishing-and-community.md)):

| Topic | Document |
| :--- | :--- |
| **Identity & User Guides (EN / VI)** | [project-profile.md](docs/project-profile.md) · [user-guide.md](docs/user-guide.md) · [user-guide.vi.md](docs/user-guide.vi.md) |
| **Core Workflow & Evolution Specs** | [new-onboarding.md](docs/new-onboarding.md) · [execution-rhythm.md](docs/execution-rhythm.md) · [communication-protocol.md](docs/communication-protocol.md) · [evolution-radar.md](docs/evolution-radar.md) |
| **Publishing & Two-Way Sync** | [docs/publishing/INDEX.md](docs/publishing/INDEX.md) · [GitHub Playbook](docs/publishing/github-publishing-and-community.md) · [Hướng Dẫn VI](docs/publishing/two-way-exchange-guide.vi.md) |
| **Architecture, Presets, Adapters & QA** | [presets/INDEX.md](presets/INDEX.md) · [architecture.md](docs/architecture.md) · [adapters/antigravity.md](docs/adapters/antigravity.md) · [qa-funnel.md](docs/qa-funnel.md) |
| **Community & Releases** | [UPGRADE.md](UPGRADE.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [extension-guide.md](docs/extension-guide.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) |

- **Planned:** Additional community-vetted OSS skill packs, projections for emerging AI IDEs, and workflow ergonomics guided by real-world `CSE` feedback.

---

## 🤝 Community & Contributing

Contributions that keep the workbench lean, portable, and zero-dependency are welcome! Read [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/extension-guide.md](docs/extension-guide.md), check [SECURITY.md](SECURITY.md) for vulnerability reports, and run `python -B wb.py --json verify-core --portable` before opening a PR.

---

## ❓ FAQ

<details>
<summary><strong>Who owns the code, reports, or products I build with ArborGraft? Can I ship closed-source commercial work?</strong></summary>

**You own `100%` of your outputs.** ArborGraft is licensed under the permissive **MIT License** and stays strictly at the workbench layer during design, build, and QA. Every deliverable you create inside `deliverables/` (apps, CLIs, automations, research reports) belongs solely to you — free to keep closed-source, commercialize, or publish under any license with zero ArborGraft runtime dependency.
</details>

<details>
<summary><strong>Will upgrading from <code>APWU v1.4.x</code> or pulling updates overwrite my local projects or break old commands?</strong></summary>

No. Personal workspaces (`workspaces/`), `PROJECT.json`, `_project/pdp.json`, `JOB*.json`, and `config/*.local.json` stay `100%` compatible, `wb.py` / `workbench-core` / `WORKBENCH_ROOT` / `/apwu-new` aliases remain active, and `_project/pdp.json` uses diff-based `2-Way Update Preview`.
</details>

<details>
<summary><strong>Do I need API keys, Docker, or <code>pip install</code>?</strong></summary>

No. Everything in `src/workbench_core/` runs strictly on the Python 3.11–3.15 standard library alongside whatever AI coding assistant or CLI you already use.
</details>

<details>
<summary><strong>Can I adopt an existing repository without starting over?</strong></summary>

Yes. Choose `RECONFIGURE_EXISTING` during `/arborgraft-new` (or legacy `/apwu-new`) to wrap your repository with checkpoints, `4-Surface` boundaries, and QA gates at your current development stage.
</details>

---

## 🙏 Credits & License

Bundles **86 third-party permissive open-source skills across 16 audited upstream repositories** (`obra/superpowers`, `mattpocock/skills`, `affaan-m/everything-claude-code`, `muratcankoylan/Agent-Skills-for-Context-Engineering`, `garrytan/gstack`, `tronghieu/agent-skills`, `addyosmani/agent-skills`, `github/awesome-copilot`, `Osipchuk/agent-skills`, `rainmanjam/poka-yoke`, `inanna-malick/agent-skills`, `jurgendn/agent-skills`, `magnus919/agent-skills`, `radarist/structured-analytic-skills`, `anthropics/skills`, `openai/skills`), with verbatim `MIT` / `Apache-2.0` licenses preserved under `skills/third-party/*/` and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

Licensed under the **MIT License** (`Copyright (c) 2026 Minsea`) — see [LICENSE](LICENSE). All user deliverables generated inside `deliverables/` remain **100% owned by the user** (closed-source and commercial use unrestricted).

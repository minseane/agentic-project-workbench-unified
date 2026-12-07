# Third-Party Licenses

`arborgraft` *(formerly `agent-workbench` / `APWU`)* is licensed under the **MIT License** (`LICENSE`, `Copyright (c) 2026 Minsea`), enforcing strict permissive-only vendoring of upstream open-source skill packs carrying verified **MIT**, **Apache-2.0**, or **BSD** licenses with **zero mandatory `mcp:*` dependencies** (**Zero-Orphan MCP-Skill Rule**). Currently `86` curated third-party skills across `16` verified upstream repositories (`89` total skills including `3` MIT core skills) are bundled under `skills/third-party/`, each alongside its verbatim upstream `LICENSE` / `LICENSE.md` / `LICENSE.txt` file. Copyleft (`AGPL-3.0`, `GPL-3.0`), non-commercial (`CC-BY-NC`), unlicensed repositories, and skills hard-bound to uninstalled MCP servers (`mcp:*`) are **never vendored** in the Public Starter.

## Summary of Vendored Packs (`86` Skills Across `16` Packs)

| Directory | Upstream Repository | License | Copyright / Holder | Skill Count |
|---|---|---|---|---:|
| `skills/third-party/obra-superpowers` | `https://github.com/obra/superpowers` | MIT | Jesse Vincent | 15 |
| `skills/third-party/mattpocock-skills` | `https://github.com/mattpocock/skills` | MIT | Matt Pocock | 15 |
| `skills/third-party/everything-claude-code` | `https://github.com/affaan-m/everything-claude-code` | MIT | Affaan Mustafa | 20 |
| `skills/third-party/context-engineering-skills` | `https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering` | MIT | Context Engineering Agent Skills Contributors | 11 |
| `skills/third-party/tronghieu-agent-skills` | `https://github.com/tronghieu/agent-skills` | MIT | Hieu T. Luu | 4 |
| `skills/third-party/addyosmani-agent-skills` | `https://github.com/addyosmani/agent-skills` | MIT | Addy Osmani | 4 |
| `skills/third-party/inanna-malick-agent-skills` | `https://github.com/inanna-malick/agent-skills` | MIT | Inanna Malick | 3 |
| `skills/third-party/gstack` | `https://github.com/garrytan/gstack` | MIT | Garry Tan / Y Combinator | 2 |
| `skills/third-party/osipchuk-agent-skills` | `https://github.com/Osipchuk/agent-skills` | MIT | Evgenii Osipchuk | 2 |
| `skills/third-party/radarist-analytic-skills` | `https://github.com/radarist/structured-analytic-skills` | MIT | Claudio Babelis | 2 |
| `skills/third-party/awesome-copilot` | `https://github.com/github/awesome-copilot` | MIT | GitHub, Inc. | 1 |
| `skills/third-party/jurgendn-agent-skills` | `https://github.com/jurgendn/agent-skills` | MIT | jurgendn | 1 |
| `skills/third-party/magnus919-agent-skills` | `https://github.com/magnus919/agent-skills` | MIT | Magnus Hedemark | 1 |
| `skills/third-party/poka-yoke` | `https://github.com/rainmanjam/poka-yoke` | MIT | rainmanjam | 1 |
| `skills/third-party/anthropic-skills` | `https://github.com/anthropics/skills` | Apache-2.0 | Anthropic | 3 |
| `skills/third-party/openai-skills` | `https://github.com/openai/skills` | Apache-2.0 | OpenAI | 1 |

## Upstream License References & Pinned Commits

- **MIT Packs (`obra-superpowers`, `mattpocock-skills`, `everything-claude-code`, `context-engineering-skills`, `tronghieu-agent-skills`, `addyosmani-agent-skills`, `inanna-malick-agent-skills`, `gstack`, `osipchuk-agent-skills`, `radarist-analytic-skills`, `awesome-copilot`, `jurgendn-agent-skills`, `magnus919-agent-skills`, `poka-yoke`):** Verbatim upstream `LICENSE` (or `LICENSE.md` for `magnus919-agent-skills`) files live under `skills/third-party/<pack>/`.
  - `everything-claude-code` (`4adeee6732a12d1540f49a4d50a38ce8c97f9a53`): includes `benchmark-optimization-loop`; `living-docs-governance` pruned (covered by `docs-governance` + `docs-sync-audit`); `deep-research` omitted (`mcp:firecrawl`).
  - `gstack` (`1179ab341bd166ba74afbc1ed681b52ce8a3b716`): keeps `design-review` & `devex-review`; planning sub-cluster (`autoplan`, `plan-ceo-review`, `plan-eng-review`) moved on-demand via `skills-sync`.
  - `inanna-malick-agent-skills` (`e148f75e91f240f6715d96e8994288c736eb4e8f`): `proptest-praxis`, `mutation-challenger`, and `root-and-branch` (`LICENSE`).
  - `jurgendn-agent-skills` (`8d1a8469e8426b373de2ed4d8a9b6ef2d750c7af`): pure-MIT `cross-domain-analogy-finder` (`LICENSE`; omits upstream `test-prep/` NOTICE exclusions).
  - `magnus919-agent-skills` (`987cb938b3872d93393bf16eee5d7400f932e3de`): pure-MIT `data-cleaning` with stdlib `profile_dataset.py` & `reconcile_dataset.py` (`LICENSE.md`).
  - `radarist-analytic-skills` (`d503ff5b164a6bed567a9c48214fd0517cad64dd`): pure-MIT subset (`quantitative-sanity-check` + `sanity.py`, `analysis-of-competing-hypotheses` + `ach.py`) with `LICENSE` and subset `THIRD-PARTY-NOTICES.md` (all separately licensed upstream skills excluded).
- **Apache-2.0 Packs:**
  - `anthropic-skills` (`6e83444ffacecd38b93d1be8381967de84a427f6`): `anthropic-pdf` (upstream `skills/pdf`), `mcp-builder`, and `skill-creator` (`LICENSE.txt`).
  - `openai-skills` (`49f948faa9258a0c61caceaf225e179651397431`): `cli-creator` (`LICENSE.txt`).

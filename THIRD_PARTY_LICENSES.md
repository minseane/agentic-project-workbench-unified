# Third-Party Licenses

`agent-workbench` is licensed under the **MIT License** (`LICENSE`, `Copyright (c) 2026 Minsea`), enforcing strict permissive-only vendoring of upstream open-source skill packs carrying verified **MIT**, **Apache-2.0**, or **BSD** licenses with **zero mandatory `mcp:*` dependencies** (**Zero-Orphan MCP-Skill Rule**). Currently `83` curated third-party skills across `12` verified upstream repositories are bundled under `skills/third-party/`, each alongside its verbatim upstream `LICENSE` / `LICENSE.txt` file. Copyleft (`AGPL-3.0`, `GPL-3.0`), non-commercial (`CC-BY-NC`), unlicensed repositories, and skills hard-bound to uninstalled MCP servers (`mcp:*`) are **never vendored** in the Public Starter (for example, `basic-memory`, `tracecat-skills`, and `deep-research` are excluded; `security-review` and `security-and-hardening` provide MIT defensive security coverage).

## Summary of Vendored Packs (`83` Skills Across `12` Packs)

| Directory | Upstream Repository | License | Copyright / Holder | Skill Count |
|---|---|---|---|---:|
| `skills/third-party/obra-superpowers` | `https://github.com/obra/superpowers` | MIT | Jesse Vincent | 15 |
| `skills/third-party/mattpocock-skills` | `https://github.com/mattpocock/skills` | MIT | Matt Pocock | 15 |
| `skills/third-party/everything-claude-code` | `https://github.com/affaan-m/everything-claude-code` | MIT | Affaan Mustafa | 20 |
| `skills/third-party/context-engineering-skills` | `https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering` | MIT | Context Engineering Agent Skills Contributors | 11 |
| `skills/third-party/gstack` | `https://github.com/garrytan/gstack` | MIT | Garry Tan / Y Combinator | 5 |
| `skills/third-party/tronghieu-agent-skills` | `https://github.com/tronghieu/agent-skills` | MIT | Hieu T. Luu | 4 |
| `skills/third-party/addyosmani-agent-skills` | `https://github.com/addyosmani/agent-skills` | MIT | Addy Osmani | 4 |
| `skills/third-party/awesome-copilot` | `https://github.com/github/awesome-copilot` | MIT | GitHub, Inc. | 2 |
| `skills/third-party/osipchuk-agent-skills` | `https://github.com/Osipchuk/agent-skills` | MIT | Evgenii Osipchuk | 2 |
| `skills/third-party/poka-yoke` | `https://github.com/rainmanjam/poka-yoke` | MIT | rainmanjam | 1 |
| `skills/third-party/anthropic-skills` | `https://github.com/anthropics/skills` | Apache-2.0 | Anthropic | 3 |
| `skills/third-party/openai-skills` | `https://github.com/openai/skills` | Apache-2.0 | OpenAI | 1 |

## Upstream License References & Pinned Commits

- **MIT Packs (`obra-superpowers`, `mattpocock-skills`, `everything-claude-code`, `context-engineering-skills`, `gstack`, `tronghieu-agent-skills`, `addyosmani-agent-skills`, `awesome-copilot`, `osipchuk-agent-skills`, `poka-yoke`):** Verbatim upstream `LICENSE` files live at `skills/third-party/<pack>/LICENSE`. *(Note: `deep-research` from `everything-claude-code` is intentionally omitted because it requires optional `mcp:firecrawl`.)*
- **Apache-2.0 Packs:**
  - `anthropic-skills` (`6e83444ffacecd38b93d1be8381967de84a427f6`): `anthropic-pdf` (upstream `skills/pdf`), `mcp-builder`, and `skill-creator`; verbatim Apache 2.0 text at `skills/third-party/anthropic-skills/LICENSE.txt`. *(Note: `doc-coauthoring` remains unvendored because its folder lacks `LICENSE.txt` and `anthropics/skills` has no root license file.)*
  - `openai-skills` (`49f948faa9258a0c61caceaf225e179651397431`): `cli-creator` with verbatim Apache 2.0 `LICENSE.txt` at `skills/third-party/openai-skills/LICENSE.txt`.

<!-- GENERATED FROM docs/adapters/antigravity.md body_sha256=3348b13253956173777bd9a3794218562c6b74c9efef538b62b1a617eed6042d -->
# Antigravity Native Adapter & Optional Projections

> **Optional ADE Integration Guide — Zero Core Lock-In.**
> The Python standard-library engine (`wb.py` / `src/workbench_core/`, `dependencies = []`) runs identically across **Antigravity IDE / CLI**, **Codex CLI**, **Claude Code**, **Cursor**, and **OpenCode**. This guide documents how to leverage Antigravity's native customization, two-phase planning, subagent, workflow, and hook mechanisms on top of the neutral core without adding required dependencies or background overhead.

---

## 1. Zero-Config Discovery (`AGENTS.md` & `.agents/skills/`)

Antigravity automatically traverses upward from your working directory to the repository root (`.git`) to discover workspace rules and skills:

- **Workspace Rules (`AGENTS.md`):** Root `AGENTS.md` (and branch `<branch>/AGENTS.md` inside a project workspace) loads automatically with path-based deduplication. Keep root `AGENTS.md <= 120` lines so progressive disclosure stays fast.
- **Onboarding Slash Skills (`.agents/skills/arborgraft-new/SKILL.md` + legacy `.agents/skills/apwu-new/SKILL.md`):** Discovered automatically via progressive disclosure (only name + description inject until invoked via `/arborgraft-new`, legacy `/apwu-new`, or natural chat). Always keep their LF SHA-256 headers synced to [docs/new-onboarding.md](../new-onboarding.md).
- **On-Demand Skill Routing:** Never dump `skills_index.json` into context or register every third-party skill unconditionally in `.agents/skills/`. Query `python -B wb.py --json route "<english keywords>"` first, then load only the selected `SKILL.md`.

---

## 2. Optional `skills.json` & Plugin Packaging

For teams sharing extra skills outside `.agents/skills/` (for example, local verified packs staged via `skills-sync`), Antigravity supports workspace-relative manifests in `.agents/skills.json` (each entry directory is scanned one level deep):

```json
{
  "entries": [
    {
      "path": "skills/core",
      "exclude": ["experimental-.*"]
    }
  ]
}
```

If packaging a reusable team bundle (skills + rules + optional hooks), follow Antigravity's native plugin directory layout under `.agents/plugins/<plugin_name>/`:

```text
.agents/plugins/<plugin_name>/
├── plugin.json        # {"name": "...", "disabled": true} (ship opt-in when adding hooks)
├── hooks.json         # Optional; native plugins MUST place hooks.json at plugin root
├── rules/AGENTS.md    # Optional consolidated plugin rules
└── skills/<skill>/SKILL.md
```

Setting `"disabled": true` in `plugin.json` lets a plugin ship switched off until a developer explicitly enables it in Antigravity settings or `agy plugin enable <name>`.

---

## 3. Two-Phase `Plan-Execute` Protocol & Executor-Tier Delegation

Antigravity supports split-mode two-phase turns (`enter_plan_mode` / `exit_plan_mode`) that align directly with `config/runtime_profiles.json#split_mode_policy`:

- **Planning / Orchestrator Turn (`Tier 1`):** Reads canonical state, runs read-only recon/design adjudication, verifies contracts (`Gate 1/2`, `W2 Plan Lock`, `Group D Data-Egress`), and emits a bounded execution plan. Delegate bulk scanning or mechanical verification cleanly via Execution turns and deterministic scripts; team-specific delegation rules live in git-ignored `config/runtime_profiles.local.json`.
- **Execution Turn (`Tier 2/3`):** Executes deterministic Python scripts (`verify-core`, `route`, `evolution-diff`, `skill-ablation`), applies bounded edits, runs multi-version test matrices, and hands back early via `enter_plan_mode` if an assumption breaks or a verification fails twice (`Fix-Loop Cap = 2`).
- **Model Neutrality:** Neither the core engine nor this adapter hardcodes proprietary model names or opaque aliases; operators choose Planner and Executor models freely in IDE settings or git-ignored `config/runtime_profiles.local.json`.

---

## 4. Subagents, `/swarm` & `run_workflow` Orchestration Rules

Choose the lightest Antigravity orchestration primitive that fits the write boundaries of the current Wave ([docs/execution-rhythm.md](../execution-rhythm.md) §4; see also [docs/evolution-radar.md](../evolution-radar.md) for offline cadence checks):

| Mechanism | When to Use | Guardrail |
|---|---|---|
| **Inline Single Agent** | Sequential edits or `< 3` tightly coupled files | Default for `V1`/`R1` tasks (`0` orchestration overhead) |
| **`invoke_subagent` (`research` / `self` / `browser`)** | Isolated read-only codebase research, fresh-context Blind QA (`FRESH_CONTEXT_SAME_HOST` fallback when no external CLI is active), or live UI/browser checks | Cap `3–5` active workers; pass-by-reference returns (`<= 15–20` lines); workers never spawn sub-workers |
| **`/swarm` (`depth = 1`)** | User-invoked multi-worker fan-out across **strictly disjoint** `Tier 2/3` `work/staging/<task_id>/` paths | Use `workspace: "share"` for concurrent builders; one accountable Integrator runs `TaskStore.integrate()`; **never** use `/teamwork` on overlapping shared-state writes |
| **`run_workflow` (Python `parallel` / `pipeline` / `phase`)** | Staged multi-file fan-out, corpus sweeps, or multi-angle blind review aggregation where orchestration logic is code | Keep scripts bounded to `JOB` allowlists and emit concise structured receipts |

- **Antigravity Interrupted-Dispatch Recovery (`RESUME FIRST — RE-DISPATCH LAST`):** After a quota/HTTP 429 break, timeout, or context compaction — **BEFORE any file edit** — run `manage_task(Action="list")` and `manage_subagents(Action="list")`, inspect minimal receipts/tail logs (`transcript.jsonl`) of any `errored` subagent, and **resume** genuinely incomplete subagents in-place via `send_message` (and external CLIs via native resume such as `codex exec resume <session_id>`) so prior steps are preserved with `0` duplicate work. Re-dispatch only the verified unfinished delta if native resume fails; never skip a Blind QA track due to same-zone overlap with another reviewer; call `manage_subagents(Action="kill")` only after verifying its complete report was harvested.

---

## 5. Opt-In Disabled-by-Default `PreToolUse` Safety Hook Template

Default installs ship with **zero active background hooks** (`0` latency overhead, `0` daemon state). Teams that want hard local pre-command guardrails in Antigravity (for example, prompting before `git push` or blocking edits to `LOCKED` surfaces) can copy the template below into `.agents/hooks.json` and flip `"enabled": true` locally:

```json
{
  "workbench-pretool-guard": {
    "enabled": false,
    "PreToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "type": "command",
            "command": "python -B -c \"import json,re,sys; p=json.load(sys.stdin); cmd=(p.get('toolCall',{}).get('args',{}).get('CommandLine') or '').strip(); danger=bool(re.search(r'(?i)(?:^|[;&|(\\s])git(?:\\.exe)?\\b.*\\b(?:push|reset\\s+--hard|clean\\s+-[a-z]*f)\\b', cmd)); print(json.dumps({'decision':'force_ask','reason':'Missing CommandLine or high-risk git mutation requires explicit approval'} if (not cmd or danger) else {'decision':'allow'}))\"",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

- **Fail-Closed Default in Hook Example:** Missing or empty `CommandLine` arguments (as well as `git push`, `git -C ... push`, `git reset --hard`, and `git clean -f`) return `"decision": "force_ask"` instead of silently allowing unclassified invocations.
- **Contract Details:** Antigravity sends **camelCase** JSON on `stdin` (`conversationId`, `workspacePaths`, `hookEventName`, `cwd`, `toolCall.name`, `toolCall.args`) and reads `{ "decision": "allow" | "deny" | "ask" | "force_ask", "reason": "..." }` from `stdout`.
- **No Side Effects on Other ADEs:** `.agents/hooks.json` is ignored by non-Antigravity hosts; `python -B wb.py --json lint --check-diff` remains the universal cross-IDE deterministic gate.

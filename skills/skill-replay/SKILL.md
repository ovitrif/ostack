---
name: skill-replay
description: Check a skill change against real past sessions before it ships, replaying sampled turns from Claude Code and Antigravity sessions with the skills before and after the change and reporting fixes and regressions. Use after editing a skill's behaviour text, before promoting a rule to a skill, or when checking whether a skill change works.
license: MIT
metadata:
  version: "0.1.0"
---

# Skill Replay

Replay turns sampled from past agent sessions with the skills before and after a change. The change should fix turns the user corrected and must not break turns the user accepted.

## Private configuration

Read `${XDG_CONFIG_HOME:-~/.config}/ostack/skill-replay/NOTES.md` first when it exists. Keep local workflow triggers and private instructions outside this skill.

The scripts read `config.yaml` from the same directory at runtime. Optional keys are `repo` (default skills repository path), `projects` (Claude Code projects dir), `gemini_brains` (Antigravity brain dirs), `replay_model`, `judge_model`, `session_start_hook` (`path`, `replace_target`, `skill_candidates`), `output_style` (`name`, `file`, `renderer`, `fallback`), `read_commands`, `read_subcommands`, and `extra_not_human`. Missing configuration uses generic defaults. `SKILL_REPLAY_*` environment variables and CLI flags take precedence.

## When to run it

- After any change to a skill's behaviour text (rule, step, description), before pushing: run it on that skill and read the report. Skip it for wording-only edits and for code with its own tests.
- With `--match <regex>` when a change concerns one topic or moved between `SKILL.md` and a reference file.
- Whenever you want evidence that a skill edit helps without regressing accepted turns.

## Run

```bash
R=~/.agents/skills/skill-replay/scripts/replay.py
uv run --with pyyaml python "$R" all <name> --skill <changed-skill> --n 8 --base origin/main --head <skills-repo>
```

- `<name>` is a folder under `${XDG_STATE_HOME:-~/.local/state}/ostack/skill-replay/`.
- `--repo <path>` selects the skills git repository (defaults to `SKILL_REPLAY_REPO`, `config.yaml` `repo`, `--head`'s git root, or the current directory), so one install works across multiple skill repositories.
- `--harness all|claude|gemini` chooses which local session transcripts `mine` samples (default `all`).
- `--model <model>` chooses the replayed model (`claude-*` via `claude -p`, `gemini-*` via `agy`); `--judge-model <model>` chooses the blind labeller and judge (supports both `claude-*` and `gemini-*`).
- `--skill` keeps turns that loaded or name the skill; omit it for a global-rules change.
- `--corrections` keeps only turns the user corrected.
- `--match REGEX` keeps only turns whose prompt, agent text, tool calls or next user message match it.

The steps also run one at a time:

| Command | What it does |
|---|---|
| `mine <name>` | Samples real turns from the last `--days` of Claude Code and Antigravity transcripts into `cases.yaml`. |
| `criteria <name>` | Labels each case `correction`, `accepted` or `unclear` and writes pass and fail criteria. |
| `run <name>` | Replays each labelled case read-only at `--base` and `--head` (a git revision of the skills repo, or a working tree). |
| `judge <name>` | A blind judge checks both replays against the criteria and picks the one the user would prefer. |
| `confirm <name>` | Reruns each fixed, worse or regressed case twice more on each side. |
| `report <name>` | Writes `report.yaml` and `report.md` with each case's outcome (a pass-rate gap of half or more is fixed or a regression; otherwise the judge's preferences give better or worse), passes per side and cost. |

## Reading the report

- A regression (after `confirm`, head passes in at least half fewer runs than base) blocks shipping: read the case and its replays (`runs/<variant>/<case>/<run>/result.yaml`), fix the change and run again.
- Look at worse cases; same-fail cases show what the change does not reach.
- Check a surprising verdict against the case's criteria before acting, since the criteria model sometimes adds its own rule.
- Record the `Verified:` line the report prints in the commit body: `Verified: skill-replay <name>: 8 cases, 2 fixed, 0 better, 5 same, 1 worse, 0 regressions`.

## Limits

- Replayed actions are recorded, not executed, so a replay tests choices rather than runtime results.
- Claude replays get the live session's MCP tool names from stand-in servers (`scripts/mcp_stub.py`; the list is cached in the state directory and refreshed weekly or with `replay.py mcp-catalog`), so no real MCP server starts during a replay; MCP calls are recorded as denied.
- Gemini replays run read-only through `agy`'s deny rules (file reads stay allowed while commands, writes, and MCP calls are recorded as denied) with global skill paths denied so the agent reads the base/head variant in its workspace.
- Each replay costs roughly $0.20 to $0.60 per case and variant depending on the model.

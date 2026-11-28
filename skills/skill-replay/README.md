# skill-replay

Test a skill change against real past agent sessions before pushing it.

`skill-replay` mines real turns from your local Claude Code and Antigravity transcripts, derives pass/fail criteria from how you actually replied next, replays each turn read-only against the base and head versions of your skills, and blind-judges both replays to flag fixes and regressions.

## Usage

Run the full pipeline against a local skills repository:

```bash
uv run --with pyyaml python scripts/replay.py all my-check \
  --skill my-skill --n 8 --base origin/main --head .
```

Switch replay or judge models (supports both `claude-*` and `gemini-*`):

```bash
uv run --with pyyaml python scripts/replay.py all my-check \
  --skill my-skill --model gemini-4-neon-high --judge-model gemini-4-neon-high
```

Run individual steps (`mine`, `criteria`, `run`, `judge`, `confirm`, `report`) to inspect or iterate on cases without re-running everything.

## How it works

1. **Mine:** Samples turns from the last `--days` of Claude Code (`~/.claude/projects`) and Antigravity (`~/.gemini/antigravity*/brain`) transcripts, skipping harness notices, compaction summaries, and secret-like strings.
2. **Criteria:** A tool-less model labels each turn `correction`, `accepted`, or `unclear` from your next message and writes observable pass/fail criteria.
3. **Run (read-only):** Replays each labelled turn twice — once with the `base` skills tree and once with `head`. Writes, edits, and mutating shell/MCP calls are blocked and logged as attempted choices.
4. **Judge & Confirm:** A blind judge scores both replays in randomized order. Any `fixed`, `worse`, or `regression` case is replayed twice more per side to filter out single-run noise.
5. **Report:** Writes `report.yaml` and `report.md` under `${XDG_STATE_HOME:-~/.local/state}/ostack/skill-replay/<name>/` and prints a `Verified:` commit trailer.

## Optional private configuration

Create `${XDG_CONFIG_HOME:-~/.config}/ostack/skill-replay/config.yaml` to set machine-local defaults without modifying this skill:

```yaml
repo: ~/path/to/your/skills
replay_model: claude-opus-5-5
judge_model: claude-sonnet-5-5
read_subcommands:
  mycli: [status, show, list]
```

Optional `NOTES.md` in the same folder holds private workflow reminders for your agents.

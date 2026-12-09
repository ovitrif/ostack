# ostack

Reusable agent skills following the [Agent Skills standard](https://agentskills.io/specification).

## Install

Install with a compatible skills manager:

```bash
npx skills add ovitrif/ostack -g
```

Or copy a directory from `skills/` into your agent's skills directory.

## Skills

| Skill | Purpose |
| - | - |
| [bro](skills/bro/README.md) | Rewrite a bloated reply or any text into the shortest factual version: result first, bullets, no filler, every fact kept. |
| [claude-switch](skills/claude-switch/README.md) | Switch Claude Code and the Claude desktop app between accounts while preserving local sessions, sidebar groups, routines and settings. |
| [grill](skills/grill/README.md) | Interview you in rounds before work starts: only your decisions, each with a recommendation, until you agree. |
| [skill-replay](skills/skill-replay/README.md) | Replay sampled turns from past Claude Code and Antigravity sessions before and after a skill edit and report fixes and regressions. |
| [twin](skills/twin/README.md) | Drive, inspect, capture, and reactively watch physical Android phones, Wear OS watches, and iPhones through Twin Mirror (`twin` CLI) for AI-assisted QA. |

## License

MIT

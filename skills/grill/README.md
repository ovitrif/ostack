# Grill

An interview before work starts. Say "grill me" and the agent asks, in a few rounds, every decision the work needs from you, each with its recommendation, until you both agree. Then it waits for your go.

## Use

- `grill me` or `/grill`: grill the plan or task in the conversation.
- `/grill <topic>`: grill that.

In Codex, type `$grill`. The skill runs only when called; agents do not load it on their own.

Answer a round by number ("1 ok, 2 B, 3 no, because …"), or "ok" to accept every recommendation. Say "wrap up" to end early; the agent lists what stayed open.

## How it works

- It looks up facts itself (code, notes, earlier decisions) and asks only what is yours to decide: scope, priorities, trade-offs, taste, risk.
- Each round asks only questions that do not depend on another open answer, about five at a time in plain words, so later rounds build on earlier ones.
- Routine calls it makes itself and lists as "My call", so you can override them.
- Each question lists its choices in their natural order, then `Recommended:` and a one-line `Why:`.
- It pushes back on contradictions, vague words and reluctant yeses, and parks questions only a prototype can settle.
- Before closing it names up to three ways the plan could fail, writes an "Agreed" list in your words, and waits for you to confirm.

## Private rules

Put house rules that should stay private in `${XDG_CONFIG_HOME:-~/.config}/ostack/grill/NOTES.md`. The skill reads that file first when it exists.

## Credits

Ideas adapted, not copied, from:

- [mattpocock/skills](https://github.com/mattpocock/skills) (MIT): its `grilling` skill: rounds over the decisions whose prerequisites are settled, a recommendation per question, facts looked up rather than asked, and no work before you confirm.
- [obra/superpowers](https://github.com/obra/superpowers) (MIT): its brainstorming skill: mark the agent's own fill-ins apart from what you said.
- [Infinite-Labs-AI/know-your-unknowns-skills](https://github.com/Infinite-Labs-AI/know-your-unknowns-skills) (MIT): ask the questions that change the most first, and none that change nothing.
- [softspark/ai-toolkit](https://github.com/softspark/ai-toolkit) (Apache-2.0): probe a reluctant yes, press vague words for numbers, and spike a looping disagreement.
- [SethGammon/Citadel](https://github.com/SethGammon/Citadel) (MIT): never invent a default for a fork that has none.
- [vibeeval/vibecosystem](https://github.com/vibeeval/vibecosystem) (MIT): surface a clash between answers the moment it appears.
- [OneWave-AI/claude-skills](https://github.com/OneWave-AI/claude-skills) (MIT): its devils-advocate skill: a few ranked failure modes, and saying so when the plan holds up.
- [stolinski/s-stack](https://github.com/stolinski/s-stack): done when someone could start the work without asking a question.

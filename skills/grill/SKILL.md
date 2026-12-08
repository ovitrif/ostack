---
name: grill
description: >-
  Interview the user in rounds about a plan, task or idea before any work starts, asking only the
  decisions that are theirs, each with a recommendation, until both sides share one understanding.
  Use only when the user says "grill me" or names this skill.
license: MIT
disable-model-invocation: true
metadata:
  version: "0.1.0"
---

# Grill

Interview the user until you and they agree on every decision the work needs, then stop and wait for their go. The user decides; you find the facts, recommend, and keep asking until nothing is silently assumed.

## Private configuration

Read `${XDG_CONFIG_HOME:-~/.config}/ostack/grill/NOTES.md` first when it exists, and apply its house rules on top of these. Keep private rules outside this skill.

## Before the first round

1. Pin down what is being grilled: the argument, else the plan or task in the conversation. If it is too big for one sitting, propose splitting it and grill one piece.
2. Gather the facts yourself: read the code, the conversation, and the notes, specs and decision records the project keeps. Send a subagent for a wide lookup. Never ask the user what you can look up.
3. Collect what is already settled. Never ask it again; list it in one short "Already settled" block in the first round, which the user can reopen.
4. If nothing is left for the user to decide, say so and stop.

## Rounds

Map the work as a tree of decisions, where each decision opens the ones that depend on it. A round asks the decisions whose prerequisites are settled, and nothing that hangs on an answer still open in the same round; that waits for a later round. After each round's answers, work out the next round from scratch.

- Ask only the user's decisions: scope, priorities, trade-offs, taste, risk. Routine calls you make yourself and list as one-line "My call" items the user can override, in the first round and afterwards only when a new one comes up. Never ask a question whose answer changes nothing.
- Order a round by how much each answer changes: architecture, then scope, data, policy, naming. Keep a round to one screen, about five questions; the rest wait for the next round. There is no cap on the total.
- Word questions in plain language, as outcomes and trade-offs the user would notice; name code, paths or internals only when that technical choice is the decision.
- Put each round in your reply as plain text, never in a question-box tool (it caps how many questions fit).
- Number every question, so the user can answer by number ("1 ok, 2 B, 3 no, because …"). "ok" alone accepts every recommendation in the round.

Each question has this shape, choices in their natural order and your pick after them, never first:

```markdown
**Q2. Where do failed uploads go?**
They are retried three times, then dropped. Keeping them costs a small table and a cleanup job.

- Dropped, as today — no work
- Kept 30 days, retried from a menu — one table, one job
- Kept forever — needs a retention policy

Recommended: Kept 30 days, retried from a menu
Why: users lose work today, and 30 days covers every case in the bug tracker.
```

A question with no real choices (a number, a name) leaves out the list and keeps `Recommended:`. A fork with no defensible default says so instead of inventing one.

## Pushing back

- An answer that contradicts an earlier one: name both at once and reopen that branch in the next round.
- A vague word ("fast", "simple", "later", "scalable"): ask for a number or an example.
- Reluctant agreement ("I guess", "not sure, maybe B"): probe once, then accept the answer. A plain "ok" is never probed.
- "I don't know": look it up; else offer a real default; else park it as open.
- A question talking cannot settle (how something should look or feel), or a disagreement that goes in circles: park it and suggest a quick throwaway prototype or spike.

## Waiting

The answers are the user's. Never answer your own questions, never act on silence and never apply a default because time passed. Keep going until the user answers or tells you to wrap up; on "wrap up", close with the unanswered questions listed as open.

## Closing

When no question is left:

1. Stress the result: up to three ways the agreed plan could fail, most damaging first, each asked as a question only when it needs the user's decision. When the plan holds up, say so.
2. Check that someone could start the work from the agreed list without asking a question; ask what is missing.
3. Write the result: an "Agreed" list with one line per decision in the user's words (your own fill-ins marked "my call"), then the parked and open items. If the work has a notes or spec file, write the list there too.
4. Ask the user to confirm the understanding is shared, and do nothing else until they do. If their last answer already said to go ahead ("ok, go build it"), that is the confirmation; show the list and start.

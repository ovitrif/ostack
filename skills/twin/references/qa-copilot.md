# AI-assisted QA copilot with Twin

Follow this loop when pairing with a human who is testing an app on physical Android, Wear OS, or iOS devices mirrored in Twin.

## 1. Start the QA session

When the user says to begin QA (or names a run/ticket):

```sh
twin session start <short-name> --json
```

This creates `~/.local/state/twin/sessions/<YYYY-MM-DD_HH-mm-ss>_<short-name>/` with:
- `events.jsonl` — chronological `action` (`actor: "human"` vs `"agent"`) and `screen_changed` events
- `screens/` — settled PNGs saved automatically whenever a screen changes and stabilizes, plus `latest-<device>.png`
- `logs/<device>.log` — live device logs started cleanly at session start

Check `twin session status --json` to confirm all expected devices are mirrored and their log tails are running before the first test case.

## 2. Stay reactively aware (no blind polling)

Avoid fixed 15–30 second polling loops. Instead, wait on real device activity:

```sh
twin wait --for any --match "ERROR|FATAL|Exception|crash|<domain-keyword>" --timeout 60 --json
```

- When the user finishes an interaction and the screen settles, `twin wait` returns immediately with:
  - the triggering `screen_changed` or `log_match` event
  - `latestScreenshots` paths (read the PNG to verify what is actually on screen)
  - `recentActions` (distinguishing `[HUMAN]` and `[AGENT]` actions)
  - `logMatches` captured since the wait began
- Run `twin wait` in a background task between steps if your harness supports async background notifications, so you automatically wake up and comment the moment a payment completes, a screen changes, or an error hits the logs.

## 3. Diagnose "what did I just do?"

When the user asks what went wrong or says *"check what I did in the last minute"*:

1. Run `twin trace --since 60s` to see every `[HUMAN]` and `[AGENT]` tap, swipe, key, button, and `[SCREEN]` transition in order.
2. Open the settled screenshot(s) referenced in the trace (or take a fresh `twin shot`) to verify the current UI.
3. Run `twin logs <device> --tail 100` (or `--match "error|exception|..."`) to match the exact action timestamp against the device log lines.

## 4. Drive devices cleanly (no WDA on iOS)

- **Android & Wear OS:** Run `twin ui android --json` (or `twin ui watch --json`) to inspect elements and their `center` / `tap` coordinates; use `twin ui android --diff --json` after an action to see only what changed.
- **iPhone:** Run `twin ui iphone --json` for labels/values/traits, inspect the settled screenshot (`latest-iphone.png` or `twin shot iphone`) for visual coordinates, then send `twin tap iphone <x> <y>` / `twin swipe` / `twin type` directly through Twin's CoreDevice HID pipe (no WebDriverAgent overlay).
- Keep real-money confirmations, sign-ins, and destructive actions human-driven unless the user explicitly asks you to perform them.

## 5. Close out

When the QA run ends, stop the session so background log tails terminate cleanly and the folder stays preserved for review:

```sh
twin session stop --json
```

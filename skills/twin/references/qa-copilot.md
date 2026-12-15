# AI-assisted QA copilot with Twin

Follow this loop when pairing with a human who is testing an app on physical Android, Wear OS, or iOS devices mirrored in Twin.

## 1. Start the QA session

First check `twin session status --json` so you do not stop or replace another active named QA session unexpectedly. When the user says to begin QA (or names a run/ticket):

```sh
twin session start <short-name> [--process MyApp --process MyAppNotification] --json
```

This creates `~/.local/state/twin/sessions/<YYYY-MM-DD_HH-mm-ss>_<short-name>/` with:
- `events.jsonl` — chronological `action` (`actor: "human"` vs `"agent"`) and `screen_changed` events
- `screens/` — settled PNGs saved automatically whenever a screen changes and stabilizes, plus `latest-<device>.png`
- `logs/<device>.log` — live device logs started cleanly at session start (on iOS, `idevicesyslog` runs with `--no-colors -K -q` by default to drop kernel and daemon noise; pass repeatable `--process <name>` flags to focus on an app and its extensions, or `--raw-syslog` when debugging launches or `SpringBoard`)

If `--process` is set and zero matching lines arrive after 30 seconds, Twin writes a `[twin] notice:` line into `logs/iphone.log` so an unpatched build that does not emit unified `os.Logger` logs is surfaced clearly rather than looking silently empty. Check `twin session status --json` to confirm all expected devices are mirrored and their log tails are running before the first test case. If USB Android/watch devices keep disconnecting unexpectedly, check `pgrep -fl 'adb .*fork-server'` for a stray second ADB server competing for the same USB interface.

## 2. Stay reactively aware (always re-arm, no blind polling)

Avoid fixed 15–30 second polling loops. Instead, wait on real device activity:

```sh
twin wait --for any --match "FATAL EXCEPTION|AndroidRuntime|<exact app log phrase>" --timeout 120 --json
```

- **Keep `--match` specific:** Use exact app log phrases (such as `"Checkout completed|Order failed"`) plus `FATAL EXCEPTION|AndroidRuntime`. Avoid broad words like `payment`, `error`, or `Finished send` that wake on unrelated OS or background SDK trace lines.
- `twin wait` wakes on **all** meaningful changes: mirror-window clicks/swipes, direct finger touches on the physical device, and **external triggers** (a web checkout triggering an OS push notification, an in-app sheet appearing, or a balance/state update arriving on the phone or watch). Minor top-bar clock ticks are filtered out so idle screens stay quiet while notifications and app updates wake you immediately.
- When `twin wait` returns, inspect:
  - the triggering `screen_changed` or `log_match` event
  - `latestScreenshots` paths (read the PNG to verify what is actually on screen)
  - `recentActions` (distinguishing `[HUMAN]` and `[AGENT]` actions sent through Twin Mirror; empty `recentActions` alongside a `screen_changed` means either the user touched the physical device directly or an external event updated the screen)
  - `logMatches` captured since the wait began
- **Never drop the watch mid-session:** In harnesses that support background tasks with async completion notifications, run `twin wait` in the background whenever the user is driving, after handing them a human-gated step (e.g. *"swipe to pay"*), or while waiting for an external event. When it wakes you, tell the user immediately what arrived (e.g. *"Notification appeared"*, *"Payment sheet opened"*, *"You swiped to pay — confirmed"*) and **immediately start the next background `twin wait`** before ending your turn. If a wait hits `timedOut: true` while QA is still active, re-arm it automatically unless the user asked to stop.
- **After your own tap or swipe:** Run a short synchronous `twin wait --device <D> --for screen --timeout 15 --json` right after `twin tap` / `twin swipe` so you wait the exact settle time (~0.5 s) instead of guessing `sleep`.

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

# Twin

Drive, inspect, capture, and reactively watch physical Android phones, Wear OS watches, and iPhones from your AI agent through [Twin](https://github.com/ovitrif/twin).

## Install

```sh
npx skills add ovitrif/ostack --skill twin -g
```

Requires [Twin](https://github.com/ovitrif/twin) installed on macOS with a Twin Mirror window open on your physical device(s).

## What it enables

- **Direct device control (no WebDriverAgent on iOS):** Agents run `twin tap`, `swipe`, `type`, `key`, and `button` through Twin Mirror's live input pipes (scrcpy for Android/Wear OS, CoreDevice HID for iOS). Every agent touch flashes a cyan ripple on screen so you see exactly what it tapped.
- **Unified UI tree inspection:** `twin ui [android|watch|iphone] --json` gives agents structured UI elements (with tap coordinates and `--diff` on Android/Wear OS, and CoreDevice accessibility reading on iOS).
- **Human vs. agent action trace:** Every click, swipe, key press, and screen transition is recorded with `actor: "human"` or `actor: "agent"`. Ask *"check what I did in the last minute and why this error happened"* and the agent reads `twin trace --since 60s` + device logs + settled screenshots.
- **Isolated QA sessions & reactive watching:** `twin session start <name>` creates a clean folder under `~/.local/state/twin/sessions/` with settled screenshots, live device logs, and `events.jsonl`. `twin wait` blocks until a screen actually settles or a log pattern hits — replacing blind 15–30 second polling loops.

## Copy-paste prompts

```text
Start a Twin QA session named checkout-qa and watch my Pixel and iPhone reactively as I test.
```

```text
Check what I did in the last minute on my watch and tell me why that error happened.
```

```text
Inspect the Android UI tree with Twin, tap Settings, and wait for the screen to settle.
```

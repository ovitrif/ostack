---
name: twin
description: >-
  Drive, inspect, capture, and reactively watch physical Android phones, Wear OS
  watches, and iPhones through Twin Mirror (`twin` CLI): tap, swipe, type, inspect
  live UI trees (no WebDriverAgent on iOS), run isolated QA sessions with device
  logs and human-vs-agent action traces, and wait on screen or log changes instead
  of blind polling. Use for live AI-assisted QA on physical devices, checking what
  changed on a phone or watch, or controlling a mirrored device via Twin.
license: MIT
metadata:
  version: "0.1.0"
---

# Twin

Drive, observe, and co-test physical Android phones, Wear OS watches, and iPhones mirrored on macOS through [Twin](https://github.com/ovitrif/twin).

## When to use it

- Use Twin whenever the user is testing or pairing with you on physical devices mirrored in Twin Mirror, asks you to check/control their phone or watch, or starts a live QA session.
- Never use Twin for headless CI, unattended simulator/emulator verification, or automated PR review bots: Twin talks to live desktop mirror windows and physical hardware.
- Never open a mirror window unasked; commands fail clearly if no Twin Mirror window is open.

## Requirements

- [Twin](https://github.com/ovitrif/twin) installed (`Twin.app` + `twin` CLI on `PATH`) with a Twin Mirror window open on the target device(s).
- In Twin Settings, **Agents control devices** (for input) and **Agents read the iPhone** (for iOS UI trees) are on by default.
- For iOS session log streaming, `idevicesyslog` on `PATH` (optional; Android/Wear OS logs use `adb`).

## Commands

Device targets: `android` (or `pixel`), `watch`, `iphone` (or `ios`), `both`, `auto` (sole open device), or a device's serial/UDID/title. Coordinates accept either normalized `0..1` fractions or pixel values (`> 1`).

| Task | Command |
| - | - |
| Start an isolated QA session + log tails | `twin session start [name] [--process P]... [--raw-syslog] [--json]` |
| Stop the active QA session | `twin session stop [--json]` |
| Active session, devices, latest screens, logs | `twin session status [--json]` |
| List historical sessions | `twin session list [--limit 20]` |
| Wait reactively for screen settle or log hit | `twin wait [--device D] [--for any\|screen\|log\|action] [--match PAT] [--timeout 60] [--json]` |
| Stream raw NDJSON events | `twin events [--device D] [--since 60s] [--follow]` |
| Chronological human + agent trace | `twin trace [--since 60s] [--actor all\|human\|agent] [--device D] [--json]` |
| Read session device logs | `twin logs [device] [--tail 80] [--match PAT]` |
| Inspect live UI tree (Android, Watch, iOS) | `twin ui [device] [--json] [--diff] [--all]` |
| Tap (or hold) | `twin tap <device> <x> <y> [--hold MS]` |
| Swipe | `twin swipe <device> <x1> <y1> <x2> <y2> [--ms 320]` |
| Type text | `twin type <device> <text>` |
| Navigation / control key | `twin key <device> <enter\|backspace\|delete\|tab\|escape\|up\|down\|left\|right>` |
| Hardware button | `twin button <device> <home\|back\|lock>` |
| Screenshot | `twin shot [both\|android\|watch\|iphone]` |
| Record MP4 | `twin record start\|stop [both\|android\|watch\|iphone]` |

## Core rules

- **Twin never touches the Mac's mouse or keyboard:** Every agent command (`tap`, `swipe`, `type`, `key`, `button`, `shot`, `ui`, `wait`, `trace`, `logs`) goes over Twin's local socket straight to the device stream (scrcpy on Android and Wear OS, CoreDevice on iPhone). It never moves the host pointer, sends host keystrokes or takes window focus once a mirror window is open, so drive the devices while the user keeps working or playing on the Mac. Only opening a new mirror window brings it forward.
- **Fence QA runs in a session:** Check `twin session status --json` first so you do not overwrite another agent's active named QA session. When starting a new QA run, call `twin session start <name>`. On iOS, Twin strips ANSI colors, kernel spam, and noisy system daemons from `idevicesyslog` by default; pass repeatable `--process <name>` flags (e.g. `--process MyApp --process MyAppNotification`) to focus `logs/iphone.log` and `twin wait --match` on an app and its extensions, or `--raw-syslog` when you need raw kernel or launch-daemon output (such as `SpringBoard`). If a `--process` filter matches no real lines after 30 seconds, Twin appends a `[twin] notice:` line to `logs/iphone.log` (for example when a build does not emit unified `os.Logger` logs). Twin captures baseline screenshots and isolates events, settled screenshots, and auto-reconnecting device log files under `~/.local/state/twin/sessions/<timestamp>_<name>/` (outside named sessions, Twin Mirror still keeps a rolling `live/` trace so `twin trace --since 60s` always works).
- **React instead of polling — and always re-arm:** Never loop `sleep 15` / `sleep 30` taking blind screenshots. Use `twin wait --for any --match "FATAL EXCEPTION|AndroidRuntime|<exact app phrase>" --timeout 120 --json` as a background task so you wake up the instant a screen settles or a relevant log fires — whether from a user tap/swipe, a physical touch on the device, or an external trigger (web checkout, incoming push notification, in-app sheet, or balance update). Match **exact app log phrases** rather than broad single words (like `payment` or `error`) that wake on noisy background/OS logs. After reporting what happened or handing a human-gated step to the user, **immediately re-arm the next background `twin wait`** so the session never goes unguarded until `twin session stop`.
- **Inspect before tapping:** Prefer `twin ui <device> --json` (and `--diff` after actions) to find exact `center` / `tap` coordinates on Android and Wear OS, or read the latest settled PNG before tapping on iOS. Right after your own `twin tap` or `twin swipe`, run a short synchronous `twin wait --device <D> --for screen --timeout 15 --json` instead of `sleep`. Every agent tap or swipe flashes a cyan indicator on the mirror window and logs as `actor: "agent"`.
- **Check fresh state before answering:** Before commenting on a screen or diagnosing an error ("check what I did in the last minute"), read `twin trace --since 60s`, the latest settled PNG (`twin session status` or `twin shot`), and `twin logs [device]`. Note that `twin trace` attributes clicks/keys sent through the Twin Mirror window (`[HUMAN]` vs `[AGENT]`); a `[SCREEN]` change with empty `recentActions` means either the user touched the physical device directly or an external event updated the app.
- **Respect human-gated actions:** On live accounts, real-money wallets, or destructive flows, let the human drive sensitive confirmations unless they explicitly ask you to tap them.

For the full human+AI live QA copilot loop, read [references/qa-copilot.md](references/qa-copilot.md).

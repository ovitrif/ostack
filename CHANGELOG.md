# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.7] - 2026-12-27

### Fixed
- `claude-switch`: A terminal session kept running by a background job that an app registered is found too, not only by one with its own file in `~/Library/LaunchAgents`.

## [0.3.6] - 2026-12-27

### Changed
- `bro`, `claude-switch`, `grill`, `skill-replay`, `twin`: Descriptions are under 200 characters, so agents that cut a long skill list show them whole.

### Fixed
- `skill-replay`: `confirm` replays the versions and model the run compared, instead of its own defaults, unless a flag names others.

## [0.3.5] - 2026-12-27

### Fixed
- `skill-replay`: App notices about other sessions, messages from agents and the summaries a compaction leaves are no longer sampled as the user's prompts; in one week of transcripts they were more than half of them. Replays also stop writing throwaway transcripts beside the real ones.

## [0.3.4] - 2026-12-27

### Fixed
- `skill-replay`: Claude replays start with the variant's session-start rules again; since 0.2.0 the mark that keeps the user's own hooks quiet silenced them too, so a change to a global-rules skill was tested without its text in context.

## [0.3.3] - 2026-12-27

### Fixed
- `claude-switch`: A wake counts as delivered when the session's transcript changes, since the app now starts sessions with `--args-from-env` and the process check alone reported every wake as failed; scripts run on Python 3.12, where plyvel-ci has wheels; the default wake text keeps every hold; the skill warns against signing the stock app in as another account and says which side of a dry-run difference wins.

## [0.3.2] - 2026-12-18

### Changed
- `claude-switch`: Every loaded keeper LaunchAgent rebuilds its tmux pane on a switch (unless it resumes another session), so the pane starts with its launcher's current flags; the sidebar tree nests a session under the parent chosen with the app's Nest under.

## [0.3.1] - 2026-12-18

### Changed
- `twin`: State that agent commands never touch the Mac's mouse, keyboard or window focus, so agents drive devices while the user keeps using the Mac.

## [0.3.0] - 2026-12-17

### Changed
- `skill-replay`: Claude replays see the same MCP tools as a live session through stand-in servers that start no real MCP server, so a replay can no longer touch a desktop app or a protected folder; `mcp-catalog` refreshes the tool list, which is otherwise refreshed weekly.

## [0.2.4] - 2026-12-15

### Changed
- `twin`: Document iPhone syslog noise filtering defaults, repeatable `--process` filtering for apps and extensions, `--raw-syslog`, and the 30-second empty-filter notice on `twin session start`.

## [0.2.3] - 2026-12-14

### Fixed
- `skill-replay`: Serialize Antigravity CLI (`agy`) startup behind a cross-process auth lock until silent authentication settles, preventing concurrent hourly token refreshes from racing macOS Keychain writes while keeping model turns parallel.

## [0.2.2] - 2026-12-09

### Changed
- `twin`: Advise exact `--match` log phrases to avoid noisy background wakes, clarify that direct physical touches show as `[SCREEN]` changes with empty `recentActions`, check `twin session status` before starting/stopping a session, and note checking for duplicate ADB servers when USB devices drop.

## [0.2.1] - 2026-12-09

### Changed
- `twin`: Require re-arming `twin wait` in the background after every reply or human-gated step, document waking on external triggers (web/Shop payments, push notifications, in-app sheets), and add `watch` as a direct screenshot/record target.

## [0.2.0] - 2026-12-09

### Added
- `twin`: Drive, inspect, capture, and reactively watch physical Android phones, Wear OS watches, and iPhones through Twin Mirror (`twin` CLI) for AI-assisted QA.
- `grill`: Interview the user in rounds before work starts, surfacing only their decisions with recommendations until aligned.
- `skill-replay`: Replay sampled turns from past Claude Code and Antigravity sessions before and after a skill edit and report fixes and regressions, defaulting the judge to Opus.
- `bro`: Rewrite bloated replies or text into the shortest factual version with result first, bullets, no filler, and every fact kept.

### Changed
- `claude-switch`: Safer app restarts, wake reports, and created-time session sorting.

### Fixed
- `claude-switch`, `bro`: Fix wake return handling, zoom precedence, fresh account handling, and examples.

## [0.1.1] - 2026-10-28

### Added
- `claude-switch`: Switch Claude Code and the Claude desktop app between accounts while preserving local sessions, sidebar groups, routines, and settings, with prompt use examples.

### Fixed
- `claude-switch`: Resume delegated work after switching accounts.

[Unreleased]: https://github.com/ovitrif/ostack/compare/v0.3.7...HEAD
[0.3.7]: https://github.com/ovitrif/ostack/compare/v0.3.6...v0.3.7
[0.3.6]: https://github.com/ovitrif/ostack/compare/v0.3.5...v0.3.6
[0.3.5]: https://github.com/ovitrif/ostack/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/ovitrif/ostack/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/ovitrif/ostack/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/ovitrif/ostack/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/ovitrif/ostack/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/ovitrif/ostack/compare/v0.2.4...v0.3.0
[0.2.4]: https://github.com/ovitrif/ostack/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/ovitrif/ostack/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/ovitrif/ostack/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/ovitrif/ostack/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/ovitrif/ostack/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/ovitrif/ostack/releases/tag/v0.1.1

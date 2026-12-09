# Public skills

Publish generic functionality and synthetic examples. Keep personal account details, operating habits, private instructions and local configuration outside this repository. Review prose and fixtures as well as code before publication.

Each skill is the sole implementation. Read optional machine-local settings from `${XDG_CONFIG_HOME:-~/.config}/ostack/<skill>/` and runtime state from `${XDG_STATE_HOME:-~/.local/state}/ostack/<skill>/`. Never import private companion files into this repository.

For every user-facing skill addition or change, add a one-line entry under `## [Unreleased]` in `CHANGELOG.md` (Keep a Changelog format: `Added`, `Changed`, `Fixed`).

## Versions and tags

This repository is built in public: push finished skill commits to `main` and their release tags directly, without asking Ovi first. The publication review above still applies before each push.

Every push that changes a skill ships as a release: one signed, annotated tag per push, never a push of skill changes left untagged.

1. Pick the version from the changes since the last tag (Semantic Versioning, `0.x` while young): a new skill or new behaviour bumps the minor (`0.2.0`), fixes and wording the patch (`0.2.1`).
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [<version>] - <YYYY-MM-DD>`, add an empty `## [Unreleased]` above it, and update the compare links at the bottom. Commit as `chore: release <version>`.
3. Tag that commit with the release's main changes as the message: a one-line title naming the headline change, a blank line, then that version's changelog section as written (`--cleanup=verbatim` keeps its `###` headings):

   ```bash
   git tag -s v0.2.0 --cleanup=verbatim -F notes.txt   # notes.txt: "ostack 0.2.0: twin and grill skills", blank line, the section
   git push origin main v0.2.0
   ```

4. Check it: `git tag -n20 v0.2.0` shows the notes and `git tag -v v0.2.0` a good signature.

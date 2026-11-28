"""Optional machine-local settings for skill-replay; keep personal paths and rules outside this repository."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


def config_path() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "ostack/skill-replay/config.yaml"


def state_dir() -> Path:
    override = os.environ.get("SKILL_REPLAY_STATE")
    if override:
        return Path(override).expanduser()
    root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return root / "ostack/skill-replay"


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text())
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a settings mapping")
    for key in ("repo", "projects", "replay_model", "judge_model"):
        if key in raw and not isinstance(raw[key], str):
            raise ValueError(f"{path}: {key} must be text")
    for key in ("gemini_brains", "read_commands", "extra_not_human"):
        if key in raw and not (isinstance(raw[key], list) and all(isinstance(x, str) for x in raw[key])):
            raise ValueError(f"{path}: {key} must be a list of strings")
    for key in ("session_start_hook", "output_style", "read_subcommands"):
        if key in raw and not isinstance(raw[key], dict):
            raise ValueError(f"{path}: {key} must be a mapping")
    if "read_subcommands" in raw:
        for cmd, subs in raw["read_subcommands"].items():
            if not isinstance(cmd, str) or not (isinstance(subs, list) and all(isinstance(x, str) for x in subs)):
                raise ValueError(f"{path}: read_subcommands.{cmd} must be a list of strings")
    return raw

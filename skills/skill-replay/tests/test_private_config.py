import importlib.util
from pathlib import Path

import pytest


def load(monkeypatch, tmp_path, text=None):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    if text is not None:
        path = tmp_path / "ostack/skill-replay/config.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(text)
    spec = importlib.util.spec_from_file_location("isolated_sr_config", Path(__file__).parents[1] / "scripts/private_config.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_defaults_and_empty_config(monkeypatch, tmp_path):
    assert load(monkeypatch, tmp_path).load_config() == {}
    assert load(monkeypatch, tmp_path, "# comment only\n").load_config() == {}


def test_loads_optional_config_fields(monkeypatch, tmp_path):
    cfg = load(monkeypatch, tmp_path, (
        "repo: ~/skills\n"
        "replay_model: my-model\n"
        "judge_model: my-judge\n"
        "read_subcommands:\n"
        "  mycli: [status, show]\n"
    )).load_config()
    assert cfg["repo"] == "~/skills"
    assert cfg["read_subcommands"] == {"mycli": ["status", "show"]}


def test_rejects_invalid_config(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="read_subcommands"):
        load(monkeypatch, tmp_path, "read_subcommands: not-a-map\n").load_config()

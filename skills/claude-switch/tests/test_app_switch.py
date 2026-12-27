import importlib
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def tasks(folder, *items):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scheduled-tasks.json").write_text(json.dumps({"scheduledTasks": list(items)}))


def read(folder):
    return {t["id"]: t["enabled"] for t in json.loads((folder / "scheduled-tasks.json").read_text())["scheduledTasks"]}


def test_recurring_routines_follow_the_switch(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    monkeypatch.setattr(mod, "SESSIONS", tmp_path)
    source, target = tmp_path / "source/org", tmp_path / "target/org"
    tasks(source,
          {"id": "review", "displayName": "daily-report", "cronExpression": "0 8 * * *", "enabled": True, "lastRunAt": "2026-01-01"},
          {"id": "new", "cronExpression": "0 9 * * *", "enabled": True},
          {"id": "once", "fireAt": 1, "enabled": True})
    tasks(target, {"id": "review", "displayName": "Daily report", "cronExpression": "0 7 * * *", "enabled": False, "lastRunAt": "2026-01-02"})

    assert len(mod.move_routines("target/org", dry=True)) == 2
    assert read(target) == {"review": False}  # a dry run writes nothing

    mod.move_routines("target/org", dry=False)
    assert read(target) == {"review": True, "new": True}
    assert read(source) == {"review": False, "new": False, "once": True}  # one-shot tasks stay put
    moved = {t["id"]: t for t in json.loads((target / "scheduled-tasks.json").read_text())["scheduledTasks"]}["review"]
    # The definition travels (a rename, a new schedule); the target keeps its newer last run.
    assert (moved["displayName"], moved["cronExpression"], moved["lastRunAt"]) == ("daily-report", "0 8 * * *", "2026-01-02")


def test_layout_follows_the_switch(tmp_path, monkeypatch):
    import plyvel
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    monkeypatch.setattr(mod.Path, "home", lambda: tmp_path)
    src, dst = tmp_path / "src", tmp_path / "dst"
    for p, panes in ((src, "left"), (dst, "old")):
        (p / "Local Storage/leveldb").mkdir(parents=True)
        db = plyvel.DB(str(p / "Local Storage/leveldb"), create_if_missing=True)
        db.put(mod.LS_PREFIX + b"desktop-frame.paneStore.v1", b"\x01" + panes.encode())
        db.put(mod.LS_PREFIX + b"dframe-store", b"\x01" + p.name.encode())
        db.close()
        (p / "claude_desktop_config.json").write_text(json.dumps(
            {"preferences": {"epitaxyPrefs": {"desktop-frame.paneStore.v1": panes, "groups": p.name}}}))
    (src / "session-popouts.json").write_text('{"popouts": ["remote-cli"]}')

    mod.carry_layout(src, dst, dry=False)
    db = plyvel.DB(str(dst / "Local Storage/leveldb"))
    assert db.get(mod.LS_PREFIX + b"desktop-frame.paneStore.v1") == b"\x01left"
    assert db.get(mod.LS_PREFIX + b"dframe-store") == b"\x01dst"  # groups stay the account's own
    db.close()
    prefs = json.loads((dst / "claude_desktop_config.json").read_text())["preferences"]["epitaxyPrefs"]
    assert prefs == {"desktop-frame.paneStore.v1": "left", "groups": "dst"}
    assert (dst / "session-popouts.json").read_text() == '{"popouts": ["remote-cli"]}'


def test_restart_keeps_the_panes_exports(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    start = '"zsh -ic \'export TOKEN=\\"\\${A:-\\$B}\\"; claude -n x --continue \'\\"\'\\"\'go\'\\"\'\\"\'; exec zsh -il\'"'

    class Out:
        stdout = start
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: Out)
    assert mod.shell_prefix("%0") == 'export TOKEN="${A:-$B}"; '
    Out.stdout = "\"claude -n memory 'go'; exec zsh -il\""
    assert mod.shell_prefix("%1") == ""


def test_running_sessions_are_not_woken_again(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    monkeypatch.setattr(mod, "SESSIONS", tmp_path)
    folder = tmp_path / "acct/org"
    folder.mkdir(parents=True)
    (folder / "local_a.json").write_text(json.dumps({"cliSessionId": "aaaa-1"}))
    (folder / "local_b.json").write_text(json.dumps({"cliSessionId": "bbbb-2"}))

    class Out:
        stdout = "/x/claude --output-format stream-json --resume=aaaa-1 -p\n/bin/zsh\n"
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: Out)
    assert mod.running_sessions() == {"local_a"}


def test_a_wake_shows_in_the_transcript(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    monkeypatch.setattr(mod, "SESSIONS", tmp_path / "sessions")
    monkeypatch.setattr(mod, "PROJECTS", tmp_path / "projects")
    (tmp_path / "sessions/acct/org").mkdir(parents=True)
    (tmp_path / "sessions/acct/org/local_a.json").write_text(json.dumps({"cliSessionId": "aaaa-1"}))
    (tmp_path / "projects/-r").mkdir(parents=True)
    transcript = tmp_path / "projects/-r/aaaa-1.jsonl"
    transcript.write_text("{}\n")
    import os
    os.utime(transcript, (100, 100))
    assert not mod.transcript_since("local_a", 200)
    assert mod.transcript_since("local_a", 50)
    assert not mod.transcript_since("local_missing", 50)


def test_open_panes_persist_without_activity_filter(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import app_switch as mod
    import local_storage
    monkeypatch.setattr(mod, "AWAKE", tmp_path / "awake.json")
    monkeypatch.setattr(mod, "SESSIONS", tmp_path / "sessions")
    folder = tmp_path / "sessions/acct/org"
    folder.mkdir(parents=True)
    for sid in ("local_a", "local_idle"):
        (folder / f"{sid}.json").write_text(json.dumps({"title": sid}))
    store = {"state": {"lastPrimaryCodeSession": {"id": "local_a"},
                       "extraPanesByMode": {"code": [{"ref": {"id": "local_idle"}}]}}}
    (tmp_path / "claude_desktop_config.json").write_text(json.dumps(
        {"preferences": {"epitaxyPrefs": {mod.LAYOUT_KEYS[0]: store}}}))
    class DB:
        def get(self, key): return None
        def close(self): pass
    monkeypatch.setattr(local_storage, "open_copy", lambda _: DB())
    assert mod.remember_awake(tmp_path, False) == {"local_a", "local_idle"}
    assert set(json.loads(mod.AWAKE.read_text())["sessions"]) == {"local_a", "local_idle"}


def test_wake_names_pick_live_sessions(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    monkeypatch.setattr(mod, "SESSIONS", tmp_path)
    for scope, sid, title, at, archived in [("other/org", "local_new", "api-fix", 2, False),
                                            ("target/org", "local_old", "api-fix", 1, False),
                                            ("other/org", "local_gone", "notes", 3, True),
                                            ("other/org", "local_os", "notes", 1, False)]:
        (tmp_path / scope).mkdir(parents=True, exist_ok=True)
        (tmp_path / scope / f"{sid}.json").write_text(
            json.dumps({"title": title, "lastActivityAt": at, "isArchived": archived}))
    assert mod.wake_choice("api-fix, notes") == {"local_new", "local_os"}  # newest live one per title
    assert mod.wake_choice("old") == {"local_old"}  # a local id, with or without its prefix
    try:
        mod.wake_choice("missing")
    except SystemExit as error:
        assert "missing" in str(error)
    else:
        raise AssertionError("an unknown name must stop the switch")



def test_port_groups_keeps_target_ids_and_target_only_members(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("port_groups", None)
    mod = importlib.import_module("port_groups")

    def profile(name, scope, groups, assignments):
        d = tmp_path / name
        d.mkdir()
        sections = {"sections": [{"id": "pinned"}] + [{"id": g["id"], "name": g["name"]} for g in groups]}
        (d / "claude_desktop_config.json").write_text(json.dumps({"preferences": {"epitaxyPrefs": {
            "dframe-group-scopes": {scope: {"groups": groups, "assignments": assignments}},
            "dframe-code-sections": {scope: sections}}}}))
        return d

    src = profile("src", "a/o", [{"id": "cg-s1", "name": "Rel"}, {"id": "cg-s2", "name": "New"}],
                  {"code:local_x": "cg-s1", "code:local_y": "cg-s2"})
    dst = profile("dst", "b/o", [{"id": "cg-t1", "name": "Rel"}, {"id": "cg-t9", "name": "Gone"}],
                  {"code:local_x": "cg-t9", "code:local_only": "cg-t1", "code:local_lost": "cg-t9"})
    groups, sections, names = mod.plan(src, "a/o", dst, "b/o", {"local_x", "local_y"})
    ids = [g["id"] for g in groups["groups"]]
    assert ids[0] == "cg-t1" and ids[1].startswith("cg-") and ids[1] != "cg-s2"
    assert groups["assignments"] == {"code:local_x": "cg-t1", "code:local_y": ids[1], "code:local_only": "cg-t1"}
    assert [s["id"] for s in sections["sections"]] == ["pinned", *ids]


def test_the_left_accounts_sidebar_wins(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    mod = importlib.import_module("app_switch")
    monkeypatch.setattr(mod, "SESSIONS", tmp_path)
    left, stale, target = tmp_path / "source/org", tmp_path / "target/org", tmp_path / "other/org"
    for folder in (left, stale, target):
        folder.mkdir(parents=True)

    def put(folder, sid, **fields):
        (folder / f"local_{sid}.json").write_text(json.dumps({"title": sid, "lastActivityAt": 1, **fields}))

    put(left, "old", isArchived=True, lastActivityAt=1)
    put(stale, "old", isArchived=False, lastActivityAt=5)  # newer, but on an account not left
    put(target, "old", isArchived=False, lastActivityAt=5)
    put(left, "renamed", title="new name")
    put(target, "renamed", title="old name")
    put(target, "gone")
    (left / "deleted_gone").write_text("")
    put(stale, "only-there", lastActivityAt=9)

    mod.copy_missing("other/org", dry=False, src_scope="source/org")
    got = {p.stem[6:]: json.loads(p.read_text()) for p in target.glob("local_*.json")}
    assert got["old"]["isArchived"] is True  # archived where it was left
    assert got["renamed"]["title"] == "new name"
    assert got["gone"]["isArchived"] is True  # deleted on the account left
    assert "only-there" in got  # a live session the left account lacks still comes
    assert json.loads((target / "archived-sessions.idx").read_text())["archived"] == ["local_gone", "local_old"]


def _mod(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("app_switch", None)
    return importlib.import_module("app_switch")


def test_a_dead_target_login_stops_the_switch(monkeypatch):
    import pytest
    mod = _mod(monkeypatch)

    class Out:
        stdout = json.dumps({"accounts": [{"number": 2, "usageStatus": "re-login needed"},
                                          {"number": 1, "usageStatus": "ok"}]})
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: Out)
    with pytest.raises(SystemExit) as stop:
        mod.check_login("2", {"email": "b@x"})
    assert "re-login needed" in str(stop.value) and "cswap add" in str(stop.value)
    mod.check_login("1", {"email": "a@x"})  # a working login passes


def test_keeper_counts_a_launch_agent_unless_it_resumes_another_session(monkeypatch):
    mod = _mod(monkeypatch)
    programs = {"com.example.session.memory": "keeper.py run --name memory --resume s-1",
                "com.example.session.security": "keeper.py run --name security",
                "com.example.session.dispatch": "keeper.py run --name dispatch"}

    def launchctl(cmd, **_kw):
        class Out:
            stdout = "PID\tStatus\tLabel\n1\t0\tcom.example.session.memory\n2\t0\tcom.example.session.security\n-\t0\tcom.example.session.dispatch\n"
        if cmd[1] == "print":
            label = cmd[2].rpartition("/")[2]
            Out.stdout = (f"{cmd[2]} = {{\n\tpath = (submitted by an app)\n\tprogram = /bin/zsh\n\targuments = {{\n\t\t/bin/zsh\n\t\t-lc\n"
                          f"\t\t{programs[label]}\n\t}}\n\n\tpid = 1\n}}\n")
        return Out
    monkeypatch.setattr(mod.subprocess, "run", launchctl)
    assert mod.keeper("memory", "s-1") == "com.example.session.memory"
    assert mod.keeper("memory", "s-2") is None  # it would resume another conversation
    assert mod.keeper("security", "s-3") == "com.example.session.security"  # it continues its own way
    assert mod.keeper("dispatch", "s-4") is None  # its job is not running


def test_an_unkept_pane_not_on_a_shell_is_never_typed_into(monkeypatch, capsys):
    mod = _mod(monkeypatch)
    sent = []
    monkeypatch.setattr(mod, "keeper", lambda name, sid: None)
    monkeypatch.setattr(mod, "pane_cli", lambda pane, old=None: None)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(mod, "tmux_out", lambda *a: "work" if "#{session_name}" in a else "node")

    def run(cmd, **k):
        sent.append(cmd)
        return type("R", (), {"stdout": "", "returncode": 0})
    monkeypatch.setattr(mod.subprocess, "run", run)
    out = mod.restart_remote_control("a@x", False, [{"pid": 1, "pane": "%3", "name": "w", "session": "s",
                                                     "argv": ["claude"], "prefix": ""}])
    assert out == [] and not any("send-keys" in c for c in sent)
    assert "not a shell" in capsys.readouterr().out


def test_wake_report_reads_assistant_turns_after_the_wake(tmp_path, monkeypatch):
    mod = _mod(monkeypatch)
    monkeypatch.setattr(mod, "PROJECTS", tmp_path / ".claude/projects")
    proj = tmp_path / ".claude/projects/p"
    proj.mkdir(parents=True)
    (proj / "c1.jsonl").write_text("\n".join(json.dumps(e) for e in [
        {"type": "assistant", "timestamp": "2026-11-06T10:00:00Z", "message": {"content": [{"type": "text", "text": "old"}]}},
        {"type": "user", "timestamp": "2026-11-06T12:00:00Z"},
        {"type": "assistant", "timestamp": "2026-11-06T12:00:05Z", "message": {"content": [{"type": "text", "text": "helpers checked"}]}}]))
    since = mod.time.mktime(mod.time.strptime("2026-11-06T11:00:00", "%Y-%m-%dT%H:%M:%S")) - mod.time.timezone
    assert mod.answered("c1", since) == (True, "helpers checked")
    assert mod.answered("c2", since) == (False, "no transcript")


def test_wake_returns_woken_sessions_when_waker_cmd_unset(monkeypatch):
    mod = _mod(monkeypatch)
    monkeypatch.setattr(mod, "WAKER_CMD", "")
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    monkeypatch.setattr(mod, "wake_here", lambda sessions, text, primary: {"local_b": "b"})
    side = {"sessions": {
        "local_a": {"title": "a", "archived": False},
        "local_b": {"title": "b", "archived": False},
    }}
    woken = mod.wake(side, "u@x", dry=False, awake={"local_a", "local_b"})
    assert woken == {"local_a": "a"}

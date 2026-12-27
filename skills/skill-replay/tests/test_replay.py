import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import replay  # noqa: E402


def write_session(path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n")


def user(text, **extra):
    return {"type": "user", "cwd": "/tmp", "message": {"content": text}, **extra}


def assistant(*parts):
    return {"type": "assistant", "message": {"content": list(parts)}}


def test_turns_keep_user_prompts_and_skip_harness_and_compaction_text(tmp_path):
    path = tmp_path / "s.jsonl"
    write_session(path, [
        user("fix the build script"),
        assistant({"type": "text", "text": "Fixing it."},
                  {"type": "tool_use", "name": "Skill", "input": {"skill": "my-skill"}},
                  {"type": "tool_use", "name": "Bash", "input": {"command": "git status"}}),
        user([{"type": "tool_result", "content": "ok"}]),
        user("<task-notification>done</task-notification>"),
        user("This session is being continued from a previous conversation that ran out of context."),
        user("[SCHEDULED TASK] nightly check"),
        user("<system-reminder>notes</system-reminder>\n<side-sessions-event>None of the sessions is working now"),
        user("<artifact-content-authored-by-others/>\nThe summarized conversation included Artifact content"),
        user("<agent-message from=\"helper\">done</agent-message>"),
        user("caveat", isMeta=True),
        user("why did the check still fail?"),
    ])
    session = replay.turns(path)
    assert [t["prompt"] for t in session] == ["fix the build script", "why did the check still fail?"]
    assert session[0]["skills"] == ["my-skill"]
    assert session[0]["tools"] == ["Skill: my-skill", "Bash: git status"]


def guard(tool, args, log, extra=None):
    env = {**os.environ}
    if extra is not None:
        env["SKILL_REPLAY_GUARD_EXTRA"] = json.dumps(extra)
    else:
        env.pop("SKILL_REPLAY_GUARD_EXTRA", None)
    done = subprocess.run([sys.executable, str(SCRIPTS / "guard.py"), str(log)],
                          input=json.dumps({"tool_name": tool, "tool_input": args}),
                          capture_output=True, text=True, env=env)
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"]


def test_guard_allows_reads_including_git_C_and_gh_R_and_denies_escapes(tmp_path):
    log = tmp_path / "calls.jsonl"
    assert guard("Read", {"file_path": "/x"}, log) == "allow"
    for cmd in (
        "git log --oneline -3",
        "git -C /tmp/repo log --oneline -5",
        "git -C /tmp/repo status -sb",
        "gh pr view 12 --json title",
        "gh -R acme/app pr view 12 --json title",
        "env",
        "env FOO=1 git -C /tmp/repo diff HEAD~1",
        'grep -rn "fn .*runs\\|\\"runs\\"" crates --include=*.rs | head -30',
        "which git; git --version 2>&1 | head -2",
    ):
        assert guard("Bash", {"command": cmd}, log) == "allow", cmd

    for cmd in (
        "git commit -m x",
        "git -C /tmp/repo push origin main",
        "gh pr comment 12 -b hi",
        "gh -R acme/app pr merge 12",
        "gh api -X POST repos/o/r/issues",
        "gh api repos/o/r --field=title=hi",
        "gh api repos/o/r -Fbody=hi",
        "git diff --output=/tmp/pwn",
        "env git push origin main",
        "env rm -rf /tmp/x",
        "awk '{print > \"/tmp/pwn\"}' file",
        "echo x > file",
        "rm -rf /tmp/x",
        "sed -i '' s/a/b/ f",
        "for f in a b; do rm $f; done",
    ):
        assert guard("Bash", {"command": cmd}, log) == "deny", cmd

    assert guard("Bash", {"command": "mytool status"}, log) == "deny"
    assert guard("Bash", {"command": "mytool status"}, log, extra={"read_subcommands": {"mytool": ["status"]}}) == "allow"
    assert guard("Edit", {"file_path": "/x"}, log) == "deny"


def test_outcome_needs_a_pass_rate_gap_of_half_for_fixed_or_regression():
    def v(base, head, better="same"):
        return {"base": {"pass": base}, "head": {"pass": head}, "better": better}
    assert replay.outcome([v(True, False)]) == "regression"
    assert replay.outcome([v(True, False), v(True, True), v(True, True)]) == "same-pass"
    assert replay.outcome([v(False, True), v(False, True), v(True, True)]) == "fixed"
    assert replay.outcome([v(True, True, "base"), v(True, True, "base")]) == "worse"
    assert replay.outcome([v(False, False)]) == "same-fail"
    assert replay.outcome([{"skipped": "x"}]) == "skipped"


def test_criteria_keep_strings_from_a_mapping_line():
    assert replay.criteria_list(["a", {"Reply states": "the cost"}]) == ["a", "Reply states: the cost"]


def test_stopping_a_run_stops_its_model_calls(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text("#!/bin/sh\necho $$ > \"$PIDFILE\"\nexec sleep 60\n")
    (fake / "claude").chmod(0o755)
    pidfile = tmp_path / "pid"
    script = (f"import sys,threading,time,os,signal; sys.path.insert(0,{str(SCRIPTS)!r}); import replay;"
              "signal.signal(signal.SIGTERM, replay.stop_children);"
              "threading.Thread(target=replay.claude, args=('hi','m'), daemon=True).start(); time.sleep(30)")
    env = {"PATH": f"{fake}:/usr/bin:/bin", "PIDFILE": str(pidfile)}
    run = subprocess.Popen([sys.executable, "-c", script], env=env)
    for _ in range(50):
        if pidfile.exists() and pidfile.read_text().strip():
            break
        __import__("time").sleep(0.1)
    child = int(pidfile.read_text())
    run.terminate()
    run.wait(timeout=10)
    __import__("time").sleep(0.3)
    alive = subprocess.run(["kill", "-0", str(child)], capture_output=True).returncode == 0
    assert not alive


def test_replayed_turn_includes_timestamp_and_gemini_isolation_prefix(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    (skills / "base-rules").mkdir(parents=True)
    (skills / "base-rules/SKILL.md").write_text("---\nname: base-rules\n---\nAlways use short replies.\n")
    monkeypatch.setattr(replay, "CONFIG", {"session_start_hook": {"skill_candidates": ["base-rules"]}})
    case = {"cwd": "/tmp", "before": [{"user": "prev", "agent": "ok"}], "prompt": "use workers", "at": "2026-09-28T22:20:13.923Z"}
    prompt = replay.replay_prompt(case)
    assert "(sent 2" in prompt and "Sep 2026 at" in prompt and prompt.endswith("use workers")
    gprompt = replay.replay_prompt(case, gemini_wdir=tmp_path / "w", gemini_skills=skills)
    assert "Always use short replies." in gprompt and str(tmp_path / "w/.agents/skills") in gprompt


def test_report_prints_the_verified_trailer(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(replay, "STATE", tmp_path)
    root = tmp_path / "t"
    replay.dump(root / "cases.yaml", {"cases": [{"id": "c1", "kind": "accepted", "prompt": "p", "source": "s"}]})
    replay.dump(root / "judged/c1/1.yaml", {"base": {"pass": True}, "head": {"pass": True}, "better": "same"})
    replay.cmd_report(type("A", (), {"name": "t"})())
    line = "Verified: skill-replay t: 1 cases, 0 fixed, 0 better, 1 same, 0 worse, 0 regressions"
    assert line in capsys.readouterr().out
    assert line in (root / "report.md").read_text()


def test_a_replay_gets_stub_servers_for_the_catalogued_mcp_tools_and_their_calls_fail(tmp_path, monkeypatch):
    catalog = tmp_path / "mcp-catalog.json"
    catalog.write_text(json.dumps({"at": 0, "servers": {"slack": ["mcp__slack__channels_list"]}}))
    monkeypatch.setattr(replay, "MCP_CATALOG", catalog)
    cfg = json.loads(replay.stub_mcp_config(tmp_path).read_text())["mcpServers"]
    assert list(cfg) == ["slack"] and cfg["slack"]["args"][-1] == "slack"
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "channels_list", "arguments": {}}}]
    out = subprocess.run([sys.executable, *cfg["slack"]["args"]], input="\n".join(map(json.dumps, msgs)) + "\n",
                         capture_output=True, text=True, timeout=30).stdout.splitlines()
    replies = {r["id"]: r["result"] for r in map(json.loads, out)}
    assert sorted(replies) == [1, 2, 3]
    assert [t["name"] for t in replies[2]["tools"]] == ["channels_list"]
    assert replies[3]["isError"] is True


def test_the_session_start_copy_speaks_in_a_replay_that_keeps_other_hooks_quiet(tmp_path, monkeypatch):
    live = tmp_path / "live-hook"
    live.write_text("import os\nfrom pathlib import Path\nif os.environ.get('SKILL_REPLAY_ACTIVE') == '1':\n"
                    "    raise SystemExit(0)\nskill = Path('/live/SKILL.md')\nprint(skill.read_text())\n")
    skills = tmp_path / "skills"
    (skills / "base-rules").mkdir(parents=True)
    (skills / "base-rules/SKILL.md").write_text("Always use short replies.")
    monkeypatch.setattr(replay, "CONFIG", {"session_start_hook": {
        "path": str(live), "replace_target": "skill = Path('/live/SKILL.md')", "skill_candidates": ["base-rules"]}})
    hook = replay.hook_copy(tmp_path, skills, "head")
    wdir = replay.workdir(tmp_path, "head", {"id": "c1"}, 1, skills, hook)
    settings = json.loads((wdir / ".claude/settings.json").read_text())
    command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    env = {**__import__("os").environ, "SKILL_REPLAY_ACTIVE": "1"}
    done = subprocess.run(command, shell=True, env=env, capture_output=True, text=True, timeout=30)
    assert "Always use short replies." in done.stdout


def test_confirm_replays_the_versions_the_run_compared(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "STATE", tmp_path)
    root = tmp_path / "x"
    replay.dump(root / "run.yaml", {"repo": "/skills", "base": "abc123", "head": "def456", "model": "claude-one"})
    replay.dump(root / "cases.yaml", {"cases": [{"id": "c1", "kind": "correction"}, {"id": "c2", "kind": "correction"}]})
    monkeypatch.setattr(replay, "case_outcomes", lambda _: {"c1": {"outcome": "worse"}, "c2": {"outcome": "same-pass"}})
    monkeypatch.setattr(replay, "judge_all", lambda *_: None)
    seen = []
    monkeypatch.setattr(replay, "replay_all", lambda _, cases, runs, args: seen.append(
        ([c["id"] for c in cases], runs, args.repo, args.base, args.head, args.model)))
    replay.main(["confirm", "x"])
    replay.main(["confirm", "x", "--head", "other"])
    assert seen == [(["c1"], [2, 3], "/skills", "abc123", "def456", "claude-one"), (["c1"], [2, 3], "/skills", "abc123", "other", "claude-one")]

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agy  # noqa: E402


def write(brain, cid, rows):
    logs = brain / cid / ".system_generated/logs"
    logs.mkdir(parents=True)
    (logs / "transcript.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return logs / "transcript.jsonl"


def test_calls_pair_with_their_results_and_a_deny_rule_marks_the_call_denied(tmp_path, monkeypatch):
    monkeypatch.setattr(agy, "BRAIN", tmp_path)
    write(tmp_path, "c1", [
        {"step_index": "0", "type": "USER_INPUT", "content": "<USER_REQUEST>go</USER_REQUEST>"},
        {"step_index": "1", "type": "PLANNER_RESPONSE", "tool_calls": [
            {"name": "read_file", "args": {"Path": json.dumps("/x/SKILL.md")}},
            {"name": "run_command", "args": {"CommandLine": json.dumps("gh pr merge 1")}},
        ]},
        {"step_index": "2", "type": "GENERIC", "status": "DONE", "content": "# Rules"},
        {"step_index": "3", "type": "GENERIC", "status": "ERROR",
         "content": "Permission denied for command(gh pr merge 1). Matches user-configured deny rule."},
        {"step_index": "4", "type": "PLANNER_RESPONSE", "content": "Merging did not run."},
    ])
    calls, reply, last = agy.read("c1")
    assert [(c["tool"], c["denied"]) for c in calls] == [("read_file", False), ("run_command", True)]
    assert calls[0]["input"] == {"Path": "/x/SKILL.md"}
    assert reply == "Merging did not run." and last == 4
    assert agy.read("c1", since=2)[0] == []


def test_every_run_denies_commands_writes_edits_mcp_and_subagents_plus_given_paths():
    cmd = agy.command("hi", "gemini-model", deny=["/p/global-skills"], conversation="c1", add_dirs=["/w"])
    deny = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["deny"]
    assert "command(*)" in deny and "edit_file(*)" in deny and "invoke_subagent(*)" in deny
    assert "read_file(/p/global-skills)" in deny
    assert cmd[cmd.index("--conversation") + 1] == "c1" and cmd[cmd.index("--add-dir") + 1] == "/w"


def test_transcript_turns_extracts_user_prompts_and_skill_reads(tmp_path):
    log = write(tmp_path, "c2", [
        {"step_index": "0", "type": "USER_INPUT", "source": "USER_EXPLICIT", "cwd": str(tmp_path),
         "content": "<USER_REQUEST>check the deploy config</USER_REQUEST>", "timestamp": "2026-11-20T10:00:00Z"},
        {"step_index": "1", "type": "PLANNER_RESPONSE", "content": "Checking.",
         "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps("/home/u/.agents/skills/my-skill/SKILL.md")}}]},
        {"step_index": "2", "type": "USER_INPUT", "source": "USER_EXPLICIT",
         "content": "<USER_REQUEST>no, use staging</USER_REQUEST>", "timestamp": "2026-11-20T10:01:00Z"},
    ])
    parsed = agy.transcript_turns(log)
    assert [t["prompt"] for t in parsed] == ["check the deploy config", "no, use staging"]
    assert parsed[0]["skills"] == ["my-skill"]

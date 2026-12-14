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


def test_spawn_locked_serializes_auth_startup_while_keeping_turns_parallel(tmp_path, monkeypatch):
    import concurrent.futures
    import subprocess
    import threading
    import time

    cli_dir = tmp_path / "cli"
    cli_dir.mkdir()
    cli_log = cli_dir / "cli.log"
    monkeypatch.setattr(agy, "CLI_LOG", cli_log)
    monkeypatch.setattr(agy, "AUTH_LOCK", tmp_path / "agy-auth.lock")
    monkeypatch.setattr(agy, "MIN_LAUNCH_GAP_S", 0.05)
    monkeypatch.setattr(agy, "AUTH_POLL_S", 0.01)
    monkeypatch.setattr(agy, "AUTH_GRACE_S", 0.02)
    monkeypatch.setattr(agy, "AUTH_FALLBACK_WAIT_S", 2.0)

    events = []
    ev_lock = threading.Lock()
    counter = [0]

    class FakeProc:
        def __init__(self, idx):
            self.idx = idx
            self._done = threading.Event()
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()

        def _run(self):
            time.sleep(0.08)
            log_file = cli_dir / f"cli-{self.idx}.log"
            log_file.write_text("keyringAuth: loaded token\nPrint mode: silent auth succeeded\n")
            if cli_log.exists() or cli_log.is_symlink():
                cli_log.unlink()
            cli_log.symlink_to(log_file)
            with ev_lock:
                events.append((self.idx, "auth_done", time.monotonic()))
            time.sleep(0.25)  # simulated model turn running in parallel
            with ev_lock:
                events.append((self.idx, "turn_done", time.monotonic()))
            self._done.set()

        def poll(self):
            return 0 if self._done.is_set() else None

        def communicate(self, timeout=None):
            self._done.wait(timeout)
            return json.dumps({"conversation_id": f"c{self.idx}", "status": "SUCCESS", "response": f"ok-{self.idx}"}), ""

        def kill(self):
            self._done.set()

    def fake_popen(cmd, **_kw):
        with ev_lock:
            counter[0] += 1
            idx = counter[0]
            events.append((idx, "spawn", time.monotonic()))
        return FakeProc(idx)

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda i: agy.plain(f"p{i}", "gemini-model", cwd=tmp_path, popen=fake_popen), (1, 2)))

    assert {r["result"] for r in results} == {"ok-1", "ok-2"}
    by_key = {(idx, kind): ts for idx, kind, ts in events}
    # Second process must not spawn until first process finished silent auth.
    assert by_key[(2, "spawn")] >= by_key[(1, "auth_done")]
    # Second process must start before first process's model turn ends (turns stay parallel).
    assert by_key[(2, "spawn")] < by_key[(1, "turn_done")]


def test_spawn_locked_serializes_across_os_processes(tmp_path):
    import subprocess

    lock = tmp_path / "agy-auth.lock"
    cli_dir = tmp_path / "cli"
    cli_dir.mkdir()
    cli_log = cli_dir / "cli.log"
    events_file = tmp_path / "events.jsonl"
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    worker = (
        f"import json, sys, time\nfrom pathlib import Path\n"
        f"sys.path.insert(0, {str(scripts_dir)!r})\nimport agy\n"
        f"agy.AUTH_LOCK = Path({str(lock)!r})\nagy.CLI_LOG = Path({str(cli_log)!r})\n"
        f"agy.MIN_LAUNCH_GAP_S = 0.05\nagy.AUTH_POLL_S = 0.01\nagy.AUTH_GRACE_S = 0.01\nagy.AUTH_FALLBACK_WAIT_S = 0.25\n"
        f"tag = sys.argv[1]\n"
        f"class P:\n"
        f"  def __init__(self): self.t0 = time.monotonic()\n"
        f"  def poll(self): return 0 if time.monotonic() - self.t0 >= 0.12 else None\n"
        f"  def communicate(self, timeout=None): return '{{}}', ''\n"
        f"def popen(*a, **k):\n"
        f"  with open({str(events_file)!r}, 'a') as f: f.write(json.dumps([tag, 'spawn', time.time()]) + '\\n')\n"
        f"  return P()\n"
        f"agy.spawn_locked(['agy'], cwd=Path({str(tmp_path)!r}), env={{}}, popen=popen)\n"
        f"with open({str(events_file)!r}, 'a') as f: f.write(json.dumps([tag, 'released', time.time()]) + '\\n')\n"
    )
    p1 = subprocess.Popen([sys.executable, "-c", worker, "A"])
    p2 = subprocess.Popen([sys.executable, "-c", worker, "B"])
    assert p1.wait(timeout=10) == 0 and p2.wait(timeout=10) == 0
    rows = [json.loads(line) for line in events_file.read_text().splitlines() if line.strip()]
    # Exact non-overlapping order: first process spawns & releases before second spawns.
    assert [r[1] for r in rows] == ["spawn", "released", "spawn", "released"]
    assert rows[0][0] == rows[1][0] and rows[2][0] == rows[3][0] and rows[0][0] != rows[2][0]

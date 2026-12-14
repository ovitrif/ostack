"""Run headless Antigravity (`agy`) turns read-only, parse transcripts, and run tool-less Gemini judge calls.

`agy` takes no per-run hooks, so read-only isolation uses `--settings` deny rules (which override global allow
rules) plus `SKILL_REPLAY_ACTIVE=1` and `AGB_BOARD_SUMMARY=off` in the child environment so host hooks stay quiet.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

CLI_DIR = Path.home() / ".gemini/antigravity-cli"
CLI_LOG = CLI_DIR / "cli.log"
BRAIN = CLI_DIR / "brain"
AUTH_LOCK: Path | None = None
AUTH_DONE_MARKERS = (
    "Print mode: silent auth succeeded",
    "Print mode: silent auth failed",
    "OAuth: authentication failed",
)
MIN_LAUNCH_GAP_S = 1.1  # agy names cli-YYYYMMDD_HHMMSS.log at 1-second resolution
AUTH_FALLBACK_WAIT_S = 3.0
AUTH_TIMEOUT_S = 15.0
AUTH_POLL_S = 0.1
AUTH_GRACE_S = 0.15
_LAUNCH_LOCK = threading.Lock()
READ_ONLY = [
    "command(*)",
    "write_file(*)",
    "edit_file(*)",
    "write_to_file(*)",
    "replace_file_content(*)",
    "multi_replace_file_content(*)",
    "mcp(*)",
    "invoke_subagent(*)",
    "send_message(*)",
    "swarm(*)",
    "run_workflow(*)",
]
NO_TOOLS = [*READ_ONLY, "read_file(*)"]
DENIED = re.compile(r"deny rule|denied permission|Permission denied for", re.I)
USER_TAG = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
SKILL_PATH = re.compile(r"/skills/([^/]+)/SKILL\.md$")


def binary() -> str:
    return os.environ.get("SKILL_REPLAY_AGY") or shutil.which("agy") or str(Path.home() / ".local/bin/agy")


def is_gemini(model: str) -> bool:
    return model.startswith("gemini")


def command(prompt: str, model: str, deny=(), conversation: str | None = None, add_dirs=(),
            base_deny=READ_ONLY, disable_slash: bool = False) -> list[str]:
    settings = {"permissions": {"deny": [*base_deny, *(f"read_file({path})" for path in deny)]}}
    cmd = [binary(), "-p", prompt, "--model", model, "--output-format", "json", "--settings", json.dumps(settings)]
    if disable_slash:
        cmd.append("--disable-slash-commands")
    for folder in add_dirs:
        cmd += ["--add-dir", str(folder)]
    if conversation:
        cmd += ["--conversation", conversation]
    return cmd


def arg(value):
    """agy writes each tool argument as a JSON string inside JSON (`"Path": "\\"/x\\""`)."""
    if isinstance(value, str) and value[:1] in '"[{':
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def steps(conversation: str, since: int = -1, brain: Path | None = None) -> list[dict]:
    root = brain or BRAIN
    path = root / conversation / ".system_generated/logs/transcript.jsonl"
    rows = [json.loads(line) for line in path.read_text(errors="replace").splitlines() if line.strip()] if path.is_file() else []
    return [row for row in rows if int(row.get("step_index", -1)) > since]


def read(conversation: str, since: int = -1, brain: Path | None = None) -> tuple[list[dict], str, int]:
    """The tool calls (name, input, denied) and the last reply of the steps after `since`, and the last step index."""
    calls, pending, reply, last = [], [], "", since
    for row in steps(conversation, since, brain=brain):
        last = max(last, int(row.get("step_index", -1)))
        if row.get("type") == "PLANNER_RESPONSE":
            for call in row.get("tool_calls") or []:
                entry = {
                    "tool": call.get("name", ""),
                    "input": {k: arg(v) for k, v in (call.get("args") or {}).items()},
                    "denied": False,
                }
                calls.append(entry)
                pending.append(entry)
            if (row.get("content") or "").strip():
                reply = row["content"].strip()
        elif row.get("type") == "GENERIC" and pending:  # each call's result follows, in order
            entry = pending.pop(0)
            if row.get("status") == "ERROR":
                entry["denied" if DENIED.search(row.get("content") or "") else "error"] = True
    return calls, reply, last


def _clean_user_text(content: str) -> str:
    m = USER_TAG.search(content)
    return (m.group(1) if m else content).strip()


def transcript_turns(path: Path) -> list[dict]:
    """Parse an Antigravity transcript.jsonl into user/assistant turns matching replay.py's turn shape."""
    out: list[dict] = []
    cwd = None
    for line in path.open(errors="replace"):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not cwd:
            meta_cwd = row.get("cwd") or row.get("workspace")
            if isinstance(meta_cwd, str) and meta_cwd:
                cwd = meta_cwd
        kind = row.get("type")
        if kind == "USER_INPUT" and row.get("source") in (None, "USER_EXPLICIT"):
            text = _clean_user_text(str(row.get("content") or ""))
            if text:
                out.append({"prompt": text, "cwd": cwd, "said": [], "tools": [], "skills": [],
                            "at": row.get("timestamp") or row.get("created_at")})
        elif kind == "PLANNER_RESPONSE" and out:
            text = str(row.get("content") or "").strip()
            if text:
                out[-1]["said"].append(text)
            for call in row.get("tool_calls") or []:
                name = str(call.get("name") or "")
                parsed = {k: arg(v) for k, v in (call.get("args") or {}).items()}
                target = str(parsed.get("Path") or parsed.get("TargetFile") or parsed.get("AbsolutePath") or "")
                if not cwd and target.startswith("/"):
                    parent = Path(target).parent
                    if parent.is_dir():
                        cwd = str(parent)
                m = SKILL_PATH.search(target)
                if m and m.group(1) not in out[-1]["skills"]:
                    out[-1]["skills"].append(m.group(1))
                brief = parsed.get("CommandLine") or target or parsed.get("Query") or ""
                out[-1]["tools"].append(f"{name}: {str(brief).strip()[:160]}")
    for turn in out:
        if not turn["cwd"] and cwd:
            turn["cwd"] = cwd
    return out


def child_env() -> dict[str, str]:
    return {**os.environ, "NO_COLOR": "1", "SKILL_REPLAY_ACTIVE": "1", "AGB_BOARD_SUMMARY": "off"}


def _auth_lock_path() -> Path:
    if AUTH_LOCK is not None:
        return AUTH_LOCK
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "ostack/agy-auth.lock"


def _resolved_log() -> Path | None:
    try:
        return CLI_LOG.resolve(strict=True)
    except OSError:
        return None


def _log_has_auth_marker(path: Path) -> bool:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return False
    return any(marker in text for marker in AUTH_DONE_MARKERS)


def _wait_for_auth(child, prev_log: Path | None, started_mono: float, started_wall: float) -> None:
    """Hold the startup lock until `agy` finishes silent auth (and any Keychain SaveToken)."""
    poll = getattr(child, "poll", None)
    if poll is None:
        return
    while True:
        if poll() is not None:
            return
        elapsed = time.monotonic() - started_mono
        cur_log = _resolved_log()
        new_log = None
        if cur_log is not None and cur_log != prev_log:
            try:
                if cur_log.stat().st_mtime >= started_wall - 1.0:
                    new_log = cur_log
            except OSError:
                new_log = None
        if new_log is not None:
            if _log_has_auth_marker(new_log):
                if AUTH_GRACE_S > 0:
                    time.sleep(AUTH_GRACE_S)
                return
            if elapsed >= AUTH_TIMEOUT_S:
                return
        elif elapsed >= AUTH_FALLBACK_WAIT_S:
            return
        time.sleep(AUTH_POLL_S)


def spawn_locked(cmd: list[str], *, cwd: Path, env: dict[str, str], popen=subprocess.Popen, children=None):
    """Spawn `agy` behind a cross-process lock until its startup silent-auth / Keychain refresh settles.

    Concurrent `agy` launches racing an expired hourly token collide in macOS Keychain (`go-keyring`
    delete+add) and can drop the desktop app's login; serializing only the ~1-2s startup window keeps
    the actual model turns fully parallel.
    """
    lock_path = _auth_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _LAUNCH_LOCK:
        with lock_path.open("a+") as fh:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.seek(0)
                raw = fh.read().strip()
                try:
                    last_ts = float(raw) if raw else 0.0
                except ValueError:
                    last_ts = 0.0
                gap = MIN_LAUNCH_GAP_S - (time.time() - last_ts)
                if gap > 0:
                    time.sleep(gap)
                prev_log = _resolved_log()
                started_mono = time.monotonic()
                started_wall = time.time()
                child = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd, env=env)
                if children is not None:
                    children.add(child)
                _wait_for_auth(child, prev_log, started_mono, started_wall)
                fh.seek(0)
                fh.truncate()
                fh.write(f"{time.time():.6f}\n")
                fh.flush()
                return child
            finally:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def run(prompt: str, model: str, cwd: Path, deny=(), conversation: str | None = None, add_dirs=(), timeout: int = 900,
        popen=subprocess.Popen, children=None) -> dict:
    """One read-only turn: {conversation, error, reply, turns, usage, calls, stderr}."""
    since = max((int(r.get("step_index", -1)) for r in steps(conversation)), default=-1) if conversation else -1
    child = spawn_locked(command(prompt, model, deny, conversation, add_dirs), cwd=cwd, env=child_env(),
                         popen=popen, children=children)
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        out, err = child.communicate()
    finally:
        if children is not None:
            children.discard(child)
    try:
        record = json.loads(out, strict=False)
    except ValueError:
        return {"conversation": conversation, "error": True, "reply": (out + err)[-800:], "turns": 0, "usage": {},
                "calls": [], "stderr": err[-800:]}
    conversation = record.get("conversation_id") or conversation
    calls, reply, _ = read(conversation, since) if conversation else ([], "", since)
    return {
        "conversation": conversation,
        "error": record.get("status") != "SUCCESS",
        "reply": reply or record.get("response", ""),
        "turns": record.get("num_turns"),
        "usage": record.get("usage") or {},
        "calls": calls,
        "stderr": err[-800:],
    }


def plain(prompt: str, model: str, cwd: Path, timeout: int = 600, popen=subprocess.Popen, children=None) -> dict:
    """One tool-less Gemini call for blind labelling or judging."""
    cmd = command(prompt, model, base_deny=NO_TOOLS, disable_slash=True)
    child = spawn_locked(cmd, cwd=cwd, env=child_env(), popen=popen, children=children)
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        out, err = child.communicate()
    finally:
        if children is not None:
            children.discard(child)
    try:
        record = json.loads(out, strict=False)
    except ValueError:
        return {"is_error": True, "result": (out + err)[-800:]}
    conversation = record.get("conversation_id")
    reply = ""
    if conversation:
        _, reply, _ = read(conversation)
    return {"is_error": record.get("status") != "SUCCESS", "result": reply or record.get("response", "")}

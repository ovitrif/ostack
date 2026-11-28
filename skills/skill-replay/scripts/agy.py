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
from pathlib import Path

BRAIN = Path.home() / ".gemini/antigravity-cli/brain"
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


def run(prompt: str, model: str, cwd: Path, deny=(), conversation: str | None = None, add_dirs=(), timeout: int = 900,
        popen=subprocess.Popen, children=None) -> dict:
    """One read-only turn: {conversation, error, reply, turns, usage, calls, stderr}."""
    since = max((int(r.get("step_index", -1)) for r in steps(conversation)), default=-1) if conversation else -1
    child = popen(command(prompt, model, deny, conversation, add_dirs), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                  text=True, cwd=cwd, env=child_env())
    if children is not None:
        children.add(child)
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
    child = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd, env=child_env())
    if children is not None:
        children.add(child)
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

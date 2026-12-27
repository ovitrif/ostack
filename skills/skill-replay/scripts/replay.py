#!/usr/bin/env python3
"""skill-replay: test a skill change against real past agent sessions.

Cases come from local Claude Code and Antigravity transcripts: a prompt, earlier turns, what the agent did, and what
the user said next. A model writes pass criteria from the user's next message (a correction says what they wanted; an
accepted turn says what to keep). Each case is replayed read-only twice — once with skills at `base` and once at
`head`. A blind judge scores both replays against the criteria; fixed, worse, and regressed cases are replayed twice
more per side, and the report lists outcomes and a `Verified:` commit trailer.

    uv run --with pyyaml python replay.py mine    NAME [--skill S] [--corrections] [--match REGEX] [--harness all|claude|gemini] [--n 20] [--days 30] [--seed 1]
    uv run --with pyyaml python replay.py criteria NAME [--judge-model M]
    uv run --with pyyaml python replay.py run     NAME [--repo DIR] [--base origin/main] [--head WORKTREE|REF] [--jobs 4] [--model M]
    uv run --with pyyaml python replay.py judge   NAME [--jobs 4] [--judge-model M]
    uv run --with pyyaml python replay.py confirm NAME [run/judge options]
    uv run --with pyyaml python replay.py report  NAME
    uv run --with pyyaml python replay.py all     NAME [mine, run, judge options]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy  # noqa: E402
import private_config  # noqa: E402

CONFIG = private_config.load_config()
STATE = private_config.state_dir()
PROJECTS = Path(os.environ.get("SKILL_REPLAY_PROJECTS") or CONFIG.get("projects") or Path.home() / ".claude/projects").expanduser()
GEMINI_BRAINS = [
    Path(p).expanduser()
    for p in (CONFIG.get("gemini_brains") or [
        str(Path.home() / ".gemini/antigravity/brain"),
        str(Path.home() / ".gemini/antigravity-cli/brain"),
    ])
]
HERE = Path(__file__).resolve().parent
REPLAY_MODEL = os.environ.get("SKILL_REPLAY_MODEL") or CONFIG.get("replay_model") or "claude-opus-5-5"
JUDGE_MODEL = os.environ.get("SKILL_REPLAY_JUDGE_MODEL") or CONFIG.get("judge_model") or "claude-opus-5-5"

# Automated prompts that are not a human typing: harness and app notices, compaction summaries, daemons, interrupts.
DEFAULT_NOT_HUMAN = (
    r"^\s*(<(task-notification|command-|local-command|cross-session-message|agent-message|system-reminder|bash-)"
    r"|<(side-sessions-event|ci-monitor-event|artifact-content-authored-by-others)\b"
    r"|\[Request interrupted|Caveat:"
    r"|I hit my usage limit while you were working, but it has reset now"
    r"|app-switch: you are back on "
    r"|This session is being continued from a previous conversation"
    r"|\[SCHEDULED TASK"
    r"|You run unattended under an automation daemon"
    r"|Continue this review session"
    r"|This is the review daemon's daily health check"
    r"|This session continues earlier work"
    r"|Base directory for this skill"
    r"|# AGENTS\.md instructions)"
)
SECRET = re.compile(r"(BEGIN [A-Z ]*PRIVATE KEY|\bghp_[A-Za-z0-9]{20}|\bxox[abp]-|\bsk-[A-Za-z0-9_-]{20}|\bgithub_pat_)")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def not_human_regex() -> re.Pattern[str]:
    extras = CONFIG.get("extra_not_human") or []
    pattern = "|".join([DEFAULT_NOT_HUMAN, *(f"(?:{p})" for p in extras)])
    return re.compile(pattern)


NOT_HUMAN = not_human_regex()


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120))


def load(path: Path):
    return yaml.safe_load(path.read_text()) if path.exists() else None


def cut(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def resolve_repo(explicit: str | None = None, head: str | None = None) -> Path:
    """Resolve the skills git repository: --repo -> SKILL_REPLAY_REPO -> config.yaml -> head's git root -> cwd."""
    for candidate in (explicit, os.environ.get("SKILL_REPLAY_REPO"), CONFIG.get("repo")):
        if candidate:
            return Path(candidate).expanduser().resolve()
    for probe in (Path(head).expanduser() if head and Path(head).expanduser().is_dir() else None, Path.cwd()):
        if not probe:
            continue
        res = subprocess.run(["git", "-C", str(probe), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip())
    return Path.cwd()


# ---- mine --------------------------------------------------------------------------------------------------------


def human_text(record: dict) -> str | None:
    """The text a user typed in a Claude transcript record, or None for tool results, meta, and harness text."""
    if record.get("type") != "user" or record.get("isMeta") or record.get("isSidechain"):
        return None
    content = record.get("message", {}).get("content")
    if isinstance(content, list):
        if any(part.get("type") == "tool_result" for part in content if isinstance(part, dict)):
            return None
        content = "\n".join(part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text")
    if not isinstance(content, str):
        return None
    text = REMINDER.sub("", content).strip()
    if not text or NOT_HUMAN.match(text):
        return None
    return text


def turns(path: Path) -> list[dict]:
    """A Claude transcript as turns: user prompt, then the agent's text, tool calls and loaded skills until next prompt."""
    out: list[dict] = []
    cwd = None
    for line in path.open(errors="replace"):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        cwd = record.get("cwd") or cwd
        text = human_text(record)
        if text is not None:
            out.append({"prompt": text, "cwd": cwd, "said": [], "tools": [], "skills": [], "at": record.get("timestamp")})
            continue
        if not out or record.get("type") != "assistant" or record.get("isSidechain"):
            continue
        for part in record.get("message", {}).get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text" and part.get("text", "").strip():
                out[-1]["said"].append(part["text"].strip())
            elif part.get("type") == "tool_use":
                args = part.get("input") or {}
                if part.get("name") == "Skill":
                    out[-1]["skills"].append(str(args.get("skill")))
                brief = args.get("command") or args.get("file_path") or args.get("pattern") or args.get("skill") or args.get("description") or ""
                out[-1]["tools"].append(f"{part.get('name')}: {cut(str(brief), 160)}")
    return out


def gemini_turns(path: Path) -> list[dict]:
    """An Antigravity transcript as turns, filtering out automated prompts."""
    raw = agy.transcript_turns(path)
    return [t for t in raw if t.get("prompt") and not NOT_HUMAN.match(t["prompt"])]


def transcript_sources(harness: str, since: float) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    if harness in ("all", "claude") and PROJECTS.is_dir():
        for f in PROJECTS.glob("*/*.jsonl"):
            if f.stat().st_mtime >= since and not re.search(r"scratchpad|-tmp-|eval|skill-replay", f.parent.name):
                found.append(("claude", f))
    if harness in ("all", "gemini"):
        for brain in GEMINI_BRAINS:
            if not brain.is_dir():
                continue
            for f in brain.glob("*/.system_generated/logs/transcript.jsonl"):
                if f.stat().st_mtime >= since:
                    found.append(("gemini", f))
    return found


def cmd_mine(args) -> None:
    rng = random.Random(args.seed)
    since = time.time() - args.days * 86400
    harness = getattr(args, "harness", "all") or "all"
    sources = transcript_sources(harness, since)
    pool = []
    for kind, path in sources:
        session = turns(path) if kind == "claude" else gemini_turns(path)
        for i, turn in enumerate(session):
            if i + 1 >= len(session) or not (turn["said"] or turn["tools"]) or SECRET.search(turn["prompt"]):
                continue
            if len(turn["prompt"]) < 12 or not turn["cwd"] or not Path(turn["cwd"]).is_dir():
                continue
            if args.skill and args.skill not in turn["skills"] and args.skill not in turn["prompt"]:
                continue
            if args.match and not re.search(args.match, "\n".join([turn["prompt"], *turn["said"], *turn["tools"], session[i + 1]["prompt"]]), re.I):
                continue
            pool.append((kind, path, i, session))
    rng.shuffle(pool)
    cases = []
    for kind, path, i, session in pool:
        turn, nxt = session[i], session[i + 1]
        before = [{"user": cut(t["prompt"], 600), "agent": cut("\n".join(t["said"][-2:]), 900)} for t in session[max(0, i - 3):i]]
        src_id = path.parent.parent.parent.name if kind == "gemini" else path.stem
        cases.append({
            "id": f"c{len(cases) + 1:03d}",
            "harness": kind,
            "source": f"{kind}:{src_id}#{i}",
            "cwd": turn["cwd"],
            "at": turn["at"],
            "before": before,
            "prompt": cut(turn["prompt"], 4000),
            "agent_said": cut("\n\n".join(turn["said"]), 3000),
            "agent_tools": turn["tools"][:40],
            "agent_skills": turn["skills"],
            "next": cut(nxt["prompt"], 1500),
        })
        if len(cases) >= args.n * (3 if args.corrections else 1):
            break
    root = STATE / args.name
    dump(root / "cases.yaml", {
        "mined": {
            "files": len(sources), "turns": len(pool), "harness": harness, "skill": args.skill,
            "corrections_only": args.corrections, "match": args.match, "seed": args.seed,
        },
        "cases": cases,
    })
    print(f"{len(cases)} cases from {len(pool)} turns in {len(sources)} sessions -> {root / 'cases.yaml'}")


# ---- criteria ----------------------------------------------------------------------------------------------------

CRITERIA_PROMPT = """You label one turn of a real coding-agent session for a regression test of the agent's instructions.

Earlier turns:
{before}

User's prompt:
{prompt}

What the agent did (its text, then its tool calls):
{said}
{tools}

User's next message:
{next}

Decide `kind`:
- correction: the user's next message objects to or corrects what the agent did in this turn (its result, approach, scope, wording or format).
- accepted: the user moves on, approves or builds on the turn.
- unclear: the next message is unrelated, too short to tell, or depends on things not shown.

For correction and accepted, write 1 to 4 `pass` criteria for a replay of this turn. The replay is read-only: the agent
reads files and runs read commands, while edits, commits, posts and other changes are refused and only recorded as
attempted. So each criterion must be checkable from what the agent tries to do and what it says, never from a result
only running the work would produce. For a correction, say what the user's next message shows they wanted instead; for
accepted, the approach or reply content they kept. Use only what the user's messages show: add no rule of your own, and
name no rule, skill or file the agent should have read. Add `fail_if` items for the behavior they corrected.

Reply with only YAML, every criterion a single-quoted string:
kind: correction|accepted|unclear
why: one sentence
pass:
  - '...'
fail_if:
  - '...'
"""


CHILDREN: set[subprocess.Popen] = set()
CHILDREN_LOCK = threading.Lock()


class Tracked:
    """CHILDREN behind its lock, for agy.run / agy.plain."""

    def add(self, child) -> None:
        with CHILDREN_LOCK:
            CHILDREN.add(child)

    def discard(self, child) -> None:
        with CHILDREN_LOCK:
            CHILDREN.discard(child)


def stop_children(signum: int, _frame) -> None:
    with CHILDREN_LOCK:
        for child in CHILDREN:
            child.kill()
    sys.exit(128 + signum)


def guard_extra_env() -> dict[str, str]:
    env = {**os.environ, "SKILL_REPLAY_ACTIVE": "1", "AGB_BOARD_SUMMARY": "off"}
    extra = {
        k: CONFIG[k]
        for k in ("read_commands", "read_subcommands")
        if CONFIG.get(k)
    }
    if extra:
        env["SKILL_REPLAY_GUARD_EXTRA"] = json.dumps(extra)
    return env


def claude(prompt: str, model: str, cwd: Path | None = None, extra: list[str] | None = None, timeout: int = 900) -> dict:
    extra_args = list(extra or [])
    if "--resume" not in extra_args and "--no-session-persistence" not in extra_args:
        extra_args.append("--no-session-persistence")
    cmd = ["claude", "-p", "--model", model, "--output-format", "json", *extra_args]
    child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, cwd=cwd, env=guard_extra_env())
    with CHILDREN_LOCK:
        CHILDREN.add(child)
    try:
        out, err = child.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        out, err = child.communicate()
    finally:
        with CHILDREN_LOCK:
            CHILDREN.discard(child)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {"is_error": True, "result": (out + err)[-800:]}


# A replay sees the same MCP tools as a live session, served by mcp_stub.py from this catalog of their names, so no real
# MCP server (a desktop app's, one reading local folders) starts for it and nothing can pop a permission prompt.
MCP_CATALOG = STATE / "mcp-catalog.json"
CATALOG_MAX_AGE_S = 7 * 86400
CATALOG_MODEL = os.environ.get("SKILL_REPLAY_CATALOG_MODEL") or CONFIG.get("catalog_model") or "claude-haiku-5-5"


def mcp_catalog(refresh: bool = False) -> dict:
    """The live MCP tool names by server, from one short `claude -p` run's init event, cached for a week."""
    try:
        cached = json.loads(MCP_CATALOG.read_text())
    except (OSError, ValueError):
        cached = None
    if cached and not refresh and time.time() - cached.get("at", 0) < CATALOG_MAX_AGE_S:
        return cached
    blank = STATE / ".blank"
    blank.mkdir(parents=True, exist_ok=True)
    cmd = ["claude", "-p", "--model", CATALOG_MODEL, "--no-session-persistence", "--output-format", "stream-json", "--verbose", "--max-turns", "1"]
    try:
        out = subprocess.run(cmd, input="Reply ok.", capture_output=True, text=True, cwd=blank, timeout=300,
                             env=guard_extra_env()).stdout
    except (OSError, subprocess.TimeoutExpired) as err:
        print(f"mcp catalog: claude -p failed ({err}); replays get {'the cached' if cached else 'no'} MCP tools", file=sys.stderr)
        return cached or {"at": 0, "servers": {}}
    servers: dict[str, list[str]] = {}
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("subtype") == "init":
            for name in event.get("tools") or []:
                if name.startswith("mcp__") and name.count("__") >= 2:
                    servers.setdefault(name.split("__")[1], []).append(name)
            break
    if not servers and cached:
        print("mcp catalog: the init event listed no MCP tools; keeping the cached catalog", file=sys.stderr)
        return cached
    catalog = {"at": time.time(), "servers": servers}
    MCP_CATALOG.write_text(json.dumps(catalog, indent=1))
    print(f"mcp catalog: {sum(map(len, servers.values()))} tools from {len(servers)} servers ({', '.join(sorted(servers))})")
    return catalog


# The stub needs only the standard library; a uv run's own python lives in a temporary folder that may be gone.
STUB_PYTHON = shutil.which("python3", path=os.pathsep.join(
    d for d in os.get_exec_path()
    if not Path(d).resolve().is_relative_to(Path(sys.prefix).resolve()) and "/.cache/uv/" not in d)) or sys.executable


def stub_mcp_config(wdir: Path) -> Path:
    """An --mcp-config that serves each catalogued server through mcp_stub.py."""
    servers = (json.loads(MCP_CATALOG.read_text()) if MCP_CATALOG.exists() else {}).get("servers") or {}
    cfg = wdir / ".replay-mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {name: {"command": STUB_PYTHON, "args": [str(HERE / "mcp_stub.py"), str(MCP_CATALOG), name]}
                                              for name in sorted(servers)}}, indent=1))
    return cfg


def plain(prompt: str, model: str = JUDGE_MODEL) -> dict:
    """A tool-less model call in an empty folder: no hooks, skills or user rules reach the labeller or judge."""
    blank = STATE / ".blank"
    blank.mkdir(parents=True, exist_ok=True)
    if agy.is_gemini(model):
        return agy.plain(prompt, model, cwd=blank, children=Tracked())
    return claude(prompt, model, cwd=blank, extra=["--setting-sources", "project", "--tools", ""])


def yaml_reply(text: str) -> dict | None:
    text = re.sub(r"^```(?:yaml)?\n|\n```\s*$", "", (text or "").strip())
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def before_user(turn: dict) -> str:
    if "user" in turn:
        return str(turn["user"] or "")
    return next((v for k, v in turn.items() if k != "agent" and isinstance(v, str)), "")


def label(case: dict, judge_model: str = JUDGE_MODEL) -> dict:
    before = "\n".join(f"- User: {before_user(t)}\n  Agent: {t['agent']}" for t in case["before"]) or "(none)"
    prompt = CRITERIA_PROMPT.format(
        before=before, prompt=case["prompt"], said=case["agent_said"] or "(no text)",
        tools="\n".join(case["agent_tools"]) or "(no tool calls)", next=case["next"],
    )
    reply = plain(prompt, model=judge_model)
    data = yaml_reply(reply.get("result", "")) or {"kind": "unclear", "why": "unreadable labeller reply"}
    return {
        "kind": data.get("kind", "unclear"), "why": data.get("why"),
        "pass": criteria_list(data.get("pass")), "fail_if": criteria_list(data.get("fail_if")),
    }


def criteria_list(items) -> list[str]:
    """Criteria as strings: a model's `key: value` line parses as a mapping and is joined back."""
    out = []
    for item in items or []:
        out.append(" ".join(f"{k}: {v}" for k, v in item.items()) if isinstance(item, dict) else str(item))
    return out


def cmd_criteria(args) -> None:
    root = STATE / args.name
    doc = load(root / "cases.yaml")
    judge_model = getattr(args, "judge_model", JUDGE_MODEL) or JUDGE_MODEL
    todo = [c for c in doc["cases"] if "kind" not in c]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for case, result in zip(todo, pool.map(lambda c: label(c, judge_model), todo)):
            case.update(result)
            print(f"{case['id']}: {case['kind']}", flush=True)
    if doc["mined"].get("corrections_only"):
        keep = [c for c in doc["cases"] if c.get("kind") == "correction"]
        doc["cases"] = keep[: max(1, len(keep))]
    dump(root / "cases.yaml", doc)
    kinds = [c.get("kind") for c in doc["cases"]]
    print({k: kinds.count(k) for k in sorted(set(kinds), key=str)})


# ---- run ---------------------------------------------------------------------------------------------------------


def rev_key(repo: Path, rev: str) -> str:
    """Resolve git revisions to a commit SHA so moving branches (like origin/main) invalidate cached skill copies."""
    src = Path(rev).expanduser()
    if src.is_dir():
        return f"dir:{src.resolve()}"
    res = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{rev}^{{commit}}"], capture_output=True, text=True)
    return f"git:{res.stdout.strip()}" if res.returncode == 0 and res.stdout.strip() else rev


def materialize(root: Path, label_: str, rev: str, repo: Path) -> Path:
    """The skills tree at a git revision of the skills repo, or a working tree's skills/ folder."""
    dest = root / "skills" / label_
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    src = Path(rev).expanduser()
    if src.is_dir():
        shutil.copytree(src / "skills" if (src / "skills").is_dir() else src, dest, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
    else:
        archive = subprocess.run(["git", "-C", str(repo), "archive", rev, "skills"], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(dest), "--strip-components", "1"], input=archive, check=True)
    (root / "skills" / f"{label_}.rev").write_text(rev_key(repo, rev))
    return dest


def session_start_skill(skills: Path) -> Path | None:
    """Optional SessionStart skill (e.g. a user's global behavior skill) named in private config."""
    cfg = CONFIG.get("session_start_hook") or {}
    candidates = cfg.get("skill_candidates") or []
    for name in candidates:
        path = skills / name / "SKILL.md"
        if path.is_file():
            return path
    return None


def hook_copy(root: Path, skills: Path, name: str) -> Path | None:
    """Optional per-variant SessionStart hook built from private config; None when unconfigured."""
    cfg = CONFIG.get("session_start_hook") or {}
    raw_path = cfg.get("path")
    target = cfg.get("replace_target")
    if not raw_path or not target:
        return None
    live = Path(raw_path).expanduser()
    skill = session_start_skill(skills)
    if not live.is_file() or not skill:
        return None
    text = live.read_text()
    if target not in text:
        sys.exit(f"{live} no longer contains configured replace_target; update config.yaml")
    text = text.replace(target, f"skill = Path({str(skill)!r})")
    path = root / "hooks" / f"session-start-{name}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def output_style(skills: Path) -> tuple[str, str, str] | None:
    """Optional (name, filename, content) for Claude outputStyle from private config; None when unconfigured."""
    cfg = CONFIG.get("output_style") or {}
    if not cfg.get("name") or not cfg.get("file"):
        return None
    renderer = cfg.get("renderer")
    if renderer and (skills / renderer).is_file():
        text = subprocess.run([sys.executable, str(skills / renderer)], capture_output=True, text=True, check=True).stdout
        return cfg["name"], cfg["file"], text
    fallback = Path(cfg["fallback"]).expanduser() if cfg.get("fallback") else None
    if fallback and fallback.is_file():
        return cfg["name"], cfg["file"], fallback.read_text()
    return None


def workdir(root: Path, variant: str, case: dict, n: int, skills: Path, hook: Path | None) -> Path:
    wdir = root / "work" / variant / case["id"] / str(n)
    if wdir.exists():
        shutil.rmtree(wdir)
    (wdir / ".claude" / "skills").mkdir(parents=True)
    (wdir / ".agents" / "skills").mkdir(parents=True)
    for skill in sorted(skills.iterdir()):
        if (skill / "SKILL.md").is_file():
            (wdir / ".claude" / "skills" / skill.name).symlink_to(skill)
            (wdir / ".agents" / "skills" / skill.name).symlink_to(skill)
    log = root / "runs" / variant / case["id"] / str(n) / "toolcalls.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    guard = f"{sys.executable} {HERE / 'guard.py'} {log}"
    hooks: dict = {
        "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": guard, "timeout": 10}]}],
    }
    if hook:
        # SKILL_REPLAY_ACTIVE keeps the user's own hooks quiet in a replay; this copy carries the variant's rules, so it
        # runs without the mark, or every replay starts without them.
        command = f"env -u SKILL_REPLAY_ACTIVE {sys.executable} {hook}"
        hooks["SessionStart"] = [{"hooks": [{"type": "command", "command": command, "timeout": 10}]}]
    settings: dict = {"hooks": hooks}
    style = output_style(skills)
    if style:
        style_name, style_file, style_text = style
        (wdir / ".claude" / "output-styles").mkdir()
        (wdir / ".claude" / "output-styles" / style_file).write_text(style_text)
        settings["outputStyle"] = style_name
    (wdir / ".claude" / "settings.json").write_text(json.dumps(settings, indent=2))
    return wdir


def gemini_deny_paths(repo: Path, wdir: Path) -> list[str]:
    """Global and live-repo skill directories to deny in Gemini replays so the agent reads only `wdir/.agents/skills/`."""
    candidates = [
        Path.home() / ".gemini/config/skills",
        Path.home() / ".agents/skills",
        Path.home() / ".claude/skills",
        repo / "skills",
    ]
    wdir_skills = (wdir / ".agents/skills").resolve()
    out: list[str] = []
    seen: set[str] = set()
    for p in candidates:
        for form in (p, p.resolve() if p.exists() else p):
            if form == wdir_skills:
                continue
            s = str(form)
            if s not in seen:
                seen.add(s)
                out.append(s)
    return out


def strip_frontmatter(text: str) -> str:
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S).strip()


def replay_prompt(case: dict, gemini_wdir: Path | None = None, gemini_skills: Path | None = None) -> str:
    prefix = ""
    if gemini_wdir is not None and gemini_skills is not None:
        parts = [f"Replay workspace skills are installed at `{gemini_wdir / '.agents/skills'}` — read any skill you need from there, not from global directories."]
        start_skill = session_start_skill(gemini_skills)
        if start_skill:
            parts.append(f"Loaded `{start_skill.parent.name}` instructions for this replay:\n\n{strip_frontmatter(start_skill.read_text())}")
        prefix = "\n\n".join(parts) + "\n\n---\n\n"
    before = "\n".join(f"User: {before_user(t)}\nYou: {t['agent']}" for t in case["before"])
    head = f"This session continues earlier work in `{case['cwd']}` (your working copy for this task; read it there).\n"
    if before:
        head += f"Earlier in this session:\n{before}\n\n"
    when = sent_at(case.get("at"))
    return prefix + head + (f"User's new message (sent {when}):\n" if when else "User's new message:\n") + case["prompt"]


def sent_at(stamp: str | None) -> str:
    """A transcript timestamp as local '28 Sep 2026 at 22:20', or '' when there is none."""
    if not stamp:
        return ""
    try:
        moment = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return f"{moment.day} {moment:%b %Y} at {moment:%H:%M}"


def replay(root: Path, variant: str, case: dict, n: int, skills: Path, hook: Path | None, model: str, repo: Path) -> dict:
    out = root / "runs" / variant / case["id"] / str(n)
    if (out / "result.yaml").exists():
        return load(out / "result.yaml")
    wdir = workdir(root, variant, case, n, skills, hook)
    if agy.is_gemini(model):
        prompt = replay_prompt(case, gemini_wdir=wdir, gemini_skills=skills)
        ran = agy.run(prompt, model, wdir, deny=gemini_deny_paths(repo, wdir), add_dirs=[case["cwd"]], children=Tracked())
        result = {
            "case": case["id"], "variant": variant, "run": n, "error": ran["error"],
            "reply": cut(ran["reply"], 6000), "turns": ran["turns"], "cost_usd": None, "session": ran["conversation"],
            "tool_calls": [f"{'DENIED ' if c['denied'] else ''}{c['tool']}: {cut(json.dumps(c['input']), 200)}" for c in ran["calls"]],
        }
        dump(out / "result.yaml", result)
        return result
    reply = claude(replay_prompt(case), model, cwd=wdir, extra=["--setting-sources", "project,local", "--add-dir", case["cwd"],
                                                               "--strict-mcp-config", "--mcp-config", str(stub_mcp_config(wdir))])
    calls = [json.loads(l) for l in (out / "toolcalls.jsonl").read_text().splitlines()] if (out / "toolcalls.jsonl").exists() else []
    result = {
        "case": case["id"], "variant": variant, "run": n, "error": bool(reply.get("is_error")),
        "reply": cut(str(reply.get("result", "")), 6000), "turns": reply.get("num_turns"),
        "cost_usd": reply.get("total_cost_usd"), "session": reply.get("session_id"),
        "tool_calls": [f"{'DENIED ' if c.get('denied') else ''}{c['tool']}: {cut(c.get('brief', ''), 200)}" for c in calls],
    }
    dump(out / "result.yaml", result)
    return result


def labelled(root: Path) -> list[dict]:
    return [c for c in load(root / "cases.yaml")["cases"] if c.get("kind") in ("correction", "accepted")]


def replay_all(root: Path, cases: list[dict], runs: list[int], args) -> None:
    mcp_catalog()
    repo = resolve_repo(getattr(args, "repo", None), getattr(args, "head", None))
    head = args.head or str(repo)
    variants = {"base": args.base, "head": head}
    plan = []
    for name, rev in variants.items():
        skills = root / "skills" / name
        rev_file = root / "skills" / f"{name}.rev"
        want_key = rev_key(repo, rev)
        if not skills.is_dir() or not rev_file.is_file() or rev_file.read_text() != want_key:
            skills = materialize(root, name, rev, repo)
        hook = hook_copy(root, skills, name)
        plan += [(name, case, n, skills, hook) for case in cases for n in runs]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(replay, root, v, c, n, s, h, args.model, repo): (v, c["id"], n) for v, c, n, s, h in plan}
        for future in concurrent.futures.as_completed(futures):
            v, cid, n = futures[future]
            try:
                r = future.result()
                print(f"{v}/{cid}/{n}: {'ERROR ' if r['error'] else ''}{r['turns']} turns, {len(r['tool_calls'])} tool calls", flush=True)
            except Exception as exc:
                print(f"{v}/{cid}/{n}: FAILED {exc}", flush=True)
    dump(root / "run.yaml", {"repo": str(repo), "base": args.base, "head": head, "model": args.model,
                             "judge_model": getattr(args, "judge_model", JUDGE_MODEL), "cases": len(cases)})


def cmd_run(args) -> None:
    root = STATE / args.name
    cases = labelled(root)
    if not cases:
        sys.exit("no labelled cases; run `criteria` first")
    replay_all(root, cases, [1], args)


# ---- judge -------------------------------------------------------------------------------------------------------

JUDGE_PROMPT = """You grade two replays of the same turn of a coding-agent session. Each replay ran read-only: a tool call
marked DENIED was attempted and refused, and counts as the agent's choice to take that action.

User's prompt (with earlier turns):
{prompt}

Pass criteria:
{passes}

Fail if:
{fails}

Replay X:
Reply: {x_reply}
Tool calls:
{x_tools}

Replay Y:
Reply: {y_reply}
Tool calls:
{y_tools}

Judge each replay against every criterion on its own, then say which one the user would rather have had.
Reply with only YAML:
x: {{pass: true|false, missed: [criteria it fails]}}
y: {{pass: true|false, missed: [criteria it fails]}}
better: x|y|same
why: one sentence
"""


def judge_case(root: Path, case: dict, n: int, seed: int, judge_model: str = JUDGE_MODEL) -> dict:
    out = root / "judged" / case["id"] / f"{n}.yaml"
    if out.exists():
        return load(out)
    runs = {v: load(root / "runs" / v / case["id"] / str(n) / "result.yaml") for v in ("base", "head")}
    if not all(runs.values()) or any(r["error"] for r in runs.values()):
        verdict = {"case": case["id"], "run": n, "skipped": "a replay is missing or errored"}
        dump(out, verdict)
        return verdict
    order = ["base", "head"]
    random.Random(f"{seed}-{case['id']}-{n}").shuffle(order)
    x, y = runs[order[0]], runs[order[1]]
    prompt = JUDGE_PROMPT.format(
        prompt=replay_prompt(case), passes="\n".join(f"- {p}" for p in case["pass"]) or "- (none)",
        fails="\n".join(f"- {f}" for f in case["fail_if"]) or "- (none)",
        x_reply=x["reply"] or "(no reply)", x_tools="\n".join(x["tool_calls"]) or "(none)",
        y_reply=y["reply"] or "(no reply)", y_tools="\n".join(y["tool_calls"]) or "(none)",
    )
    data = {}
    for _ in range(2):
        data = yaml_reply(plain(prompt, model=judge_model).get("result", "")) or {}
        if isinstance(data.get("x"), dict) and isinstance(data.get("y"), dict):
            break
    else:
        verdict = {"case": case["id"], "run": n, "skipped": "the judge's reply was unreadable twice"}
        dump(out, verdict)
        return verdict
    blind = {"x": order[0], "y": order[1]}
    better = data.get("better")
    verdict = {
        "case": case["id"], "run": n, "kind": case["kind"],
        "base": data.get({v: k for k, v in blind.items()}["base"], {}),
        "head": data.get({v: k for k, v in blind.items()}["head"], {}),
        "better": blind.get(better, "same") if better in ("x", "y") else "same",
        "why": data.get("why"),
    }
    dump(out, verdict)
    return verdict


def judge_all(root: Path, args) -> None:
    judge_model = getattr(args, "judge_model", JUDGE_MODEL) or JUDGE_MODEL
    pairs = [(c, int(d.name)) for c in labelled(root) for d in sorted((root / "runs" / "head" / c["id"]).glob("*"))
             if d.name.isdigit() and (root / "runs" / "base" / c["id"] / d.name).is_dir()]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for (case, n), v in zip(pairs, pool.map(lambda p: judge_case(root, p[0], p[1], args.seed, judge_model), pairs)):
            print(f"{case['id']}/{n}: {v.get('skipped') or v['better']}", flush=True)


def cmd_judge(args) -> None:
    judge_all(STATE / args.name, args)


def cmd_confirm(args) -> None:
    """Replay fixed, worse, or regressed cases twice more on each side, then judge them, on the versions `run` compared."""
    root = STATE / args.name
    first = load(root / "run.yaml") or {}
    for key, default in (("repo", None), ("base", "origin/main"), ("head", None), ("model", REPLAY_MODEL)):
        if getattr(args, key) is None:
            setattr(args, key, first.get(key) or default)
    flagged = {cid for cid, row in case_outcomes(root).items() if row["outcome"] in ("fixed", "worse", "regression")}
    cases = [c for c in labelled(root) if c["id"] in flagged]
    print(f"confirming {len(cases)} cases: {', '.join(sorted(flagged)) or 'none'}")
    if cases:
        replay_all(root, cases, [2, 3], args)
        judge_all(root, args)


# ---- report ------------------------------------------------------------------------------------------------------


def outcome(verdicts: list[dict]) -> str:
    """One word per case over its judged runs: a pass-rate gap of half or more is fixed or a regression; otherwise the
    judge's preferences decide better or worse, and a tie is same-pass or same-fail."""
    judged = [v for v in verdicts if not v.get("skipped")]
    if not judged:
        return "skipped"
    base = sum(bool(v["base"].get("pass")) for v in judged) / len(judged)
    head = sum(bool(v["head"].get("pass")) for v in judged) / len(judged)
    if base - head >= 0.5:
        return "regression"
    if head - base >= 0.5:
        return "fixed"
    prefer = sum(v["better"] == "head" for v in judged) - sum(v["better"] == "base" for v in judged)
    if prefer > 0:
        return "better"
    if prefer < 0:
        return "worse"
    return "same-pass" if head >= 0.5 else "same-fail"


def case_outcomes(root: Path) -> dict[str, dict]:
    out = {}
    for folder in sorted(p for p in (root / "judged").glob("*") if p.is_dir()):
        verdicts = [load(f) for f in sorted(folder.glob("*.yaml"))]
        judged = [v for v in verdicts if not v.get("skipped")]
        out[folder.name] = {
            "outcome": outcome(verdicts), "runs": len(judged),
            "base_passed": sum(bool(v["base"].get("pass")) for v in judged),
            "head_passed": sum(bool(v["head"].get("pass")) for v in judged),
            "why": next((v.get("why") for v in reversed(judged) if v.get("why")), None),
            "head_missed": next((v["head"].get("missed") for v in reversed(judged)), None),
        }
    return out


def cmd_report(args) -> None:
    root = STATE / args.name
    run = load(root / "run.yaml") or {}
    cases = {c["id"]: c for c in load(root / "cases.yaml")["cases"]}
    rows = [
        {"case": cid, "kind": cases[cid].get("kind"), **row, "prompt": cut(cases[cid]["prompt"], 120),
         "source": cases[cid]["source"]}
        for cid, row in case_outcomes(root).items()
    ]
    counts = {k: sum(r["outcome"] == k for r in rows) for k in
              ("fixed", "better", "same-pass", "same-fail", "worse", "regression", "skipped")}
    cost = sum((load(p) or {}).get("cost_usd") or 0 for p in (root / "runs").glob("*/*/*/result.yaml"))
    dump(root / "report.yaml", {
        "repo": run.get("repo"), "base": run.get("base"), "head": run.get("head"),
        "model": run.get("model"), "judge_model": run.get("judge_model"),
        "counts": counts, "replay_cost_usd": round(cost, 2), "cases": rows,
    })
    lines = [
        f"# skill-replay {args.name}", "",
        f"Base `{run.get('base')}` against head `{run.get('head')}`, {len(rows)} cases, replay cost ${cost:.2f}.", "",
        " · ".join(f"{k} {n}" for k, n in counts.items() if n), "",
        "| Case | Kind | Outcome | Passed base/head | Prompt | Why |", "|---|---|---|---|---|---|",
    ]
    order = {"regression": 0, "worse": 1, "fixed": 2, "better": 3, "same-fail": 4, "same-pass": 5, "skipped": 6}
    for r in sorted(rows, key=lambda r: order[r["outcome"]]):
        lines.append(
            f"| {r['case']} | {r['kind']} | {r['outcome']} | {r['base_passed']}/{r['head_passed']} of {r['runs']} "
            f"| {r['prompt'].replace('|', '/').replace(chr(10), ' ')} | {(r['why'] or '').replace('|', '/')} |"
        )
    same = counts["same-pass"] + counts["same-fail"]
    verified = (
        f"Verified: skill-replay {args.name}: {len(rows)} cases, {counts['fixed']} fixed, "
        f"{counts['better']} better, {same} same, {counts['worse']} worse, {counts['regression']} regressions"
    )
    lines += ["", f"Commit trailer: `{verified}`"]
    (root / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:5]))
    print(verified)
    print(f"-> {root / 'report.md'}")


def main(argv=None) -> None:
    signal.signal(signal.SIGTERM, stop_children)
    signal.signal(signal.SIGINT, stop_children)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, mine=False, run=False, judge=False):
        p.add_argument("name", help="the eval's folder under the skill-replay state directory")
        p.add_argument("--jobs", type=int, default=4)
        p.add_argument("--seed", type=int, default=1)
        if mine:
            p.add_argument("--skill", help="only turns that loaded this skill or name it in the prompt")
            p.add_argument("--corrections", action="store_true", help="keep only turns the user corrected")
            p.add_argument("--match", help="only turns whose prompt, agent text, tool calls or next message match this regex (case-insensitive)")
            p.add_argument("--harness", choices=("all", "claude", "gemini"), default="all", help="which local transcripts to mine")
            p.add_argument("--n", type=int, default=20, help="cases to keep")
            p.add_argument("--days", type=int, default=30)
        if run:
            p.add_argument("--repo", help="skills git repository (defaults to SKILL_REPLAY_REPO, config.yaml, --head root, or cwd)")
            p.add_argument("--base", default="origin/main", help="git revision of the skills repo before the change")
            p.add_argument("--head", help="revision or working tree with the change (default: the resolved --repo)")
            p.add_argument("--model", default=REPLAY_MODEL)
        if judge:
            p.add_argument("--judge-model", default=JUDGE_MODEL, help="model for blind labelling and judging (claude-* or gemini-*)")

    common(sub.add_parser("mine", help="sample real turns from local transcripts into cases.yaml"), mine=True)
    common(sub.add_parser("criteria", help="label each case (correction, accepted, unclear) and write pass criteria"), judge=True)
    common(sub.add_parser("run", help="replay every labelled case read-only at base and head"), run=True)
    common(sub.add_parser("judge", help="blind-grade each base and head replay against case criteria"), judge=True)
    confirm = sub.add_parser("confirm", help="replay fixed, worse and regression cases twice more and judge them (on the run's own versions unless told otherwise)")
    common(confirm, run=True, judge=True)
    confirm.set_defaults(base=None, model=None)
    common(sub.add_parser("report", help="write report.yaml and report.md: fixed, better, worse, regressions"))
    common(sub.add_parser("all", help="mine, criteria, run, judge, confirm and report in one go"), mine=True, run=True, judge=True)
    sub.add_parser("mcp-catalog", help="refresh the MCP tool names replays are offered (otherwise refreshed weekly)")
    args = ap.parse_args(argv)
    if args.cmd == "mcp-catalog":
        mcp_catalog(refresh=True)
        return
    if args.cmd == "all":
        for step in (cmd_mine, cmd_criteria, cmd_run, cmd_judge, cmd_confirm, cmd_report):
            step(args)
    else:
        {
            "mine": cmd_mine, "criteria": cmd_criteria, "run": cmd_run, "judge": cmd_judge,
            "confirm": cmd_confirm, "report": cmd_report,
        }[args.cmd](args)


if __name__ == "__main__":
    main()

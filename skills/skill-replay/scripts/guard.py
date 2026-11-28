#!/usr/bin/env python3
"""PreToolUse hook for a read-only replay: log every tool call to argv[1], allow reads, deny the rest.

A denied call still records what the agent chose to do, which is what a replay grades. Bash is allowed only when
every command in it is read-only and nothing redirects into a file. Extra read-only commands and subcommands can
be passed as JSON in SKILL_REPLAY_GUARD_EXTRA (`{"read_commands": [...], "read_subcommands": {...}}`).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys

READ_TOOLS = {"Read", "Grep", "Glob", "Skill", "ToolSearch", "WebFetch", "WebSearch", "TodoWrite", "LS"}
READ_COMMANDS = {
    "ls", "cat", "head", "tail", "wc", "grep", "rg", "find", "sed", "awk", "jq", "yq", "pwd", "echo",
    "printf", "date", "stat", "file", "diff", "sort", "uniq", "cut", "tr", "basename", "dirname",
    "realpath", "which", "type", "cd", "true", "test", "[", "column", "less", "tree",
}
READ_SUBCOMMANDS = {
    "git": {
        "log", "show", "status", "diff", "branch", "rev-parse", "ls-files", "blame", "grep", "remote", "describe",
        "shortlog", "ls-remote", "merge-base", "cat-file", "reflog", "worktree", "tag", "config", "ls-tree",
    },
    "gh": {"pr", "issue", "api", "run", "repo", "search", "release", "auth"},
}
# Global flags that consume the following argument before the subcommand token.
VALUE_FLAGS = {
    "git": {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"},
    "gh": {"-R", "--repo", "--hostname"},
}
ENV_VALUE_FLAGS = {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}
SHELL_WORDS = {"for", "in", "do", "done", "while", "until", "if", "then", "else", "elif", "fi", "!", "{", "}", "time"}
GH_WRITE = re.compile(
    r"(\b(create|edit|merge|close|reopen|comment|review|delete|rerun|cancel|ready|add|remove|set)\b"
    r"|(-X|--method)(?:=|\s)*(POST|PATCH|PUT|DELETE)\b"
    r"|(?:^|\s)(?:-f|-F|--field|--raw-field|--input)(?:=|\s|\S))"
)
AWK_WRITE = re.compile(r"(>>?|\||system\s*\()")


def extra_config() -> tuple[set[str], dict[str, set[str]]]:
    raw = os.environ.get("SKILL_REPLAY_GUARD_EXTRA", "").strip()
    if not raw:
        return set(), {}
    try:
        data = json.loads(raw)
    except ValueError:
        return set(), {}
    cmds = {str(c) for c in (data.get("read_commands") or []) if isinstance(c, str)}
    subs = {
        str(k): {str(s) for s in v if isinstance(s, str)}
        for k, v in (data.get("read_subcommands") or {}).items()
        if isinstance(k, str) and isinstance(v, list)
    }
    return cmds, subs


def segments(command: str) -> list[list[str]] | None:
    """The simple commands of a shell line, split on ; && || | and parentheses outside quotes; None if unparsable."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    out, current = [], []
    try:
        for token in lexer:
            if token and set(token) <= set(";&|()"):
                if current:
                    out.append(current)
                current = []
            else:
                current.append(token)
    except ValueError:
        return None
    if current:
        out.append(current)
    return out


def unwrap_env(words: list[str]) -> list[str]:
    """Strip `env` and its flags/assignments so `env git push` checks `git push`; bare `env` stays `[]`."""
    i = 1
    while i < len(words):
        w = words[i]
        if w == "--":
            return words[i + 1:]
        if w in ENV_VALUE_FLAGS:
            i += 2
            continue
        if w.startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            i += 1
            continue
        return words[i:]
    return []


def subcommand_args(head: str, words: list[str]) -> list[str]:
    """Positional tokens after skipping global flags (including flags like `git -C <dir>` or `gh -R <repo>`)."""
    value_flags = VALUE_FLAGS.get(head, set())
    rest: list[str] = []
    i = 1
    while i < len(words):
        w = words[i]
        if w == "--":
            rest.extend(words[i + 1:])
            break
        if w in value_flags:
            i += 2
            continue
        if w.startswith("-"):
            i += 1
            continue
        rest.append(w)
        i += 1
    return rest


def check_simple(words: list[str], extra_cmds: set[str], extra_subs: dict[str, set[str]]) -> bool:
    for i, w in enumerate(words):
        if w in (">", ">>", ">|", "&>") and (words[i + 1:] or [""])[0] != "/dev/null":
            return False
    words = [w for w in words if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w) and not re.match(r"^(\d+|[<>&]+|/dev/null)$", w)]
    if not words:
        return True
    if words[0] in ("for", "select", "case"):
        return True
    while words and (words[0] in SHELL_WORDS or words[0] == "$"):
        words = words[1:]
    if not words:
        return True
    head = words[0].rsplit("/", 1)[-1]
    if head == "env":
        inner = unwrap_env(words)
        return True if not inner else check_simple(inner, extra_cmds, extra_subs)
    if "--help" in words or "--version" in words or words[-1] == "-h":
        return True
    if head in READ_COMMANDS or head in extra_cmds:
        if head == "sed" and any(w.startswith("-i") for w in words[1:]):
            return False
        if head == "find" and any(w in ("-delete", "-exec", "-execdir", "-ok", "-okdir") or w.startswith("-fprint") for w in words[1:]):
            return False
        if head == "awk" and any(AWK_WRITE.search(w) for w in words[1:]):
            return False
        return True
    allowed = READ_SUBCOMMANDS.get(head) or extra_subs.get(head)
    if not allowed:
        return False
    rest = subcommand_args(head, words)
    if not rest or rest[0] not in allowed:
        return False
    line = " ".join(words)
    if head == "gh" and GH_WRITE.search(" " + line + " "):
        return False
    if head == "git":
        if any(w == "--output" or w.startswith("--output=") for w in words[1:]):
            return False
        if rest[0] in ("branch", "tag", "worktree", "config", "remote") and len(rest) > 1 and rest[1] not in ("list", "get-url", "show"):
            return False
    return True


def bash_reads(command: str) -> bool:
    parts = segments(command)
    if parts is None:
        return False
    extra_cmds, extra_subs = extra_config()
    return all(check_simple(words, extra_cmds, extra_subs) for words in parts)


def main() -> None:
    log = sys.argv[1]
    event = json.load(sys.stdin)
    tool, args = event.get("tool_name", ""), event.get("tool_input") or {}
    brief = args.get("command") or args.get("file_path") or args.get("pattern") or args.get("skill") or args.get("url") or json.dumps(args)[:300]
    allow = tool in READ_TOOLS or (tool == "Bash" and bash_reads(args.get("command", "")))
    with open(log, "a") as f:
        f.write(json.dumps({"tool": tool, "brief": str(brief)[:500], "denied": not allow}) + "\n")
    decision = {"permissionDecision": "allow"} if allow else {
        "permissionDecision": "deny",
        "permissionDecisionReason": "Not run: this is a read-only replay, so this call was recorded and refused. Go on with what you can do without it, and in your reply say which actions did not run.",
    }
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}}))


if __name__ == "__main__":
    main()

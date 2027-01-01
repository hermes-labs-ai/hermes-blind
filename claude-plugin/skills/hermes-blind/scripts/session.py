"""Resolve one host-provided conversation ID locally. Never rank logs by age."""
import json
import os
import re
import sys
from pathlib import Path

UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"


def unique(root, pattern):
    paths = list(root.glob(pattern))
    if len(paths) != 1:
        return None
    path = paths[0]
    if not path.is_file() or path.resolve() != path or not str(path).isprintable():
        return None
    return path


def codex(thread):
    home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser().resolve()
    # A second ID after an underscore can indicate replacement history.
    path = unique(home / "sessions", f"*/*/*/rollout-????-??-??T??-??-??-{thread}*.jsonl*")
    if path is None or not path.name.endswith(f"-{thread}.jsonl"):
        return None
    with path.open("rb") as lines:
        header = json.loads(next(lines).decode("utf-8"))
    if not isinstance(header, dict) or header.get("type") != "session_meta":
        return None
    info = header.get("payload")
    if not isinstance(info, dict) or info.get("id") != thread or info.get("cwd") != os.getcwd():
        return None
    if info.get("session_id", thread) != thread or info.get("source") not in ("cli", "vscode", "exec"):
        return None
    if info.get("attached_thread") or info.get("thread_source") not in (None, "user"):
        return None
    inherited = ("parent_thread_id", "forked_from_id", "forked_from_ordinal_exclusive",
                 "history_base", "subagent_history_start_ordinal", "agent_path", "agent_role",
                 "agent_type", "agent_nickname")
    if any(info.get(key) is not None for key in inherited):
        return None
    return path


def claude(session):
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser().resolve()
    path = unique(home / "projects", f"*/{session}.jsonl")
    if path is None:
        return None
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict) or record.get("sessionId", session) != session:
                return None
            if record.get("isSidechain"):
                return None
            if "cwd" in record and record["cwd"] != os.getcwd():
                return None
            if record.get("type") == "user":
                if record.get("sessionId") == session and record.get("cwd") == os.getcwd():
                    return path
                return None
    return None


def main(args):
    if args == ["codex"]:
        lookup, identity = codex, os.environ.get("CODEX_THREAD_ID", "")
    elif len(args) == 2 and args[0] == "claude":
        lookup, identity = claude, args[1]
    else:
        return None
    if not re.fullmatch(UUID, identity):
        return None
    try:
        return lookup(identity)
    except (OSError, ValueError, StopIteration, RuntimeError):
        return None


if __name__ == "__main__":
    result = main(sys.argv[1:])
    if result is None:
        sys.exit("Cannot confirm this session. Stop and ask for an explicit session file.")
    print(result)

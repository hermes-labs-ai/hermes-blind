"""On-demand adapter for Gemini CLI 0.73 main-session JSONL, run from the project root."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from hermes_blind.apply import build_anchor

UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
CONTEXT = (
    "/", "?", "!", "<", "Here is the user's editor context",
    "Here is a summary of changes in the user's editor context",
)


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def record(line):
    obj = json.loads(line, object_pairs_hook=unique_keys)
    if not isinstance(obj, dict):
        raise ValueError
    return obj


def session_path(home: Path, project: str, identity: str) -> Path:
    if not re.fullmatch(UUID, identity):
        raise ValueError
    registry = home / "projects.json"
    if registry.resolve() != registry:
        raise ValueError
    name = record(registry.read_text(encoding="utf-8"))["projects"][project]
    if not isinstance(name, str) or not re.fullmatch("[a-z0-9-]+", name):
        raise ValueError
    chats = home / "tmp" / name / "chats"
    if chats.resolve() != chats:
        raise ValueError
    # Gemini uses an eight-character prefix. A collision is ambiguous even
    # when the newest log has the right prefix. Never rank sessions by time.
    paths = list(chats.glob(f"session-*-{identity[:8]}.jsonl"))
    if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_file():
        raise ValueError
    return paths[0]


def plain_text(parts) -> str:
    if isinstance(parts, str):
        return parts
    if not isinstance(parts, list):
        raise ValueError
    text = []
    for part in parts:
        if isinstance(part, str):
            text.append(part)
        elif isinstance(part, dict) and set(part) == {"text"} and isinstance(part["text"], str):
            text.append(part["text"])
        else:
            raise ValueError
    return "".join(text)


def apply_safe_patch(patch, seen, opening):
    """A failed later turn may disappear. Never resurrect a removed opening."""
    if (opening is None or not isinstance(patch, dict) or not patch
            or set(patch) - {"updates", "removeIds"}):
        raise ValueError
    updates = patch.get("updates", [])
    if not isinstance(updates, list):
        raise ValueError
    for item in updates:
        if (not isinstance(item, dict) or set(item) != {"id", "content"}
                or seen.get(item["id"]) != "gemini"):
            raise ValueError
    removed = patch.get("removeIds", [])
    if not isinstance(removed, list):
        raise ValueError
    for key in removed:
        if key in opening or key not in seen:
            raise ValueError
        del seen[key]


def seeded_context(row):
    parts = row.get("content")
    if not (isinstance(parts, list) and len(parts) == 1 and "displayContent" not in row):
        return False
    text = plain_text(parts)
    return (text.startswith("<session_context>\nThis is the Gemini CLI. We are setting up the context for our chat.\n")
            and text.endswith("</session_context>") and text.count("</session_context>") == 1)


def first_candidate(lines, project: str, identity: str) -> str:
    header = record(next(lines))
    if (header.get("sessionId") != identity or header.get("kind") != "main"
            or header.get("projectHash") != hashlib.sha256(project.encode()).hexdigest()
            or "messages" in header):
        raise ValueError
    seen = {}
    candidate = None
    opening = None
    # Read to EOF. A later mutation can retract or replace the opening turn.
    for line in lines:
        if not line.strip():
            continue
        row = record(line)
        if set(row) == {"$set"} and isinstance(row["$set"], dict) and set(row["$set"]) <= {
            "lastUpdated", "summary", "directories", "memoryScratchpad",
        }:
            continue
        if row == {"$set": {"sessionId": identity}}:
            continue
        if set(row) == {"$patch"}:
            apply_safe_patch(row["$patch"], seen, opening)
            continue
        if any(k.startswith("$") for k in row):
            raise ValueError
        key = row["id"]
        kind = row["type"]
        if not isinstance(key, str) or not key:
            raise ValueError
        # Tool progress records reuse the model message ID in 0.73.0.
        if key in seen and not (seen[key] == kind == "gemini"):
            raise ValueError
        seen[key] = kind
        if len(seen) == 1 and kind == "user" and seeded_context(row):
            continue
        if kind not in {"user", "gemini", "error", "info", "warning"}:
            raise ValueError
        if candidate is not None or kind in {"info", "warning", "error"}:
            continue
        if kind != "user":
            raise ValueError
        opening = set(seen)
        raw = plain_text(row["content"]).strip()
        candidate = plain_text(row.get("displayContent", raw)).strip()
        for text in (raw, candidate):
            if not text or text.startswith(CONTEXT) or "<hook_context>" in text or "<session_context>" in text:
                raise ValueError
    if candidate is None:
        raise ValueError
    return candidate


def recover(identity: str) -> Path:
    home = Path.home() / ".gemini"
    project = os.getcwd()
    path = session_path(home, project, identity)
    with path.open(encoding="utf-8") as lines:
        text = first_candidate(lines, project, identity)
    anchor = build_anchor([text], 1, anchor_mode="full", session_name="Gemini CLI candidate")
    if anchor.full_truncated:
        raise ValueError
    # Private output is local user data. Keep it outside the current workspace.
    if home.is_relative_to(Path(project)) or not os.path.isabs(project):
        raise ValueError
    directory = Path(tempfile.mkdtemp(prefix="blind-", dir=home))
    result = directory / "review.txt"
    with open(result, "x", opener=lambda path, flags: os.open(path, flags, 0o600), encoding="utf-8") as out:
        out.write("Candidate only. Compare with your first human request before reuse.\n")
        out.write("Only the opening message was supplied to Blind.\n\n")
        out.write(anchor.markdown)
    return result


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError
        result = recover(sys.argv[1])
    except (ValueError, OSError, TypeError, KeyError, StopIteration, RecursionError):
        sys.exit("Cannot verify a plain opening request. Check the full session ID and project root, "
                 "or review the conversation manually.")
    print("Review privately under ~/.gemini/" + result.parent.name + "/review.txt")

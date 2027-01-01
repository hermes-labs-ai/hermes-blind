"""Run the Gemini extension helper with an isolated session store only."""
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = "ba117eb5-3783-4cd5-a0cc-162e6e12fe27"
TIME = "2027-01-01T13:21:00.000Z"
REQUEST = "Ship the installer. Do not overwrite existing settings."


def synthetic(project, home):
    dot = home / ".gemini"
    chats = dot / "tmp/demo/chats"
    chats.mkdir(parents=True, exist_ok=True)
    (dot / "projects.json").write_text(json.dumps({"projects": {str(project): "demo"}}))
    path = chats / "session-2027-01-01T13-21-ba117eb5.jsonl"
    rows = [
        {"sessionId": IDENTITY, "kind": "main", "startTime": TIME, "lastUpdated": TIME,
         "projectHash": hashlib.sha256(str(project).encode()).hexdigest()},
        {"id": "1", "type": "user", "timestamp": TIME, "content": [{"text": REQUEST}]},
        {"$set": {"lastUpdated": TIME}},
        {"id": "2", "type": "gemini", "timestamp": TIME, "content": "Later model response"},
        {"id": "3", "type": "user", "timestamp": TIME, "content": "Later user request"},
    ]
    return path, rows


def save(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def invoke(project, home, identity=IDENTITY, script=ROOT / "gemini/recover.py"):
    return subprocess.run(
        [sys.executable, "-I", str(script), identity], cwd=project, env={"HOME": str(home)},
        capture_output=True, text=True, timeout=15,
    )


@pytest.fixture
def store(tmp_path):
    project = tmp_path.resolve() / "work tree"
    project.mkdir()
    home = project.parent / "test home"
    path, rows = synthetic(project, home)
    return project, home, path, rows


def test_read_only_session_private_full_result(store):
    project, home, path, rows = store
    rows[1]["content"] = [{"text": "Expanded material"}]
    rows[1]["displayContent"] = [{"text": REQUEST[:10]}, {"text": REQUEST[10:]}]
    save(path, rows)
    before = path.read_bytes()
    newer = path.with_name("session-2027-01-01T13-22-12345678.jsonl")
    save(newer, [{"sessionId": "12345678"}, {"content": "Wrong conversation"}])
    result = invoke(project, home)
    assert result.returncode == 0, result.stderr
    assert REQUEST not in result.stdout + result.stderr
    assert str(path) not in result.stdout + result.stderr
    review, = (home / ".gemini").glob("blind-*/review.txt")
    assert review.parent.name in result.stdout
    output = review.read_text()
    assert "Candidate only" in output and REQUEST in output
    assert all(word not in output for word in ["Expanded material", "Later", "Wrong conversation"])
    assert path.read_bytes() == before and not list(project.iterdir())
    if os.name == "posix":
        assert stat.S_IMODE(review.stat().st_mode) == 0o600
        assert stat.S_IMODE(review.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize("case", [
    "project", "unknown", "prefix", "collision", "subagent", "missing", "rewind", "replace",
    "patch", "repeat", "tool", "hook", "ide", "command", "blank", "truncated", "malformed",
    "symlink", "moved", "untrusted-directory", "unknown-message", "partial",
])
def test_no_candidate_on_uncertain_input(store, case):
    project, home, path, rows = store
    identity = IDENTITY
    if case == "project":
        rows[0]["projectHash"] = "0" * 64
    elif case == "unknown":
        identity = IDENTITY[:-1] + "8"
    elif case == "prefix":
        identity = IDENTITY[:8]
    elif case == "collision":
        save(path.with_name("session-2027-01-01T13-22-ba117eb5.jsonl"), rows)
    elif case == "subagent":
        rows[0]["kind"] = "subagent"
    elif case == "missing":
        rows = rows[:1]
    elif case == "rewind":
        rows.append({"$rewindTo": "1"})
    elif case == "replace":
        rows.append({"$set": {"messages": []}})
    elif case == "patch":
        rows.append({"$patch": {"removeIds": ["1"]}})
    elif case == "repeat":
        rows.append(dict(rows[1], content="Edited"))
    elif case == "tool":
        rows[1]["content"].append({"functionResponse": {}})
    elif case == "hook":
        rows[1]["content"] = REQUEST + "<hook_context>extra"
    elif case == "ide":
        rows[1]["content"] = "Here is the user's editor context as a JSON object."
    elif case == "command":
        rows[1]["content"] = "/resume"
    elif case == "blank":
        rows[1]["displayContent"] = " "
    elif case == "truncated":
        rows[1]["content"] = REQUEST * 100
    elif case == "moved":
        project = project.parent
    elif case == "untrusted-directory":
        (home / ".gemini/projects.json").write_text(json.dumps({"projects": {str(project): "../demo"}}))
    elif case == "unknown-message":
        rows[1]["type"] = "unsupported"
    elif case == "partial":
        rows.pop(1)
    save(path, rows)
    if case == "malformed":
        path.write_text(path.read_text() + "{")
    if case == "symlink":
        original = path.rename(home / "elsewhere")
        path.symlink_to(original)
    result = invoke(project, home, identity)
    assert result.returncode != 0 and not result.stdout
    assert "Cannot verify" in result.stderr and REQUEST not in result.stderr
    assert not list((home / ".gemini").glob("blind-*"))


def recorded_sequence(rows):
    """Minimized Gemini 0.73.0 CLI recording from a loopback model and synthetic request."""
    seed = "<session_context>\nThis is the Gemini CLI. We are setting up the context for our chat.\nWorkspace\n</session_context>"
    update = rows[2]
    model = rows[3]
    return [
        rows[0], dict(rows[1], id="seed", content=[{"text": seed}]), update,
        rows[1], update, model, update,
        dict(model, toolCalls=[{"name": "activate_skill", "status": "executing"}]),
        dict(model, toolCalls=[{"name": "activate_skill", "status": "success"}]),
        dict(rows[1], id="tool", content=[{"functionResponse": {"name": "activate_skill"}}]),
        update, {"$set": {"sessionId": IDENTITY}},
        {"$patch": {"updates": [{"id": "2", "content": "Updated model response"}]}},
        update, rows[4], update,
    ]


def test_seed_tool_updates_and_resume_preserve_first_request(store):
    project, home, path, rows = store
    save(path, recorded_sequence(rows))
    result = invoke(project, home)
    assert result.returncode == 0, result.stderr
    review, = (home / ".gemini").glob("blind-*/review.txt")
    output = review.read_text()
    assert REQUEST in output and "session_context" not in output and "Later" not in output


@pytest.mark.parametrize("bad", [
    {"$set": {"sessionId": "different"}},
    {"$patch": {"updates": [{"id": "1", "content": "Edited user request"}]}},
    {"$patch": {"updates": [{"id": "2", "content": "Edited"}], "removeIds": ["1"]}},
    {"$patch": {"updates": [{"id": "2", "type": "user"}]}},
    {"id": "2", "type": "user", "content": "Role changed"},
])
def test_resume_never_replaces_identity_or_request(store, bad):
    project, home, path, rows = store
    save(path, [*recorded_sequence(rows), bad])
    assert invoke(project, home).returncode != 0
    assert not list((home / ".gemini").glob("blind-*"))


def test_do_not_skip_user_markup(store):
    project, home, path, rows = store
    sequence = recorded_sequence(rows)
    sequence[1]["content"] = "<session_context>My original request</session_context>"
    save(path, sequence)
    assert invoke(project, home).returncode != 0


def test_failure_after_first_request_can_remove_only_later_records(store):
    project, home, path, rows = store
    sequence = recorded_sequence(rows)
    sequence.extend([
        {"id": "notice", "type": "info", "content": "Request cancelled."},
        {"$patch": {"updates": [{"id": "2", "content": "Earlier reply"}],
                    "removeIds": ["3", "notice"]}},
    ])
    save(path, sequence)
    assert invoke(project, home).returncode == 0


@pytest.mark.parametrize("ids", [["1", "2"], ["seed"], ["missing"], ["3", "3"]])
def test_stop_if_history_removal_is_uncertain_or_includes_opening(store, ids):
    project, home, path, rows = store
    sequence = recorded_sequence(rows)
    sequence.extend([
        {"id": "snapshot", "type": "user", "content": "<state_snapshot>Summary</state_snapshot>"},
        {"$patch": {"removeIds": ids}},
    ])
    save(path, sequence)
    assert invoke(project, home).returncode != 0
    assert not list((home / ".gemini").glob("blind-*"))

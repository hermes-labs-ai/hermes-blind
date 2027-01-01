"""Synthetic rollouts only. Never inspect the developer's own session store."""
import json
import os
from pathlib import Path

import pytest

from hermes_blind.apply import main as apply
from hermes_blind.evidence import main as evidence


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    folder = tmp_path.resolve() / "feature one"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "custom home"))
    return folder


def meta(folder):
    return {"type": "session_meta", "payload": {"cwd": str(folder)}}


def log(name, records, when, message="Other request"):
    path = Path(os.environ["CODEX_HOME"]) / "sessions/2027/01/01" / f"rollout-{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    if message:
        records = [*records, {"type": "event_msg", "payload": {"type": "user_message", "message": message}}]
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records))
    os.utime(path, (when, when))


@pytest.mark.parametrize("command", [apply, evidence])
def test_worktree_beyond_three_newer_logs(workspace, capsys, command):
    log("mine", [meta(workspace)], 10, "Ship this feature.")
    log("empty", [meta(workspace)], 11, None)
    for i in range(4):
        log(i, [meta(workspace.parent / f"feature {i}"), meta(workspace)], 20 + i)
    assert command(["--latest", "--codex-cwd", ".", "--anchor-mode", "full"]) == 0
    out, err = capsys.readouterr()
    assert "Ship this feature." in out and "Other request" not in out + err
    assert "rollout-mine.jsonl" in err and "5 newer" in err
    assert os.environ["CODEX_HOME"] not in err


@pytest.mark.parametrize("first", [
    "{", [], {"type": "session_meta", "payload": None}, meta("."), {},
    {"type": "turn_context"}, {"type": "session_meta", "payload": {"cwd": 42}},
])
def test_no_later_header_can_establish_start_folder(workspace, first, capsys):
    log("unknown", [first, meta(workspace)], 10)
    assert apply(["--latest", "--codex-cwd", ".", "--out", "result.md"]) == 1
    out, err = capsys.readouterr()
    assert not out and not Path("result.md").exists()
    assert "--session" in err and "Other request" not in err


def test_never_select_sibling_child_or_retargeted_link(workspace, capsys):
    alias = workspace.parent / "former-project"
    alias.symlink_to(workspace, target_is_directory=True)
    for i, folder in enumerate([alias, workspace / "src", workspace.parent]):
        log(i, [meta(folder)], i + 10)
    assert apply(["--latest", "--format", "codex", "--codex-cwd", "."]) == 1
    assert not capsys.readouterr().out
    log("mine", [meta(workspace)], 5, "Correct project.")
    assert apply(["--latest", "--codex-cwd", str(alias), "--anchor-mode", "full"]) == 0
    assert "Correct project." in capsys.readouterr().out


@pytest.mark.parametrize("command", [apply, evidence])
@pytest.mark.parametrize("args", [
    ["--latest", "--codex-cwd", ""], ["--session", "file", "--codex-cwd", "."],
    ["--latest", "--cwd", ".", "--codex-cwd", "."],
    ["--latest", "--format", "claude", "--codex-cwd", "."],
])
def test_conflicting_options_stop_before_reading(workspace, command, args):
    with pytest.raises(SystemExit) as error:
        command(args)
    assert error.value.code == 2


def test_tied_matching_logs_still_require_explicit_selection(workspace, capsys):
    log("a", [meta(workspace)], 10)
    log("b", [meta(workspace)], 10)
    assert apply(["--latest", "--codex-cwd", "."]) == 1
    out, err = capsys.readouterr()
    assert not out and "--session" in err and os.environ["CODEX_HOME"] not in err

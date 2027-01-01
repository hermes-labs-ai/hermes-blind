"""Exercise the installed workflow with synthetic host identities and no personal logs."""
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/hermes-blind"
THREAD = "018ccc80-0000-7000-8000-000000000001"
OTHER = "018ccc80-0000-7000-8000-000000000002"


def test_session_scripts_ship_together():
    for root in (ROOT / ".claude", ROOT / "claude-plugin"):
        assert (root / "skills/hermes-blind/scripts/session.py").read_bytes() == (
            SKILL / "scripts/session.py"
        ).read_bytes()


@pytest.fixture
def project(tmp_path):
    project = tmp_path.resolve() / "work tree"
    project.mkdir()
    return project


def env(project):
    return {"HOME": str(project.parent), "PATH": os.environ["PATH"],
            "CODEX_HOME": str(project.parent / "custom [profile]"), "CODEX_THREAD_ID": THREAD}


def rollout(project, thread=THREAD, **changes):
    folder = Path(env(project)["CODEX_HOME"]) / "sessions/2027/01/01"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"rollout-2027-01-01T02-00-00-{thread}.jsonl"
    payload = {"id": thread, "cwd": str(project), "source": "cli", **changes}
    message = "Keep existing settings." if thread == THREAD else "Other request."
    path.write_text(json.dumps({"type": "session_meta", "payload": payload}) + "\n" +
                    json.dumps({"type": "event_msg", "payload": {
                        "type": "user_message", "message": message}}) + "\n")
    return path


def lookup(project, skill=SKILL, **overrides):
    lines = (skill / "SKILL.md").read_text().splitlines()
    command = next(line for line in lines if 'session.py" codex' in line)
    args = shlex.split(command.replace("<skill-dir>", str(skill)))
    assert args[:2] == ["python3", "-I"]
    return subprocess.run([sys.executable, *args[1:]], cwd=project, capture_output=True,
                          text=True, env={**env(project), **overrides})


@pytest.mark.parametrize("changes", [
    {"id": OTHER}, {"session_id": OTHER}, {"cwd": "/another"}, {"source": {"subagent": {}}},
    {"thread_source": "subagent"}, {"thread_source": "guardian_review"},
    {"parent_thread_id": OTHER}, {"forked_from_id": OTHER}, {"attached_thread": True},
    {"forked_from_ordinal_exclusive": 0}, {"history_base": {}},
    {"subagent_history_start_ordinal": 0}, {"agent_role": "worker"},
])
def test_uncertain_or_inherited_session_stops(project, changes):
    rollout(project, **changes)
    result = lookup(project)
    assert result.returncode and not result.stdout and "Cannot confirm" in result.stderr


def test_no_fallback_to_latest_or_shared_session_id(project):
    path = rollout(project)
    for identity in ("", "*", "../bad", OTHER):
        result = lookup(project, CODEX_THREAD_ID=identity, CODEX_SESSION_ID=THREAD)
        assert result.returncode and not result.stdout
    replacement = path.with_name(path.stem + "_" + OTHER + ".jsonl")
    shutil.copy(path, replacement)
    assert lookup(project).returncode
    path.unlink()
    assert lookup(project).returncode
    path.write_text("damaged\n" + replacement.read_text())
    replacement.unlink()
    assert lookup(project).returncode


def check_workflow(project, skill):
    target = rollout(project, session_id=THREAD, thread_source="user")
    os.utime(target, (10, 10))
    rollout(project, OTHER)
    result = lookup(project, skill)
    assert result.returncode == 0 and result.stdout.splitlines() == [str(target)]
    line = next(s.strip() for s in (skill / "SKILL.md").read_text().splitlines()
                if s.strip().startswith("hermes-blind apply --session"))
    values = {"<path>": str(target), "<N>": "9", "<private-dir>/recovery.md": str(project.parent / "recovery.md")}
    args = [values.get(arg, arg) for arg in shlex.split(line)[1:]]
    subprocess.run([sys.executable, "-m", "hermes_blind", *args], check=True, cwd=project,
                   env={**env(project), "PYTHONPATH": str(ROOT / "src")})
    output = (project.parent / "recovery.md").read_text()
    assert "Keep existing settings." in output and "Other request." not in output


def test_codex_workflow(project):
    check_workflow(project, SKILL)


@pytest.mark.skipif(not shutil.which("codex"), reason="Codex CLI unavailable")
def test_codex_installed_skill(project):
    from hermes_blind import __version__

    home = Path(env(project)["CODEX_HOME"])
    home.mkdir()
    for args in (["marketplace", "add", str(ROOT)], ["add", "hermes-blind@hermes-blind"]):
        subprocess.run(["codex", "plugin", *args], check=True, cwd=project, env=env(project),
                       capture_output=True, text=True, timeout=45)
    installed = home / "plugins/cache/hermes-blind/hermes-blind" / __version__ / "skills/hermes-blind"
    assert (installed / "scripts/session.py").read_bytes() == (SKILL / "scripts/session.py").read_bytes()
    check_workflow(project, installed)

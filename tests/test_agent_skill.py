"""Tests for the Claude Code Agent Skill entry surface.

`.claude/skills/hermes-blind/SKILL.md` is a discovery surface, not new
runtime behavior: it documents the exact `hermes-blind apply` invocation a
host agent should run to recover a session's original goal. These tests
verify the file is well-formed and that its documented command actually
does what it says against the real package — a positive path (a real
first-turn fixture) and an adversarial one (a malformed session file).
"""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest

from hermes_blind.apply import main

SKILL_PATH = Path(__file__).parent.parent / ".claude" / "skills" / "hermes-blind" / "SKILL.md"


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md must start with a YAML frontmatter block"
    end = text.index("\n---", 4)
    block = text[4:end]
    fields = {}
    for line in block.splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, text[end + 4:]


def test_skill_frontmatter_is_well_formed():
    text = SKILL_PATH.read_text(encoding="utf-8")
    fields, body = _frontmatter(text)
    # name must match the directory name for Claude Code to discover it correctly.
    assert fields["name"] == SKILL_PATH.parent.name == "hermes-blind"
    assert fields["description"], "description is required for skill discovery/triggering"
    assert "hermes-blind apply" in body


def test_skill_never_auto_executes_a_command():
    """Guard against someone adding a `!`-prefixed auto-exec line.

    hermes-blind apply --out writes a file; auto-running it on skill load
    (before a real session path is known) would write to an unintended
    path. The skill must stay instructional, not self-executing.
    """
    text = SKILL_PATH.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if ln.strip().startswith("!")]
    assert lines == [], f"SKILL.md must not auto-execute commands, found: {lines}"


def test_documented_command_recovers_a_real_session(tmp_path):
    """Positive check: the exact command line from SKILL.md works end to end."""
    out = tmp_path / "recovery.md"
    rc = main([
        "--session", "fixtures/lab/claude-first-turn.jsonl",
        "--format", "auto",
        "--anchor-mode", "full",
        "--turn", "9",
        "--out", str(out),
    ])
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    assert "Recovery scaffold" in text
    assert "Ship the onboarding flow" in text


def test_documented_command_refuses_malformed_session(tmp_path, capsys):
    """Adversarial check: a malformed session file fails safely, no anchor invented."""
    out = tmp_path / "recovery.md"
    rc = main([
        "--session", "fixtures/lab/garbage.jsonl",
        "--format", "auto",
        "--anchor-mode", "full",
        "--turn", "9",
        "--out", str(out),
    ])
    assert rc != 0
    assert not out.exists(), "no anchor should be written when no user turn is found"
    err = capsys.readouterr().err
    assert "Traceback" not in err


def test_latest_instruction_carries_a_fallback_for_an_older_pinned_runner():
    """The skill pins an exact release; a newer flag must degrade, not hard-fail.

    SKILL.md pins `uvx hermes-blind==X` so the agent never fetches an
    unreviewed release. That pin and the flags the skill teaches move on
    different schedules: a flag merged here is not on PyPI until the release
    ships, so between the two an agent following step 2 verbatim gets
    `error: unrecognized arguments: --latest` and exit 2. Step 3 must name
    that case, so the agent falls back to --session instead of stopping.
    """
    text = SKILL_PATH.read_text(encoding="utf-8")
    if "--latest" not in text:
        return
    assert "unrecognized arguments: --latest" in text, (
        "SKILL.md teaches --latest but does not tell the agent what to do when "
        "the pinned runner predates it"
    )
    assert "--session" in text, "the fallback must name the explicit --session path"


ROOT = Path(__file__).parent.parent
DOCS_WITH_COMMANDS = [
    "README.md",
    "llms.txt",
    "skills/hermes-blind/SKILL.md",
    ".claude/skills/hermes-blind/SKILL.md",
    "claude-plugin/skills/hermes-blind/SKILL.md",
]


@pytest.mark.parametrize("name", DOCS_WITH_COMMANDS)
def test_documented_recovery_commands_keep_the_whole_first_message(name):
    """The default mode can drop "do not" rules, so no copied command may use it."""
    text = (ROOT / name).read_text(encoding="utf-8").replace("\\\n", " ")
    commands = [
        line for line in text.splitlines()
        if re.search(r"hermes-blind apply .*--(latest|session) |hermes-agent-hook --at-turn|hermes_blind\.evidence --", line)
    ]
    assert commands, f"{name} documents no recovery command"
    for command in commands:
        assert "--anchor-mode full" in command, f"{name}: {command.strip()}"
        if "--latest" in command:
            assert '--latest --format claude --cwd "$PWD"' in command, f"{name}: {command.strip()}"


def test_documented_latest_command_never_writes_another_projects_request(tmp_path, monkeypatch, capsys):
    """With no log for this folder, the copied command stops and writes nothing."""
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.chdir(project)
    other = home / ".claude" / "projects" / "-another-project" / "s.jsonl"
    codex = home / ".codex" / "sessions" / "2027" / "01" / "01" / "rollout-x.jsonl"
    for path, record in (
        (other, {"type": "user", "message": {"role": "user", "content": "Private request."}}),
        (codex, {"type": "event_msg", "payload": {"type": "user_message", "message": "Private request."}}),
    ):
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    text = SKILL_PATH.read_text(encoding="utf-8")
    line = next(ln.strip() for ln in text.splitlines() if ln.strip().startswith("hermes-blind apply --latest"))
    args = [
        {"$PWD": str(project), "<N>": "9"}.get(arg, arg)
        for arg in shlex.split(line)[2:]
    ]
    assert main(args) == 1
    assert not (project / "recovery.md").exists()
    assert "Private request" not in "".join(capsys.readouterr())

    unsafe = [a for a in args if a not in ("--cwd", str(project))]
    assert main(unsafe) == 0, "without --cwd the search widens, which is why the docs pass it"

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
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hermes_blind import __version__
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
    if "apply --latest" not in text:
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
        if re.search(r"hermes-blind(==\S+)? apply .*--(latest|session) |hermes-agent-hook --at-turn|hermes_blind\.evidence --", line)
    ]
    assert commands, f"{name} documents no recovery command"
    for command in commands:
        assert "--anchor-mode full" in command, f"{name}: {command.strip()}"
        if "--latest" in command:
            # Before 0.5.0 the same options could pick another project's log.
            assert f"uvx hermes-blind=={__version__} apply" in command, command
            assert "--format claude --cwd . " in command, command


@pytest.mark.parametrize("name", [n for n in DOCS_WITH_COMMANDS if n.endswith("SKILL.md")])
def test_skill_uses_an_installed_version_only_if_it_has_what_the_steps_need(name):
    """Step 4 relies on goals named with their origin, which came with 0.5.1."""
    text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
    step = text[text.index("1. Pick a runner"):text.index("2. Find this session's log")]
    assert "if `hermes-blind --version` prints 0.5.1 or later" in step
    assert "`hermes-blind --help` works" not in step
    assert f"`uvx hermes-blind=={__version__}`" in step


def _claude_log(home, cwd, name, text, mtime, first=()):
    """A log where Claude Code puts it: blue/api and blue-api share one directory."""
    folder = home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
    folder.mkdir(parents=True, exist_ok=True)
    records = [
        *first,
        {"type": "user", "cwd": str(cwd), "message": {"role": "user", "content": text}},
        {"type": "user", "cwd": f"{cwd}/src", "message": {"role": "user", "content": "Later."}},
    ]
    path = folder / name
    path.write_text(
        "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records), encoding="utf-8"
    )
    os.utime(path, (mtime, mtime))
    return path


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("name", [n for n in DOCS_WITH_COMMANDS if n.endswith("SKILL.md")])
def test_documented_steps_never_recover_another_projects_request(tmp_path, capsys, name, shell):
    """Follow the copied steps with two projects whose logs share a directory."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    tmp_path = tmp_path.resolve()
    home, mine, other = tmp_path / "home", tmp_path / "blue" / "api", tmp_path / "blue-api"
    mine.mkdir(parents=True)
    other.mkdir()
    link = tmp_path / "link"
    link.symlink_to(mine, target_is_directory=True)
    # Neither text nor a nested field that names this folder may count.
    quoted = {"type": "queue-operation", "content": f'"cwd":"{mine}"', "nested": {"cwd": str(mine)}}
    theirs = _claude_log(home, other, "b.jsonl", "Private request.", 9_000, first=[quoted])

    text = (ROOT / name).read_text(encoding="utf-8")
    steps = re.search(r"^python3 -I -c '\n.*?^'$", text, re.M | re.S)
    assert steps, f"{name} does not show how to find a Claude Code log"

    def found(cwd, **env):
        run = subprocess.run(
            [shell, "-c", f'cd "{cwd}" && {steps.group(0)}'],
            env={"HOME": str(home), "PATH": os.environ["PATH"], **env}, capture_output=True, text=True,
        )
        assert "request" not in run.stdout + run.stderr
        assert run.returncode == 0, run.stderr
        return run.stdout.splitlines()

    none = ["No log found for this folder."]
    assert found(mine) == none, "only the other project has a log"
    log = _claude_log(home, mine, "a.jsonl", "My request.", 1_000)
    assert log.parent == theirs.parent
    assert found(mine) == found(link) == [str(log)]
    assert found(other) == [str(theirs)]

    # Another configuration folder, with characters a file search would expand.
    config = tmp_path / "it's [1]"
    (home / ".claude").rename(config)
    assert found(mine) == none
    moved_log = str(config / log.relative_to(home / ".claude"))
    assert found(mine, CLAUDE_CONFIG_DIR=str(config)) == [moved_log]
    config.rename(home / ".claude")

    # The other project moves away and its old place becomes a link to this one.
    other.rename(tmp_path / "moved")
    other.symlink_to(mine, target_is_directory=True)
    assert found(mine) == found(other) == [str(log)]
    assert found(tmp_path / "moved") == none, "a moved folder is not guessed"

    for index, line in enumerate(('{"type":"us', '{"type":"user","message":{"content":"x"}}', "[1]", "null", '{"cwd":"."}', '{"cwd":0}')):
        unclear = _claude_log(home, mine, f"unclear-{index}.jsonl", "Unclear request.", 20_000)
        unclear.write_text(line + "\n" + unclear.read_text(encoding="utf-8"), encoding="utf-8")
    (log.parent / "gone.jsonl").symlink_to(tmp_path / "missing.jsonl")
    assert found(mine) == [str(log)], "a log with an unclear start is left out"
    newer = _claude_log(home, mine, "0.jsonl", "My newer request.", 5_000)
    assert found(mine) == [str(newer), str(log)], "newest first"

    line = next(ln.strip() for ln in text.splitlines() if ln.strip().startswith("hermes-blind apply --session"))
    out = tmp_path / "recovery.md"
    values = {"/path/to/session.jsonl": str(log), "<path>": str(log), "<N>": "9", "recovery.md": str(out)}
    assert main([values.get(arg, arg) for arg in shlex.split(line)[2:]]) == 0
    recovered = out.read_text(encoding="utf-8") + "".join(capsys.readouterr())
    assert "My request." in recovered and "Private request" not in recovered


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("name", ["README.md", "llms.txt"])
def test_documented_latest_command_never_recovers_another_projects_request(tmp_path, name, shell):
    """Run the copied command, as this source, in both folders that share a log directory."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    tmp_path = tmp_path.resolve()
    home, mine, other = tmp_path / "home", tmp_path / "blue" / "api", tmp_path / "blue-api"
    mine.mkdir(parents=True)
    other.mkdir()
    link = tmp_path / "link"
    link.symlink_to(mine, target_is_directory=True)
    _claude_log(home, other, "b.jsonl", "Private request.", 9_000)

    text = (ROOT / name).read_text(encoding="utf-8").replace("\\\n", " ")
    line = next(ln.strip() for ln in text.splitlines() if "apply --latest" in ln)
    runner = f"uvx hermes-blind=={__version__} "
    assert line.startswith(runner)
    assert line.endswith(" --out recovery.md")
    command = line.replace(runner, f"{shlex.quote(sys.executable)} -m hermes_blind ").removesuffix(" --out recovery.md")

    def recovered(cwd, before=""):
        return subprocess.run(
            [shell, "-c", f"cd {shlex.quote(str(cwd))} && {before}{command}"],
            env={"HOME": str(home), "PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT / "src")},
            capture_output=True, text=True,
        )

    def stopped(cwd):
        run = recovered(cwd)
        assert run.returncode == 1 and run.stdout == "" and "--session" in run.stderr, run
        return True

    assert stopped(mine), "only the other project has a log"
    log = _claude_log(home, mine, "a.jsonl", "My request.", 1_000)
    for folder in (mine, link):
        run = recovered(folder)
        assert "My request." in run.stdout and str(log) in run.stderr, run
        assert "Private" not in run.stdout + run.stderr

    other.rename(tmp_path / "moved")
    other.symlink_to(mine, target_is_directory=True)
    assert "My request." in recovered(mine).stdout
    assert stopped(tmp_path / "moved"), "a moved folder is not guessed"

    if name == "README.md":
        config = tmp_path / "it is [1]"
        (home / ".claude").rename(config)
        export = next(ln for ln in text.splitlines() if ln.startswith("export CLAUDE_CONFIG_DIR="))
        assert stopped(mine)
        before = export.replace("/path/to/claude-folder", str(config)) + "\n"
        assert "My request." in recovered(mine, before).stdout

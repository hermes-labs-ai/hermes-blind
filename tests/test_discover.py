"""Tests for `--latest` session discovery (hermes_blind.discover).

Every test builds a fake home directory on disk and sets HOME (or
CLAUDE_CONFIG_DIR / CODEX_HOME) at it, so nothing here reads the real
machine's session logs.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hermes_blind.apply import main as apply_main  # noqa: E402
from hermes_blind.discover import (  # noqa: E402
    MAX_SKIPPED_SHOWN,
    DiscoveryError,
    claude_projects_dir,
    codex_sessions_dir,
    describe,
    discover_latest,
    encoded_project_names,
)
from hermes_blind.evidence import main as evidence_main  # noqa: E402

PROJECT = Path("/nowhere/dev/app")


def _write(path: Path, records: list[dict], mtime: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8"
    )
    os.utime(path, (mtime, mtime))
    return path


def _claude_session(
    text: str = "Ship the onboarding flow.", cwd: Path | str = PROJECT
) -> list[dict]:
    return [
        {"type": "user", "cwd": str(cwd), "message": {"role": "user", "content": text}},
        {"type": "assistant", "message": {"role": "assistant", "content": "ok"}},
    ]


def _claude_subagent_only() -> list[dict]:
    """A sub-agent log: every user record is a sidechain or a tool result."""
    return [
        {
            "type": "user",
            "isSidechain": True,
            "message": {"role": "user", "content": "Search the repo for X."},
        },
        {
            "type": "assistant",
            "isSidechain": True,
            "message": {"role": "assistant", "content": "found"},
        },
    ]


def _codex_rollout(text: str = "Drain the review queue.") -> list[dict]:
    return [
        {"type": "session_meta", "payload": {"id": "abc"}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": text}},
    ]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty fake home directory, with HOME pointed at it."""
    fake = tmp_path / "home"
    fake.mkdir()
    monkeypatch.setenv("HOME", str(fake))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake))
    return fake


def _project_dir(home: Path, project: Path = PROJECT) -> Path:
    return home / ".claude" / "projects" / encoded_project_names(project)[0]


# ---------------------------------------------------------------------------
# Path convention
# ---------------------------------------------------------------------------


def test_project_directory_name_is_the_path_with_separators_as_dashes():
    assert encoded_project_names(Path("/nowhere/dev/app"))[0] == "-nowhere-dev-app"


def test_a_punctuated_path_also_offers_a_folded_candidate():
    names = encoded_project_names(Path("/home/dev/my.app"))
    assert names[0] == "-home-dev-my.app"
    assert "-home-dev-my-app" in names


def test_roots_default_under_home(home):
    assert claude_projects_dir({}) == home / ".claude" / "projects"
    assert codex_sessions_dir({}) == home / ".codex" / "sessions"


# ---------------------------------------------------------------------------
# Choosing a log
# ---------------------------------------------------------------------------


def test_picks_the_newest_log_in_this_projects_directory(home):
    directory = _project_dir(home)
    _write(directory / "old.jsonl", _claude_session("Old goal."), 1_000)
    newest = _write(directory / "new.jsonl", _claude_session("New goal."), 2_000)

    found = discover_latest(cwd=PROJECT)

    assert found.path == newest
    assert found.fmt == "claude"
    assert found.skipped == 0


def test_a_newer_subagent_only_log_is_skipped(home):
    directory = _project_dir(home)
    real = _write(directory / "real.jsonl", _claude_session(), 1_000)
    _write(directory / "sub.jsonl", _claude_subagent_only(), 9_000)

    found = discover_latest(cwd=PROJECT)

    assert found.path == real
    assert found.skipped == 1


def test_other_projects_are_not_considered_when_cwd_is_given(home):
    _write(
        _project_dir(home) / "mine.jsonl", _claude_session("Mine."), 1_000
    )
    other = home / ".claude" / "projects" / "-home-dev-other"
    _write(other / "theirs.jsonl", _claude_session("Theirs."), 9_000)

    assert discover_latest(cwd=PROJECT).path.name == "mine.jsonl"


def test_falls_back_to_all_projects_only_when_cwd_is_not_given(home, monkeypatch):
    elsewhere = home / ".claude" / "projects" / "-home-dev-elsewhere"
    fallback = _write(elsewhere / "s.jsonl", _claude_session(), 1_000)
    empty = home / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)

    assert discover_latest().path == fallback
    with pytest.raises(DiscoveryError, match="no session log found"):
        discover_latest(cwd=PROJECT)


def test_codex_rollouts_are_found_under_the_dated_directories(home):
    rollout = _write(
        home / ".codex" / "sessions" / "2026" / "09" / "11" / "rollout-2026-09-11.jsonl",
        _codex_rollout(),
        1_000,
    )

    found = discover_latest(fmt="codex")

    assert found.path == rollout
    assert found.fmt == "codex"


def test_auto_ranks_claude_and_codex_logs_together_by_mtime(home):
    _write(_project_dir(home) / "c.jsonl", _claude_session(), 1_000)
    rollout = _write(
        home / ".codex" / "sessions" / "2026" / "09" / "11" / "rollout-x.jsonl",
        _codex_rollout(),
        5_000,
    )

    assert discover_latest(cwd=PROJECT).path == rollout
    assert discover_latest(fmt="claude", cwd=PROJECT).path.name == "c.jsonl"


# ---------------------------------------------------------------------------
# Environment overrides
# ---------------------------------------------------------------------------


def test_claude_config_dir_overrides_the_home_location(home, monkeypatch, tmp_path):
    config = tmp_path / "elsewhere"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    _write(_project_dir(home) / "ignored.jsonl", _claude_session(), 9_000)
    wanted = _write(
        config / "projects" / encoded_project_names(PROJECT)[0] / "wanted.jsonl",
        _claude_session(),
        1_000,
    )

    assert discover_latest(fmt="claude", cwd=PROJECT).path == wanted


def test_codex_home_overrides_the_home_location(home, monkeypatch, tmp_path):
    codex = tmp_path / "codex-elsewhere"
    monkeypatch.setenv("CODEX_HOME", str(codex))
    _write(
        home / ".codex" / "sessions" / "2026" / "09" / "11" / "rollout-ignored.jsonl",
        _codex_rollout(),
        9_000,
    )
    wanted = _write(
        codex / "sessions" / "2026" / "09" / "11" / "rollout-wanted.jsonl",
        _codex_rollout(),
        1_000,
    )

    assert discover_latest(fmt="codex").path == wanted


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_nothing_found_names_every_location_it_looked_in(home):
    with pytest.raises(DiscoveryError) as error:
        discover_latest(cwd=PROJECT)
    message = str(error.value)
    assert "no session log found" in message
    assert ".claude/projects/-nowhere-dev-app" in message
    assert ".codex/sessions" in message
    assert "--session" in message


def test_only_subagent_logs_is_a_refusal_not_a_guess(home):
    _write(_project_dir(home) / "sub.jsonl", _claude_subagent_only(), 1_000)

    with pytest.raises(DiscoveryError, match="none contains a user turn"):
        discover_latest(cwd=PROJECT)


def test_two_logs_with_the_same_mtime_are_ambiguous(home):
    directory = _project_dir(home)
    _write(directory / "a.jsonl", _claude_session("A."), 4_000)
    _write(directory / "b.jsonl", _claude_session("B."), 4_000)

    with pytest.raises(DiscoveryError, match="share the newest modification time"):
        discover_latest(cwd=PROJECT)


def test_cross_format_same_mtime_is_ambiguous_but_explicit_format_resolves(home):
    claude = _write(
        _project_dir(home) / "claude.jsonl", _claude_session("Claude goal."), 4_000
    )
    codex = _write(
        home / ".codex" / "sessions" / "2026" / "09" / "11" / "rollout-codex.jsonl",
        _codex_rollout("Codex goal."),
        4_000,
    )

    with pytest.raises(DiscoveryError, match="share the newest modification time"):
        discover_latest(cwd=PROJECT)

    claude_found = discover_latest(fmt="claude", cwd=PROJECT)
    assert claude_found.path == claude
    assert claude_found.fmt == "claude"

    codex_found = discover_latest(fmt="codex")
    assert codex_found.path == codex
    assert codex_found.fmt == "codex"


def test_an_unknown_format_is_rejected():
    with pytest.raises(ValueError, match="unknown format"):
        discover_latest(fmt="vim")


# ---------------------------------------------------------------------------
# CLI wiring
# ---------------------------------------------------------------------------


def test_apply_latest_writes_the_anchor_and_names_the_log_on_stderr(home, tmp_path, capsys):
    chosen = _write(
        _project_dir(home) / "s.jsonl", _claude_session("Ship the onboarding flow."), 1_000
    )
    out = tmp_path / "recovery.md"

    assert apply_main(["--latest", "--cwd", str(PROJECT), "--turn", "9", "--out", str(out)]) == 0

    captured = capsys.readouterr()
    assert str(chosen) in captured.err
    assert "Ship the onboarding flow" in out.read_text(encoding="utf-8")


def test_apply_latest_and_session_are_mutually_exclusive(home, capsys):
    with pytest.raises(SystemExit) as exit_info:
        apply_main(["--latest", "--session", "x.jsonl"])
    assert exit_info.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


def test_apply_cwd_without_latest_is_an_error(home, capsys):
    assert apply_main(["--cwd", str(PROJECT), "--prompt", "hi"]) == 2
    assert "--cwd only applies with --latest" in capsys.readouterr().err


def test_apply_latest_exits_1_when_nothing_is_found(home, capsys):
    assert apply_main(["--latest", "--cwd", str(PROJECT)]) == 1
    assert "no session log found" in capsys.readouterr().err


def test_apply_session_is_unchanged_by_discovery(tmp_path, capsys):
    session = _write(tmp_path / "explicit.jsonl", _claude_session("Explicit goal."), 1_000)

    assert apply_main(["--session", str(session)]) == 0
    assert "Explicit goal" in capsys.readouterr().out


def test_evidence_latest_emits_an_envelope_for_the_discovered_log(home, capsys):
    chosen = _write(_project_dir(home) / "s.jsonl", _claude_session(), 1_000)

    assert evidence_main(["--latest", "--cwd", str(PROJECT)]) == 0

    captured = capsys.readouterr()
    assert str(chosen) in captured.err
    envelope = json.loads(captured.out)
    assert envelope["data"]["sessionName"] == "s.jsonl"
    assert envelope["data"]["format"]["detected"] == "claude"


def test_evidence_requires_a_session_or_latest(capsys):
    with pytest.raises(SystemExit) as exit_info:
        evidence_main([])
    assert exit_info.value.code == 2


def test_a_symlinked_project_directory_is_found_by_its_real_path(home, tmp_path):
    """Claude Code 2.1.358 records the real path when it is started through a link."""
    real = tmp_path / "real" / "app"
    real.mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)

    chosen = _write(_project_dir(home, real) / "s.jsonl", _claude_session(cwd=real), 1_000)
    assert discover_latest(cwd=link).path == chosen

    _write(chosen, _claude_session(cwd=link), 1_000)
    with pytest.raises(DiscoveryError, match="could not confirm"):
        discover_latest(cwd=link)


# ---------------------------------------------------------------------------
# Skipped-log diagnostics
# ---------------------------------------------------------------------------


def test_a_skipped_subagent_log_is_named_with_its_reason(home):
    directory = _project_dir(home)
    real = _write(directory / "real.jsonl", _claude_session(), 1_000)
    _write(directory / "sub.jsonl", _claude_subagent_only(), 9_000)

    found = discover_latest(cwd=PROJECT)

    assert found.path == real
    assert [(log.name, log.reason) for log in found.skipped_logs] == [
        ("sub.jsonl", "no user turn")
    ]


def test_an_unreadable_log_is_skipped_as_unreadable(home):
    directory = _project_dir(home)
    real = _write(directory / "real.jsonl", _claude_session(), 1_000)
    bad = directory / "bad.jsonl"
    bad.write_bytes(b"\xff\xfe not utf-8 \xff\n")
    os.utime(bad, (9_000, 9_000))

    found = discover_latest(cwd=PROJECT)

    assert found.path == real
    assert found.skipped == 1
    assert found.skipped_logs[0].name == "bad.jsonl"
    assert found.skipped_logs[0].reason.startswith("unreadable")


def test_a_log_of_only_corrupt_lines_reports_the_unparseable_count(home):
    directory = _project_dir(home)
    real = _write(directory / "real.jsonl", _claude_session(), 1_000)
    corrupt = directory / "corrupt.jsonl"
    corrupt.write_text("not json\n{truncated\n", encoding="utf-8")
    os.utime(corrupt, (9_000, 9_000))

    found = discover_latest(cwd=PROJECT)

    assert found.path == real
    assert found.skipped_logs[0].reason == "no user turn (2 unparseable line(s))"


def test_a_skipped_codex_log_is_named_too(home):
    day = home / ".codex" / "sessions" / "2026" / "10" / "01"
    real = _write(day / "rollout-real.jsonl", _codex_rollout(), 1_000)
    _write(day / "rollout-empty.jsonl", [{"type": "session_meta", "payload": {}}], 9_000)

    found = discover_latest(fmt="codex")

    assert found.path == real
    assert [log.name for log in found.skipped_logs] == ["rollout-empty.jsonl"]


def test_skipped_logs_are_listed_newest_first(home):
    directory = _project_dir(home)
    _write(directory / "real.jsonl", _claude_session(), 1_000)
    _write(directory / "older.jsonl", _claude_subagent_only(), 5_000)
    _write(directory / "newer.jsonl", _claude_subagent_only(), 9_000)

    found = discover_latest(cwd=PROJECT)

    assert [log.name for log in found.skipped_logs] == ["newer.jsonl", "older.jsonl"]


def test_the_skipped_list_is_bounded_but_the_count_is_not(home):
    directory = _project_dir(home)
    real = _write(directory / "real.jsonl", _claude_session(), 1_000)
    extra = MAX_SKIPPED_SHOWN + 2
    for i in range(extra):
        _write(directory / f"sub-{i:02d}.jsonl", _claude_subagent_only(), 2_000 + i)

    found = discover_latest(cwd=PROJECT)
    text = describe(found)

    assert found.path == real
    assert found.skipped == extra
    assert len(found.skipped_logs) == MAX_SKIPPED_SHOWN
    assert text.count("  skipped sub-") == MAX_SKIPPED_SHOWN
    assert "  ... and 2 more" in text


def test_discovery_diagnostics_are_deterministic(home):
    directory = _project_dir(home)
    _write(directory / "real.jsonl", _claude_session(), 1_000)
    for name in ("b.jsonl", "a.jsonl", "c.jsonl"):
        _write(directory / name, _claude_subagent_only(), 9_000)  # same mtime

    first = describe(discover_latest(cwd=PROJECT))
    second = describe(discover_latest(cwd=PROJECT))

    assert first == second
    assert [line.split()[1] for line in first.splitlines()[1:]] == [
        "a.jsonl:",
        "b.jsonl:",
        "c.jsonl:",
    ]


def test_skipped_logs_are_shown_by_basename_not_absolute_path(home):
    directory = _project_dir(home)
    _write(directory / "real.jsonl", _claude_session(), 1_000)
    _write(directory / "sub.jsonl", _claude_subagent_only(), 9_000)

    skipped_lines = describe(discover_latest(cwd=PROJECT)).splitlines()[1:]

    assert skipped_lines == ["  skipped sub.jsonl: no user turn"]
    assert str(directory) not in "".join(skipped_lines)


def test_describe_is_one_line_when_nothing_was_skipped(home):
    _write(_project_dir(home) / "s.jsonl", _claude_session(), 1_000)

    assert "\n" not in describe(discover_latest(cwd=PROJECT))


def test_refusal_when_no_log_has_a_user_turn_names_what_was_skipped(home):
    directory = _project_dir(home)
    _write(directory / "sub.jsonl", _claude_subagent_only(), 1_000)

    with pytest.raises(DiscoveryError) as excinfo:
        discover_latest(cwd=PROJECT)

    message = str(excinfo.value)
    assert "none contains a user turn" in message
    assert "  skipped sub.jsonl: no user turn" in message
    assert "--session" in message


def test_apply_latest_prints_skipped_logs_on_stderr(home, tmp_path, capsys):
    directory = _project_dir(home)
    _write(directory / "real.jsonl", _claude_session(), 1_000)
    _write(directory / "sub.jsonl", _claude_subagent_only(), 9_000)
    out = tmp_path / "recovery.md"

    assert apply_main(["--latest", "--cwd", str(PROJECT), "--turn", "9", "--out", str(out)]) == 0

    err = capsys.readouterr().err
    assert "1 newer log(s) skipped" in err
    assert "  skipped sub.jsonl: no user turn" in err


# ---------------------------------------------------------------------------
# --cwd: only sessions started in that folder
# ---------------------------------------------------------------------------


@pytest.fixture
def twins(home, tmp_path):
    """Two projects whose logs Claude Code keeps in one directory."""
    mine, other = tmp_path / "blue" / "api", tmp_path / "blue-api"
    mine.mkdir(parents=True)
    other.mkdir()
    logs = _project_dir(home, mine)
    assert logs == _project_dir(home, other)
    return mine, other, logs


def _latest(cwd, out, command=apply_main):
    args = ["--latest", "--format", "claude", "--cwd", str(cwd), "--anchor-mode", "full"]
    return command(args + (["--out", str(out)] if command is apply_main else []))


def test_cwd_skips_a_newer_log_from_a_project_that_shares_the_directory(twins, tmp_path, capsys):
    mine, other, logs = twins
    _write(logs / "mine.jsonl", _claude_session("My request.", mine), 1_000)
    _write(logs / "other.jsonl", _claude_session("Private request.", other), 9_000)
    out = tmp_path / "recovery.md"

    assert _latest(mine, out) == 0

    assert "My request." in out.read_text(encoding="utf-8")
    err = capsys.readouterr().err
    assert "skipped other.jsonl: started in another folder" in err
    assert _latest(other, tmp_path / "other.md") == 0
    assert "Private request." in (tmp_path / "other.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("command", [apply_main, evidence_main])
def test_cwd_stops_when_only_the_other_project_has_a_log(twins, tmp_path, capsys, command):
    mine, other, logs = twins
    _write(logs / "other.jsonl", _claude_session("Private request.", other), 9_000)
    out = tmp_path / "recovery.md"

    assert _latest(mine, out, command) == 1

    captured = capsys.readouterr()
    assert not out.exists()
    assert captured.out == ""
    assert "could not confirm" in captured.err and "--session" in captured.err
    assert "Private request" not in captured.err


def test_the_folder_a_session_started_in_counts_not_the_ones_it_moved_to(twins):
    mine, other, logs = twins
    moved = _claude_session("Mine.", mine) + _claude_session("Later.", mine / "src")
    wanted = _write(logs / "mine.jsonl", moved, 1_000)
    visitor = _claude_session("Theirs.", other) + _claude_session("Later.", mine)
    _write(logs / "other.jsonl", visitor, 9_000)

    assert discover_latest(fmt="claude", cwd=mine).path == wanted


def test_records_without_a_folder_before_the_first_message_are_passed_over(twins):
    mine, _, logs = twins
    records = [{"type": "queue-operation"}, {"type": "file-history-snapshot"}]
    wanted = _write(logs / "s.jsonl", records + _claude_session("Mine.", mine), 1_000)

    assert discover_latest(fmt="claude", cwd=mine).path == wanted


NO_FOLDER = {"type": "user", "message": {"role": "user", "content": "Private request."}}


@pytest.mark.parametrize("first_line", [
    json.dumps(NO_FOLDER),
    json.dumps({**NO_FOLDER, "cwd": None}),
    json.dumps({**NO_FOLDER, "cwd": ""}),
    json.dumps({**NO_FOLDER, "cwd": "."}),
    json.dumps({**NO_FOLDER, "cwd": 0}),
    json.dumps({**NO_FOLDER, "cwd": ["x"]}),
    json.dumps(NO_FOLDER)[:-9],
    "[1]",
])
def test_a_log_that_does_not_show_its_first_folder_is_not_used(twins, monkeypatch, first_line):
    mine, _, logs = twins
    path = _write(logs / "s.jsonl", _claude_session("Later.", mine), 1_000)
    path.write_text(first_line + "\n" + path.read_text(encoding="utf-8"), encoding="utf-8")

    monkeypatch.chdir(mine)
    with pytest.raises(DiscoveryError, match="could not confirm") as error:
        discover_latest(fmt="claude", cwd=mine)
    assert "s.jsonl: does not show which folder it started in" in str(error.value)


def test_cwd_accepts_other_spellings_of_the_same_folder(twins, tmp_path, monkeypatch):
    mine, _, logs = twins
    link = tmp_path / "link"
    link.symlink_to(mine, target_is_directory=True)
    wanted = _write(logs / "s.jsonl", _claude_session("Mine.", mine), 1_000)
    monkeypatch.chdir(mine)

    for spelling in (f"{mine}/", str(link), ".", f"{mine}/../api"):
        assert discover_latest(fmt="claude", cwd=Path(spelling)).path == wanted, spelling


def test_another_letter_case_is_not_guessed(twins):
    mine, _, logs = twins
    _write(logs / "s.jsonl", _claude_session("Mine.", mine), 1_000)

    with pytest.raises(DiscoveryError, match="--session"):
        discover_latest(fmt="claude", cwd=mine.with_name("API"))


def test_a_link_left_where_another_project_was_does_not_count(twins, tmp_path):
    mine, other, logs = twins
    wanted = _write(logs / "mine.jsonl", _claude_session("Mine.", mine), 1_000)
    _write(logs / "other.jsonl", _claude_session("Private request.", other), 9_000)
    other.rename(tmp_path / "moved")
    other.symlink_to(mine, target_is_directory=True)

    assert discover_latest(fmt="claude", cwd=mine).path == wanted
    assert discover_latest(fmt="claude", cwd=other).path == wanted


def test_a_renamed_folder_stops_and_points_to_session(twins, tmp_path):
    mine, _, logs = twins
    _write(logs / "s.jsonl", _claude_session("Mine.", mine), 1_000)
    renamed = mine.rename(tmp_path / "blue" / "renamed")

    with pytest.raises(DiscoveryError, match="--session"):
        discover_latest(fmt="claude", cwd=renamed)


@pytest.mark.parametrize("command", [apply_main, evidence_main])
def test_an_empty_cwd_is_an_error_not_a_search_of_every_project(home, capsys, command):
    _write(home / ".claude" / "projects" / "-x" / "s.jsonl", _claude_session("Private."), 1_000)

    with pytest.raises(SystemExit) as exit_info:
        command(["--latest", "--cwd", ""])
    assert exit_info.value.code == 2
    assert "Private" not in capsys.readouterr().out

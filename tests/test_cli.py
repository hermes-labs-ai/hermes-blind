"""Tests for the intentionally narrow public CLI."""

import io
import json
from contextlib import nullcontext
from importlib.resources import files

import pytest

from hermes_blind.cli import main


def test_help_lists_public_operations(capsys):
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "hermes-blind demo" in out
    assert "hermes-blind apply" in out
    assert "hermes-blind hermes-agent-hook" in out
    assert "experiment" not in out


def test_cwd_help_promises_to_stop_only_with_format_claude(capsys):
    """Without --format claude, a Codex log from another project can still be used."""
    with pytest.raises(SystemExit):
        main(["apply", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "With --format claude, stop and write nothing if none is." in text
    assert text.count("write nothing") == 1


def test_unknown_subcommand_is_usage_error(capsys):
    assert main(["experiment"]) == 2
    assert "unknown subcommand" in capsys.readouterr().err


def test_demo_recovers_the_bundled_first_turn(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["demo"]) == 0
    result = capsys.readouterr()
    assert "bundled synthetic session" in result.out
    assert "Ship the sample installer and verify it from a clean environment" in result.out
    assert "Verify that it leaves the existing configuration files intact" in result.out
    assert "compare the two build logs" not in result.out
    assert "user turns observed: 2" in result.out
    assert "session file: synthetic-demo.jsonl" in result.out
    assert str(tmp_path) not in result.out
    assert not result.err
    assert not list(tmp_path.iterdir())

    extracted = tmp_path / "random-prefix-synthetic-demo.jsonl"
    extracted.write_bytes(files("hermes_blind").joinpath("synthetic-demo.jsonl").read_bytes())
    monkeypatch.setattr("hermes_blind.cli.as_file", lambda resource: nullcontext(extracted))
    assert main(["demo"]) == 0
    assert capsys.readouterr().out == result.out


def _hook_payload(turns):
    return {
        "hook_event_name": "pre_llm_call",
        "session_id": "private-session-id",
        "extra": {
            "user_message": turns[-1],
            "conversation_history": [
                item
                for text in turns
                for item in (
                    {"role": "user", "content": text},
                    {"role": "assistant", "content": "ok"},
                )
            ],
        },
    }


def test_hermes_agent_hook_injects_once_at_user_chosen_turn(monkeypatch, capsys):
    payload = _hook_payload(["Build and verify the release.", "Continue."])
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert main(["hermes-agent-hook", "--at-turn", "2"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert "Build and verify the release" in result["context"]
    assert "private-session-id" not in result["context"]


def test_hermes_agent_hook_is_noop_on_other_turn(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(_hook_payload(["Goal."]))))
    assert main(["hermes-agent-hook", "--at-turn", "9"]) == 0
    assert json.loads(capsys.readouterr().out) == {}


def test_hermes_agent_hook_fails_open_on_malformed_input(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("not-json"))
    assert main(["hermes-agent-hook", "--at-turn", "9"]) == 0
    assert json.loads(capsys.readouterr().out) == {}


def test_version_flag_prints_package_version(capsys):
    from hermes_blind import __version__

    for flag in ("--version", "version"):
        assert main([flag]) == 0
        assert capsys.readouterr().out.strip() == f"hermes-blind {__version__}"

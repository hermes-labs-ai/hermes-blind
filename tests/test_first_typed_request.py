"""The anchor is the first request a person typed, not what the host wrote first.

All logs here are made up. Their record shapes follow Claude Code and Codex.
"""
from __future__ import annotations

import json
import os

import pytest

from hermes_blind.apply import main
from hermes_blind.evidence import envelope_for

REQUEST = "Migrate billing to Stripe v12. Never delete customer records."
GOAL = "Keep the importer green. Do not touch the schema."
LONG_GOAL = "Port every importer.\n" + "- keep the column order\n" * 40 + "Do not touch the schema."
HOOK = '<hook_prompt hook_run_id="stop:1">Run the tests before you stop.</hook_prompt>'
STEERING = (
    '<codex_internal_context source="goal">\nContinue working toward the active thread goal.\n'
    "</codex_internal_context>"
)


def _claude(text, **extra):
    return {"type": "user", "message": {"role": "user", "content": text}, **extra}


def _command(name, args=""):
    return _claude(
        f"<command-name>{name}</command-name>\n<command-message>{name[1:]}</command-message>\n"
        f"<command-args>{args}</command-args>"
    )


def _codex(text, kind=None, role="user"):
    payload = {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]}
    if kind:
        payload["internal_chat_message_metadata_passthrough"] = {"content_item_kinds": [kind]}
    return {"type": "response_item", "payload": payload}


def _user_goal(body, kind="user.goal"):
    return _codex(f'<codex_internal_context source="user_goal">\n{body}\n</codex_internal_context>', kind)


def _set(goal):
    return _user_goal(f"User set the goal: {json.dumps(goal)}\nUser set goal status: \"active\".")


OMITTED = _user_goal("User set the goal: [objective omitted; exceeds the evidence limit].", "user.goal.omitted")


def _goal_event(goal):
    return {"type": "event_msg", "payload": {"type": "thread_goal_updated", "goal": {"objective": goal}}}


REPLY = _codex("Working on it.", role="assistant")
STDOUT = _claude("<local-command-stdout></local-command-stdout>")


@pytest.fixture
def recover(tmp_path, capsys):
    def run(rows, fmt, mode="full"):
        path = tmp_path / "log.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        code = main(["--session", str(path), "--format", fmt, "--anchor-mode", mode])
        out, err = capsys.readouterr()
        # The evidence command must show the same anchor.
        assert (envelope_for(path, anchor_mode=mode, turn=9)["data"]["markdown"] or "") == out
        return code, out, err
    return run


@pytest.mark.parametrize("before", [
    [_claude("<local-command-caveat>Caveat.</local-command-caveat>", isMeta=True), _command("/clear"), STDOUT],
    [_command("/compact", "keep the test names"), STDOUT],
    [_command("/model", "opus"), STDOUT],
    [_claude("<bash-input>ls</bash-input>"), _claude("<bash-stdout>a</bash-stdout><bash-stderr></bash-stderr>")],
])
def test_claude_request_after_a_control_command_or_shell_line(recover, before):
    code, out, _ = recover([*before, _claude(REQUEST)], "claude")
    assert code == 0
    assert f"```\n{REQUEST}\n```" in out
    assert "user turns observed: 1" in out
    assert recover(before, "claude")[:2] == (1, "")


@pytest.mark.parametrize("command", [
    "/review fix the login", "/init", "/plan move the importer", "/goal all tests pass", "/team:clear the backlog",
])
def test_claude_command_that_can_carry_a_request_is_kept(recover, command):
    name, _, args = command.partition(" ")
    # Claude Code can write local output after these as well.
    _, out, _ = recover([_command(name, args), STDOUT, _claude("thanks")], "claude")
    assert f"```\n{command}\n```" in out


def test_claude_typed_text_that_quotes_a_shell_tag_is_kept_whole(recover):
    text = "Why does <bash-input>ls</bash-input> end up in my log? Do not change it."
    assert f"```\n{text}\n```" in recover([_claude(text)], "claude")[1]


@pytest.mark.parametrize("kind", ["unknown", None])
@pytest.mark.parametrize("text", [STEERING, HOOK])
def test_codex_steering_and_hook_text_is_never_the_request(recover, text, kind):
    steering = _codex(text, kind)
    _, out, _ = recover([steering, REPLY, _codex(REQUEST, "user.text")], "codex")
    assert f"```\n{REQUEST}\n```" in out
    assert text not in out and "goal set in Codex" not in out

    code, out, err = recover([steering, REPLY], "codex")
    assert (code, out) == (1, "")
    assert "Blind found no typed request in it." in err


@pytest.mark.parametrize("mode", ["full", "goals", "first-sentence"])
def test_codex_goal_set_before_the_request_is_shown_next_to_it(recover, mode):
    """The goal came first and work may have started on it. Dropping it would
    lose the original request whenever the typed text is only a follow-up."""
    _, out, _ = recover([_set(GOAL), REPLY, _codex("Go on with step two.", "user.text")], "codex", mode)
    assert '- stated_goal: "Go on with step two"' in out
    assert f"- goal set in Codex before this message:\n\n```\n{GOAL}\n```" in out
    assert "user turns observed: 1" in out


def test_codex_goal_without_a_typed_request_is_shown_with_its_origin(recover):
    code, out, _ = recover([_set(GOAL), _codex(STEERING), REPLY], "codex")
    assert code == 0
    assert '- stated_goal: "Keep the importer green"\n- origin: a goal set in Codex.' in out
    assert f"```\n{GOAL}\n```" in out
    assert "user turns observed: 0" in out
    assert "this is not the whole goal." in recover([_set(LONG_GOAL), REPLY], "codex", "goals")[1]


def test_codex_long_goal_comes_from_the_event_right_after_its_block(recover):
    assert f"```\n{LONG_GOAL}\n```" in recover([OMITTED, _goal_event(LONG_GOAL), REPLY], "codex")[1]

    # A later event can be a goal the agent set itself.
    late = [OMITTED, REPLY, _goal_event("Something the agent chose.")]
    code, out, err = recover(late, "codex")
    assert (code, out) == (1, "")
    assert "A goal was set in Codex, but this log leaves its text out." in err
    _, out, _ = recover([*late, _codex(REQUEST, "user.text")], "codex")
    assert "a goal was set in Codex before this message, but this log leaves its text out" in out
    assert "agent chose" not in out


def test_codex_cleared_or_later_goal_is_not_shown(recover):
    cleared = _user_goal("User cleared the goal.")
    request = _codex(REQUEST, "user.text")
    for rows in ([_set(GOAL), cleared, request], [request, REPLY, _set(GOAL)]):
        _, out, _ = recover(rows, "codex")
        assert f"```\n{REQUEST}\n```" in out
        assert "importer" not in out


def test_codex_block_that_the_person_pasted_is_kept(recover):
    assert STEERING in recover([_codex(STEERING, "user.text")], "codex")[1]


def test_latest_does_not_pass_over_a_codex_log_with_a_set_goal(tmp_path, monkeypatch, capsys):
    logs = tmp_path / "codex" / "sessions" / "2027" / "01" / "01"
    logs.mkdir(parents=True)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    other, log = logs / "rollout-a.jsonl", logs / "rollout-b.jsonl"
    other.write_text(json.dumps(_codex("Another project's request.")) + "\n", encoding="utf-8")
    os.utime(other, (1, 1))

    log.write_text(json.dumps(_set(GOAL)) + "\n", encoding="utf-8")
    assert main(["--latest", "--format", "codex"]) == 0
    assert "- origin: a goal set in Codex." in capsys.readouterr().out

    log.write_text(json.dumps(OMITTED) + "\n", encoding="utf-8")
    assert main(["--latest", "--format", "codex"]) == 1
    out, err = capsys.readouterr()
    assert out == "" and "this log leaves its text out" in err

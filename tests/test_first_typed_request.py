"""The anchor is the first request a person typed, not what the host wrote first.

All logs here are made up. Their record shapes follow Claude Code and Codex.
"""
from __future__ import annotations

import json
import os

import pytest

from hermes_blind.apply import _CLAUDE_CONTROL_COMMANDS, main
from hermes_blind.evidence import envelope_for
from hermes_blind.evidence import main as evidence_main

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
    [_command("/compact"), STDOUT],
    [_command("/model", "opus"), STDOUT],
    [_command("/add-dir", "../api"), STDOUT],
    [_claude("<bash-input>ls</bash-input>"), _claude("<bash-stdout>a</bash-stdout><bash-stderr></bash-stderr>")],
])
def test_claude_request_after_a_control_command_or_shell_line(recover, before):
    code, out, _ = recover([*before, _claude(REQUEST)], "claude")
    assert code == 0
    assert f"```\n{REQUEST}\n```" in out
    assert "user turns observed: 1" in out
    assert "before this message" not in out

    code, out, err = recover(before, "claude")
    assert (code, out) == (1, "")
    assert "It holds only commands such as /clear" in err
    assert "Pass --session <path> to choose another log." in err


@pytest.mark.parametrize("name", sorted(_CLAUDE_CONTROL_COMMANDS))
def test_claude_words_after_any_control_command_are_kept_with_their_origin(recover, name):
    typed = f"{name} Summarize only the disputed invoice lines"
    origin = "typed with a command that only controls Claude Code"
    _, out, _ = recover([_command(name, typed.removeprefix(f"{name} ")), STDOUT, _claude("Continue to phase two")], "claude")
    assert '- stated_goal: "Continue to phase two"' in out
    assert f"- before this message: {origin}:\n\n```\n{typed}\n```" in out

    code, out, _ = recover([_command(name, typed.removeprefix(f"{name} ")), STDOUT], "claude")
    assert code == 0
    assert f'- stated_goal: "{typed}"\n- origin: {origin}.' in out


@pytest.mark.parametrize("name", sorted(_CLAUDE_CONTROL_COMMANDS))
def test_claude_own_command_with_a_built_in_name_is_the_request(recover, name):
    own = _claude(
        f"<command-message>{name[1:]}</command-message>\n<command-name>{name}</command-name>\n"
        "<command-args>the payment service. Never delete records.</command-args>"
    )
    _, out, _ = recover([own, _claude("Yes, go on.")], "claude")
    assert f"```\n{name} the payment service. Never delete records.\n```" in out
    assert "user turns observed: 2" in out


@pytest.mark.parametrize("name", ["/clear", "/compact", "/new", "/rename", "/reset"])
def test_claude_single_word_after_a_command_that_takes_words_is_kept(recover, name):
    assert f"```\n{name} invoices\n```" in recover([_command(name, "invoices"), _claude(REQUEST)], "claude")[1]


def test_claude_single_word_in_a_script_without_spaces_is_kept(recover):
    assert "/model 請求書を直して" in recover([_command("/model", "請求書を直して"), _claude(REQUEST)], "claude")[1]


@pytest.mark.parametrize("command", [
    "/review fix the login", "/init", "/plan move the importer", "/goal all tests pass", "/team:clear the backlog",
])
def test_claude_command_that_can_carry_a_request_is_kept(recover, command):
    name, _, args = command.partition(" ")
    # Claude Code can write local output after these as well.
    _, out, _ = recover([_command(name, args), STDOUT, _claude("thanks")], "claude")
    assert f"```\n{command}\n```" in out


@pytest.mark.parametrize("text", [
    "Why does <bash-input>ls</bash-input> end up in my log? Do not change it.",
    "<bash-input>ls</bash-input> or <bash-input>pwd</bash-input>",
    "Explain this markup: <command-name>/clear</command-name> <command-args>old invoices</command-args>",
    "<command-name>/clear</command-name> <command-args>old</command-args> What does this do?",
    "<command-name>/clear</command-name> <command-name>/compact</command-name>",
])
def test_claude_typed_text_that_quotes_host_tags_is_kept_whole(recover, text):
    assert f"```\n{text}\n```" in recover([_claude(text)], "claude")[1]


@pytest.mark.parametrize("kind", ["unknown", None])
@pytest.mark.parametrize("text", [STEERING, HOOK])
def test_codex_steering_and_hook_text_is_never_the_request(recover, text, kind):
    steering = _codex(text, kind)
    _, out, _ = recover([steering, REPLY, _codex(REQUEST, "user.text")], "codex")
    assert f"```\n{REQUEST}\n```" in out
    assert text not in out and "before this message" not in out

    code, out, err = recover([steering, REPLY], "codex")
    assert (code, out) == (1, "")
    assert "text that the app wrote. Pass --session <path> to choose another log." in err


@pytest.mark.parametrize("block", [STEERING, HOOK, f"Set by me:\n{STEERING}"])
def test_codex_typed_text_around_or_between_blocks_is_kept_whole(recover, block):
    question = f"{block}\nWhat is the difference between these two?\n{block}"
    _, out, _ = recover([_codex(question), REPLY, _codex("Thanks, go on.")], "codex")
    assert f"```\n{question}\n```" in out
    two_parts = _codex(block)
    two_parts["payload"]["content"].append({"type": "input_text", "text": "Explain this block."})
    assert "Explain this block." in recover([two_parts, _codex("Thanks.")], "codex")[1]


@pytest.mark.parametrize("mode", ["full", "goals", "first-sentence"])
def test_codex_goal_set_before_the_request_is_shown_next_to_it(recover, mode):
    """The goal came first and work may have started on it. Dropping it would
    lose the original request whenever the typed text is only a follow-up."""
    _, out, _ = recover([_set(GOAL), REPLY, _codex("Go on with step two.", "user.text")], "codex", mode)
    assert '- stated_goal: "Go on with step two"' in out
    assert f"- before this message: goal set in Codex:\n\n```\n{GOAL}\n```" in out
    assert "user turns observed: 1" in out


def test_codex_goal_without_a_typed_request_is_shown_with_its_origin(recover):
    code, out, _ = recover([_set(GOAL), _codex(STEERING), REPLY], "codex")
    assert code == 0
    assert '- stated_goal: "Keep the importer green"\n- origin: goal set in Codex.' in out
    assert f"```\n{GOAL}\n```" in out
    assert "user turns observed: 0" in out
    for mode in ("goals", "first-sentence"):  # nothing is left out in the short modes either
        assert f"```\n{LONG_GOAL}\n```" in recover([_set(LONG_GOAL), REPLY], "codex", mode)[1]


def test_codex_long_goal_comes_from_the_event_right_after_its_block(recover):
    assert f"```\n{LONG_GOAL}\n```" in recover([OMITTED, _goal_event(LONG_GOAL), REPLY], "codex")[1]

    # Any record in between, and the event can be about a goal the agent set.
    started = {"type": "event_msg", "payload": {"type": "task_started"}}
    _, out, _ = recover([OMITTED, REPLY, _set("The second goal.")], "codex")
    assert "- also in this log: goal set in Codex. The log leaves its text out." in out

    late = [OMITTED, started, _goal_event("Something the agent chose.")]
    code, out, err = recover(late, "codex")
    assert (code, out) == (1, "")
    assert "It names a Codex goal but leaves the text of that goal out." in err
    _, out, _ = recover([*late, _codex(REQUEST, "user.text")], "codex")
    assert "- before this message: goal set in Codex. The log leaves its text out." in out
    assert "agent chose" not in out


def test_codex_every_goal_before_the_request_is_shown_and_a_cleared_one_says_so(recover):
    request = _codex(REQUEST, "user.text")
    rows = [_set(GOAL), _user_goal("User cleared the goal."), _set("Ship it."), request]
    _, out, _ = recover(rows, "codex")
    assert f"```\n{REQUEST}\n```" in out
    assert f"goal set in Codex and later cleared:\n\n```\n{GOAL}\n```" in out
    assert "goal set in Codex:\n\n```\nShip it.\n```" in out

    _, out, _ = recover([request, REPLY, _set(GOAL)], "codex")
    assert "importer" not in out  # after the first request, as with any later turn


def test_codex_goal_without_the_label_is_shown_but_not_credited_to_the_person(recover):
    old_style = STEERING.replace("goal.\n", f"goal.\n<untrusted_objective>\n{GOAL}\n</untrusted_objective>\n")
    one_line = STEERING.replace("goal.\n", f"goal.\n<objective>{GOAL}</objective>\n")
    for block in (_codex(old_style, "unknown"), _codex(one_line), _codex(_set(GOAL)["payload"]["content"][0]["text"])):
        _, out, _ = recover([block, REPLY, _codex(REQUEST, "user.text")], "codex")
        assert f"which does not show who set it:\n\n```\n{GOAL}\n```" in out
        assert "goal set in Codex" not in out


def test_codex_unlabelled_block_with_other_text_is_shown(recover):
    pasted = '<codex_internal_context source="goal">Fix this block for me.</codex_internal_context>'
    assert pasted in recover([_codex(pasted), _codex("Go on.")], "codex")[1]


@pytest.mark.parametrize("pasted", [STEERING, HOOK, _set(GOAL)["payload"]["content"][0]["text"]])
def test_codex_block_that_the_person_pasted_is_their_text_and_sets_no_goal(recover, pasted):
    _, out, _ = recover([_codex(pasted, "user.text"), REPLY, _codex("Go on.", "user.text")], "codex")
    assert f"```\n{pasted}\n```" in out
    assert "before this message" not in out


@pytest.mark.parametrize("command", [main, evidence_main])
@pytest.mark.parametrize(("fmt", "newest"), [
    ("codex", [_codex(STEERING, "unknown")]),
    ("codex", [_codex(HOOK, "unknown")]),
    ("codex", [OMITTED]),
    ("claude", [_command("/clear"), STDOUT]),
    ("claude", [_claude("<bash-input>ls</bash-input>")]),
])
def test_latest_stops_at_a_newest_session_without_a_request(tmp_path, monkeypatch, capsys, command, fmt, newest):
    """Another session's request, maybe another project's, must not stand in for it."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    folder = os.path.realpath(tmp_path)
    if fmt == "codex":
        logs, options = tmp_path / "codex" / "sessions" / "2027", []
        older = [{"type": "session_meta", "payload": {"cwd": "/other"}}, _codex("Another request.", "user.text")]
    else:
        logs = tmp_path / "claude" / "projects" / "".join(c if c.isalnum() else "-" for c in folder)
        options = ["--cwd", folder]
        older = [{**_claude("Another request."), "cwd": folder}]
        newest = [{**row, "cwd": folder} for row in newest]
    logs.mkdir(parents=True)
    (tmp_path / "older").write_text("".join(json.dumps(row) + "\n" for row in older), encoding="utf-8")
    os.utime(tmp_path / "older", (1, 1))
    (tmp_path / "older").rename(logs / "rollout-older.jsonl")
    newest_log = logs / "rollout-newest.jsonl"
    newest_log.write_text("".join(json.dumps(row) + "\n" for row in newest), encoding="utf-8")

    out_file = tmp_path / "recovery.md"
    options = ["--latest", "--format", fmt, *options, *(["--out", str(out_file)] if command is main else [])]
    assert command(options) == 1
    out, err = capsys.readouterr()
    assert not out_file.exists()
    assert "Another request" not in out + err
    assert "rollout-newest.jsonl" in err
    assert "Pass --session <path> to choose another log." in out + err

    # A newest log without any message is passed over, as before.
    newest_log.write_text(json.dumps({"type": "event_msg", "payload": {"type": "task_started"}}) + "\n", encoding="utf-8")
    assert command(options) == 0
    assert "Another request" in (out_file.read_text(encoding="utf-8") if command is main else capsys.readouterr().out)

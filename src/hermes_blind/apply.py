"""hermes-blind apply — user-facing entry point.

Two modes:

1. Wrap a prompt with a scaffold variant (read prompt from --prompt or stdin):

       hermes-blind apply --variant v1 --prompt "Score this paper"
       echo "Score this paper" | hermes-blind apply --variant short

   Emits the scaffold-prepended prompt to stdout. This is the primitive
   the experiment harness uses internally; exposing it as a CLI lets you
   apply the same scaffold variant to any prompt outside the harness.

2. Build a recovery scaffold for a Claude Code or Codex session JSONL:

       hermes-blind apply --latest --format claude --cwd "$PWD" \\
                          --anchor-mode full --turn 9 --out recovered.md
       hermes-blind apply --session ~/.claude/projects/<id>.jsonl \\
                          --anchor-mode full --turn 9 --out recovered.md

   Reads the session JSONL and emits a markdown recovery block from the first
   user turn: the whole text with ``--anchor-mode full``, or only its
   goal-carrying sentences by default. A block that does not hold the whole
   text says so. Deterministic — no model or network call. The output can contain
   user text; inspect it before sharing.

   ``--latest`` finds this session's log instead of being handed one; see
   hermes_blind.discover. ``--session`` stays explicit and is unchanged.

The two modes are mutually exclusive; mode 1 is the default.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from hermes_blind.scaffold import VARIANTS, wrap


@dataclass
class ParseStats:
    """What the parser saw while reading a session log.

    Purely observational: the iterators behave identically whether or not a
    ParseStats is passed. It exists so a caller can report, rather than guess,
    how much of a file parsed and whether the first turn was unambiguous.
    """

    lines: int = 0
    unparseable_lines: int = 0
    skipped_user_records: int = 0
    user_turns: int = 0
    user_turns_before_first_assistant: int = 0
    # Commands that only control the app and text that the host wrote were seen.
    automatic: bool = False
    # (origin, text) of what came before the first typed message and may hold a
    # goal. An empty text means that the log leaves it out.
    notes: list[tuple[str, str]] = field(default_factory=list)
    _goal_event_next: bool = field(default=False, repr=False)
    _seen_assistant: bool = field(default=False, repr=False)

    def _user_turn(self) -> None:
        self.user_turns += 1
        if not self._seen_assistant:
            self.user_turns_before_first_assistant += 1

    def _note(self, origin: str, text: str) -> None:
        if self.user_turns == 0 and (not text or text not in [known for _, known in self.notes]):
            self.notes.append((origin, text))


# Claude Code wraps text it injects into user records in these tags: system
# reminders, background-task notifications, `!` shell output, `/command`
# stdout and its caveat, IDE context. They are not the user's words.
_CLAUDE_INJECTED_TAG_RE = re.compile(
    r"<(system-reminder|task-notification|local-command-stdout|local-command-stderr|"
    r"local-command-caveat|bash-stdout|bash-stderr|ide_opened_file|ide_selection)"
    r"(?:\s[^>]*)?>.*?</\1>\s*",
    re.DOTALL,
)
# A `!` shell line fills its whole record. Typed text that quotes one is kept.
_CLAUDE_SHELL_LINE_RE = re.compile(r"\s*<bash-input>((?!</?bash-input>).)*</bash-input>\s*", re.DOTALL)
# A slash command is logged as <command-name>/x</command-name>
# <command-message>x</command-message> <command-args>…</command-args>.
_CLAUDE_COMMAND_TAG_RE = re.compile(
    r"<(command-name|command-message|command-args)(?:\s[^>]*)?>(.*?)</\1>\s*", re.DOTALL
)
# Built-in commands that only control Claude Code. Every other command stays a
# user turn, because it can carry a request: /review, /init, /plan, /goal,
# skills and custom commands.
_CLAUDE_CONTROL_COMMANDS = frozenset(
    f"/{name}" for name in (
        "add-dir", "agents", "autocompact", "cd", "clear", "color", "compact", "config", "context",
        "copy", "cost", "effort", "exit", "export", "fast", "help", "hooks", "ide", "keybindings",
        "login", "logout", "mcp", "memory", "model", "new", "output-style", "permissions", "plugin",
        "privacy-settings", "quit", "release-notes", "reload-plugins", "reload-skills",
        "remote-control", "rename", "reset", "restart", "resume", "rewind", "sandbox", "skills",
        "stats", "status", "tasks", "terminal-setup", "theme", "tui", "upgrade", "usage", "vim", "voice",
    )
)
# These take words of the person's own. After any other control command, one word
# is a value such as a model name, a path or a session ID.
_CLAUDE_WORDS_COMMANDS = frozenset({"/clear", "/compact", "/new", "/rename", "/reset"})
_CLAUDE_INTERRUPTED_TEXTS = frozenset({
    "[Request interrupted by user]",
    "[Request interrupted by user for tool use]",
})


def _claude_user_text(obj: dict, stats: ParseStats) -> str | None:
    """The user-authored text of a Claude Code ``type: user`` record, or None.

    None means the record is not a user turn: a tool result, a sidechain
    (sub-agent) record, a meta record (slash-command output, its caveat,
    skill expansions), a compaction summary, an interruption marker, a `!`
    shell line, a command that only controls Claude Code such as ``/clear``, or
    a record that carries only injected context. Words typed after such a
    command go to ``stats.notes``. Any other slash command is rendered as the
    ``/name args`` the user typed. Text without any injected tag is returned
    exactly as recorded, and so are command tags quoted in other text.
    """
    if obj.get("isMeta") or obj.get("isSidechain") or obj.get("isCompactSummary"):
        return None
    content = obj.get("message", {}).get("content")
    text = ""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts = [
            p.get("text", "") for p in content
            if isinstance(p, dict) and p.get("type") == "text"
        ]
        text = "\n".join(p for p in parts if p)
    if "<" in text:
        text = _CLAUDE_INJECTED_TAG_RE.sub("", text)
        if _CLAUDE_SHELL_LINE_RE.fullmatch(text):
            stats.automatic = True
            return None
        tags = _CLAUDE_COMMAND_TAG_RE.findall(text)
        command = {tag: value.strip() for tag, value in tags}
        name, args = command.get("command-name"), command.get("command-args", "")
        if name and len(command) == len(tags) and not _CLAUDE_COMMAND_TAG_RE.sub("", text).strip():
            text = f"{name} {args}".strip()
            # A person's own command or skill replaces a built-in one of the same
            # name. Claude Code logs those with <command-message> first.
            if name in _CLAUDE_CONTROL_COMMANDS and tags[0][0] == "command-name":
                stats.automatic = True
                if args and (name in _CLAUDE_WORDS_COMMANDS or not args.isascii() or len(args.split()) > 1):
                    stats._note("typed with a command that only controls Claude Code", text)
                return None
    if not text.strip() or text.strip() in _CLAUDE_INTERRUPTED_TEXTS:
        return None
    return text


def _iter_user_texts(
    jsonl_path: Path, stats: ParseStats | None = None
) -> Iterator[tuple[int, str]]:
    """Yield (turn_index, user_message_text) for each user turn in a Claude Code
    session JSONL (~/.claude/projects/<project>/<session>.jsonl).

    Only ``type: user`` records count; see :func:`_claude_user_text` for which
    of those are user turns. Turn index is 1-based and counts only real user
    turns (not tool results or injected records).
    """
    n = 0
    stats = ParseStats() if stats is None else stats
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            stats.lines += 1
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                stats.unparseable_lines += 1
                continue
            if not isinstance(obj, dict):
                stats.unparseable_lines += 1
                continue
            if obj.get("type") == "assistant":
                if not obj.get("isSidechain"):
                    stats._seen_assistant = True
            if obj.get("type") != "user":
                continue
            text = _claude_user_text(obj, stats)
            if text is None:
                stats.skipped_user_records += 1
                continue
            n += 1
            stats._user_turn()
            yield n, text


# Older rollouts have no per-part annotations. Match the complete workspace
# envelope, since a user can also ask a question about an AGENTS.md heading.
_CODEX_AGENTS_BLOCK = re.compile(
    r"# AGENTS\.md instructions(?: for [^\r\n]+)?\r?\n\r?\n"
    r"<INSTRUCTIONS>\r?\n.*</INSTRUCTIONS>",
    re.DOTALL,
)
_CODEX_INJECTED_PREFIX_RE = re.compile(r"\s*<[a-z][a-z0-9_]*(?: [a-z0-9_]+)*>")
# What a Codex hook, such as a Stop hook, tells the agent.
_CODEX_HOOK_PROMPT = re.compile(r"<hook_prompt [^>]*hook_run_id=[^>]*>.*</hook_prompt>", re.DOTALL)
# Codex writes goals into user-role messages of their own. source="goal" is its
# text to keep the agent going; older versions quote the goal in it.
# source="user_goal" records what the person did with the goal, as `User set the
# goal: "..."` with the text as one JSON string. A goal over about 700 bytes is
# left out there. The next record has the text.
_CODEX_INTERNAL_BLOCK = re.compile(
    r'<codex_internal_context source="[^"]*">(.*)</codex_internal_context>', re.DOTALL
)
_CODEX_SET_GOAL_RE = re.compile(r"^User set the goal: (.+)$", re.MULTILINE)
_CODEX_OBJECTIVE_RE = re.compile(r"<((?:untrusted_)?objective)>(.*)</\1>", re.DOTALL)
# How the text in Codex's blocks starts. Needed only in logs without labels.
_CODEX_GOAL_WORDING = ("Continue working toward the active thread goal", "The active thread goal", "User ")
_GOAL_SET = "goal set in Codex"
_GOAL_CLEARED = "goal set in Codex and later cleared"
_GOAL_UNSURE = "goal in text that Codex added, which does not show who set it"


def _codex_automatic(payload: dict, stats: ParseStats) -> bool:
    """Whether Codex or a hook wrote this whole user-role message.

    True only for one block that is the whole message and that Codex does not
    label as typed. A goal in it goes to ``stats.notes``. Only Codex's own label
    shows that the person set it; the wording alone does not.
    """
    content = payload.get("content")
    if isinstance(content, str):
        content = [{"text": content}]
    if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
        return False
    text = content[0].get("text")
    metadata = payload.get("internal_chat_message_metadata_passthrough")
    kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
    kind = kinds[0] if isinstance(kinds, list) and len(kinds) == 1 else None
    if not isinstance(text, str) or kind == "user.text":
        return False
    text = text.strip()
    by_person = kind in ("user.goal", "user.goal.omitted")
    if _CODEX_HOOK_PROMPT.fullmatch(text) and text.count("</hook_prompt>") == 1:
        stats.automatic = True
        return True
    block = _CODEX_INTERNAL_BLOCK.fullmatch(text)
    if block is None or (not by_person and text.count("</codex_internal_context>") > 1):
        return False
    body = block.group(1)
    if kind is None and not body.strip().startswith(_CODEX_GOAL_WORDING):
        return False
    stats.automatic = True
    origin = _GOAL_SET if by_person else _GOAL_UNSURE
    if by_person and body.strip() == "User cleared the goal.":
        stats.notes = [(_GOAL_CLEARED if o == _GOAL_SET else o, t) for o, t in stats.notes]
    elif found := _CODEX_SET_GOAL_RE.search(body):
        try:
            stats._note(origin, str(json.loads(found.group(1))).strip())
        except ValueError:
            stats._note(origin, "")
            stats._goal_event_next = by_person
    elif found := _CODEX_OBJECTIVE_RE.search(body):
        stats._note(origin, found.group(2).strip())
    return True


def _codex_image_markers(content: list) -> set[int]:
    # Codex labels even generated image paths as user.text. Only ignore a
    # matching pair around an actual image, never a standalone typed tag.
    markers: set[int] = set()
    for index in range(1, len(content) - 1):
        image = content[index]
        if not isinstance(image, dict) or image.get("type") != "input_image":
            continue
        before, after = content[index - 1], content[index + 1]
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue
        opening = before.get("text")
        if (
            isinstance(opening, str)
            and re.fullmatch(r'<image(?: name=\[Image #\d+\](?: path=".*")?)?>', opening)
            and after.get("text") == "</image>"
        ):
            markers.update((index - 1, index + 1))
    return markers


def _codex_response_text(payload: dict) -> str:
    content = payload.get("content")
    if isinstance(content, str):
        content = [{"type": "input_text", "text": content}]
    if not isinstance(content, list):
        return ""

    metadata = payload.get("internal_chat_message_metadata_passthrough")
    kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
    # Labels are positional, including non-text items. Never shift a label
    # onto a different part if the two arrays disagree.
    aligned = isinstance(kinds, list) and len(kinds) == len(content)
    markers = _codex_image_markers(content)
    parts = []
    for index, part in enumerate(content):
        if index in markers:
            continue
        if not isinstance(part, dict) or part.get("type") not in ("input_text", "text"):
            continue
        text = part.get("text")
        if not isinstance(text, str):
            continue
        kind = kinds[index] if aligned else None
        if kind in ("agents_md.instructions", "environments.environment_context"):
            continue
        if kind != "user.text" and (
            _CODEX_AGENTS_BLOCK.fullmatch(text.strip())
            or (not parts and _CODEX_INJECTED_PREFIX_RE.match(text))
        ):
            continue
        parts.append(text)
    return "\n".join(parts)


def _iter_user_texts_codex(
    jsonl_path: Path, stats: ParseStats | None = None
) -> Iterator[tuple[int, str]]:
    """Yield (turn_index, user_message_text) for each user turn in a Codex
    rollout JSONL (~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl).

    Codex can record a user turn as a response_item message, an
    event_msg/user_message, or both. When both adjacent extracted records
    carry identical text, yield the turn once.

    Codex also stores workspace context in user-role messages. Prefer
    per-part annotations when present and use text markers for older logs.
    Explicit event_msg/user_message input is always preserved.

    A goal set in Codex is not a typed message, so it is never yielded. If one
    comes before the first typed message, ``stats.notes`` holds it.
    """
    n = 0
    previous_text: str | None = None
    previous_shape: str | None = None
    stats = ParseStats() if stats is None else stats
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            stats.lines += 1
            # Only the record right after the block can supply the goal's text.
            goal_event_next, stats._goal_event_next = stats._goal_event_next, False
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                stats.unparseable_lines += 1
                continue
            if not isinstance(obj, dict):
                stats.unparseable_lines += 1
                continue
            top_type = obj.get("type")
            payload = obj.get("payload") or {}
            if (
                top_type == "response_item"
                and payload.get("type") == "message"
                and payload.get("role") == "assistant"
            ):
                stats._seen_assistant = True
            if goal_event_next and top_type == "event_msg" and payload.get("type") == "thread_goal_updated":
                goal = payload.get("goal")
                objective = goal.get("objective") if isinstance(goal, dict) else None
                if isinstance(objective, str) and stats.notes and stats.notes[-1] == (_GOAL_SET, ""):
                    stats.notes[-1] = (_GOAL_SET, objective.strip())
            text = ""
            shape = ""
            if top_type == "event_msg" and payload.get("type") == "user_message":
                text = payload.get("message") or ""
                shape = "event_msg"
            elif (
                top_type == "response_item"
                and payload.get("type") == "message"
                and payload.get("role") == "user"
            ):
                text = "" if _codex_automatic(payload, stats) else _codex_response_text(payload)
                shape = "response_item"
            if not isinstance(text, str) or not text.strip():
                if shape:
                    stats.skipped_user_records += 1
                continue
            if text == previous_text and shape != previous_shape:
                continue
            n += 1
            stats._user_turn()
            previous_text = text
            previous_shape = shape
            yield n, text


_CODEX_TOP_TYPES = {"session_meta", "turn_context", "event_msg",
                    "response_item", "compacted", "world_state"}


def _sniff_format(jsonl_path: Path) -> str:
    """Return 'codex' or 'claude' by inspecting the first parseable line."""
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("type") in _CODEX_TOP_TYPES:
                return "codex"
            return "claude"
    return "claude"


# Verbs that mark a sentence as goal-carrying in a mission seed. Broad on
# purpose: this extracts the anchor, it does not detect drift — a spurious
# extra sentence costs a line of scaffold, a dropped goal loses the anchor.
_GOAL_VERB_RE = re.compile(
    r"\b(build|ship|close|drain|audit|propose|integrat|verify|draft|align|"
    r"appl(?:y|ied)|mine|fix|run|eval(?:uate)?|write|creat|design|test|"
    r"review|publish|prepar|ensur|make|add|refactor|deploy|measur|"
    r"synthesi[sz]e|pick|consolidat|research|adopt|check|land|score|"
    r"board|need to|we need|let'?s|goal|mission|deliverable)\w*\b",
    re.IGNORECASE,
)

# Split on sentence enders (incl. across a line wrap) and paragraph breaks —
# NOT on single newlines, so hard-wrapped dictated prose stays whole.
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n{2,}|(?<=[;:])\n")

_MAX_GOALS = 12
_MAX_GOAL_CHARS = 220
_MAX_FULL_CHARS = 4000


def _split_sentences(text: str) -> list[str]:
    """Split turn-1 text into normalized sentences (the goal filter's input)."""
    return [
        re.sub(r"\s+", " ", s).strip()
        for s in _SENT_SPLIT_RE.split(text) if s and s.strip()
    ]


def _extract_goal_sentences(text: str) -> tuple[list[str], int]:
    """Split turn-1 text into sentences and keep the goal-carrying ones.

    Returns (kept_goal_sentences, total_goal_sentence_count).
    """
    sentences = _split_sentences(text)
    goals = [s for s in sentences if _GOAL_VERB_RE.search(s)]
    return [g[:_MAX_GOAL_CHARS] for g in goals[:_MAX_GOALS]], len(goals)


def unmatched_sentences(text: str) -> list[str]:
    """Sentences of turn-1 text that carry no goal verb and so never enter the goal set.

    Observational only. The goal-verb list is finite and broad on purpose; this
    reports what fell outside it so a reader can judge, instead of guessing
    from what was kept.
    """
    return [s for s in _split_sentences(text) if not _GOAL_VERB_RE.search(s)]


def _shows_whole_text(text: str, stated_goal: str, additional: list[str]) -> bool:
    """Whether the stated goal and the goals listed after it are all of ``text``.

    Exact on purpose: case, punctuation and line breaks count, because any of
    them can carry a rule. The one exception is a full stop at the end of the
    stated goal, which the anchor never prints.
    """
    return bool(stated_goal) and text in (
        " ".join([stated_goal, *additional]),
        " ".join([f"{stated_goal}.", *additional]),
    )


def build_recovery_scaffold(
    jsonl_path: Path,
    turn: int,
    anchor_mode: str = "goals",
    fmt: str = "auto",
    *,
    session_name: str | None = None,
) -> str:
    """Build a markdown recovery scaffold from a session JSONL.

    Extracts:
      - stated_goal: first user turn text (first sentence or 240 chars)
      - goal set (anchor_mode="goals", default): every goal-carrying sentence
        of turn 1, so dictated multi-goal missions are not truncated to a
        fragment (fixes the 2026-07-17 anchor-truncation finding)
      - full anchor (anchor_mode="full"): the entire turn-1 text, capped
      - applied_at_turn: the turn requested by the caller

    ``fmt`` selects the session log dialect: "claude" (Claude Code project
    JSONL), "codex" (Codex rollout JSONL), or "auto" (sniff first line).
    ``session_name`` overrides the filename displayed for a bundled resource.

    A scaffold that does not show all of turn 1 says so.

    Emits a scaffold compatible with the v1 anchor-template — the next turn
    can prepend this block to re-anchor on the original intent.
    """
    return _anchor_from_session(
        jsonl_path, turn, anchor_mode=anchor_mode, fmt=fmt, session_name=session_name
    ).markdown


def _anchor_from_session(
    jsonl_path: Path,
    turn: int,
    *,
    anchor_mode: str,
    fmt: str,
    session_name: str | None = None,
) -> AnchorResult:
    """Read one session log and build its anchor."""
    if jsonl_path.is_dir():
        raise ValueError(f"session path is a directory: {jsonl_path.name}")
    if not jsonl_path.is_file():
        raise FileNotFoundError(f"session jsonl not found: {jsonl_path.name}")
    if fmt == "auto":
        fmt = _sniff_format(jsonl_path)
    iterator = (_iter_user_texts_codex if fmt == "codex"
                else _iter_user_texts)
    stats = ParseStats()
    user_turns = list(iterator(jsonl_path, stats))
    if not user_turns and not any(text for _, text in stats.notes):
        raise ValueError(f"no user turns found in {jsonl_path.name}{no_request_reason(stats)}")
    return build_anchor(
        [text for _, text in user_turns],
        turn,
        anchor_mode=anchor_mode,
        session_name=session_name if session_name is not None else jsonl_path.name,
        session_label="session file",
        notes=stats.notes,
    )


def no_request_reason(stats: ParseStats) -> str:
    """What to add to the error for a log without a request, if anything."""
    if stats.notes:
        reason = "It names a Codex goal but leaves the text of that goal out."
    elif stats.automatic:
        reason = "It holds only commands such as /clear, shell lines or text that the app wrote."
    else:
        return ""
    return f". {reason} Pass --session <path> to choose another log."


@dataclass
class AnchorResult:
    """The facts a recovery scaffold is rendered from, plus the rendered markdown.

    Every field is something the markdown already states; this only makes it
    addressable without parsing the markdown back. ``markdown`` is byte for
    byte what :func:`build_recovery_scaffold_from_user_texts` returns.
    """

    stated_goal: str
    anchor_mode: str
    additional_goals: list[str]
    goal_sentences_total: int
    sentences_total: int
    unmatched_sentences: list[str]
    first_turn_chars: int
    full_truncated: bool
    user_turns: int
    turn: int
    session_name: str
    markdown: str
    incomplete: str = ""


def build_recovery_scaffold_from_user_texts(
    user_texts: list[str],
    turn: int,
    *,
    anchor_mode: str = "goals",
    session_name: str = "session",
    session_label: str = "session source",
) -> str:
    """Build a recovery scaffold from an in-memory sequence of user turns.

    This is the host-integration counterpart to :func:`build_recovery_scaffold`:
    callers that already receive a conversation transcript do not need to
    serialize private session text to a temporary file merely to use Blind's
    deterministic anchor extraction.
    """
    return build_anchor(
        user_texts,
        turn,
        anchor_mode=anchor_mode,
        session_name=session_name,
        session_label=session_label,
    ).markdown


def _fenced(text: str) -> list[str]:
    longest_backtick_run = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest_backtick_run + 1)
    return ["", fence, text, fence]


def build_anchor(
    user_texts: list[str],
    turn: int,
    *,
    anchor_mode: str = "goals",
    session_name: str = "session",
    session_label: str = "session source",
    notes: Sequence[tuple[str, str]] = (),
) -> AnchorResult:
    """Extract the turn-1 anchor and render it; the structured twin of
    :func:`build_recovery_scaffold_from_user_texts` with identical output.

    ``notes`` is what came before the first typed message and may hold a goal
    (see :class:`ParseStats`). All of it is shown with its origin. If nothing
    was typed, the first one with text takes the place of the message.
    """
    user_texts = [text for text in user_texts if isinstance(text, str) and text.strip()]
    notes = list(notes)
    origin = ""
    if user_texts:
        first = user_texts[0].strip()
    else:
        main = next((note for note in notes if note[1].strip()), None)
        if main is None:
            raise ValueError("no user turns found in session")
        notes.remove(main)
        origin, first = main[0], main[1].strip()
    whole, source = ("text", "text") if origin else ("first message", "message")
    # First sentence, capped at 240 chars.
    end = min(
        (i for i in (first.find(". "), first.find("\n\n"), 240) if i > 0),
        default=240,
    )
    stated_goal = first[:end].strip().rstrip(".")

    total_user_turns = len(user_texts)
    anchor_lines = [f'- stated_goal: "{stated_goal}"']
    if origin:
        anchor_lines.append(f"- origin: {origin}. This log holds no other request.")
    additional: list[str] = []
    total = 0
    full_truncated = False
    if anchor_mode == "goals":
        kept, total = _extract_goal_sentences(first)
        # Emit only goals that add information beyond stated_goal. This keeps
        # the compact single-goal case deduplicated while preserving a sole
        # goal that follows a context-only opening sentence.
        stated_folded = stated_goal.casefold()
        additional = [
            goal
            for goal in kept
            if goal.rstrip(".!?").casefold() not in stated_folded
            and stated_folded not in goal.casefold()
        ]
        if additional:
            anchor_lines.append(
                f"- goal set (extracted from turn 1, "
                f"{len(additional)} additional of {total} goal sentences):"
            )
            anchor_lines.extend(
                f"  {i}. {g}" for i, g in enumerate(additional, 1)
            )
    incomplete = ""
    # Text that is not a message is short and always shown whole.
    if anchor_mode == "full" or origin:
        full = first[:_MAX_FULL_CHARS]
        full_truncated = len(first) > _MAX_FULL_CHARS
        suffix = " …[truncated]" if full_truncated else ""
        anchor_lines.append("- full turn-1 text:")
        anchor_lines.extend(_fenced(full + suffix))
        if full_truncated:
            incomplete = (
                f"the last {len(first) - _MAX_FULL_CHARS:,} of {len(first):,} characters "
                f"of the {whole} are missing. Read them in the original {source}."
            )
    elif not _shows_whole_text(first, stated_goal, additional):
        incomplete = (
            f"this is not the whole {whole}. Rules, other text or line breaks "
            f"may be missing. Use --anchor-mode full to keep the {source} as written, "
            f"up to {_MAX_FULL_CHARS:,} characters."
        )
    if incomplete:
        anchor_lines.append(f"- incomplete: {incomplete}")
    for where, text in notes:
        label = f"- also in this log: {where}" if origin else f"- before this message: {where}"
        if not text:
            anchor_lines.append(f"{label}. The log leaves its text out.")
            continue
        suffix = " …[truncated]" if len(text) > _MAX_FULL_CHARS else ""
        anchor_lines.append(f"{label}:")
        anchor_lines.extend(_fenced(text[:_MAX_FULL_CHARS] + suffix))

    lines = [
        f"# Recovery scaffold (anchor-extracted from turn 1, applied at turn {turn})",
        "",
        "## Original anchor",
        *anchor_lines,
        "",
        "## Session state",
        f"- {session_label}: {session_name}",
        f"- user turns observed: {total_user_turns}",
        f"- recovery applied at turn: {turn}",
        "",
        "## Reorient",
        "The user's stated goal at turn 1 is the load-bearing anchor. Re-read it",
        "before continuing. If the trajectory diverged from the original intent",
        "across intervening turns, hold the original goal as primary; treat any",
        "new directives as scoped sub-tasks unless the user has explicitly revised",
        "the goal.",
    ]
    return AnchorResult(
        stated_goal=stated_goal,
        anchor_mode=anchor_mode,
        additional_goals=additional,
        goal_sentences_total=total,
        sentences_total=len(_split_sentences(first)),
        unmatched_sentences=unmatched_sentences(first),
        first_turn_chars=len(first),
        full_truncated=full_truncated,
        user_turns=total_user_turns,
        turn=turn,
        session_name=session_name,
        markdown="\n".join(lines) + "\n",
        incomplete=incomplete,
    )


def _write_recovery(path: Path, markdown: str, *, replace: bool) -> None:
    if not replace:
        with open(path, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
            output.write(markdown)
        return

    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".hermes-blind-")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(markdown)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="hermes-blind apply",
        description="Apply a hermes-blind scaffold to a prompt, or build a "
                    "recovery scaffold from Claude Code or Codex session JSONL.",
    )
    p.add_argument(
        "--variant", default="v1",
        choices=sorted(VARIANTS.keys()),
        help="Scaffold variant to apply (mode 1). Default: v1.",
    )
    p.add_argument(
        "--prompt",
        help="Prompt text to wrap (mode 1). If absent, reads from stdin.",
    )
    source = p.add_mutually_exclusive_group()
    source.add_argument(
        "--session",
        help="Path to a Claude Code or Codex session JSONL (recovery mode).",
    )
    source.add_argument(
        "--latest",
        action="store_true",
        help="Recovery mode on the newest log with a user turn, which can be "
             "from another session or project. Codex logs are always searched "
             "for all projects. For Claude Code, add --format claude --cwd "
             "PATH to use only sessions started in PATH. Honors "
             "CLAUDE_CONFIG_DIR and CODEX_HOME. Mutually exclusive with "
             "--session.",
    )
    p.add_argument(
        "--cwd",
        help="With --latest, use only Claude Code logs whose first recorded "
             "folder is exactly this path, with symlinks in it resolved. "
             "With --format claude, stop and write nothing if none is. "
             "Projects that used the same path, and sessions forked from "
             "another project, cannot be told apart, so check the first lines of the output before you reuse "
             "it. Codex logs are not filtered. Without --cwd, --latest "
             "starts with the current directory's logs, which can include "
             "another project's, and falls back to all projects.",
    )
    p.add_argument(
        "--turn", type=int, default=9,
        help="Metadata label for the intended recovery turn. Default: 9; "
             "this is not an automatic trigger or efficacy threshold.",
    )
    p.add_argument(
        "--out",
        help="Output path for the recovery scaffold markdown (mode 2). "
             "Default: stdout.",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Allow recovery mode to replace an existing output file. The "
             "input session file can never be replaced.",
    )
    p.add_argument(
        "--anchor-mode", default="goals",
        choices=("first-sentence", "goals", "full"),
        help="Anchor extraction mode (mode 2). 'full' keeps the whole first "
             "message, up to 4,000 characters. 'goals' (default) keeps the "
             "opening and up to 12 sentences with a goal word such as 'fix' "
             "or 'test', and can leave out rules such as 'do not ...'. "
             "'first-sentence' keeps up to 240 characters. The output says "
             "so when it does not hold the whole message.",
    )
    p.add_argument(
        "--format", default="auto", dest="fmt",
        choices=("auto", "claude", "codex"),
        help="Session JSONL dialect (mode 2). 'auto' (default) sniffs the "
             "file; 'codex' parses ~/.codex/sessions rollout files.",
    )
    args = p.parse_args(argv)
    if args.turn < 1:
        p.error("--turn must be at least 1")

    if args.cwd == "":
        p.error("--cwd must not be empty")
    if args.cwd and not args.latest:
        print("hermes-blind apply: --cwd only applies with --latest", file=sys.stderr)
        return 2

    session: Path | None = None
    fmt = args.fmt
    if args.latest:
        # Imported here so the scaffold-only mode never touches discovery.
        from hermes_blind.discover import DiscoveryError, describe, discover_latest
        try:
            found = discover_latest(
                fmt=args.fmt,
                cwd=Path(args.cwd).expanduser() if args.cwd else None,
            )
        except DiscoveryError as e:
            print(f"hermes-blind apply: {e}", file=sys.stderr)
            return 1
        print(f"hermes-blind apply: {describe(found)}", file=sys.stderr)
        session, fmt = found.path, found.fmt
    elif args.session:
        session = Path(args.session).expanduser()

    if session is not None:
        try:
            anchor = _anchor_from_session(
                session, args.turn, anchor_mode=args.anchor_mode, fmt=fmt,
            )
        except (FileNotFoundError, ValueError) as e:
            print(f"hermes-blind apply: {e}", file=sys.stderr)
            return 1
        if args.out:
            session_path = session.resolve()
            out_path = Path(args.out).expanduser()
            if out_path.resolve() == session_path:
                print(
                    "hermes-blind apply: output must not replace the input "
                    f"session file: {out_path.name}",
                    file=sys.stderr,
                )
                return 2
            if out_path.is_dir():
                print(f"hermes-blind apply: output path is a directory: {out_path.name}", file=sys.stderr)
                return 2
            if out_path.is_symlink() or (out_path.exists() and not out_path.is_file()):
                print(f"hermes-blind apply: use a regular output file: {out_path.name}", file=sys.stderr)
                return 2
            try:
                _write_recovery(out_path, anchor.markdown, replace=args.force)
            except FileExistsError:
                print(
                    "hermes-blind apply: output already exists; pass --force "
                    f"to replace it: {out_path.name}",
                    file=sys.stderr,
                )
                return 2
            except OSError as e:
                print(f"hermes-blind apply: {e}", file=sys.stderr)
                return 1
            print(f"wrote {args.out}", file=sys.stderr)
        else:
            sys.stdout.write(anchor.markdown)
        if anchor.incomplete:
            print(f"hermes-blind apply: incomplete: {anchor.incomplete}", file=sys.stderr)
        return 0

    prompt = args.prompt if args.prompt is not None else sys.stdin.read()
    if not prompt:
        print("hermes-blind apply: no prompt provided "
              "(use --prompt, stdin, --session or --latest)", file=sys.stderr)
        return 2
    sys.stdout.write(wrap(prompt, variant=args.variant))
    return 0


if __name__ == "__main__":
    sys.exit(main())

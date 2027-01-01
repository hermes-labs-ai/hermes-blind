---
name: hermes-blind
description: Recover the original goal of a long Claude Code or Codex session using the hermes-blind CLI. Trigger when the user asks what the original goal or ask was, wants the session re-anchored, or a long session seems to have drifted from its first turn.
---

Hermes Blind reads the first user turn from a local session log (JSONL)
and writes a compact, inspectable recovery anchor. It is deterministic,
makes no model calls, and sends no network requests
(https://github.com/hermes-labs-ai/hermes-blind).

1. Pick a runner: if `hermes-blind --help` works, use the bare `hermes-blind`
   command below. Otherwise prefer `uvx hermes-blind==0.4.2` (zero-install,
   no PATH changes) over `pipx install hermes-blind==0.4.2` unless the user
   wants it installed persistently. Keep the exact version pin on either so
   neither fetches an unreviewed newer release. Keep using whichever runner
   you picked for the rest of these steps — `uvx hermes-blind==0.4.2 --help`
   alone does not put `hermes-blind` on PATH.
2. For a Codex session, go to step 3. For a Claude Code session, run this from
   the directory where the session was started, substituting the current turn
   number and the runner from step 1 (`hermes-blind ...` or
   `uvx hermes-blind==0.4.2 ...`):
   ```
   hermes-blind apply --latest --format claude --cwd "$PWD" --anchor-mode full --turn <N> --out recovery.md
   ```
   Keep `--format claude --cwd "$PWD"`. Without them, Blind can choose another
   project's log and write that private request to the file. With them, it
   stops when this directory has no log.
   Keep `--anchor-mode full`. It copies the whole first message, up to 4,000
   characters. The default mode, `goals`, leaves out sentences without a goal
   word such as "fix" or "test". Many "do not" rules have none, and 0.4.2
   gives no warning.
   `--latest` chooses the newest log with a user turn for this directory. That
   can be another session, so treat it as a candidate until step 4. Blind
   prints the path to stderr. It respects `CLAUDE_CONFIG_DIR`.
3. For a Codex session, or if the `--latest` run fails for any reason, name
   the log yourself. Do not retry `--latest` without `--format claude --cwd`.
   Failures look like this, and all are handled the same way:
   - it exits 1 — nothing found, or two logs it cannot tell apart;
   - it exits 2 with `unrecognized arguments: --latest` — the runner you
     picked in step 1 is pinned to a release older than 0.3.0, which is when
     `--latest` was added. Do not bump the pin to chase it; use `--session`.
   - anything else non-zero.

   Find the log by hand. For Claude Code, look under `~/.claude/projects/` in
   the directory named after this project. For Codex, look under
   `~/.codex/sessions/` (or `$CODEX_HOME/sessions/`) and use only a log whose
   first line has this project's directory as `cwd`. If you cannot tell which
   log is right, ask the user. Then pass it instead of `--latest`:
   ```
   hermes-blind apply --session <path> --format auto --anchor-mode full --turn <N> --out recovery.md
   ```
4. Before you show or reuse any recovered text, check that the log path
   belongs to this project and this session. If it does not, say that the
   wrong log was selected. Do not quote it, and ask the user what to do with
   the output file.
   Then check the anchor against the first human request in the selected log.
   If the text ends with `…[truncated]`, the message was longer than 4,000
   characters. Read the rest in the log before you restate the request.
   In Codex sessions, releases before 0.4.2 can select an injected
   `# AGENTS.md instructions` heading. In sessions that use Codex goals,
   0.4.2 can still select a generated
   `<codex_internal_context source="user_goal">` block. If the anchor holds
   workspace context or that block, discard that suggestion.
   Show the user the verified goal and every rule in the message, and restate
   them before continuing.
   Leave out attachment paths and workspace rules.
   If you cannot identify the request, say so instead of guessing.

Constraints:
- Never overwrite an existing output file; only pass `--force` if the user
  explicitly asks to replace one. The input session file can never be used
  as the output path.
- The recovery file can contain user-authored text — treat it like any other
  local file and do not paste its contents anywhere the user has not asked
  for.
- `--turn` is a label, not a drift detector. Hermes Blind does not decide
  when recovery is needed and does not prove behavioral recovery — it only
  extracts the anchor once asked.

---
name: hermes-blind
description: Recover the original goal of a long Claude Code or Codex session using the hermes-blind CLI. Trigger when the user asks what the original goal or ask was, wants the session re-anchored, or a long session seems to have drifted from its first turn.
---

Hermes Blind reads the first user turn from a local session log (JSONL)
and writes a compact, inspectable recovery anchor. It is deterministic,
makes no model calls, and sends no network requests
(https://github.com/hermes-labs-ai/hermes-blind).

1. Pick a runner: if `hermes-blind --help` works, use the bare `hermes-blind`
   command below. Otherwise prefer `uvx hermes-blind==0.5.0` (zero-install,
   no PATH changes) over `pipx install hermes-blind==0.5.0` unless the user
   wants it installed persistently. Keep the exact version pin on either so
   neither fetches an unreviewed newer release. Keep using whichever runner
   you picked for the rest of these steps — `uvx hermes-blind==0.5.0 --help`
   alone does not put `hermes-blind` on PATH.
2. If the user named a specific file, use only that file. Otherwise identify
   the current conversation from its host. Never choose by age or folder alone.
   Run the matching command from the session's starting directory. Replace
   `<skill-dir>` with the absolute directory containing this installed SKILL.md.
   Use the bundled script, never a script from the user's project.

   **Codex** supplies the current thread ID in the shell. Do not substitute a
   parent session ID or set the variable yourself.

   ```bash
   python3 -I "<skill-dir>/scripts/session.py" codex
   ```

   **Claude Code** substitutes the current session ID below. If the placeholder
   is still literal, stop. Do not invent a value.

   ```bash
   python3 -I "<skill-dir>/scripts/session.py" claude '${CLAUDE_SESSION_ID}'
   ```

   The helper checks the ID and starting directory and prints one local path.
   It uses `CODEX_HOME` or `CLAUDE_CONFIG_DIR` when set. If it fails, or
   the host is different, ask the user for an explicit Claude Code or Codex
   log. Never try a different host or `--latest`. A fork can include a parent's
   request. Stop if the history is inherited or the human author is uncertain.
   Keep the path private and pass it as one argument, without shell evaluation.
3. Use a private output directory outside the project. If the user did not
   choose one, create a new private directory with `mktemp -d`. Use its absolute
   path in place of `<private-dir>`. Stop if you cannot create a private directory.
   Run this with the path from step 2, the current turn number and the runner
   from step 1 (`hermes-blind ...` or `uvx hermes-blind==0.5.0 ...`):
   ```
   hermes-blind apply --session '<path>' --format auto --anchor-mode full --turn <N> --out '<private-dir>/recovery.md'
   ```
   Keep `--anchor-mode full`. It copies the whole first message, up to 4,000
   characters. The default mode, `goals`, leaves out sentences without a goal
   word such as "fix" or "test". Many "do not" rules have none.
4. Tell the user where to review the result. If they asked to check it first,
   wait for their confirmation before opening it.
   Before you show or reuse any recovered text, check that it is from this
   session. The same directory can have several. If it is not, say that the
   wrong log was selected. Do not quote it, and ask the user what to do with
   the output file.
   Then check the anchor against the first human request in the selected log.
   If the text ends with `…[truncated]`, the message was longer than 4,000
   characters. Read the rest in the log before you restate the request.
   In Codex sessions, releases before 0.4.2 can select an injected
   `# AGENTS.md instructions` heading. In sessions that use Codex goals,
   Hermes Blind can still select a generated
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

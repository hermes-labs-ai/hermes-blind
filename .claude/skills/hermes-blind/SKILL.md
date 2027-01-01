---
name: hermes-blind
description: Recover the original goal of a long Claude Code, Codex or Gemini CLI session for private review. Trigger when the user asks what the original goal or ask was, wants the session re-anchored, or a long session seems to have drifted from its first turn.
---

Hermes Blind reads the first user turn from a local session log (JSONL)
and writes a compact, inspectable recovery anchor. It is deterministic,
makes no model calls, and sends no network requests
(https://github.com/hermes-labs-ai/hermes-blind).

**Gemini CLI, current conversation only.** Use this route instead of steps 1–4
when the user wants a Gemini request. Ask for the full Session ID from
`/stats session` if they have not supplied it. Never infer it from a filename,
a list of recent sessions or the conversation. Use only a lowercase UUID
(8-4-4-4-12 hexadecimal digits). Stop if the installed Gemini extension lacks
`gemini/recover.py`, the project root is uncertain, or uv is unavailable.

Run this from the launch project root with that ID as one argument.
The first run may download Python and the pinned package.

```bash
uv run --no-project --isolated --with hermes-blind==0.5.0 python -I "$HOME/.gemini/extensions/hermes-blind/gemini/recover.py" <session-id>
```

On success tell the user where to review the candidate locally. Never read
it back without their permission. Gemini can record generated context as a
user message. Have the user compare the text with the original request.
A cancellation or API error may change history. If the opening was removed
(for instance by `/compress`), or the helper fails, stop and request manual
review. Do not open other logs or use a summary as the original.

**Claude Code or Codex logs**

1. Pick a runner: if `hermes-blind --help` works, use the bare `hermes-blind`
   command below. Otherwise prefer `uvx hermes-blind==0.5.0` (zero-install,
   no PATH changes) over `pipx install hermes-blind==0.5.0` unless the user
   wants it installed persistently. Keep the exact version pin on either so
   neither fetches an unreviewed newer release. Keep using whichever runner
   you picked for the rest of these steps — `uvx hermes-blind==0.5.0 --help`
   alone does not put `hermes-blind` on PATH.
2. Find this session's log. Do not use `--latest`: an installed version before
   0.5.0 can write another project's private request to the file, even with
   `--cwd`, and no version filters Codex logs by project.
   - **Claude Code:** run this in the directory where the session was started.
     It prints only the paths of logs from sessions started in exactly that
     directory, newest first. It uses `CLAUDE_CONFIG_DIR` if that is set.

```
python3 -I -c '
import glob, json, os
found = []
home = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")
for log in glob.glob(glob.escape(home) + "/projects/*/*.jsonl"):
    try:
        records = map(json.loads, open(log, encoding="utf-8"))
        first = next(r for r in records if "cwd" in r or r["type"] == "user")
        if first["cwd"] == os.getcwd():
            found.append((os.path.getmtime(log), log))
    except Exception:
        pass  # Leave out a log that does not show where it started.
print("\n".join(log for _, log in sorted(found, reverse=True)[:3]) or "No log found for this folder.")
'
```

   - **Codex:** look under `~/.codex/sessions/` (or `$CODEX_HOME/sessions/`) and
     use only a log whose first line has this project's directory as `cwd`.

   If nothing is found, for example because the directory was moved or renamed,
   or if you cannot tell which log is this session, ask the user for the path.
   Do not guess, and do not open logs of other projects.
   Both lookups compare paths only. Projects that used the same path, such as
   `/workspace` in two containers, look the same, and a session forked from
   another project starts with that project's request.
3. Run this with the path from step 2, the current turn number and the runner
   from step 1 (`hermes-blind ...` or `uvx hermes-blind==0.5.0 ...`):
   ```
   hermes-blind apply --session '<path>' --format auto --anchor-mode full --turn <N> --out recovery.md
   ```
   Keep `--anchor-mode full`. It copies the whole first message, up to 4,000
   characters. The default mode, `goals`, leaves out sentences without a goal
   word such as "fix" or "test". Many "do not" rules have none.
4. Before you show or reuse any recovered text, check that it is from this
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

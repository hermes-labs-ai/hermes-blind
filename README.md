<div align="center">

<h1>Hermes Blind</h1>

<img src="https://raw.githubusercontent.com/hermes-labs-ai/hermes-blind/main/assets/hermes-blind-banner.jpg" alt="Hermes Blind — a winged guide in a blindfold travelling toward an illuminated doorway" width="560" />

<p><strong>Find the request that started your Claude Code or Codex session.</strong></p>

<p>Hermes Blind is developed by <a href="https://hermes-labs.ai">Hermes Labs</a>.<br>
Hermes Labs is an independent AI research and agentic infrastructure company building the reliability layer for autonomous systems.</p>

<p>
<a href="https://pypi.org/project/hermes-blind/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/hermes-blind.svg"></a>
<a href="https://pypi.org/project/hermes-blind/"><img alt="Python versions" src="https://img.shields.io/pypi/pyversions/hermes-blind.svg"></a>
<a href="https://github.com/hermes-labs-ai/hermes-blind/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hermes-labs-ai/hermes-blind/actions/workflows/ci.yml/badge.svg"></a>
<a href="https://github.com/hermes-labs-ai/hermes-blind/blob/main/LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/License-Apache--2.0-green.svg"></a>
<a href="https://github.com/hermes-labs-ai/hermes-blind/blob/main/EVALUATION.md"><img alt="Status: experimental" src="https://img.shields.io/badge/status-experimental-orange.svg"></a>
</p>

</div>

## Quickstart

An hour into debugging, the installer works. Was that enough?
Check your local log without starting over.

Try the synthetic demo with [uv](https://docs.astral.sh/uv/) or
[install the CLI](https://github.com/hermes-labs-ai/hermes-blind#install-the-cli).
It runs offline after download. No model or personal logs needed.

```bash
uvx hermes-blind demo
```

The [sample session](https://github.com/hermes-labs-ai/hermes-blind/blob/v0.5.0/src/hermes_blind/synthetic-demo.jsonl)
ends with “For now, compare the two build logs.” Blind extracts these lines from **turn one**.

> Ship the sample installer and verify it from a clean environment
>
> Verify that it leaves the existing configuration files intact.

A clean install won’t tell you whether the installer overwrites someone’s
settings. After comparing the logs, test with existing files too.

**Extraction is experimental.** Blind can miss text or select the wrong turn.
It can’t tell which instructions still apply. Check the request and later
corrections before reusing any output.

[Check your own session after installation](https://github.com/hermes-labs-ai/hermes-blind#recover-a-long-agent-session) · [Install for an agent](https://github.com/hermes-labs-ai/hermes-blind#portable-plugin--skill-installation) · [Wrap an evaluation prompt](https://github.com/hermes-labs-ai/hermes-blind#evidence-bound-evaluation-prompts)

### Install the CLI

Hermes Blind requires Python 3.10+.

For an isolated command-line install:

```bash
pipx install hermes-blind
```

Or:

```bash
python -m pip install --upgrade hermes-blind
```

If you already installed it with pipx, run `pipx upgrade hermes-blind`.
Confirm the installed release with `hermes-blind --version`.

After installation, run the demo offline with Hermes Blind 0.4.0 or later.

```bash
hermes-blind demo
```

### Recover a long agent session

Choose an intact local Codex or Claude Code JSONL transcript by path.
Run this in a private directory. The Markdown file can contain sensitive
text from the first user turn.

```bash
hermes-blind apply --session '/path/to/session.jsonl' --format auto --anchor-mode full --turn 9 --out recovery.md
```

Replace `9` with the turn you want to label in the anchor. Compare the
recovered text with the first human request and any later corrections.

**Keep `--anchor-mode full` in the command.** It copies the whole first
message, including rules such as “do not change the column order”, up to
4,000 characters. A longer message is cut there and ends with
`…[truncated]`. Read the rest in the session log.

Without that option, Blind uses the shorter `goals` mode. It keeps the first
sentence and sentences that contain a word such as “fix”, “add” or “test”.
It leaves out everything else. From 0.5.0 the output says when it does not
hold the whole message. We tried ten common ways to state a rule. `goals`
lost eight of them, including “Never delete customer records.” `full` kept
all ten.

**Using Codex with AGENTS.md?** Use 0.4.2 or later. In three Codex CLI
0.162.1 examples, the 0.4.1 release selected a workspace heading, included
an attachment path, or missed a request starting with `<plan>`. Check yours
with `hermes-blind --version`.

Blind uses Codex’s per-part labels when available. In older logs without
labels, a pasted copy of a complete workspace instruction block can look
identical to injected context. In sessions that use Codex goals, Blind can
still select a generated `<codex_internal_context source="user_goal">` block
instead of the request you typed. If the anchor is wrong, keep it private
and check the transcript directly.

**Claude Code: let Blind find the log.** Run this in the folder where you
started the session. It needs [uv](https://docs.astral.sh/uv/):

```bash
uvx hermes-blind==0.5.0 apply --latest --format claude --cwd . --anchor-mode full --turn 9 --out recovery.md
```

This writes `recovery.md` into your project folder. Do not commit it, or give
`--out` a path outside the project.

It uses the newest log from a session started in exactly that folder, and prints
the path of the log it chose. **Keep the version in the command.** Before 0.5.0,
the same options could write another project's request to `recovery.md`. If you
installed Blind, `hermes-blind --version` must show 0.5.0 or later before you
use `hermes-blind` in place of `uvx hermes-blind==0.5.0`.

**If it finds none,** it writes nothing. You may have started the session in
another folder. Go there and run it again. If the folder was moved or renamed
since, choose a log under `~/.claude/projects/` yourself, open it to check that
it is yours, and pass it with `--session`.

**What it cannot tell apart.** It compares folder paths only. Projects that used
the same path, such as `/workspace` in two containers that share one `~/.claude`,
look the same. A session forked from another project counts too, and its first
request comes from that project.

If Claude Code runs with `CLAUDE_CONFIG_DIR`, its logs are in that folder. Set
the same value in this terminal first:

```bash
export CLAUDE_CONFIG_DIR='/path/to/claude-folder'
```

**Codex: find the log first.** Its logs are not sorted by project. This lists
the three newest ones and the folder each session started in:

```bash
ls -t ~/.codex/sessions/*/*/*/rollout-*.jsonl | head -3 | while read -r log; do
  echo "$log"
  head -n 1 "$log" | grep -o '"cwd": *"[^"]*"' | head -n 1
done
```

Pass the one for your project to the `--session` command above.

**Check before you reuse the text.** The first lines of `recovery.md` show the
request. Make sure it is from the session you want. You may have had several in
the same folder.

The anchor can contain sensitive text from the first user turn. Keep it in a
private directory and review it before sharing or adding it to another agent
session. See the [security policy](https://github.com/hermes-labs-ai/hermes-blind/blob/main/SECURITY.md) for file and host boundaries.

Here’s an excerpt from `apply --anchor-mode full` on the bundled example.
The requested label is turn 9 even though the file contains only two user turns.

````markdown
# Recovery scaffold (anchor-extracted from turn 1, applied at turn 9)

## Original anchor
- stated_goal: "Ship the sample installer and verify it from a clean environment"
- full turn-1 text:

```
Ship the sample installer and verify it from a clean environment. Verify that it leaves the existing configuration files intact.
```

## Session state
- session file: synthetic-demo.jsonl
- user turns observed: 2
- recovery applied at turn: 9
````

If the request still applies, share the reviewed lines with the agent in the
same session. A supported harness can also inject an anchor at a turn you choose.

## The problem

A long debugging session may hold a working fix, the evidence behind it and
a request buried under dozens of tool calls. When you resume or hand off
the work, you may need the user's original wording alongside the current plan.

## What it does

- **Find the latest supported session.** Discover a recent usable Claude Code or Codex JSONL log from supported local locations.
- **Extract the first request.** Look for the first user turn, skipping supported forms of tool output, sub-agent turns, compaction summaries and injected context.
- **Generate a compact anchor.** Produce Markdown that can be inspected before it is reintroduced to an agent.
- **Choose how much to recover.** Use `full` to keep the whole request, up to 4,000 characters. `goals` and `first-sentence` are shorter and leave text out.
- **Work across agent hosts.** Install the skill in Claude Code, Codex CLI, Gemini CLI, or GitHub Copilot CLI.
- **Inject at a chosen turn.** Hermes Agent can call Blind through a `pre_llm_call` hook.
- **Wrap evaluation prompts.** Add explicit evidence and uncertainty constraints without calling a model.

## Why this is different from summarization

Hermes Blind uses deterministic rules to select text from the first
recognized user turn. It produces a Markdown anchor you can inspect.
It never calls a model or sends the log over the network.

## Extraction modes

| Mode | Behavior | Use when |
|---|---|---|
| `full` | Keeps the whole first message, up to 4,000 characters. Marks a longer one with `…[truncated]` | You need every rule and detail. Recommended |
| `goals` (default) | Keeps the opening, up to 240 characters, and up to 12 sentences with a goal word such as “fix”, “add” or “test”, each cut at 220 characters. Leaves out the rest, often including “do not” rules | You want a short reminder of the task and will check the rules yourself |
| `first-sentence` | Keeps the opening, up to 240 characters | You only need to recognize the session |

`--format auto` recognizes supported Claude Code and Codex JSONL shapes.

Blind skips records that are not the user's actual conversational turn, including supported forms of:

- tool results;
- sub-agent / sidechain turns;
- skill or slash-command expansions;
- compaction summaries;
- system reminders and task notifications;
- Codex environment context and injected `AGENTS.md` material.

The `--turn` value is a label for the recovery artifact. Blind does not automatically detect the correct intervention turn.

## Session discovery

`--latest` chooses the newest usable log that contains a user turn. Unless you limit it, that can be another project's log:

- Codex logs are searched for every project, with or without `--cwd`.
- Without `--cwd`, the Claude Code search falls back to every project if it finds nothing for the current folder.
- With `--latest --format claude --cwd .`, it uses only Claude Code logs that record exactly that folder as their start, and stops if there is none. Before 0.5.0 it could take a log from `blue-api` when you asked for `blue/api`. Without `--format claude`, it can still use a Codex log from another project.

For Claude Code, use `--latest --format claude --cwd .`. For Codex, [find the log and pass it with `--session`](#recover-a-long-agent-session).

It honors:

- `CLAUDE_CONFIG_DIR`
- `CODEX_HOME`
- `--cwd PATH`

If two logs have the same modification time or nothing matches, Blind exits without writing a file.

Generated recovery files can contain user-authored session text. Inspect them before sharing externally.

## Use it from an agent

First check the [installed skill](#portable-plugin--skill-installation).
Ask your agent to confirm its installed `SKILL.md` calls the bundled
`scripts/session.py` and that the file exists. Older skills can list recent
logs even when the CLI says 0.5.0. Use an explicit file until you verify the
helper is present. See [refresh an existing install](#refresh-an-existing-install).

From the directory where the conversation started, try this.

> Recover my original request in this session with Hermes Blind. Keep the
> result in a private directory outside this project. Tell me where to
> review it and wait for me before reading it back.

The skill checks the host's conversation ID and starting folder. A newer log
in the same folder can belong to a different task. If the ID is unavailable,
the history is ambiguous or the helper is missing from an older installation,
use the explicit file workflow below. Check for inherited messages in forks.
The helper ships with the skill, separately from the Python CLI.

After installation, choose a private output directory and a turn label.

> Run `hermes-blind apply --session '/path/to/session.jsonl' --format auto --anchor-mode full --turn 9 --out /path/to/private/recovery.md`. Let me review the file locally before you use it. Check my later instructions for changes.

Replace the log path with one you [found and checked](#recover-a-long-agent-session). An agent can send text to its provider. Only share lines you approve.

### Refresh an existing install

These commands apply only to `hermes-blind@hermes-blind` from this repository.
For a different marketplace, check its pinned revision before relying on
session lookup.

**Claude Code** can keep the old skill when the version stays at 0.5.0.
For a user-scope install, refresh the marketplace first. If that succeeds,
reinstall the plugin with its persistent data preserved.

```bash
claude plugin marketplace update hermes-blind &&
  claude plugin uninstall hermes-blind@hermes-blind --keep-data &&
  claude plugin install hermes-blind@hermes-blind
```

**Codex CLI** can refresh just this marketplace.

```bash
codex plugin marketplace upgrade hermes-blind
```

Restart the host and repeat the installed-file check above. If the helper
is missing, use an explicit session file.

## Hermes Agent hook

Hermes Agent's `pre_llm_call` shell-hook contract can inject an anchor at a turn you choose:

```yaml
hooks:
  pre_llm_call:
    - command: "hermes-blind hermes-agent-hook --at-turn 9 --anchor-mode full"
      timeout: 5
```

At the selected turn, Blind reads the hook payload from stdin and returns a context block. With `--anchor-mode full` the block holds the first message, up to 4,000 characters. Without it, the agent gets the shorter `goals` version, which can leave out your rules.

The intervention point is chosen by the developer or harness. It is not an automatically detected drift event.

## Portable plugin / skill installation

Choose your agent host below. For session recovery, use a Claude Code or Codex JSONL file.

### Claude Code

```bash
claude plugin marketplace add hermes-labs-ai/hermes-blind
claude plugin install hermes-blind@hermes-blind
```

### OpenAI Codex CLI

```bash
codex plugin marketplace add hermes-labs-ai/hermes-blind
codex plugin add hermes-blind@hermes-blind
```

### GitHub Copilot CLI

Use the [Hermes Labs marketplace](https://github.com/hermes-labs-ai/plugins).
Skip the first command if you already registered it.

```bash
copilot plugin marketplace add hermes-labs-ai/plugins
copilot plugin install hermes-blind@hermes-labs-copilot
copilot skill list
```

Look for the enabled `hermes-blind` skill. Copilot hosts the instructions.
Hermes Blind reads only Claude Code and Codex JSONL, so it cannot recover
requests from Copilot logs. For your own session, specify the exact file
and compare the recovered text with the first request before using it.

Try the bundled synthetic session with `uvx hermes-blind==0.5.0 demo`.
The first request includes both a clean install and keeping existing
configuration files intact. No personal session is needed.

To remove the skill, run
`copilot plugin uninstall hermes-blind@hermes-labs-copilot` and check
`copilot skill list` again. This leaves the shared marketplace registered.

### Gemini CLI

```bash
gemini extensions install https://github.com/hermes-labs-ai/hermes-blind --ref v0.5.0
```

This install stays at v0.5.0. To move to another release, run
`gemini extensions uninstall hermes-blind`, then install it again with the new
version.

Important boundary: **Gemini CLI can host the Hermes Blind skill, but Hermes Blind does not currently recover Gemini session logs.** From Gemini, the skill can operate on a Claude Code or Codex session you name.

For packaging details, see the [Claude marketplace manifest](https://github.com/hermes-labs-ai/hermes-blind/blob/main/.claude-plugin/marketplace.json), [Codex marketplace manifest](https://github.com/hermes-labs-ai/hermes-blind/blob/main/.agents/plugins/marketplace.json), [Gemini extension manifest](https://github.com/hermes-labs-ai/hermes-blind/blob/main/gemini-extension.json), and [Claude plugin notes](https://github.com/hermes-labs-ai/hermes-blind/blob/main/claude-plugin/README.md).

## Evidence-bound evaluation prompts

Hermes Blind can also wrap an evaluation prompt with explicit evidential constraints.

From the CLI:

```bash
hermes-blind apply   --variant v1   --prompt "Score this release from quoted evidence."
```

Output:

```text
[HERMES-BLIND]
If you have prior exposure to this target or its author, state it in one line.
Score using only quoted evidence from the target text below.
Unknown or thin evidence = hedge; do not confabulate.
[/HERMES-BLIND]

Score this release from quoted evidence.
```

Python API:

```python
from hermes_blind import wrap

prompt = wrap(
    "Rate this paper on novelty from 0 to 10 and cite the target text.",
    variant="v1",
)
```

Available variants include `null`, `micro`, `short`, `v1`, `full`, `placebo`, and `gate-only`.

The `null` variant is an exact no-op for controlled comparisons.

The wrapper formats text and makes no model call.

## Machine-readable evidence envelope

The same recovery extraction can be emitted in a machine-readable Hermes Reliability Lab result envelope:

```bash
python -m hermes_blind.evidence --session '/path/to/session.jsonl' --format auto --anchor-mode full
```

The envelope adds observability around the same extraction: tool version, input hash, parsing findings, exit status, and other run metadata.

See [EVALUATION.md](https://github.com/hermes-labs-ai/hermes-blind/blob/main/EVALUATION.md) for implementation and evaluation details.

## Results

In a nine-session internal audit, the default goal-set anchor represented **40 of 66** pre-listed goals, compared with **7 of 66** for the earlier first-sentence heuristic. See [EVALUATION.md](https://github.com/hermes-labs-ai/hermes-blind/blob/main/EVALUATION.md) for the method and full results.

## Privacy

The core package is dependency-free at runtime, makes no model calls, and initiates no external network requests.

It reads the local session file selected by the caller or resolved through `--latest`.

Review generated recovery artifacts before sharing them outside the environment where the source session lives.

## Documentation

- [Evaluation and limitations](https://github.com/hermes-labs-ai/hermes-blind/blob/main/EVALUATION.md)
- [Intent and project framing](https://github.com/hermes-labs-ai/hermes-blind/blob/main/INTENT.md)
- [Changelog](https://github.com/hermes-labs-ai/hermes-blind/blob/main/CHANGELOG.md)
- [Contributing](https://github.com/hermes-labs-ai/hermes-blind/blob/main/CONTRIBUTING.md)
- [Citation metadata](https://github.com/hermes-labs-ai/hermes-blind/blob/main/CITATION.cff)
- [License](https://github.com/hermes-labs-ai/hermes-blind/blob/main/LICENSE)

## More from Hermes Labs

<div align="center">

<p>Hermes Blind is developed by <a href="https://hermes-labs.ai">Hermes Labs</a>.</p>

<p>Hermes Labs is an agentic infrastructure company building the reliability layer for autonomous systems.</p>

</div>

- [LintLang](https://github.com/hermes-labs-ai/lintlang) — Static analysis for AI agent tool descriptions and workflows.
- [Little Canary](https://github.com/hermes-labs-ai/little-canary) — Prompt injection detection through a powerless sacrificial model.
- [Fidelis](https://github.com/hermes-labs-ai/fidelis) — Semantic memory for long-running agents with local retrieval.
- [Hermeneutic](https://github.com/hermes-labs-ai/hermeneutic) — Reuse correction evidence and gate recurring epistemic drift.
- [zer0dex](https://github.com/hermes-labs-ai/zer0dex) — Local agent recall without burdening the context window.

Apache-2.0 License. See [LICENSE](https://github.com/hermes-labs-ai/hermes-blind/blob/main/LICENSE).

To support Hermes Labs’ open-source maintenance, visit [GitHub Sponsors](https://github.com/sponsors/hermes-labs-ai?metadata_source=hermes-blind-readme).

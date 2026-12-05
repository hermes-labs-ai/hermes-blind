"""Command-line interface for the public hermes-blind package.

The public CLI exposes the deterministic prompt and recovery operations
implemented by hermes_blind.apply:

* wrap an evaluation prompt with a named scaffold; or
* extract a recovery anchor from a Claude Code or Codex session JSONL, or
  try the same extraction on the bundled synthetic session.

Research harnesses used to evaluate candidate mechanisms are not part of the
public runtime surface.
"""
from __future__ import annotations

import argparse
import sys
from importlib.resources import as_file, files

from hermes_blind import __version__
from hermes_blind.apply import build_recovery_scaffold
from hermes_blind.apply import main as apply_main
from hermes_blind.hermes_agent_hook import main as hermes_agent_hook_main


def _print_help() -> None:
    print(
        """hermes-blind — deterministic prompt and session recovery scaffolds

Usage:
  hermes-blind demo
  hermes-blind apply [options]
  hermes-blind hermes-agent-hook --at-turn N
  hermes-blind --version
  hermes-blind --help

Run a subcommand with --help for all options.
"""
    )


def _demo(args: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="hermes-blind demo",
        description="Recover the first user turn of a bundled synthetic session.",
    )
    parser.parse_args(args)
    fixture = files("hermes_blind").joinpath("synthetic-demo.jsonl")
    with as_file(fixture) as session:
        anchor = build_recovery_scaffold(session, turn=2, session_name=fixture.name)
    print("> Hermes Blind demo from a bundled synthetic session.\n")
    sys.stdout.write(anchor)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        _print_help()
        return 0
    if args[0] in ("--version", "version"):
        print(f"hermes-blind {__version__}")
        return 0
    if args[0] == "demo":
        return _demo(args[1:])
    if args[0] == "apply":
        return apply_main(args[1:])
    if args[0] == "hermes-agent-hook":
        return hermes_agent_hook_main(args[1:])
    print(f"hermes-blind: unknown subcommand {args[0]!r}", file=sys.stderr)
    print("Run 'hermes-blind --help' for usage.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

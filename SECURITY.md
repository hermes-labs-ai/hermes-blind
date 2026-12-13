# Security policy

## Supported releases

Security fixes target the latest published release. See the
[release history](https://github.com/hermes-labs-ai/hermes-blind/releases)
for the current version.

## Reporting

Email **roli@hermes-labs.ai** with the subject `[security] hermes-blind`.
Please report suspected vulnerabilities privately. Include the version,
command or integration in use, and the observed behavior. Use a synthetic
example or redact transcripts and credentials before sharing. The organization
maintains a [current security contact](https://hermes-labs.ai/.well-known/security.txt).

## Data and trust boundaries

- The Python package uses the standard library and makes no network
  requests. The CLI processes prompts and supported local Claude Code or
  Codex session JSONL. `--session` reads a caller-selected file. `--latest`
  searches the supported session roots, honoring `CLAUDE_CONFIG_DIR` and
  `CODEX_HOME`. The local evidence utility can run Git to resolve project
  context.
- Recovery Markdown can contain verbatim user text from the first turn.
  The Markdown omits the absolute source path by default. Treat the file
  and stdout as sensitive. Starting with version 0.4.1, `--out` requests
  POSIX mode `0600` for new files, including replacements made with
  `--force`. Use a private directory with filesystem access controls
  appropriate for your environment.
- The optional Hermes Agent shell hook consumes host-provided conversation
  history at a caller-selected turn and returns a recovery anchor. An agent
  that reuses the anchor may send it to its configured provider or retain it
  in transcripts. Inspect recovery output before reintroducing it.
- The prompt wrapper and evidence extractor are diagnostic tools. They
  provide no sandbox, prompt-injection defense, or proof that a model
  followed the recovered goal.

## Supply chain

Published package files and their attestations are available on
[PyPI](https://pypi.org/project/hermes-blind/#files). The
[CycloneDX SBOM](sbom.cdx.json) describes the repository source and declared
runtime dependencies. Installing or updating a host skill, extension, or
runner can contact its package source. See the [README](README.md) for
supported installation paths.

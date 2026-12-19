# The version a run launched

Status: ready-for-agent

Seams: configurator (`start`, `result`), agents (`execute`).

## What to build

Interface 5 of the spec. It resolves the note on `runtime_version` in `.scratch/open-notes/noticed.md`.

## Behaviours to test first

- V1. A command that answers `--version` as the Codex CLI: `agent.version_observed` and each worker result's
  `runtime_version` hold its answer.
- V2. A command that gives no such answer: `agent.version_observed` is null, `agent.version_reason` says why, and
  the run goes on.
- V3. A version the client states stays `agent.version`.
- V4. A run on another runtime asks nothing.

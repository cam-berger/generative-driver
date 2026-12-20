# The version a run launched

Status: resolved

Seams: configurator (`start`, `result`), agents (`execute`).

## What to build

Interface 5 of the spec. It resolves the note on `runtime_version` in `.scratch/open-notes/noticed.md`.

## Behaviours to test first

- V1. A command that answers `--version` as the Codex CLI: `agent.version_observed` and each worker result's
  `runtime_version` hold its answer.
- V2. A command that gives no such answer: `agent.version_observed` is null, `agent.version_reason` says why, and
  the run goes on.
- V3. A version the client states stays `agent.version`.
- V4. A run that has launched nothing and a run on another runtime have asked nothing.
- V5. A resumed run asks again, and its later workers carry the later answer.
- V6. No worker is held back for the answer, and a cancelled run stops the asking: it has no answer, so
  `agent.version_observed` and `agent.version_reason` are both null.
- V7. A command that never answers costs a worker that ended no more than the asking's bound.
- V8. A cancel ends the wait of a worker that ended before the answer.

## Done

`agents.reported_version`, which a `stop` event ends early; `configurator._RuntimeAsked`, which the run's thread
starts beside its first worker each time the run is set going (a start and each resume) and stops when it ends;
the answer is a `runtime.observed` event, `result.agent.version_observed` and `version_reason` read the last one, and
the configurator writes `runtime_version` into each worker's result. `tests/test_runtime_version.py`;
`docs/client-interface.md`. The note in `noticed.md` is removed.

Asked before the first worker, as first built, a command that does not answer `--version` held every run back for
the asking's 10 seconds: 45 tests whose stand-in command only sleeps failed. Asked beside the worker, two tests
changed: their stand-in scripts act on every launch (one records its prompt, one alters its input once), so they now
end at once when asked for a version.

After review (2026-12-20): a cancel set while such a result waited was not seen until the asking ended, so the run
stayed `stopping` for up to the asking's bound. `_RuntimeAsked.version` now takes the run's cancel event, and ends the
asking when it is set (V8). The spec and `docs/client-interface.md` said "no worker waits for the answer"; they now
say that no worker is held back and that a result can be. They also said that a null `version_observed` comes with
a reason; a run cancelled before its first answer has neither, and they now say so (V6 asserts it).

Left: a worker that ends on its own before the command answered has its result wait for the answer, at most
`VERSION_ANSWER_SECONDS` (10), once for each time the run is set going. A cancelled worker does not wait and has no
version unless the answer was there. A command that changes while a run is going is seen only at the next resume.
A configured command that is not the Codex CLI is launched once more with `--version` and may not expect it.

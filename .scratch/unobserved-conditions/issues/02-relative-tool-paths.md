# A relative path names a place in the stage workspace

Status: claimed

Seam: configurator/workers (the gateway's check of a worker's tool arguments).

## Problem

A worker runs in its stage workspace, so `model_dir: "model"` means the workspace's own `model` folder. The gateway
(`src/generative_driver/configurator.py`, the loop over `toolkit._PATH_ARGUMENTS`) resolves the path against the
configurator's working directory and refuses the call: `Tool path is outside this stage workspace: model_dir`. The
worker then repeats the call with the absolute path.

In the 2026-11-30 rerun this happened in 7 of 10 runs, mostly in ground. It costs one round trip each time.

## What to build

Interface: [spec](../spec.md), section 5.

- Read a relative path argument against the stage workspace.
- Keep the containment check and its refusal text.
- Pass the tool the absolute path.

## Behaviours to test first

Configurator (`tests/test_configurator.py`, scripted worker; the refusal test for `probe_json` in
`tests/test_service.py` now names a relative path that leaves the workspace):

- A1. A stage call with `model_dir: "model"` is dispatched on the workspace's `model` folder.
- A2. A relative path that leaves the workspace, such as `../other`, is refused with today's reason.
- A3. An absolute path inside the workspace is dispatched as today.

## Done when

- The behaviours above pass, and the whole kit test command passes.

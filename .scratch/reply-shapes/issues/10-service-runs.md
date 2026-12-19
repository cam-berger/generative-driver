# One run per addition through the service

Status: ready-for-agent
Blocked by: 09

Seams: CLI and configurator with a scripted worker (`tests/test_line_reply_run.py` is the pattern).

## What to build

A register device that answers a write with one of two frames, and a console that echoes and prompts, each as a
scripted stand-in on a TCP port. A scripted worker hands off a model tagged 9; the run probes the device, emits the
package and replays its record. Then the full suite, and the new pin reported with its tag.

## Behaviours to test first

- R1 of the spec.

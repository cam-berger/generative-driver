# A successful live call leaves the record that packaging needs

Status: needs-triage

Seams: runtime/package (the tools `interface_execute` and `probe_run`), configurator (evidence and packaging).

## State: open

`emit_package` needs an `interface-probe/1` record of its model, and only `probe_run` writes one. `interface_execute`
sends the same request through the same connection, returns the same exchange and writes nothing. When the workers of
probe and ground use it alone, every call succeeds and the run ends without a driver, on both paths:

- `observed_probe_execution` fails in the notes of probe, and nothing acts on it.
- Ground's check, `observed_device_test`, accepts the same calls.
- The emit worker is told that a record is missing, when no stage is left to make one.

## What to build

1. A live `interface_execute` that succeeds writes the record `probe_run` writes, through one shared function, into the
   stage's own folder, and returns its path as `probe`. The gateway then hashes the file as it does for `probe_run`
   (`worker_gateway.py:297`).
2. What asks for `probe_run` by name asks for a record: `device_evidence._probe_records` and `observe_device`,
   `dispatch_outcome._answered`, `emitted_package.recorded_live_probes`.
3. A stage hands on the newest such record of each operation, beside those of `probe_run`, so that many calls do not
   become many inputs. `packaged_record` prefers a function to the identity already.

1 and 2 were tried in a scratch copy, 30 changed lines: both runs end with a package that replays the recorded
exchanges, fresh reuse runs, and on the operator's binding the verdict is "equivalent".

## Where this differs from the request

The request's first choice is that the configurator runs `probe_run` on one read before packaging. That ends these runs
with a package too. Three things speak against it:

- It opens the device once more after the workers are done. A device that resets when opened, a value that clears when
  it is read or a condition that only the worker had set up can answer otherwise, or not at all.
- It needs a read beyond the identity, with arguments. A model whose functions are writes has none, and a record of the
  identity alone ends in the verdict "not equivalent".
- The configurator starts no operation of a model by itself today.

The record in this ticket is of the exchange that worked. The request's second choice, a sentence to the probe worker,
depends on the worker following it, and on the operator's binding that worker's objective is the goal of the run alone.

## What it changes in the tests in force

- `test_01_B3_answered` and `test_01_B5_the_gateway_records_a_dispatch…` say that `interface_execute` leaves no record.
- `test_warn_W18_…` expects a repaired driver to be put back because its only record is of the identity. Its ground
  worker also executes a function, and that call would now count. The test then needs a ground worker that runs the
  identity alone.

## On a physical device

Both paths use the same tools and get the same record. A physical device is where one more opening would do harm.

## Behaviours to test first

`tests/test_packaged_record.py`, on both paths unless one is named:

- V13. A probe worker that calls only `interface_execute` ends the run with a package whose `verified_by` is the replay
  of the recorded exchanges, and fresh reuse runs.
- V14. A call that fails, a replay and a row that does not apply write no record.
- V15. A model whose only function is a write is packaged from the one write that succeeded; the device gets no second
  one.
- V16. After many calls the handoff holds the newest successful record of each operation.
- V17. The identity alone, through `interface_execute`, gives the verdict it gives through `probe_run`.

## Done when

V13 to V17 pass.

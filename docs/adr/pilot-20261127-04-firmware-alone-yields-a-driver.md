# Firmware alone still yields a driver, marked untested

Status: ready-for-agent

Seams: configurator/workers (stages without a device, the verdict), runtime/package (evidence kind), CLI/MCP (status).

Decision of the user, 2026-11-28: Generative Driver works with firmware alone and with an attached device, and emits a
driver in both cases. Verification labels the output; it never withholds it.

This ticket amends two accepted decisions, so **its first step is an ADR for the user to accept** (see "Order").
That ADR is written: [ADR 0012](0012-firmware-alone-yields-an-untested-driver.md), Proposed. Tickets 01 to 03 of the
workstream are resolved ([resolved work](../../.scratch/resolved.md#pilot-20261127-tickets-01-to-03)).

Grading stays apart: this work changes the kit to match firmware, never to match a grader. Tests use scripted
transports and made-up devices, and name no benchmark device, command word or table layout.

## Problem

A run with firmware and a mission but no device emits nothing.

- On a run without a supplied device, probe, ground and reuse return an operator stop: "This stage needs the supplied
  device, and this run has none" (`src/generative_driver/supplied/stages.py:157`, `:216`, `:273`, `:510`).
  `docs/design.md` (amendment of 2026-10-07) lists "a missing binding" among operator stops.
- A package needs a successful probe record: `emit_package` (`src/generative_driver/_toolchain/interface.py:231`),
  `check_probe` (`src/interface_runtime/evidence.py:264`, kinds `live` and `replay` only), the manifest
  (`src/interface_runtime/package.py:89`) and both emit preparations (`configurator.py:2037` `_emit_inputs`,
  `supplied/stages.py:254`: "emit_package needs one, so report what is missing").

## Behaviour

1. **A run without a device finishes.** Acquire and interpret run as today. Probe, ground and reuse hand off empty
   with the note `no device`, as a stage that produced nothing does, and the run ends `completed`. The start result
   and the run's status say `device: none` from the first moment, so a forgotten device is seen at once, not at probe.
2. **Emit builds the package from the model and predicted evidence.** The evidence file is an `interface-probe/1`
   record of the identity operation run over the model's own predicted replies (`replies.json`), with
   `evidence_kind: "predicted"`: the replies come from the interpreter's reading of the firmware, and no device was
   contacted. Timing policy as for `replay`.
3. **The package says so.** The manifest's driver entry has `evidence_kind: "predicted"`. `README.md` opens with
   "Not tested on a device." and each generated tool's description ends with it. The five files and the format's
   name stay as they are.
4. **The ledger says so** (ticket 02): rows are listed and implemented; every row's `checked` is `not_tested`,
   reason `no device`.
5. **The verdict says so.** The configurator's own verdict has `equivalent: null`, basis `self-evidence`, and a
   `diff` entry "not tested on a device". It is never `true` for a package with predicted evidence.
6. **An untested package is usable.** `generative-driver serve` and a managed session take it like any package; the
   driver still verifies identity before each operation. `emit_check` replays the predicted record.
7. **With a device attached nothing changes.** Evidence is `live`, the ledger carries its device marks, the verdict
   is formed as today.

Predicted evidence is never shown as `live` or `replay`, in any record, status or rendered text.

## Choices to put in the ADR

Recommended, with the alternative:

- **A third evidence kind in the same package format.** An older install refuses such a package with its
  "evidence_kind must be live or replay" error, which is safe. Alternative: a new format name, which every existing
  package and the frozen benchmark code would have to follow.
- **No device is inferred from the start request, and shown.** Alternative: an explicit option, which a client must
  learn.
- **Reuse is skipped without a device.** Alternative: run it over predicted replies, which would look like evidence
  of use.

## Check first

Not verified when this ticket was written; settle before the ADR:

- What a generic run does at probe, ground and reuse when the operator bound no device (`configurator.py:2065`
  `_prepare`, the gateway's refusals).
- What `_self_evidence` (`configurator.py:980`) records when no device call was made.
- Whether benchmark code reads `evidence_kind`.

ADR 0012 answers all three under "Verified current state before this change"; no benchmark code is in this
repository any more.

## Red tests

Made-up firmware and devices only.

- `tests/test_package.py` / `tests/test_package_data.py`: `emit_package` without a probe builds a package whose
  manifest says `predicted`; the package check accepts it; the README's first line and each tool description carry
  the sentence; a package claiming `live` over a predicted record is refused.
- `tests/test_supplied_runs.py` or `tests/test_configurator.py`, scripted workers: a run started without a device
  ends `completed` with a package, three empty handoffs noting `no device`, status `device: none`, and a verdict with
  `equivalent: null`.
- `tests/test_package_tools.py`: `emit_check` replays a predicted record.
- A run with a device behaves as before (existing suites stay green).

## Also change

- `docs/adr/`: the new ADR; a line in ADR 0010 pointing to it.
- `docs/design.md`: the opening sentence of the original design ("connect a supported device"), the operator-stop
  list, and "What a package holds".
- `CONTEXT.md`: "Package" and "Equivalence".
- `README.md` and `docs/setup.md` where they say a device is needed.

## Order

1. Settle "Check first". Write the ADR as Proposed, with the behaviour above and the three choices. **Stop for the
   user's acceptance.**
2. Package: the predicted kind, rendered texts, package check.
3. Stages without a device, status, verdict.

## Not in this ticket

- Turning an untested package into a tested one without a new run.
- Shipping the behaviour table and ledger inside the package.

## Done when

The ADR is accepted, the red tests pass, the package, configurator and supplied-run suites pass, and a run with
firmware and no device ends `completed` with a package that says it was not tested on a device.

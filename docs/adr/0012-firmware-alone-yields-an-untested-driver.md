# 12. Firmware alone yields an untested driver

Status: Proposed, 2026-11-28.

A run given firmware without a device currently emits no driver. On a supplied-style start, `start` refuses `firmware` and `mission` without `device`, and the supplied `probe`, `ground` and `reuse` stages return an operator block ("This stage needs the supplied device, and this run has none"). On a generic run without a `binding`, `probe` and `ground` still launch workers whose every live tool call is refused by the gateway (`No operator-owned device binding for this stage`), `emit_package` requires a probe record of kind `live` or `replay`, and when no package is emitted `verdict.self_evidence` records `equivalent: false` ("no driver emitted"). Verification was withholding output instead of labelling it.

This amends the accepted design (`docs/design.md`: connecting a device is no longer required, and a missing binding is no longer an operator stop) and extends [ADR 0010](0010-a-package-is-data-in-one-format.md) (which keeps `interface-package/3` as five files of data, now permitting a third `evidence_kind`).

## Verified current state before this change

- **Generic runs without a binding.** `prepare` (`stage_preparation.py`) launches `probe` and `ground` workers with no `context.device`, and the gateway (`worker_gateway.py`) refuses live `probe_run` and `interface_execute` calls with `No operator-owned device binding for this stage`. `_emit_inputs` hands the latest interpreted model alone with a missing-probe note, and `emit_package` refuses to run without a probe file. `reuse` skips when no single package was emitted; if a replay package was emitted, `DeviceAccess.worker_tool` refuses every generated tool call with the same missing-binding error.
- **`self_evidence` (`verdict.py`) with no device calls.** `why_unreachable(None, ...)` returns `UNBOUND`. With no emitted package, `self_evidence` returns `equivalent: false` ("no driver emitted"). When one package passes `emit_check` offline without live exchanges while `UNBOUND`, `self_evidence` already returns `equivalent: null`, `basis: "self-evidence"`, `passed: null`, with `diff` explaining that no device was bound.
- **`evidence_kind` consumers.** No benchmark code resides in this repository; external clients and benchmarks reach the kit through `docs/client-interface.md` and `interface_runtime`. Within the kit, `interface_runtime/package.py` and `interface_runtime/evidence.py` restrict `evidence_kind` to `live` or `replay`, while `device_evidence.py`, `emitted_package.py`, `dispatch_outcome.py`, `behaviour_ledger.py`, `supplied/instrument_evidence.py`, `_toolchain/interface.py` and `_toolchain/readme.py` read `evidence_kind` and already treat anything other than `live` as non-live. Runs with a device attached keep `evidence_kind: "live"`, so benchmark runs keep today's behaviour.

## Proposed behaviour

1. **A run without a device finishes.** `acquire` and `interpret` run as today. `probe`, `ground` and `reuse` hand off empty with the note `no device` (no worker is launched and no operator stop occurs), and the run ends `completed`. Both the `start` reply and `status` report `device: "none"` from the start, so a forgotten device is visible at once rather than at probe.
2. **Emit builds from the model and predicted evidence.** Without a device probe, `emit_package` builds the `interface-probe/1` evidence file by running the identity operation over the model's own predicted replies (`replies.json`) with `evidence_kind: "predicted"` and `timing_policy: "skip_delays"`. No device is contacted.
3. **The package states that it is untested.** The manifest's driver entry holds `evidence_kind: "predicted"`. `README.md` opens with `Not tested on a device.` and every generated MCP tool description ends with `Not tested on a device.`. The five-file layout and format name `interface-package/3` do not change.
4. **The behaviour ledger states why rows were not tested.** Every row is listed and checked offline (recording each row's actual `implemented` result), and every row has `checked: "not_tested"` with `reason: "no device"`.
5. **The verdict states that it is untested.** The configurator's own verdict has `equivalent: null`, `basis: "self-evidence"`, and a `diff` entry `"not tested on a device"`. A package with `predicted` evidence never yields `equivalent: true`.
6. **An untested package remains usable.** `generative-driver serve` and a managed session accept it like any package, and the driver still verifies identity before each operation. `emit_check` replays the predicted record and refuses a package claiming `live` or `replay` over a `predicted` record.
7. **Runs with a device attached do not change.** Evidence stays `live`, the ledger carries device marks, and verdicts form as today.

Predicted evidence is never labelled `live` or `replay` in any record, status or rendered text.

## Choices

Three decisions need acceptance:

1. **A third `evidence_kind` (`"predicted"`) inside `interface-package/3` (recommended).**
   - *Why:* Existing packages, tooling and external clients stay on `interface-package/3`, while an older installation safely refuses an untested package with `evidence_kind must be live or replay` instead of mistaking it for live evidence.
   - *Alternative:* Bump the package format name (e.g. `interface-package/4`), which would force every existing package and external client or benchmark reader to migrate.
2. **Infer no-device from the `start` request and show `device: "none"` immediately (recommended).**
   - *Why:* Starting with firmware and no `binding` (generic) or with `firmware` and `mission` and no `device` needs no extra flag for clients to learn, and surfacing `device: "none"` in the `start` response and `status` catches accidental omissions immediately.
   - *Alternative:* Require an explicit `no_device: true` option on `start`.
3. **Skip `reuse` when there is no device (recommended).**
   - *Why:* Running fresh reuse against predicted replies would look like evidence that the driver worked on a device when no device was ever contacted.
   - *Alternative:* Run `reuse` over the model's predicted replies.

One detail to confirm alongside these three: when a client starts a run with `firmware` and `mission` (no `device`) and supplies `evaluation_token_sha256`, should the completed run still wait for `record_evaluation` (so the client can grade the untested package offline or on an emulator later), while omitting `evaluation_token_sha256` records the configurator's `self-evidence` (`equivalent: null`) verdict directly?

## Cost

An older installation cannot load an untested package (it refuses `"predicted"` safely). Clients that previously relied on a missing-binding operator stop at probe to catch configuration mistakes must read `device: "none"` from `start` or `status` instead.

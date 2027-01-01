# Decisions and tickets

Everything planned for this repository is in this one folder:

- **Decision records** (ADRs), `NNNN-<slug>.md`. A record that a workstream builds ends with a section
  ``## Workstream `<slug>` `` holding that workstream's terms, numbered interfaces, ticket order and rules.
- **Open tickets**, `<workstream>-NN-<slug>.md`, one file each.

There is no other tickets folder and no spec file; [the conventions](../agents/issue-tracker.md) say how to add to
this folder. Finished work leaves it: what was built is in [resolved work](../../.scratch/resolved.md), and what was
noticed and left open is in [the open notes](../../.scratch/open-notes/noticed.md).

## Decision records

| ADR | Decides | Status |
| --- | --- | --- |
| [0002](0002-driver-contract-and-generated-mcp.md) | The driver contract and the generated MCP server | Accepted |
| [0008](0008-run-the-installed-runtime-over-package-data.md) | The installed runtime runs over a package's data | Accepted |
| [0009](0009-device-first-interpretation.md) | Interpretation talks to the device when there is no firmware | no status line |
| [0010](0010-a-package-is-data-in-one-format.md) | A package is data in one format | Accepted |
| [0011](0011-what-leaves-an-effect-uncertain.md) | What leaves an effect uncertain, when a refused write does not, and when a worker may have the device replaced | Accepted |
| [0012](0012-firmware-alone-yields-an-untested-driver.md) | Firmware alone yields a driver marked untested | Proposed |
| [0013](0013-how-a-generality-claim-is-measured.md) | How any generality claim is measured: a named population, one registered run per device, a draw after the kit is frozen, every run counted, the kit's own verdict checked against the grader's | Accepted |
| [0014](0014-interpretation-classifies-the-host-interface.md) | Interpretation records a host-interface kind before the inventory, with a strategy per kind | Proposed |
| [0015](0015-interface-model-8.md) | TX from captures, bounded poll, 24-bit and `i8`, COBS/SLIP, session mode, relative effects, rows with setup | Proposed |
| [0016](0016-the-verdict-says-what-was-tested.md) | The configurator's `equivalent: true` needs ledger coverage; every verdict reports coverage | Proposed |
| [0017](0017-a-standard-protocol-is-a-runtime-profile.md) | A published protocol is a runtime profile (`modbus-rtu/1` first); the package carries the register map's dictionary | Proposed |
| [0018](0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md) | A receive rule denotes a self-delimiting reply language (`interface-model/9`) | Accepted |
| [0019](0019-a-testers-warning-starts-a-repair.md) | A ground or fresh reuse worker's warning starts a repair, and the finished driver stays until a better one replaces it | Accepted |
| [0020](0020-one-reader-with-a-table-of-methods.md) | One reader acquires firmware from the sources the operator lists, each way to read is a row of data, and one record says what was read | Accepted |

## Waiting for the owner

Each Proposed record gives a recommended option and its alternative. Nothing marked `needs-triage` should start
before the record it names under `Blocked by:` is accepted. ADR 0017 amends ADRs 0013 to 0016 where it says so;
`interface-model-8` ticket 01 can start when either ADR 0015 or ADR 0017 is accepted.

[Firmware-acquisition 03](firmware-acquisition-03-program-rows.md) waits for a list of about ten devices of the
owner's. Two smaller decisions are tickets: how an emulated I2C or SPI bus reaches the runtime
([supplied-transports 03](supplied-transports-03-decide-how-an-emulated-bus-reaches-the-runtime.md), recommended: a
TCP bus bridge) and where SVD files come from ([analysis-front-end 05](analysis-front-end-05-svd-peripherals.md),
recommended: operator-supplied only).

## Workstreams

| Workstream | Kind | Open tickets | Ready now | Depends on |
| --- | --- | --- | --- | --- |
| [analysis-front-end](analysis-front-end-03-firmware-file-formats.md) | Correction and extension | 3 | open parts of 03, 04 (01, 02 done) | none |
| [effect-labels](effect-labels-01-observe-read-state-changes.md) | Measurement integrity | 1 | none | triage |
| [firmware-acquisition](0020-one-reader-with-a-table-of-methods.md#workstream-firmware-acquisition) | Gap: firmware from more devices and ports | 3 | none (01, 02 done) | its ticket 03, a list of the owner's devices |
| [generality-eval](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) | Measurement (lives with the benchmark) | 5 | 01, 02 (human), 03 (human); 06 done | none |
| [honest-ledger](0016-the-verdict-says-what-was-tested.md#workstream-honest-ledger) | Measurement integrity | 1 | none (01 done) | ADR 0016 |
| [interface-model-8](0015-interface-model-8.md#workstream-interface-model-8) | Gap: protocols the model language cannot express | 8 | none | ADR 0015 |
| [interface-triage](0014-interpretation-classifies-the-host-interface.md#workstream-interface-triage) | Gap: firmware without a dispatcher | 7 | none | ADR 0014 |
| [learning-loop](learning-loop-01-tabletop.md) | Parked tabletop | 1 | none | triage |
| [modbus-rtu](0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) | Gap: a published protocol with a per-device register map | 17 | 01 (human), 03 | ADR 0017, interface-model-8 01, sealed test devices |
| [pilot-20261127](pilot-20261127-04-firmware-alone-yields-a-driver.md) | Firmware without a device | 1 | none (01 to 03 done) | ADR 0012 |
| [supplied-transports](supplied-transports-03-decide-how-an-emulated-bus-reaches-the-runtime.md) | Gap: graded runs beyond UART | 3 | none | its ticket 03, a decision |

## Order

```mermaid
flowchart LR
    subgraph P1["Phase 1: correct and measure honestly"]
      F1[analysis-front-end 03, 04]
      G[generality-eval 03, 04<br/>first registered release]
      GR[generality-eval 01, 02<br/>real firmware, cells A-D, N]
    end
    subgraph P2["Phase 2: widen reach"]
      A16{{ADR 0016}} --> L2[honest-ledger 02]
      ST[supplied-transports]
      FA[firmware-acquisition 03-05]
      A14{{ADR 0014}} --> T[interface-triage]
    end
    subgraph P3["Phase 3: widen expressiveness"]
      A15{{ADR 0015}} --> M[interface-model-8]
      A17{{ADR 0017}} --> MB[modbus-rtu]
    end
    M -->|ticket 01| MB
    MB --> G3[cell D again<br/>cells H, K, P]
    F1 --> T
    G --> G5[generality-eval 05<br/>two revisions compared]
    ST --> G2[cells E, G]
    T --> G2
    M --> G2
```

1. **Phase 1.** Fix what is wrong and make results comparable. None of it waits for a decision. A graded run now
   records the kit's own verdict. Beside the correction workstream, run the first registered release on devices the
   generator draws, so there is a baseline before any larger change lands. The list of real firmware can start at the
   same time and holds nothing up.
2. **Phase 2.** Widen what the kit can read and grade: firmware from more devices and ports, interface triage, the bus
   bridge, and the stronger verdict.
   Try each change on development material. Before stating its gain, compare the kit with and without it on devices
   drawn for that comparison, as ADR 0013 decision 6 requires, since changes landing in sequence make a comparison with
   the Phase 1 baseline unable to isolate any one of them.
3. **Phase 3.** Widen what a model can say. This is the largest change and the one most worth ablating, so it goes
   after the evaluation can show its effect. The Modbus RTU profile belongs here. Two of its tickets wait for
   nothing: 01 (someone other than the designer seals the test devices) and 03 (a defect of the qualifier).

## Not verified

The plan of phases was drafted on 2026-12-04 from the generality critique and extended on 2026-12-10 from
`docs/research/2026-12-10-modbus-rtu.md`. The benchmark, its generator and its reports live outside the repository, so
the cell given for the 2026-11-30 result in ADR 0013 is an inference. ESP chip ids, Ghidra language ids and the Renode
capabilities named are from memory, and each ticket says to confirm them against a pinned source first.

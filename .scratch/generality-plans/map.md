# Generality plans: index

Drafted 2026-12-04 from the generality critique, against `cam-berger/generative-driver` at `079609a`. The paths below
mirror the repository's own layout (`docs/adr/`, `.scratch/<feature>/spec.md`, `.scratch/<feature>/issues/NN-*.md`,
`Status:` and `Blocked by:` lines per `docs/agents/issue-tracker.md`), so each workstream lives where the repository keeps its plans.

## Decisions for the owner

Each is an ADR in `Proposed` state with a recommended option and its alternative. Nothing marked `needs-triage`
should start before its ADR is accepted.

| ADR | Decides | Unblocks |
| --- | --- | --- |
| [0013](../../docs/adr/0013-how-a-generality-claim-is-measured.md) | How any generality claim is measured: cells, real firmware, three seeds, held-out test set, pre-registered grading, ablation | generality-eval |
| [0014](../../docs/adr/0014-interpretation-classifies-the-host-interface.md) | Interpretation records a host-interface kind before the inventory, with a strategy per kind | interface-triage |
| [0015](../../docs/adr/0015-interface-model-8.md) | `interface-model/8` and `interface-behaviour/2`: TX from captures, bounded poll, 24-bit and `i8`, COBS/SLIP, session mode, relative effects, rows with setup | interface-model-8 |
| [0016](../../docs/adr/0016-the-verdict-says-what-was-tested.md) | The configurator's `equivalent: true` needs ledger coverage; every verdict reports coverage | honest-ledger 02 |

Two smaller decisions sit inside specs: how an emulated I2C/SPI bus reaches the runtime
(`supplied-transports/spec.md`, recommended: a TCP bus bridge) and where SVD files come from
(`analysis-front-end/spec.md`, recommended: operator-supplied only).

## Workstreams

| Workstream | Kind | Tickets | Ready now | Depends on |
| --- | --- | --- | --- | --- |
| [esp-riscv-images](../esp-riscv-images/spec.md) | Correction (bug) | 2 | all | none |
| [analysis-front-end](../analysis-front-end/spec.md) | Correction and extension | 5 | 01 to 04 | none |
| [honest-ledger](../honest-ledger/spec.md) | Measurement integrity | 2 | 01 | ADR 0016 for 02 |
| [supplied-transports](../supplied-transports/spec.md) | Gap: graded runs beyond UART | 2 | none | bus-bridge decision |
| [generality-eval](../generality-eval/spec.md) | Measurement (lives with the benchmark) | 5 | none | ADR 0013 |
| [interface-triage](../interface-triage/spec.md) | Gap: firmware without a dispatcher | 7 | none | ADR 0014, analysis-front-end 01 |
| [interface-model-8](../interface-model-8/spec.md) | Gap: protocols /7 cannot express | 8 | none | ADR 0015 |

## Order

```mermaid
flowchart LR
    subgraph P1["Phase 1: correct and measure honestly"]
      E[esp-riscv-images]
      F1[analysis-front-end 01-04]
      L1[honest-ledger 01]
      A13{{ADR 0013}}
      G[generality-eval 01-04<br/>cells A-D, N]
    end
    subgraph P2["Phase 2: widen reach"]
      A16{{ADR 0016}} --> L2[honest-ledger 02]
      ST[supplied-transports]
      A14{{ADR 0014}} --> T[interface-triage]
    end
    subgraph P3["Phase 3: widen expressiveness"]
      A15{{ADR 0015}} --> M[interface-model-8]
    end
    A13 --> G
    L1 --> G
    F1 --> T
    G --> G5[generality-eval 05<br/>ablation]
    ST --> G2[cells E, G]
    E --> G2
    T --> G2
    M --> G2
```

1. **Phase 1.** Fix what is wrong and make results comparable. The three correction workstreams need no decision and
   can start at once. In parallel, accept ADR 0013 and build the provider and corpus for cells A to D and N, so the
   first release run gives a baseline before any larger change lands.
2. **Phase 2.** Widen what the kit can read and grade: interface triage, the bus bridge, and the stronger verdict.
   Measure each change on the development set. Before stating its gain, run each change on the test set with and
   without it, as ADR 0013 decision 6 requires, since changes landing in sequence make a comparison with the Phase 1
   baseline unable to isolate any one of them.
3. **Phase 3.** Widen what a model can say. This is the largest change and the one most worth ablating, so it goes
   after the evaluation can show its effect.

## What each ticket holds

A `Status:` line, `Blocked by:` where it applies, the seams it touches, the problem with file references, what to
build (pointing at numbered interfaces in its spec), behaviours to test first with IDs in the repository's
`test_<NN>_<ID>_...` style, and what is out of scope. Specs hold terms, interfaces, ticket order, rules and the check
to run afterwards.

## Not verified

The benchmark, generator and pilot report live outside the repository, so cell A's description and the claim that
the generator produces only Cortex-M command dispatchers are inferences. ESP chip ids, Ghidra language ids and the
Renode capabilities named are from memory and each ticket says to confirm them against a pinned source first.

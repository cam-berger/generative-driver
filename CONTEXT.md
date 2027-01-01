# Domain

| Term | Meaning |
|---|---|
| Configurator | Background owner of runs, workers and exclusive device access. Codex and the CLI are clients. |
| Runtime / provider / model | Worker application, AI service and selected model; record separately. |
| Stage / assignment | Acquire, interpret, probe, ground, emit or reuse; one active worker with bounded inputs/tools/effects. |
| Handoff | Immutable artifacts and hashed notes: worker checks, truth-free configurator checks and open questions. Empty stages still hand off. |
| Worker report | A claim, never a reason by itself to stop a run. A tester's `needs_revision` starts a repair and decides nothing else. |
| Scripted worker | A program the kit ships that the configurator launches in place of the Codex CLI, doing a stage's work by a fixed script with no model. Its runs show the kit's machinery works, never a model's ability. |
| Stand-in device | A fictional line-protocol device served on a localhost TCP port for one smoke. Its exchanges are not physical evidence. |
| Supplied device | A device that a client of the [client interface](docs/client-interface.md) owns, starts and stops, and describes to the service. A run on one ends `completed` and waits for the one verdict that client posts. |
| Firmware source | A place where a run's firmware may be: a chip on a serial port or behind a debug probe, or a file. The operator lists them, and the configurator reads them before the first worker starts. |
| Firmware record | The record beside every acquired image (`firmware-readout/2`): where the bytes came from, what confirmed them, and what is known of the device and of the image, such as the address it loads at. Interpretation gets all of it but where the bytes came from. |
| Kit analysis | The firmware analysis the configurator makes once per run, before interpretation, with its index of functions and likely command dispatchers. Workers read it; they do not rerun it unless the evidence contradicts how it loaded the image. |
| Interpret task | One fresh worker inside an interpret stage attempt run in task mode: the inventory, one handler task per command, or the cross-check. Tasks are recorded under the stage's one assignment, never as stage attempts. |
| Supplementary document | A datasheet, protocol specification or operator-supplied file acquired beside the firmware. Interpreters read it as evidence of meanings, units and framing; where it disagrees with the firmware or the device, the firmware or the device wins. |
| Device-first interpretation | Interpretation in a generic run with no single firmware image: the interpret worker writes the model from the device's replies to operations it declares read-only, and hands it on as usual. |
| Equivalence | One final verdict: the configurator's own, with basis `self-evidence`, or the one posted through the client interface for a run on a supplied device, with basis `evaluator`. Completion alone does not mean success. |
| Own verdict | What the configurator's rule says of the driver of a run on a supplied device, kept as `own_verdict` beside the verdict the client posts. A claim whose errors are counted, never the run's verdict. |
| Interface model / binding | The driver document a worker writes for one controller: for each operation its meaning, effect, wire steps and decoding / operator-selected host connection. |
| Driver contract | The public part of an interface model: operations, meanings, value schemas, units, scoped caveats and preconditions. A view, not a file of its own. |
| Declarative protocol | The wire part of an interface model: exchanges and decoders, executed by the installed runtime. |
| Precondition | Driver-declared requirement checked from fresh read observations before the requested command. |
| Answer | What the firmware does with one request: `accepts` it, `rejects` it (a reply the model declares as an error) or stays `silent`. Nothing comes back before the deadline, or only the echo and the end of the reply. A rejection or silence the firmware explains is the device's answer, not a defect of the model. |
| Behaviour table | `behaviour.json` beside an interface model: for each operation, one row for each condition the firmware's handler checks, in its order, with the answer, the state it changes and the reply. The first row whose condition holds applies. An offline check says whether each row is listed and whether the model implements it. |
| Ledger | The configurator's record, for one model and table, of which rows are listed, implemented and checked on the device (`agreed`, `differed`, `condition_not_met`, `condition_not_observed`, `not_tested`). `condition_not_observed` means the device could not show which row applied and did what another row says; that call counts for no row. Its counts name `condition_not_met`, `condition_not_observed` and `unobservable_listed` (rows whose condition no read operation reports) apart from `not_tested`, so rows a call could not fail are visible. It is computed from the configurator's own check and device calls, never from a worker's report, and labels a driver without withholding it. |
| Effect grant | Permission for a driver call to write, actuate or reset; reads need none. The operator grants a run's effects; a call needing an ungranted effect is refused before any device I/O. |
| Dispatch | One tool call the configurator runs for a worker or a client, recorded before it starts and again when it ends. One that ends without a result is recorded as abandoned. |
| Outcome | How a dispatch ended, read from its result: succeeded; refused (stopped before the device was contacted); failed (the model failed on the device); inconclusive (an operator, host or transport fault, which says nothing about the driver). The same reading decides whether it leaves an uncertain effect. |
| Uncertain effect | A write or actuation that may have been sent to a device and whose outcome the configurator does not know. A call that succeeded, or whose result shows the requested command was never sent, leaves none. Neither does a write that the device refused when the configurator's own readings before and after it show that nothing changed. It is never repeated silently. The operator resolves it by stating, with a source, that the earlier execution has stopped and the device is safe; so does the verified replacement of a supplied device. Until then the device stays with its run or session, and nothing else that would change it is sent. A reset is not one: it needs its effect grant and nothing more. |
| Application MCP layer | Separately authored tools composing public managed-driver operations through the supported SDK. |
| Semantic uncertainty | Missing or weakly supported operation or field meaning; retained as a scoped warning. |
| Package | What a run emits for a device: its interface models (one for each controller), the MCP tools rendered from them with an entry for an MCP client, documentation, evidence and an integrity manifest. Data only; the installed tool runs it. |
| Ground / fresh reuse | Test meanings against the device / new agent uses only package and objective. Reuse is the final stage. Their workers are the run's testers. |
| Instrument observation | Device-state readings visible to workers, never grades. |
| Public mission | Required task meanings, inputs, output units and the objective for fresh reuse. |

Functional compatibility compares required outputs/effects, not source code. Hashes prove identity/integrity, not physical truth or access control. Keep passwords and answers out of worker inputs; the configurator holds neither.

Only safety, integrity, operator and host stops end runs. Model/device differences drive bounded interpretation repair, and so does a tester's warning once the driver is finished. A model an interpretation worker did not leave, or left without an operation, is a model difference. Operator stops need configuration; host stops need environment repair. After the repair budget is spent, continue with the latest revision. A finished driver is replaced only by a repaired one that earns it on the device and with its testers.

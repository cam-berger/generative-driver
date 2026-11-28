# Domain

| Term | Meaning |
|---|---|
| Configurator | Background owner of runs, workers and exclusive device access. Codex and the CLI are clients. |
| Runtime / provider / model | Worker application, AI service and selected model; record separately. |
| Stage / assignment | Acquire, interpret, probe, ground, emit or reuse; one active worker with bounded inputs/tools/effects. |
| Handoff | Immutable artifacts and hashed notes: worker checks, truth-free configurator checks and open questions. Empty stages still hand off. |
| Worker report | A claim, never a reason by itself to stop a run. |
| Scripted worker | A program the kit ships that the configurator launches in place of the Codex CLI, doing a stage's work by a fixed script with no model. Its runs show the kit's machinery works, never a model's ability. |
| Stand-in device | A fictional line-protocol device served on a localhost TCP port for one smoke. Its exchanges are not physical evidence. |
| Supplied device | A device that a client of the [client interface](docs/client-interface.md) owns, starts and stops, and describes to the service. A run on one ends `completed` and waits for the one verdict that client posts. |
| Kit analysis | The firmware analysis the configurator makes once per run, before interpretation, with its index of functions and likely command dispatchers. Workers read it; they do not rerun it unless the evidence contradicts how it loaded the image. |
| Interpret task | One fresh worker inside an interpret stage attempt run in task mode: the inventory, one handler task per command, or the cross-check. Tasks are recorded under the stage's one assignment, never as stage attempts. |
| Supplementary document | A datasheet, protocol specification or operator-supplied file acquired beside the firmware. Interpreters read it as evidence of meanings, units and framing; where it disagrees with the firmware or the device, the firmware or the device wins. |
| Device-first interpretation | Interpretation in a generic run with no single firmware image: the interpret worker writes the model from the device's replies to operations it declares read-only, and hands it on as usual. |
| Equivalence | One final verdict: the configurator's own, with basis `self-evidence`, or the one posted through the client interface for a run on a supplied device, with basis `evaluator`. Completion alone does not mean success. |
| Interface model / binding | The driver document a worker writes for one controller: for each operation its meaning, effect, wire steps and decoding / operator-selected host connection. |
| Driver contract | The public part of an interface model: operations, meanings, value schemas, units, scoped caveats and preconditions. A view, not a file of its own. |
| Declarative protocol | The wire part of an interface model: exchanges and decoders, executed by the installed runtime. |
| Precondition | Driver-declared requirement checked from fresh read observations before the requested command. |
| Effect grant | Permission for a driver call to write, actuate or reset; reads need none. The operator grants a run's effects; a call needing an ungranted effect is refused before any device I/O. |
| Dispatch | One tool call the configurator runs for a worker or a client, recorded before it starts and again when it ends. One that ends without a result is recorded as abandoned. |
| Outcome | How a dispatch ended, read from its result: succeeded; refused (stopped before the device was contacted); failed (the model failed on the device); inconclusive (an operator, host or transport fault, which says nothing about the driver). The same reading decides whether it leaves an uncertain effect. |
| Answer | How the firmware answers an operation under one condition: `accepts`, `rejects` or `silent`. An answer the behaviour table predicts is not a device difference. |
| Behaviour table | `behaviour.json` (`interface-behaviour/1`), handed on beside `model.json`: ordered rows per operation giving the condition, predicted answer, post-call read effects, scripted replies and code references. |
| Ledger | `configurator.behaviour` in stage notes: the configurator-computed record of which rows of the behaviour table are listed, implemented offline and agreed, differed, `condition_not_met` or `not_tested` on the device. A worker's report never sets a mark. |
| Uncertain effect | A write or actuation that may have been sent to a device and whose outcome the configurator does not know. A call that succeeded, or whose result shows the requested command was never sent, leaves none. It is never repeated silently. The operator resolves it by stating, with a source, that the earlier execution has stopped and the device is safe; so does the verified replacement of a supplied device. Until then the device stays with its run or session, and nothing else that would change it is sent. A reset is not one: it needs its effect grant and nothing more. |
| Application MCP layer | Separately authored tools composing public managed-driver operations through the supported SDK. |
| Semantic uncertainty | Missing or weakly supported operation or field meaning; retained as a scoped warning. |
| Package | What a run emits for a device: its interface models (one for each controller), the MCP tools rendered from them with an entry for an MCP client, documentation, evidence and an integrity manifest. Data only; the installed tool runs it. |
| Ground / fresh reuse | Test meanings against the device / new agent uses only package and objective. Reuse is the final stage. |
| Instrument observation | Device-state readings visible to workers, never grades. |
| Public mission | Required task meanings, inputs, output units and the objective for fresh reuse. |

Functional compatibility compares required outputs/effects, not source code. Hashes prove identity/integrity, not physical truth or access control. Keep passwords and answers out of worker inputs; the configurator holds neither.

Only safety, integrity, operator and host stops end runs. Model/device differences drive bounded interpretation repair. Operator stops need configuration; host stops need environment repair. After repair budget is spent, continue with the best revision.

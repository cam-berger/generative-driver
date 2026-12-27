# 19. A tester's warning starts a repair, and the finished driver stays until a better one replaces it

Status: Accepted, 2026-12-27. The owner merged the pull request that built it, with each choice as recommended.

Two workers test what the others made: ground tests the model on the device, and fresh reuse tests the emitted driver.
Each reports `needs_revision` when it doubts what it tested. Until now that report became an open question in the notes
and nothing followed. A repair started only from the device diff, the differences the configurator recorded itself.

For one kind of fault the report is the only sign there is. A level read with the wrong scale is a level all the same:
the device answers, the model decodes the answer, and nothing differs. In the owner's benchmark testers named the real
fault of wrong drivers, and each of those runs ended with the wrong driver. Testers doubted correct drivers too, so a
repair that trusted them would trade one fault for another.

Scripted runs on an invented gauge showed two more faults in the way:

- `docs/design.md` said that a run goes on with its best revision once its repairs are spent. The code went on with the
  latest, whatever the one before it was worth.
- A worker's device calls are saved under request ids the worker chooses, so that a lost reply can be read again. They
  were saved for the whole run. When the fresh worker of a repaired driver chose an id that the first one had used, it
  was given the first driver's saved reading, and the device was not asked.

## Decision

1. **The signal** is the status `needs_revision` in the report of a ground or a fresh reuse worker. A probe worker's
   starts nothing, since ground tests the same model after it.
2. **First the driver, then the repair.** The run finishes its driver as if no one had doubted it, through emit and
   fresh reuse. Then a doubt sends it back to interpretation, if a repair is left and the run has a device. A doubt of a
   model that became no driver does so too.
3. **A claim starts a repair and decides nothing else.** The interpreter gets the claim beside the configurator's record
   of that worker's device calls. It is told that the claim can be wrong, and to hand back the same model when neither
   the firmware nor the calls bear it out. The claim never enters the device diff.
4. **The finished driver stays until a repaired one earns its place.** The repaired driver replaces it only when all of
   this holds:
   - the device contradicts nothing in it, it passes each check the finished driver passed, and it lost no operation;
   - each operation the repair changed worked when a worker of the repair last ran it on the device. An operation whose
     effect was not granted is left out, as long as another changed one worked;
   - fresh reuse ran it, and both testers completed without a doubt. A tester that the operator's grants or the host
     blocked for the finished driver may be blocked again;
   - the configurator's own verdict holds for it, if it held for the finished driver.

   Otherwise the run puts the finished driver back (`run.restored`, with the reason): its handoffs become the latest
   again, and the verdict is about that driver.
5. **A repair never costs a run its driver.** A run whose time ends in the repair ends with the finished driver. A host
   fault, an operator stop and a cancellation stop the run as before. A resume goes on with the repair, or ends with the
   finished driver once the time has ended and no more is given. An uncertain effect still stops the run for safety.
6. **The testers judge for themselves.** Their instructions are the same as before. The ground worker of a repair learns
   which operations it changed, so that it runs them, and not what was doubted. The fresh worker learns neither.
7. **One budget.** `max_revisions` counts every repair, whatever started it.
8. **The workers of each revision have request ids of their own.**

## Choices

1. **Repair after the driver is finished (recommended, chosen).** *Alternative:* go back as soon as ground doubts. That
   saves emit and fresh reuse of a driver that may be wrong, and leaves nothing to fall back on.
2. **The status alone is the signal (recommended, chosen).** *Alternative:* a failed check in a report that says
   `completed` counts too. That catches more faults and raises more false alarms.
3. **When both drivers are doubted, the finished one stays (recommended, chosen).** *Alternative:* take the repaired
   one. That recovers a driver whose second doubt was the false one, and lets a false first doubt cost a correct driver.
4. **A repair that drops an operation is refused (recommended, chosen),** also when the operation was invented or has
   another name now. *Alternative:* accept it when both testers do.
5. **A tester blocked for both drivers is excused (recommended, chosen).** With the default grant, `read`, an objective
   that writes blocks its tester whatever the driver. *Alternative:* ask both testers to complete. That is stricter, and
   in such a run no repair could replace a wrong driver.
6. **A stop stays a stop (recommended, chosen).** A host fault in the repair, such as a spent Codex allowance, leaves a
   run to resume. *Alternative:* complete at once with the finished driver, which never waits for the operator and gives
   up the repair.

## Consequences

- A run without a warning takes the same steps as before, and its workers get the same instructions.
- A warned run takes up to two more passes: their time, their Codex allowance and, within the same grants, their
  actions on the device. When the interpreter hands back the same model, the repair ends there, or on a supplied device
  after the mapping of the mission's tasks. A run that spent its repairs on device differences only notes a warning.
- A repair that starts from a device difference before any driver is finished still goes on with the latest revision.
- One risk stays. A false warning breaks a correct driver when the interpreter takes it up and both testers then miss
  the fault it made. The device cannot decide such a case, since both drivers run on it. A tester that sees the readings
  of both drivers without knowing which is which would lower the risk; that is not built.
- A warned run holds both drivers. The first is the one the kit would have ended with before this decision, so a client
  that grades both measures what the repair did within the run. A claim about the gain still needs devices drawn for
  that comparison ([ADR 0013](0013-how-a-generality-claim-is-measured.md), decision 6).
- The client interface is version 7: a run can finish more than one driver.

## Not verified

The scripted runs show the routing on both paths, the operator's binding and a supplied device. No model ran, and no
physical device. How often an interpreter takes up a true warning and refuses a false one is not known.

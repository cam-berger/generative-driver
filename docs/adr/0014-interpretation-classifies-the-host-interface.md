# 14. Interpretation classifies the host interface first

Status: Proposed, 2026-12-04.

Task-mode interpretation starts from one assumption: the firmware's commands pass through a dispatcher, a function
with a switch table or with command-like strings (`analysis_index.Export.candidates`, `INVENTORY.md`). The parked
learning-loop spec states it outright: "The firmware's shared landmark is its dispatcher." That holds for
hand-written command shells. It does not hold for a large share of device firmware:

- **Registration tables**: commands registered at start-up as a name and a function pointer (`esp_console`, Zephyr
  shell, FreeRTOS+CLI, struct arrays). The strings sit in `app_main` or a data table; the dispatch loop is a library
  function with neither switch nor strings.
- **Register-file slaves**: an I2C or SPI peripheral-role device whose interrupt handler indexes an array by the
  register address. There are no command strings, and the handler is reachable only through the vector table.
- **Protocol libraries**: Modbus, USB class drivers, lwIP httpd, BLE GATT. The framing and dispatch are the library's;
  the device-specific part is a callback table.
- **Interpreted firmware**: MicroPython, Lua, Forth. The commands live in bytecode or source the decompiler never
  sees.

When the inventory finds no dispatcher, the run falls back to a single worker with no structure.

## Decision

1. Before the inventory, interpretation records the firmware's **host-interface kind**: one of `dispatcher`,
   `registration_table`, `register_file`, `protocol_library`, `interpreted`, `unknown`, with evidence.
2. The configurator proposes a kind from the kit analysis (deterministic signals: switch tables and command strings;
   calls that pass a string and a function pointer in a loop; an interrupt handler that indexes a RAM array by a
   value read from a bus peripheral; known library symbols or strings). A triage task confirms or overrides it with
   evidence. The configurator's proposal and the task's decision are both recorded.
3. Each kind has its own inventory brief and its own way of choosing a handler task's code. `dispatcher` is today's
   behaviour, unchanged.
4. `interpreted` ends interpretation with no model and the note `interpreted firmware`, and the run continues device
   first when a device is bound (ADR 0009). It never emits a model inferred from the interpreter's own code.
5. `unknown` runs today's single-worker interpretation.

## Choices

1. **A recorded kind with a triage task (recommended).** Auditable, and the kind becomes a reporting axis for ADR 0013.
   *Alternative:* let the inventory worker choose its own approach, which records nothing comparable across runs.
2. **The configurator proposes, the task decides (recommended).** Cheap signals start the task; the model can override
   with evidence. *Alternative:* configurator-only classification, which cannot see past its heuristics.
3. **`interpreted` stops interpretation (recommended).** A model of the interpreter is not a model of the device.
   *Alternative:* attempt bytecode extraction, a separate research effort.

## Consequences

- Amends the task-mode inventory of `docs/design.md` and the dispatcher assumption of `.scratch/learning-loop/spec.md`.
- One more fresh worker per task-mode run. Its brief and the five kind briefs are hashed into `skills_revision`.
- The kit analysis must expose indirect-call and vector-table evidence, which `.scratch/analysis-front-end` adds.

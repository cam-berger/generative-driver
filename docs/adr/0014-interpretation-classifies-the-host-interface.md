# 14. Interpretation classifies the host interface first

Status: Proposed, 2026-12-04.

Task-mode interpretation starts from one assumption: the firmware's commands pass through a dispatcher, a function
with a switch table or with command-like strings (`analysis_index.Export.candidates`, `INVENTORY.md`). The parked
learning-loop tabletop states it outright: "The firmware's shared landmark is its dispatcher." That holds for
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

- Amends the task-mode inventory of `docs/design.md` and the dispatcher assumption of the [learning-loop tabletop](learning-loop-01-tabletop.md).
- One more fresh worker per task-mode run. Its brief and the five kind briefs are hashed into `skills_revision`.
- The kit analysis must expose indirect-call and vector-table evidence, which `analysis-front-end` adds.

## Workstream `interface-triage`

Interpretation classifies the host interface first. Its tickets are `needs-triage` until this record is accepted.

Seams: configurator (kit analysis index, interpret tasks), interpret briefs.

### Terms

- **Host-interface kind**: `dispatcher`, `registration_table`, `register_file`, `protocol_library`, `interpreted`,
  `unknown`.
- **Kind signal**: a deterministic fact from the kit analysis that points to a kind.
- **Triage task**: a fresh interpret task, before the inventory, that confirms or overrides the proposed kind.

### Interfaces

1. **Index signals.** `kit-analysis-index/2` adds, beside `dispatcher_candidates`:
   - `registration_candidates`: call sites that pass a string literal and a function address to the same callee two
     or more times, and data tables whose entries pair a string pointer with a function pointer; each with the callee
     or table address and the pairs found.
   - `pointer_tables`: arrays of three or more consecutive in-image code pointers, with the functions they reach.
   - `vector_handlers`: functions seeded from vector tables (needs `analysis-front-end` 01), each with
     `peripheral_reads` (the peripheral addresses it reads, and names with an SVD) and `indexed_ram` (each RAM range it
     reads or writes at a base plus a variable offset, with the base, the access width and whether the offset derives
     from a peripheral read in the same function), taken from the exporter's references and decompiled p-code. Ticket 01 produces both fields.
   - `library_markers`: known library symbols or strings matched against a small pinned registry
     (`resources/toolchain/libraries.json`, `library-registry/1`), each with what it matched.
2. **Proposed kind.** `analysis_index.propose_kind(index)` returns `{kind, signals, why}` by fixed rules, in order:
   library marker → `protocol_library`; interpreter marker → `interpreted`; registration candidate with ≥ 3 pairs →
   `registration_table`; vector handler with a `peripheral_reads` entry on a bus peripheral and an `indexed_ram` entry
   whose offset derives from a peripheral read → `register_file`; dispatcher candidate → `dispatcher`; else `unknown`.
3. **Triage task.** `TRIAGE.md` brief; inputs: the index, the proposed kind, excerpts of the signals' code, strings,
   documents. Output `triage.json`: `{schema: "interpret-triage/1", kind, evidence, overrides_proposal, notes}`. The
   configurator records both proposal and decision in the stage notes.
4. **Kind inventories.** Each kind has an inventory brief that writes today's `inventory.json`; what differs is where
   commands and handlers come from:
   - `registration_table`: one command per registered pair; handler is the registered function.
   - `register_file`: one operation per register or register block, handlers are the vector handler's branches; the
     channel is `i2c` or `spi` and operations are register reads and writes.
   - `protocol_library`: the library entry in `libraries.json` names its framing and the callback table to read;
     one command per callback entry.
5. **Code excerpts reach through pointers.** `Export.nearest` follows `pointer_tables` and registration pairs as
   callees, so a handler task's `CODE.c` holds functions reached indirectly.
6. **Interpreted stops.** `interpreted` ends the interpret stage with no model and the note `interpreted firmware`;
   with a bound device the run proceeds device first (ADR 0009).
7. **Reporting.** The run's status and final verdict name the kind, so ADR 0013 reports can use it as an axis.

### Tickets

1. [Registration and pointer-table signals](interface-triage-01-registration-and-pointer-signals.md)
2. [Reach handlers through pointers](interface-triage-02-reach-through-pointers.md)
3. [Propose a kind and run the triage task](interface-triage-03-propose-and-triage.md)
4. [Registration-table inventory](interface-triage-04-registration-inventory.md)
5. [Register-file inventory](interface-triage-05-register-file-inventory.md)
6. [Protocol-library inventory and registry](interface-triage-06-protocol-library-inventory.md)
7. [Interpreted firmware stops interpretation](interface-triage-07-interpreted-stops.md)

Order: 01, 02, then 03; 04 to 07 after 03 in any order. 05 needs `analysis-front-end` 01 and, to be graded,
`supplied-transports`.

### Rules for this work

As the pilot rules: synthetic exports in tests (hand-written `functions.tsv`, `references.tsv`, `strings.tsv`,
`switches.tsv`), no corpus firmware, no benchmark names. Each brief is hashed; update pinned digests only where a test
requires it.

### Check after

On the development material of ADR 0013 (decision 4): the proposed and triaged kind per device against the kind the
benchmark records. The pass rate per kind before and after, only on a draw of its own (decision 6).

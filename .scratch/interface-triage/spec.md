# Interpretation classifies the host interface first

Status: needs-triage (until ADR 0014 is accepted)

Implements [ADR 0014](../../docs/adr/0014-interpretation-classifies-the-host-interface.md). Seams: configurator
(kit analysis index, interpret tasks), interpret briefs.

## Terms

- **Host-interface kind**: `dispatcher`, `registration_table`, `register_file`, `protocol_library`, `interpreted`,
  `unknown`.
- **Kind signal**: a deterministic fact from the kit analysis that points to a kind.
- **Triage task**: a fresh interpret task, before the inventory, that confirms or overrides the proposed kind.

## Interfaces

1. **Index signals.** `kit-analysis-index/2` adds, beside `dispatcher_candidates`:
   - `registration_candidates`: call sites that pass a string literal and a function address to the same callee two
     or more times, and data tables whose entries pair a string pointer with a function pointer; each with the callee
     or table address and the pairs found.
   - `pointer_tables`: arrays of three or more consecutive in-image code pointers, with the functions they reach.
   - `vector_handlers`: functions seeded from vector tables (needs `.scratch/analysis-front-end` 01), each with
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

## Tickets

1. [Registration and pointer-table signals](issues/01-registration-and-pointer-signals.md)
2. [Reach handlers through pointers](issues/02-reach-through-pointers.md)
3. [Propose a kind and run the triage task](issues/03-propose-and-triage.md)
4. [Registration-table inventory](issues/04-registration-inventory.md)
5. [Register-file inventory](issues/05-register-file-inventory.md)
6. [Protocol-library inventory and registry](issues/06-protocol-library-inventory.md)
7. [Interpreted firmware stops interpretation](issues/07-interpreted-stops.md)

Order: 01, 02, then 03; 04 to 07 after 03 in any order. 05 needs `.scratch/analysis-front-end` 01 and, to be graded,
`.scratch/supplied-transports`.

## Rules for this work

As the pilot rules: synthetic exports in tests (hand-written `functions.tsv`, `references.tsv`, `strings.tsv`,
`switches.tsv`), no corpus firmware, no benchmark names. Each brief is hashed; update pinned digests only where a test
requires it.

## Check after

On the development set of ADR 0013: the proposed and triaged kind per entry against the kind the corpus records, and
the pass rate per kind before and after.

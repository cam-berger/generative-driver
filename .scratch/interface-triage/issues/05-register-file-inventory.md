# Register-file inventory

Status: needs-triage
Blocked by: 03; `.scratch/analysis-front-end` 01

Seams: brief `INVENTORY_REGISTER_FILE.md`, `HANDLER.md` (register operations), `interpret_tasks`.

## Behaviours to test first

- F1. With kind `register_file`, the inventory task receives the vector handlers that read a bus peripheral and their
  excerpts.
- F2. A scripted inventory with an `i2c` channel and register operations assembles into a valid model whose
  operations are register reads and writes.
- F3. A handler task for a writable register gets the read of the same register in its inputs, so it can write a
  read-modify-write when `interface-model/8` allows it.

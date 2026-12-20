# Experiment: the two failures at `2e149be`

Scripted evidence, 2026-12-19: the kit's engine, qualifier and behaviour check over simulated devices. No worker, no
emulated firmware and no physical device took part. The drivers are our reconstruction of the benchmark's reference
drivers from the owner's description, not the benchmark's files.

Run from the repository root with `PYTHONPATH=src python .scratch/reply-shapes/experiment/<script>`.

| Script | What it shows |
| --- | --- |
| `sim.py` | The simulated devices: a register device with a 5-byte exception reply, and a console that echoes |
| `mb1.py` | A write that reads `exact` 8 times out on a refusal; a split read of 5 then 3 bytes reads it |
| `mb1_gates.py` | The qualifier passes the first driver 7 of 7 and fails the second 0 of 7 |
| `sh1.py` | A console driver with an `exact` echo fails an argument of another width; `lines` cannot end at a prompt |
| `sh1b.py` | `until` on the prompt's bytes returns a cut reply with `ok: true` |

`results.txt` is the recorded output at `2e149be`. The scripts name `interface-model/8` and are a record of that pin:
after this workstream the split drivers qualify, which is ticket 01.

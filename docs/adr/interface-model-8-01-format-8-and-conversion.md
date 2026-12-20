# Read format 8 and convert format 7

Status: needs-triage
Blocked by: ADR 0015 accepted, or ADR 0017 accepted

Seams: runtime (`engine.validate_model`, `behaviour.validate_table`, `package`).

## Behaviours to test first

- V1. Every `/7` model in the test fixtures validates as `/8` after conversion, and its replay transcripts are byte
  for byte unchanged.
- V2. A `/8` model with a field unknown to `/8` is refused, naming the field.
- V3. A package built from a converted model records `interface-model/8` and the original format.
- V4. `/6` is still refused by name.

## Comments

- 2026-12-10, planning agent: ADR 0017 (Proposed) adds to format 8 a channel field `protocol`, a `modbus` step,
  `word_swap` on decoders and TX parts, a `float64` decoder and 64-bit TX formats (ADR 0017, workstream `modbus-rtu`,
  interfaces 1, 2 and 4). This ticket can then start when either ADR 0015 or ADR 0017 is accepted; its `Blocked by:`
  line and ADR 0015's workstream section say the same.
- 2026-12-12, implementing agent: `interface-model/8` exists since the line-reply additions (decoder options
  `skip_blank`, `delimiter`/`index`/`quote` and `line`, decoder `line_number`, receive options `skip_blank_lines` and
  `end_on_reject`). `engine.validate_model` reads 8 and 7 by the tag a model names and converts nothing; `checks_run`
  names the tag read; 6 and earlier are refused by name (V4, `tests/test_line_replies.py`, `FormatTests`). Still open
  here: V1 and V3 (conversion and the manifest entry), `interface-behaviour/2`, and which tag the additions of ADR 0015
  and ADR 0017 take.

# Wire a model to the binding the descriptor names

Status: needs-triage
Blocked by: 02

Seams: configurator (`supplied/evaluate.adapt_model`, `supplied/stages.adapt`), worker texts.

## Behaviours to test first

`tests/test_supplied_stages.py`, `tests/test_supplied_runs.py`:

- W1. A `uart` model on a TCP binding is wired as today, byte for byte.
- W2. An `i2c` model on a bridge binding keeps its channel; the record names `bridge`.
- W3. An `i2c` model on a TCP binding is refused before any device use, naming both kinds.
- W4. A run on a scripted bridge device probes an I2C model and records a live probe.
- W5. No worker text says "UART byte stream over TCP" for a non-UART binding.

## Comments

- 2026-12-10, planning agent: `adapt_model` replaces a model's channel with `{"type": "tcp"}`. With ADR 0017 (Proposed)
  a channel may hold `protocol`, which the wiring has to keep (`.scratch/modbus-rtu` ticket 08, behaviour L5).

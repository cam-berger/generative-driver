# Wire a model to the binding the descriptor names

Status: needs-triage
Blocked by: 02, and the decision in [03](supplied-transports-03-decide-how-an-emulated-bus-reaches-the-runtime.md)

Seams: configurator (`supplied/evaluate.adapt_model`, `supplied/stages.adapt`), worker texts.

## What to build

With option 1 of the decision:

- `adapt_model` keeps a model's channel when the descriptor's binding can carry it: TCP for `uart`/`tcp`, bridge for
  `i2c`/`spi`, USB ids for `usb`, an FTDI URL for `i2c`/`spi`. It refuses a pair it cannot carry, naming both.
- The adaptation record names the binding kind and keeps today's `limitation` text per kind (a bridge measures no
  bus timing or electrical behaviour).
- Worker texts stop calling every supplied device "the emulator binding (a UART byte stream over TCP)"; they name
  the binding kind.

## Behaviours to test first

`tests/test_supplied_stages.py`, `tests/test_supplied_runs.py`:

- W1. A `uart` model on a TCP binding is wired as today, byte for byte.
- W2. An `i2c` model on a bridge binding keeps its channel; the record names `bridge`.
- W3. An `i2c` model on a TCP binding is refused before any device use, naming both kinds.
- W4. A run on a scripted bridge device probes an I2C model and records a live probe.
- W5. No worker text says "UART byte stream over TCP" for a non-UART binding.

## Comments

- 2026-12-10, planning agent: `adapt_model` replaces a model's channel with `{"type": "tcp"}`. With ADR 0017 (Proposed)
  a channel may hold `protocol`, which the wiring has to keep (`modbus-rtu` ticket 08, behaviour L5).

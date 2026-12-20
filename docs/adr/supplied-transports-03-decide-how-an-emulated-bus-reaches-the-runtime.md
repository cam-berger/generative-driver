# Decide how an emulated bus reaches the runtime

Status: needs-triage

Seams: configurator (supplied stages), client interface, runtime transports.

The decision that the workstream `supplied-transports` (supplied devices on every transport the runtime has) waits
for. [Ticket 02](supplied-transports-02-bus-bridge-transport.md) builds option 1 and
[ticket 01](supplied-transports-01-wire-to-the-named-binding.md) wires a model to it, in that order: 01's I2C and SPI
cases need 02.

## Problem

The runtime executes I2C, SPI, UART, TCP and USB models, and a device descriptor's `binding` may be "a host and
port, a serial port, an FTDI URL, or a USB vendor and product id" (`docs/client-interface.md`). Yet the supplied
stages wire every model to TCP and refuse any other channel: `supplied/evaluate.adapt_model` raises unless the
channel is `uart` or `tcp`, and `supplied/stages.adapt` reports "The emulator binding (a UART byte stream over TCP)
cannot carry this model". Every graded run so far is therefore a UART line or frame protocol, and no I2C, SPI or USB
driver has ever been graded. An evaluation across buses (ADR 0013) is impossible until this changes.

## Options

1. **A bus bridge over TCP (recommended).** A small framed protocol, `bus-bridge/1`, carries I2C and SPI
   transactions (address, write bytes, read length, ack/nack) over a TCP socket. The runtime gains channel bindings
   `{"bridge": {"host", "port"}}` for `i2c` and `spi`; an emulator provider (Renode's I2C/SPI peripherals behind a
   socket) implements the other end. The model's channel stays `i2c`/`spi`; only the binding changes. Real FTDI
   bindings are unchanged.
2. **Emulate the FTDI chip.** Present a fake FTDI device to PyFtdi. Exercises more of the real path, but is far more
   work and ties the harness to one adapter.

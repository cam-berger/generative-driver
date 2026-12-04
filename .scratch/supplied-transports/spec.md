# Supplied devices on every transport the runtime has

Status: needs-triage (decision below)

Seams: configurator (supplied stages), client interface, runtime transports.

## Problem

The runtime executes I2C, SPI, UART, TCP and USB models, and a device descriptor's `binding` may be "a host and
port, a serial port, an FTDI URL, or a USB vendor and product id" (`docs/client-interface.md`). Yet the supplied
stages wire every model to TCP and refuse any other channel: `supplied/evaluate.adapt_model` raises unless the
channel is `uart` or `tcp`, and `supplied/stages.adapt` reports "The emulator binding (a UART byte stream over TCP)
cannot carry this model". Every graded run so far is therefore a UART line or frame protocol, and no I2C, SPI or USB
driver has ever been graded. An evaluation across buses (ADR 0013) is impossible until this changes.

## Decision needed

How an emulated bus reaches the runtime.

1. **A bus bridge over TCP (recommended).** A small framed protocol, `bus-bridge/1`, carries I2C and SPI
   transactions (address, write bytes, read length, ack/nack) over a TCP socket. The runtime gains channel bindings
   `{"bridge": {"host", "port"}}` for `i2c` and `spi`; an emulator provider (Renode's I2C/SPI peripherals behind a
   socket) implements the other end. The model's channel stays `i2c`/`spi`; only the binding changes. Real FTDI
   bindings are unchanged.
2. **Emulate the FTDI chip.** Present a fake FTDI device to PyFtdi. Exercises more of the real path, but is far more
   work and ties the harness to one adapter.

## Interfaces (with option 1)

1. `adapt_model` keeps a model's channel when the descriptor's binding can carry it: TCP for `uart`/`tcp`, bridge for
   `i2c`/`spi`, USB ids for `usb`, an FTDI URL for `i2c`/`spi`. It refuses a pair it cannot carry, naming both.
2. `interface_runtime.transports` gains a bridge adapter for `i2c` and `spi` with the same `exchange` semantics and
   error codes as the FTDI adapters; `capabilities()` lists it.
3. The adaptation record names the binding kind and keeps today's `limitation` text per kind (a bridge measures no
   bus timing or electrical behaviour).
4. Worker texts stop calling every supplied device "the emulator binding (a UART byte stream over TCP)"; they name
   the binding kind.

## Tickets

1. [Wire a model to the binding the descriptor names](issues/01-wire-to-the-named-binding.md)
2. [Bus bridge transport for I2C and SPI](issues/02-bus-bridge-transport.md)

Order: 02 then 01 (01's I2C/SPI cases need 02).

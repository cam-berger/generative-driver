# Support and limits

The core targets native macOS and Windows 11+. Development uses Apple silicon macOS. Windows 11 UI setup and native Windows Ghidra remain unmeasured.

| Component | Support / requirement |
|---|---|
| Configurator | Durable background owner; native socket or Windows named pipe. Windows MCP needs an independently started owner. |
| Codex | Installed and authenticated CLI for model runs |
| Firmware | The sources that the operator [lists with a run](setup.md#read-a-devices-firmware), or a pinned local import; operator owns acquisition rights. A file in Intel HEX, S-record or UF2 is read as the bytes it places. Where a gap above 1 MiB separates them into regions of memory, interpretation gets only the region that holds the start address the file names, otherwise the largest. The record names the others. An ESP32's flash is read with esptool 5. Interpretation gets its intact applications, and `image.bin` is the one that the bootloader starts, as far as the flash shows it. A pin, the fuses of a bootloader with anti-rollback, a bootloader built to start images unchecked, or an image for another kind or revision of the chip can make the device start another application. The choice was checked on flash layouts made by the tests, not on a device. STM32 flash is read through an ST-LINK probe with STM32CubeProgrammer. The configurator's reading of an ESP32 was tried with esptool 5.7.0 on Espressif's emulator, which shows no wiring, no baud rate and no reset. Its reading of an STM32 has scripted evidence only. A flash is handed on only when a checksum that the chip computed confirms it, or two readings in a row agree. |
| Datasheets | Registered vendor fetch, hash and extraction; optional PDF dependency; PDFs not bundled |
| USB | Explicit read-only discovery; control/bulk/interrupt execution via PyUSB/libusb |
| FTDI | Explicit I2C scan/register sweep and I2C/SPI execution via PyFtdi/libusb |
| UART / TCP | pyserial with identity binding and `reset` grant for reset-on-open / Python standard library |
| Interface model | `interface-model/9`, and `interface-model/8` and `interface-model/7` are still read: executable operations and typed decoding; framing and features depend on the transport |
| Package | Five files of data in one format, `interface-package/3`, and no code; the installed tool runs it, and `generative-driver serve` serves it over MCP. An earlier format is refused by name. |
| Ground / reuse | Test meanings against the device, then fresh package-only use. One final verdict: the configurator's self-evidence, or one posted after a run on a supplied device. |

BLE and SCPI discovery are absent. An available adapter does not qualify arbitrary hardware; frame checks do not prove decoding, physical meaning or state sequencing. The owner of a supplied device runs it; the configurator uses its control endpoint and holds no password. A stopped run needs a healthy device matching its recorded session before resuming.

Effect grants bound the effects a model declares. Only a USB control transfer's direction is checked against the request. Elsewhere, on I2C, SPI, UART, TCP and USB bulk/interrupt, a `read` label is the model author's claim, and probe and ground workers may run models they wrote. A read-only grant does not show that the device was left unchanged, and an interrupted read is never held uncertain.

Local macOS scripted CLI/MCP tests cover reconnection, owner loss, Windows missing-owner policy and pagination. Simulated Windows policy checks are not native Windows results.

Without a single firmware binary, the managed interpreter needs a device binding and interprets device first; see [Codex](codex.md). Acquired USB descriptors, datasheet pages and FTDI scans remain evidence; automatic selection of their non-firmware front-ends is absent. Acquisition alone does not establish a generated driver.

---
name: generative-driver
description: Generate a device interface from firmware, or reconnect to an existing driver workflow.
---

# Generate a device interface

1. Run `driver_doctor` to check dependencies. An authenticated Codex runtime is configured with `generative-driver configure`. Credentials stay with Codex.
2. Establish objective, inputs, binding and effects. Reads are default; writes/actuation require task authorization. Grant `reset` only for devices that restart on port open and for reading firmware. To read firmware, list its places in `firmware_sources` in the order to try: `{"reader": "esptool", "port": "..."}` for an ESP32, which needs `reset`; `{"reader": "stm32-programmer"}` for an STM32 behind an ST-LINK, which is reset only under that grant; `{"reader": "file", "path": "...", "origin": "public_release"}` for a file, whose `origin` may also be `device_dump` or `provided_binary`. Smoke uses no inference.
3. Start once with `driver_start`, stable request ID; save `run_id`. Configurator owns workers/access/handoffs. When authorized, use `scoped_tool_approval: "bound-device"` for the selected binding/effects. Preserve prior authorization.
4. Follow status/events and stage notes, including failed/not-run checks and open questions. Worker reports never stop runs; only safety, integrity, operator and host faults do. Use `driver_respond` for requested observations, naming the observer. Cancel when asked; resolve causes before resuming.
5. Retrieve `driver_result`: report stages/notes, `equivalence` with basis, evidence and limits separately. Generic verdicts are `self-evidence`, not independent grades. Label replay, emulation and physical results.

Six stages: acquire → interpret → probe → ground → emit → reuse. Pass notes forward except fresh reuse, which gets only package/objective and permitted operating information. Ground tests meanings against the device. Device differences drive bounded repair. So does a warning of the ground or reuse worker, once the driver is finished: that driver stays unless the repaired one does better on the device and with its testers. Record one verdict, then `completed` regardless of equivalence. A package's structure does not prove its behavior.

Workers see instrument readings as device evidence and are not read-isolated. Interrupted writes stay uncertain until checked; never silently retry them. An observation that resolves an uncertain effect holds `effect_resolution: "confirmed_safe"`, a `source` and a `message` that are not blank, and `prior_execution_stopped: true`.

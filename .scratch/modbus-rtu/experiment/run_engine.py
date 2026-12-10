"""Run the experiment's model on the pymodbus slave through the repository's real engine and TCP transport.
Run: python run_engine.py MODEL_DIR PORT"""
import json
import sys
import time
from pathlib import Path

from interface_runtime import engine

model = json.loads((Path(sys.argv[1]) / "model.json").read_text(encoding="utf-8"))
binding = {"host": "127.0.0.1", "port": int(sys.argv[2])}

report = engine.validate_model(model)
print("validate_model:", report["ok"], report["defects"])


def call(operation, parameters=None, effects=()):
    started = time.monotonic()
    result = engine.execute(model, operation, parameters or {}, binding=binding, allow_effects=effects)
    took = (time.monotonic() - started) * 1000
    last = result["transcript"][-1] if result["transcript"] else {}
    line = {"ok": result["ok"], "outputs": result["outputs"], "error": result.get("error"),
            "last_tx": last.get("tx_hex"), "last_rx": last.get("rx_hex"),
            "device_rejected": last.get("device_rejected", False), "ms": round(took)}
    print("%-22s %-28s %s" % (operation, json.dumps(parameters or {}), json.dumps(line)))
    return result


print("\n-- the success path --")
call("identify")
call("read_setpoint")
call("read_register", {"address": 1})
call("read_inputs")
call("read_coil_2")
call("write_setpoint", {"value": 275}, effects=("write",))
call("read_setpoint")
call("write_setpoint", {"value": 250}, effects=("write",))

print("\n-- multi-register values --")
call("read_float_abcd")
call("read_float_cdab")
call("read_float64")

print("\n-- the device answers with an exception (illegal data address) --")
call("read_register", {"address": 20})
call("write_register", {"address": 20, "value": 1}, effects=("write",))
call("read_register_up_to", {"address": 20})
call("read_register_up_to", {"address": 1})

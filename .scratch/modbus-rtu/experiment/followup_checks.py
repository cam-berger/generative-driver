"""Two follow-up checks on the experiment's model, both offline through interface_runtime.qualify.

1. Who owns an invalid frame today: the error code and the fault of a reply with a wrong CRC, wrong sync bytes and
   a wrong length field.
2. Why a correct CRC-checked read fails the `mutate` guard: the "mutated" frame the qualifier builds, beside the
   positive reply it started from.
Run: PYTHONPATH=<repo>/src python followup_checks.py MODEL_DIR REPLIES_JSON"""
import json
import sys
from pathlib import Path

from interface_runtime import qualify

model = json.loads((Path(sys.argv[1]) / "model.json").read_text(encoding="utf-8"))
replies = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))

print("== who owns an invalid frame (identify, frame receive with crc16_modbus) ==")
for fault in ("corrupt_check", "bad_sync", "bad_length"):
    case = qualify.run_case(model, replies, "identify", {}, "BINARY", 7, fault, "identity")
    error = case["error"] or {}
    print("%-14s code=%-10s fault=%-6s %s" % (fault, error.get("code"), error.get("fault"), error.get("message")))

print("\n== what the qualifier sends for read_setpoint ==")
step = model["operations"]["read_setpoint"]["steps"][0]
positive = bytes.fromhex(replies["operations"]["read_setpoint"]["steps"][0]["hex"])
print("positive reply      ", positive.hex())
for fault in ("mutate:" + step["expect"]["prefix_hex"], "unrelated"):
    changed, applicable, note = qualify.binary_fault(positive, fault, step)
    print("%-20s %s applicable=%s equals_positive=%s (%s)" % (fault, changed.hex(), applicable, changed == positive, note))

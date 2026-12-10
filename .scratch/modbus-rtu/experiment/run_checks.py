"""Run the kit's two offline gates on the experiment's Modbus model: the qualifier (interface_runtime.qualify) and the
behaviour check (interface_runtime.behaviour). No device is contacted: both use the kit's own scripted device.
Run: PYTHONPATH=<repo>/src python run_checks.py MODEL_DIR REPLIES_JSON"""
import json
import sys
from pathlib import Path

from interface_runtime import behaviour, engine, qualify


def crc(data):
    value = 0xFFFF
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ 0xA001 if value & 1 else value >> 1
    return bytes([value & 0xFF, value >> 8])


def adu(hex_body):
    body = bytes.fromhex(hex_body)
    return (body + crc(body)).hex()


model = json.loads((Path(sys.argv[1]) / "model.json").read_text(encoding="utf-8"))
replies = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
print("validate_model:", engine.validate_model(model)["ok"])

print("\n== qualifier ==")
print(qualify.summary(qualify.qualify(model, replies)))

# One accepting row for every operation, and the standard exception (02, illegal data address) as a rejecting row
# for the three operations that take an address.
ACCEPTS = {
    "identify": ({}, adu("0103041234" "0102")),
    "read_setpoint": ({}, adu("010302" "00fa")),
    "read_register": ({"address": 1}, adu("010302" "0102")),
    "read_float_abcd": ({}, adu("010304" "41ac0000")),
    "read_float_cdab": ({}, adu("010304" "000041ac")),
    "read_float64": ({}, adu("010308" "40934a456d5cfaad")),
    "read_inputs": ({}, adu("010406" "00d701e003f5")),
    "read_coil_2": ({}, adu("010101" "05")),
    "write_setpoint": ({"value": 275}, adu("01060002" "0113")),
    "write_register": ({"address": 2, "value": 250}, adu("01060002" "00fa")),
    "read_register_up_to": ({"address": 1}, adu("010302" "0102")),
}
REJECTS = {
    "read_register": ({"address": 20}, adu("018302")),
    "write_register": ({"address": 20, "value": 1}, adu("018602")),
    "read_register_up_to": ({"address": 20}, adu("018302")),
}


def row(name, kind, parameters, reply, when):
    return {"id": name + "." + kind, "when": when, "answer": "accepts" if kind == "ok" else "rejects", "effect": [],
            "replies": {"parameters": parameters, "steps": [{"hex": reply}]},
            "evidence_refs": ["experiment: Modbus application protocol, exception responses"],
            "description": "Accepted." if kind == "ok" else "Illegal data address (exception 02)."}


table = {"schema": "interface-behaviour/1", "operations": {}}
for name in model["operations"]:
    rows = []
    if name in REJECTS:
        parameters, reply = REJECTS[name]
        rows.append(row(name, "no_such_address", parameters, reply,
                        {"input": [{"parameter": "address", "operator": "ge", "value": 20}]}))
    parameters, reply = ACCEPTS[name]
    rows.append(row(name, "ok", parameters, reply, {}))
    table["operations"][name] = {"rows": rows}

print("\n== behaviour check ==")
report = behaviour.behaviour_check(model, table)
print("ok:", report["ok"])
for defect in report.get("defects", []):
    print("defect:", json.dumps(defect)[:420])
for name, entry in report.get("operations", {}).items():
    for item in entry.get("rows", []) if isinstance(entry, dict) else []:
        print("row", item.get("id"), "implemented:", item.get("implemented"))
if "rows" in report:
    for item in report["rows"]:
        print("row", item.get("id"), "implemented:", item.get("implemented"))

"""Is the qualifier's refusal of Modbus reads specific to Modbus? An invented, non-Modbus framed device with two
reads that differ in one thing only: whether the reply repeats the request's opcode before the data.
Frame: sync AA 55, one length byte (payload bytes), payload, CRC-16 (low byte first). Total = length + 5.
Run: PYTHONPATH=<repo>/src python toy_dataonly.py"""
import json

from interface_runtime import engine, qualify


def crc(data):
    value = 0xFFFF
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ 0xA001 if value & 1 else value >> 1
    return bytes([value & 0xFF, value >> 8])


def frame(payload):
    body = bytes([0xAA, 0x55, len(payload)]) + payload
    return (body + crc(body)).hex()


RX = {"mode": "frame", "sync_hex": "aa55", "length": {"offset": 2, "size": 1, "byteorder": "big", "add": 5},
      "max_bytes": 32, "check": {"algorithm": "crc16_modbus", "from": 0, "byteorder": "little"}}


def read(opcode, capture, pin):
    return {"op": "exchange",
            "tx": [{"hex": "aa5501" + opcode}, {"check": "crc16_modbus", "over_parts": [0, 1], "byteorder": "little"}],
            "rx": RX, "timeout_ms": 1000, "capture": capture, "expect": {"prefix_hex": pin}}


def level(offset):
    return {"level": {"from": "r", "kind": "integer", "offset": offset, "size": 2, "byteorder": "big",
                      "signed": False, "unit": "1", "description": "Level."}}


model = {
    "schema": "interface-model/7",
    "device": {"name": "invented framed device"},
    "channel": {"type": "tcp"},
    "identity": {"operation": "identify"},
    "operations": {
        "identify": {"effect": "read", "parameters": {}, "description": "Identity.",
                     "steps": [read("01", "r", "aa5503015459")],
                     "outputs": {"id": {"from": "r", "kind": "hex", "description": "The frame."}}},
        "read_level_echo": {"effect": "read", "parameters": {}, "description": "Reply repeats the opcode, then data.",
                            "steps": [read("10", "r", "aa550310")], "outputs": level(4)},
        "read_level_bare": {"effect": "read", "parameters": {}, "description": "Reply is the data alone.",
                            "steps": [read("11", "r", "aa5502")], "outputs": level(3)},
    },
    "provenance": [],
}
model["provenance"] = [{"item": "operations." + name, "source": "experiment: invented device"}
                       for name in model["operations"]]

replies = {"schema": "interface-replies/2", "operations": {
    "identify": {"steps": [{"hex": frame(bytes([0x01, 0x54, 0x59]))}]},
    "read_level_echo": {"steps": [{"hex": frame(bytes([0x10, 0x01, 0x2C]))}]},
    "read_level_bare": {"steps": [{"hex": frame(bytes([0x01, 0x2C]))}]},
}}

report = engine.validate_model(model)
print("validate_model:", report["ok"], report["defects"])
result = qualify.qualify(model, replies)
print(qualify.summary(result))
for name, entry in result.get("operations", {}).items():
    print(name, json.dumps({k: entry[k] for k in entry if k in ("qualifies", "guard_gaps", "positives", "faults")}))

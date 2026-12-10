"""Write the experiment's interface-model/7 for the pymodbus slave: Modbus RTU frames stated with today's generic
primitives only (frame receive with sync, a byte-count length and a crc16_modbus check; exact receive for the
fixed-length write echo). Run: python make_model.py OUT_DIR"""
import json
import sys
from pathlib import Path

CRC_RX = {"algorithm": "crc16_modbus", "from": 0, "byteorder": "little"}


def read_frame(function="03", max_bytes=64):
    # unit 01, function, byte count, data, CRC low, CRC high: total = byte count + 5
    return {"mode": "frame", "sync_hex": "01" + function,
            "length": {"offset": 2, "size": 1, "byteorder": "big", "add": 5},
            "max_bytes": max_bytes, "check": CRC_RX}


def read_fixed(address, quantity, capture, pin, function="03", reject=False):
    head = "01" + function + "%04x%04x" % (address, quantity)
    expect = {"prefix_hex": pin}
    if reject:
        expect["reject_prefix_hex"] = ["01" + "%02x" % (int(function, 16) | 0x80)]
    return {"op": "exchange", "tx": [{"hex": head}, {"check": "crc16_modbus", "over_parts": [0, 1], "byteorder": "little"}],
            "rx": read_frame(function), "timeout_ms": 1000, "capture": capture, "expect": expect}


model = {
    "schema": "interface-model/7",
    "device": {"name": "experiment slave"},
    "channel": {"type": "tcp"},
    "identity": {"operation": "identify"},
    "operations": {
        "identify": {
            "effect": "read", "parameters": {}, "description": "Device type and firmware version.",
            "steps": [read_fixed(0, 2, "id", "0103041234")],
            "outputs": {
                "device_type": {"from": "id", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big",
                                "signed": False, "unit": "1", "description": "Device type code."},
                "firmware": {"from": "id", "kind": "integer", "offset": 5, "size": 2, "byteorder": "big",
                             "signed": False, "unit": "1", "description": "Firmware version word."}}},
        "read_setpoint": {
            "effect": "read", "parameters": {}, "description": "Read the setpoint.",
            "steps": [read_fixed(2, 1, "sp", "010302")],
            "outputs": {"setpoint": {"from": "sp", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big",
                                     "signed": True, "scale": 0.1, "unit": "Cel", "description": "Setpoint."}}},
        "read_register": {
            "effect": "read", "description": "Read one holding register by its wire address.",
            "parameters": {"address": {"type": "integer", "minimum": 0, "maximum": 65535,
                                       "description": "Wire address of the holding register."}},
            "steps": [{"op": "exchange",
                       "tx": [{"hex": "0103"}, {"arg": "address", "format": "u16be"}, {"hex": "0001"},
                              {"check": "crc16_modbus", "over_parts": [0, 3], "byteorder": "little"}],
                       "rx": read_frame(), "timeout_ms": 1000, "capture": "reg",
                       "expect": {"prefix_hex": "010302", "reject_prefix_hex": ["0183"]}}],
            "outputs": {"value": {"from": "reg", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big",
                                  "signed": False, "unit": "1", "description": "Register value."}}},
        "read_float_abcd": {
            "effect": "read", "parameters": {}, "description": "Float32 stored high word first.",
            "steps": [read_fixed(10, 2, "f", "010304")],
            "outputs": {"value_big": {"from": "f", "kind": "float32", "offset": 3, "byteorder": "big", "unit": "Cel",
                                      "description": "Decoded big-endian."}}},
        "read_float_cdab": {
            "effect": "read", "parameters": {}, "description": "The same float32 stored low word first.",
            "steps": [read_fixed(12, 2, "f", "010304")],
            "outputs": {"value_big": {"from": "f", "kind": "float32", "offset": 3, "byteorder": "big", "unit": "Cel",
                                      "description": "Decoded big-endian."},
                        "value_little": {"from": "f", "kind": "float32", "offset": 3, "byteorder": "little",
                                         "unit": "Cel", "description": "Decoded little-endian."},
                        "raw": {"from": "f", "kind": "hex", "description": "The frame."}}},
        "read_float64": {
            "effect": "read", "parameters": {}, "description": "Float64 across four registers.",
            "steps": [read_fixed(14, 4, "d", "010308")],
            "outputs": {"as_integer": {"from": "d", "kind": "integer", "offset": 3, "size": 8, "byteorder": "big",
                                       "signed": False, "unit": "1", "description": "The 8 bytes as an integer."}}},
        "read_inputs": {
            "effect": "read", "parameters": {}, "description": "Temperature, humidity and pressure.",
            "steps": [read_fixed(0, 3, "ir", "010406", function="04")],
            "outputs": {
                "temperature": {"from": "ir", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big",
                                "signed": True, "scale": 0.1, "unit": "Cel", "description": "Temperature."},
                "humidity": {"from": "ir", "kind": "integer", "offset": 5, "size": 2, "byteorder": "big",
                             "signed": False, "scale": 0.1, "unit": "%", "description": "Relative humidity."},
                "pressure": {"from": "ir", "kind": "integer", "offset": 7, "size": 2, "byteorder": "big",
                             "signed": False, "unit": "hPa", "description": "Pressure."}}},
        "read_coil_2": {
            "effect": "read", "parameters": {}, "description": "State of coil 2.",
            "steps": [read_fixed(0, 8, "c", "010101", function="01")],
            "outputs": {"on": {"from": "c", "kind": "integer", "offset": 3, "size": 1, "byteorder": "big",
                               "signed": False, "shift": 2, "mask": 1, "unit": "1", "description": "1 when on.",
                               "value": {"type": "integer", "enum": [0, 1]}}}},
        "write_setpoint": {
            "effect": "write", "description": "Write the setpoint.",
            "parameters": {"value": {"type": "integer", "minimum": 0, "maximum": 1000, "unit": "1",
                                     "description": "Setpoint in tenths of a degree."}},
            "steps": [{"op": "exchange",
                       "tx": [{"hex": "01060002"}, {"arg": "value", "format": "u16be"},
                              {"check": "crc16_modbus", "over_parts": [0, 2], "byteorder": "little"}],
                       "rx": {"mode": "exact", "length": 8}, "timeout_ms": 1000, "capture": "ack",
                       "expect": {"prefix_hex": "01060002", "reject_prefix_hex": ["0186"]}}],
            "outputs": {}},
        "write_register": {
            "effect": "write", "description": "Write one holding register by its wire address.",
            "parameters": {"address": {"type": "integer", "minimum": 0, "maximum": 65535, "description": "Address."},
                           "value": {"type": "integer", "minimum": 0, "maximum": 65535, "description": "Value."}},
            "steps": [{"op": "exchange",
                       "tx": [{"hex": "0106"}, {"arg": "address", "format": "u16be"}, {"arg": "value", "format": "u16be"},
                              {"check": "crc16_modbus", "over_parts": [0, 3], "byteorder": "little"}],
                       "rx": {"mode": "exact", "length": 8}, "timeout_ms": 1000, "capture": "ack",
                       "expect": {"prefix_hex": "0106", "reject_prefix_hex": ["0186"]}}],
            "outputs": {}},
        "read_register_up_to": {
            "effect": "read", "description": "As read_register, but with an up_to receive in place of a frame.",
            "parameters": {"address": {"type": "integer", "minimum": 0, "maximum": 65535, "description": "Address."}},
            "steps": [{"op": "exchange",
                       "tx": [{"hex": "0103"}, {"arg": "address", "format": "u16be"}, {"hex": "0001"},
                              {"check": "crc16_modbus", "over_parts": [0, 3], "byteorder": "little"}],
                       "rx": {"mode": "up_to", "max_bytes": 64}, "timeout_ms": 1000, "capture": "reg",
                       "expect": {"prefix_hex": "010302", "reject_prefix_hex": ["0183"]}}],
            "outputs": {"value": {"from": "reg", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big",
                                  "signed": False, "unit": "1", "description": "Register value."}}},
    },
    "provenance": [],
}
model["provenance"] = [{"item": "operations." + name, "source": "experiment: written by hand from the Modbus specification"}
                       for name in model["operations"]]

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
(out / "model.json").write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8")
print("wrote", out / "model.json")

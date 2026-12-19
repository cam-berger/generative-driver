import json, sys
from interface_runtime.engine import execute, validate_model
from interface_runtime.behaviour import answer_of
from interface_runtime import qualify, behaviour
import sim

CRC = {"check": "crc16_modbus", "over_parts": [0, 3], "byteorder": "little"}
def req(fc):
    return [{"hex": "01" + fc}, {"arg": "address", "format": "u16be"}, {"arg": "value", "format": "u16be"}, CRC]
P = {"address": {"type": "integer", "minimum": 0, "maximum": 65535}, "value": {"type": "integer", "minimum": 0, "maximum": 65535}}
PR = {"address": {"type": "integer", "minimum": 0, "maximum": 65535}}
def rd():
    return [{"hex": "0103"}, {"arg": "address", "format": "u16be"}, {"hex": "0001"}, CRC]

model = {"schema": "interface-model/8", "device": {"name": "MB sim"}, "channel": {"type": "uart", "baudrate": 9600},
 "identity": {"operation": "identify"},
 "operations": {
  "identify": {"effect": "read", "parameters": {}, "steps": [
      {"op": "exchange", "tx": [{"hex": "010300000002c40b"}], "rx": {"mode": "exact", "length": 9}, "timeout_ms": 300,
       "capture": "id", "expect": {"prefix_hex": "0103041234"}}], "outputs": {"device_type": {"from": "id", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big", "signed": False}}},
  "write_fixed": {"effect": "write", "parameters": P, "steps": [
      {"op": "exchange", "tx": req("06"), "rx": {"mode": "exact", "length": 8}, "timeout_ms": 300,
       "expect": {"prefix_hex": "0106", "reject_prefix_hex": ["0186"]}}], "outputs": {}},
  "write_split": {"effect": "write", "parameters": P, "steps": [
      {"op": "exchange", "tx": req("06"), "rx": {"mode": "exact", "length": 5}, "timeout_ms": 300,
       "expect": {"prefix_hex": "0106", "reject_prefix_hex": ["0186"]}},
      {"op": "exchange", "tx": [], "rx": {"mode": "exact", "length": 3}, "timeout_ms": 300}], "outputs": {}},
  "read_frame": {"effect": "read", "parameters": PR, "steps": [
      {"op": "exchange", "tx": rd(), "rx": {"mode": "frame", "sync_hex": "0103", "length": {"offset": 2, "size": 1, "byteorder": "big", "add": 5},
        "max_bytes": 16, "check": {"algorithm": "crc16_modbus", "from": 0, "byteorder": "little"}}, "timeout_ms": 300, "capture": "r",
       "expect": {"prefix_hex": "010302", "reject_prefix_hex": ["0183"]}}],
      "outputs": {"value": {"from": "r", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big", "signed": False}}},
  "read_split": {"effect": "read", "parameters": PR, "steps": [
      {"op": "exchange", "tx": rd(), "rx": {"mode": "exact", "length": 5}, "timeout_ms": 300, "capture": "r",
       "expect": {"prefix_hex": "010302", "reject_prefix_hex": ["0183"]}},
      {"op": "exchange", "tx": [], "rx": {"mode": "exact", "length": 2}, "timeout_ms": 300}],
      "outputs": {"value": {"from": "r", "kind": "integer", "offset": 3, "size": 2, "byteorder": "big", "signed": False}}},
 },
 "provenance": [{"item": "operations." + n, "source": "simulated"} for n in ("identify", "write_fixed", "write_split", "read_frame", "read_split")]}

print("validate:", validate_model(model))
def run(op, params, chunk=0):
    r = execute(model, op, params, allow_effects=("write",), transport_factory=sim.factory(sim.modbus_slave, chunk))
    last = r["transcript"][-1]
    print(f"{op:12} {json.dumps(params):32} ok={r['ok']!s:5} answer={answer_of(r)!s:8} "
          f"err={(r.get('error') or {}).get('code')!s:16} last_rx={last.get('rx_hex')!s:18} outputs={r['outputs']}")
    return r
for op in ("write_fixed", "write_split"):
    run(op, {"address": 2, "value": 42}); run(op, {"address": 20, "value": 42})
for op in ("read_frame", "read_split"):
    run(op, {"address": 1}); run(op, {"address": 20})
print("-- fragmented 1 byte at a time --")
run("write_split", {"address": 2, "value": 42}, 1); run("write_split", {"address": 20, "value": 42}, 1)
json.dump(model, open("mb1_model.json", "w"))

import json
from interface_runtime.engine import execute, validate_model
from interface_runtime.behaviour import answer_of
from interface_runtime import qualify
import sim

def hexs(b): return b.hex()
def ex(tx, rx, **kw):
    return dict({"op": "exchange", "tx": tx, "rx": rx, "timeout_ms": 300}, **kw)
UNTIL = {"mode": "until", "delimiter_hex": "3e20", "max_bytes": 512}
LEVEL = {"level": {"type": "integer", "minimum": 0, "maximum": 100}}
ops = {
 # identity as the reference drivers do it: discard the echo by its known length, then read to the prompt
 "identify": {"effect": "read", "parameters": {}, "steps": [
     ex([{"text": "id\r"}], {"mode": "exact", "length": 4}, expect={"equals_hex": hexs(b"id\r\n")}),
     ex([], UNTIL, capture="id", expect={"first_line_prefix": "SH1 console"})],
     "outputs": {"banner": {"from": "id", "kind": "line_text", "line": 0}}},
 # A: completion-aware lines cannot end at a prompt that has no line end
 "stat_lines": {"effect": "read", "parameters": {}, "steps": [
     ex([{"text": "stat\r"}], {"mode": "lines", "max_bytes": 512, "end": {"line_prefix": "> "}}, capture="s",
        expect={"line_prefix_present": "level=", "reject_line_prefix": ["ERR"]})],
     "outputs": {"level": {"from": "s", "kind": "kv_number", "key": "level="}}},
 # B: read to the prompt, echo left in the capture
 "stat_until": {"effect": "read", "parameters": {}, "steps": [
     ex([{"text": "stat\r"}], UNTIL, capture="s", expect={"first_line_prefix": "level=", "reject_line_prefix": ["ERR"]})],
     "outputs": {"level": {"from": "s", "kind": "kv_number", "key": "level="}}},
 # C: the reference workaround
 "stat_split": {"effect": "read", "parameters": {}, "steps": [
     ex([{"text": "stat\r"}], {"mode": "exact", "length": 6}, expect={"equals_hex": hexs(b"stat\r\n")}),
     ex([], UNTIL, capture="s", expect={"first_line_prefix": "level=", "reject_line_prefix": ["ERR"]})],
     "outputs": {"level": {"from": "s", "kind": "kv_number", "key": "level="}}},
 # C with a parameter: the echo is 8 to 10 bytes, and `exact` takes one length
 "set_level_split": {"effect": "write", "parameters": LEVEL, "steps": [
     ex([{"text": "level "}, {"arg": "level", "format": "ascii"}, {"text": "\r"}], {"mode": "exact", "length": 9}),
     ex([], UNTIL, capture="a", expect={"first_line_prefix": "OK", "reject_line_prefix": ["ERR"]})], "outputs": {}},
 # the prompt bytes inside a reply: `until` ends at the first of them
 "quote_split": {"effect": "read", "parameters": {}, "steps": [
     ex([{"text": "quote\r"}], {"mode": "exact", "length": 7}),
     ex([], UNTIL, capture="q")], "outputs": {"text": {"from": "q", "kind": "utf8"}}},
}
model = {"schema": "interface-model/8", "device": {"name": "SH sim"}, "channel": {"type": "uart", "baudrate": 115200},
         "identity": {"operation": "identify"}, "operations": ops,
         "provenance": [{"item": "operations." + n, "source": "simulated"} for n in ops]}
print("validate:", validate_model(model))
json.dump(model, open("sh1_model.json", "w"))

def run(op, params=None, chunk=0):
    r = execute(model, op, params or {}, allow_effects=("write",), transport_factory=sim.factory(sim.shell, chunk))
    last = r["transcript"][-1]
    print(f"{op:16} {json.dumps(params or {}):14} ok={r['ok']!s:5} answer={answer_of(r)!s:8} "
          f"err={(r.get('error') or {}).get('code')!s:16} msg={(r.get('error') or {}).get('message', '')[:44]!s:44} "
          f"last_rx={bytes.fromhex(last.get('rx_hex', ''))!r:60} out={r['outputs']}")
    return r
run("identify"); run("stat_lines"); run("stat_until"); run("stat_split")
for level in (7, 42, 100):
    run("set_level_split", {"level": level})
run("quote_split")

print("\n-- the kit's qualifier on the workaround --")
replies = {"schema": "interface-replies/2", "operations": {
    "identify": {"steps": [{"hex": hexs(b"id\r\n")}, {"hex": hexs(b"SH1 console v2\r\n> ")}]},
    "stat_split": {"steps": [{"hex": hexs(b"stat\r\n")}, {"hex": hexs(b"level=40\r\n> ")}]}}}
print(qualify.summary(qualify.qualify(model, replies)))
one = {"schema": "interface-replies/2", "operations": {
    "identify": {"steps": [{"hex": hexs(b"id\r\nSH1 console v2\r\n> ")}, {"hex": "00"}]},
    "stat_split": {"steps": [{"hex": hexs(b"stat\r\nlevel=40\r\n> ")}, {"hex": "00"}]}}}
print("-- same, with the whole reply given to the step that transmits --")
print(qualify.summary(qualify.qualify(model, one)))
try:
    qualify.validate_replies(model, {"schema": "interface-replies/1", "operations": {"identify": {"steps": [["id"], ["SH1 console v2", "> "]]}}})
    case = qualify.run_case(model, {"schema": "interface-replies/1", "operations": {"identify": {"steps": [["id"], ["SH1 console v2", "> "]]}}}, "identify", {}, "CRLF", 0)
    print("-- prompt given as a reply line (interface-replies/1 ends every line with a newline) --")
    print({k: case[k] for k in ("engine_ok", "consumed", "error")})
except Exception as exc:
    print("replies/1:", type(exc).__name__, exc)

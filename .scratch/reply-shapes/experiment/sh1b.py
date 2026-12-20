import json
from interface_runtime.engine import execute
import sim
model = json.load(open("sh1_model.json"))
r = execute(model, "quote_split", {}, transport_factory=sim.factory(sim.shell))
print(r["ok"], repr(r["outputs"]["text"]))
print("device sent after the echo:", b"usage: quote <text> [n]\r\nprints text n times\r\n> ")

import json
from interface_runtime import qualify, behaviour
from interface_runtime.engine import execute
import sim
model = json.load(open("mb1_model.json"))
ident = {"steps": [{"hex": "010304123401023ed4"}]}
replies = {"schema": "interface-replies/2", "operations": {
  "identify": ident,
  "write_fixed": {"steps": [{"hex": "01060002002aa9d5"}], "parameters": {"address": 2, "value": 42}},
  "write_split": {"steps": [{"hex": "0106000200"}, {"hex": "2aa9d5"}], "parameters": {"address": 2, "value": 42}},
  "read_frame": {"steps": [{"hex": "01030201023815"}], "parameters": {"address": 1}},
  "read_split": {"steps": [{"hex": "0103020102"}, {"hex": "3815"}], "parameters": {"address": 1}}}}
rep = qualify.qualify(model, replies)
for name, op in rep["operations"].items():
    print(name, {k: op[k] for k in op if k in ("qualifies", "status", "guard_gaps", "positive_failures")} if isinstance(op, dict) else op)
print(json.dumps(qualify.summary(rep), indent=1)[:1500])

def row(i, answer, steps, params):
    return {"id": i, "when": {}, "answer": answer, "effect": [], "replies": {"parameters": params, "steps": steps},
            "evidence_refs": ["sim"], "description": "x"}
table = {"schema": "interface-behaviour/1", "operations": {
  "identify": {"rows": [row("identify.ok", "accepts", ident["steps"], {})]},
  "write_fixed": {"rows": [dict(row("wf.bad", "rejects", [{"hex": "018602c3a1"}], {"address": 20, "value": 42}), when={"input": [{"parameter": "address", "operator": "ge", "value": 20}]}),
                           row("wf.ok", "accepts", [{"hex": "01060002002aa9d5"}], {"address": 2, "value": 42})]},
  "write_split": {"rows": [dict(row("ws.bad", "rejects", [{"hex": "018602c3a1"}], {"address": 20, "value": 42}), when={"input": [{"parameter": "address", "operator": "ge", "value": 20}]}),
                           row("ws.ok", "accepts", [{"hex": "0106000200"}, {"hex": "2aa9d5"}], {"address": 2, "value": 42})]},
  "read_frame": {"rows": [dict(row("rf.bad", "rejects", [{"hex": "018302c0f1"}], {"address": 20}), when={"input": [{"parameter": "address", "operator": "ge", "value": 20}]}),
                          row("rf.ok", "accepts", [{"hex": "01030201023815"}], {"address": 1})]},
  "read_split": {"rows": [dict(row("rs.bad", "rejects", [{"hex": "018302c0f1"}], {"address": 20}), when={"input": [{"parameter": "address", "operator": "ge", "value": 20}]}),
                          row("rs.ok", "accepts", [{"hex": "0103020102"}, {"hex": "3815"}], {"address": 1})]}}}
chk = behaviour.behaviour_check(model, table)
print("behaviour ok:", chk["ok"])
for d in chk.get("defects", []):
    print(" defect:", d.get("row"), "|", d["what"][:230])
for r in chk.get("rows", []):
    print(" row", r.get("id"), "implemented:", r.get("implemented"))

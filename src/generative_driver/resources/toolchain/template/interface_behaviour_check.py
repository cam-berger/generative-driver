"""Relocatable offline behaviour-table checker: python3 behaviour_check.py [model_dir [behaviour.json]].

Drives the sealed runtime beside this file over `model.json` and `behaviour.json` without a device.
Writes `<model_dir>/behaviour_check/result.json` with the SHA-256 of both files and exits 0 only when
the table is valid, every row replays to its declared answer, and no operation prepends another task's command.
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / '_toolkit'))
from interface_runtime.behaviour import behaviour_check
from interface_runtime.evidence import read_json_hashed

if len(sys.argv) > 3:
    print('usage: python3 behaviour_check.py [model_dir [behaviour.json]]')
    raise SystemExit(2)
model_dir = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
table_path = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else model_dir / 'behaviour.json'
hashes = {}
try:
    model, hashes['model_sha256'] = read_json_hashed(model_dir / 'model.json', 1048576)
    table, hashes['behaviour_sha256'] = read_json_hashed(table_path, 4194304)
    report = behaviour_check(model, table)
except (OSError, ValueError, TypeError, KeyError) as exc:
    report = {'ok': False, 'defects': [{'where': 'behaviour.json', 'what': str(exc)}], 'rows': []}
report = {**report, **hashes}
output = model_dir / 'behaviour_check'
output.mkdir(exist_ok=True)
(output / 'result.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
print(json.dumps(report, allow_nan=False))
raise SystemExit(0 if report.get('ok') else 1)

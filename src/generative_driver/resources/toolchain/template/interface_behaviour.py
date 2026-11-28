"""Relocatable check of a behaviour table against its model; dependencies are sealed beside this file.

It reads `model.json` and `behaviour.json` from the folder named, prints the result and writes it to
`behaviour_check/result.json`: `ok`, `defects` and, for each listed row, whether the model implements it.
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent/'_toolkit'))
from interface_runtime.behaviour import behaviour_check
from interface_runtime.evidence import read_json

model_dir = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
try:
    model = read_json(model_dir/'model.json', 1048576)
except (OSError, ValueError, TypeError, KeyError) as exc:
    result = {'ok': False, 'defects': [{'where': 'model.json', 'what': str(exc)}], 'rows': []}
else:
    try:
        table = read_json(model_dir/'behaviour.json', 1048576)
    except FileNotFoundError:
        result = {'ok': False, 'defects': [{'where': 'behaviour.json', 'what': 'missing'}], 'rows': []}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result = {'ok': False, 'defects': [{'where': 'behaviour.json', 'what': str(exc)}], 'rows': []}
    else:
        result = behaviour_check(model, table)
output = model_dir/'behaviour_check'
output.mkdir(exist_ok=True)
(output/'result.json').write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
print(json.dumps(result, allow_nan=False))
raise SystemExit(0 if result['ok'] else 1)

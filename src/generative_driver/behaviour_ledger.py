"""Configurator-owned behaviour table checks, ledgers and change tracking.

Computes `configurator.behaviour`, `configurator.behaviour_changes` and probe-stage
`source: 'behaviour'` feedback from the configurator's own records
(`.scratch/pilot-20261127/spec.md`, ticket 02 parts B, C, E and F). A worker's report
never sets a ledger mark, and nothing in the ledger stops a run.
"""
import copy
import json
from pathlib import Path

from interface_runtime.behaviour import (
    behaviour_check,
    diff_tables,
    find_row,
    input_holds,
    read_answer,
    state_test_holds,
    values_equal,
)
from interface_runtime.evidence import read_json_hashed

from .integrity import IntegrityError, digest

TABLE_BYTES_LIMIT = 4 * 1024 * 1024
WRITE_UNCERTAIN_REASON = 'would leave a write uncertain'


def _configurator_notes(handoff):
    notes = (handoff.get('notes') or {}).get('inline') if isinstance(handoff, dict) else None
    cfg = notes.get('configurator') if isinstance(notes, dict) else None
    return cfg if isinstance(cfg, dict) else {}


def _artifact_file(handoff, name):
    """Return `(Path, sha256)` for artifact `name` in `handoff` (either direct file or inside a model dir)."""
    if not isinstance(handoff, dict):
        return None
    for artifact in handoff.get('artifacts') or ():
        path = Path(artifact['path'])
        sha = artifact.get('sha256')
        if path.is_file() and (path.name == name or path.name.endswith('-' + name)):
            return path, sha
        if path.is_dir() and (path / name).is_file():
            return path / name, None
    return None


def load_table_file(path, expected_sha=None):
    """Read and hash `path` as a JSON behaviour table, checking `expected_sha` when given."""
    table, actual_sha = read_json_hashed(path, TABLE_BYTES_LIMIT)
    if expected_sha is not None and actual_sha != expected_sha:
        raise IntegrityError('Accepted behaviour table bytes changed: ' + Path(path).name)
    return table, actual_sha


def find_assigned_table(accepted, model_dir=None):
    """Find and hash-verify the behaviour table for the current assigned model.

    Returns `(table, table_sha, model_sha, error)` where `table` is None if absent or unreadable.
    `model_sha` is the SHA-256 of the assigned `model.json` when `model_dir` is given.
    """
    model_sha = None
    original_sha = None
    if model_dir is not None:
        mdir = Path(model_dir)
        mfile = mdir / 'model.json'
        if mfile.is_file():
            model_sha = digest(mfile)
        adapt_file = mdir / 'adaptation.json'
        if adapt_file.is_file():
            try:
                original_sha = json.loads(adapt_file.read_text(encoding='utf-8')).get('original_model_sha256')
            except (OSError, ValueError):
                original_sha = None
        # Generic runs hand on a model directory that holds behaviour.json right beside model.json.
        local_table = mdir / 'behaviour.json'
        if local_table.is_file():
            try:
                table, tsha = load_table_file(local_table)
                return table, tsha, model_sha, None
            except IntegrityError:
                raise
            except (OSError, ValueError) as exc:
                return None, None, model_sha, f'unreadable behaviour.json: {exc}'

    # Supplied runs (and generic runs whose interpret handoff bound behaviour.json) locate it on the interpret handoff.
    target_sha = original_sha or model_sha
    for handoff in reversed(accepted or ()):
        if handoff.get('stage') != 'interpret':
            continue
        bound = _configurator_notes(handoff).get('behaviour_table')
        found_model = _artifact_file(handoff, 'model.json')
        handoff_model_sha = (bound.get('model_sha256') if isinstance(bound, dict) else None)
        if handoff_model_sha is None and found_model is not None:
            handoff_model_sha = found_model[1] or digest(found_model[0])
        if target_sha is not None and handoff_model_sha is not None and handoff_model_sha != target_sha:
            continue
        found = _artifact_file(handoff, 'behaviour.json')
        if found is None:
            return None, None, model_sha or handoff_model_sha, None
        expected_sha = bound.get('sha256') if isinstance(bound, dict) else found[1]
        try:
            table, tsha = load_table_file(found[0], expected_sha=expected_sha)
            return table, tsha, model_sha or handoff_model_sha, None
        except IntegrityError:
            raise
        except (OSError, ValueError) as exc:
            return None, None, model_sha or handoff_model_sha, f'unreadable behaviour.json: {exc}'
    return None, None, model_sha, None


def is_device_first(accepted, model_dir=None):
    """Whether the matching interpret handoff for `model_dir` ran in device-first mode (no firmware image)."""
    target_sha = None
    if model_dir is not None:
        mfile = Path(model_dir) / 'model.json'
        if mfile.is_file():
            target_sha = digest(mfile)
    for handoff in reversed(accepted or ()):
        if handoff.get('stage') != 'interpret':
            continue
        found_model = _artifact_file(handoff, 'model.json')
        if target_sha is not None and found_model is not None:
            handoff_sha = found_model[1] or digest(found_model[0])
            if handoff_sha != target_sha:
                continue
        interp = _configurator_notes(handoff).get('interpretation')
        return isinstance(interp, dict) and interp.get('mode') == 'device'
    return False


def find_previous_interpret_table(accepted):
    """Return the parsed behaviour table from the latest accepted `interpret` handoff, or None."""
    for handoff in reversed(accepted or ()):
        if handoff.get('stage') != 'interpret':
            continue
        found = _artifact_file(handoff, 'behaviour.json')
        if found is None:
            return None
        try:
            table, _ = load_table_file(found[0], expected_sha=found[1])
            return table if isinstance(table, dict) else None
        except (OSError, ValueError, IntegrityError):
            return None
    return None


def table_changes(previous, current):
    """Return `{added, removed, changed}` row id lists between `previous` and `current` tables."""
    return diff_tables(previous or {}, current or {})


def prior_behaviour_defects(accepted, previous_feedback=None):
    """Set of `(where, what)` pairs already raised as `source: 'behaviour'` in earlier feedback of this run."""
    seen = set()
    sources = []
    for handoff in accepted or ():
        diff = _configurator_notes(handoff).get('device_diff')
        if isinstance(diff, list):
            sources.extend(diff)
    if isinstance(previous_feedback, list):
        sources.extend(previous_feedback)
    for entry in sources:
        if isinstance(entry, dict) and entry.get('source') == 'behaviour':
            for defect in entry.get('defects') or ():
                if isinstance(defect, dict):
                    seen.add((defect.get('where'), defect.get('what')))
    return seen


def check_probe_behaviour(model, table, accepted, *, table_error=None, previous_feedback=None):
    """Run the pure behaviour check on probe's assigned model and table.

    Defects (or a missing/unreadable table) become one `{source: 'behaviour', defects}` entry the first time
    they appear in a run; a defect already in previous repair feedback becomes an open question instead.
    """
    prior = prior_behaviour_defects(accepted, previous_feedback)
    rows = []
    if table_error is not None:
        raw_defects = [{'where': 'behaviour.json', 'what': table_error}]
    elif table is None:
        raw_defects = [{'where': 'behaviour.json', 'what': 'missing behaviour.json'}]
    else:
        checked = behaviour_check(model, table)
        raw_defects = list(checked['defects'])
        rows = list(checked['rows'])
    fresh, repeated = [], []
    for defect in raw_defects:
        key = (defect.get('where'), defect.get('what'))
        (repeated if key in prior else fresh).append(defect)
    device_diff = [{'source': 'behaviour', 'defects': fresh}] if fresh else []
    open_questions = [
        f'Behaviour defect remained after repair ({d.get("where")}): {d.get("what")}'
        for d in repeated
    ]
    check = {
        'name': 'behaviour_table',
        'passed': not raw_defects,
        **({'defects': raw_defects} if raw_defects else {}),
        **({'reason': 'Missing behaviour.json'} if table is None and table_error is None else {}),
    }
    return {'check': check, 'device_diff': device_diff, 'open_questions': open_questions, 'rows': rows}


def _prior_ledger(accepted, model_sha, table_sha):
    """Latest ledger in `accepted` matching both `model_sha` and `table_sha`, or None."""
    if not model_sha or not table_sha:
        return None
    for handoff in reversed(accepted or ()):
        ledger = _configurator_notes(handoff).get('behaviour')
        if (isinstance(ledger, dict) and ledger.get('model_sha256') == model_sha
                and isinstance(ledger.get('table'), dict) and ledger['table'].get('sha256') == table_sha):
            return ledger
    return None


def _counts(rows):
    return {
        'listed': len(rows),
        'implemented': sum(1 for r in rows if r.get('implemented') is True),
        'agreed': sum(1 for r in rows if r.get('checked') == 'agreed'),
        'differed': sum(1 for r in rows if r.get('checked') == 'differed'),
        'not_tested': sum(1 for r in rows if r.get('checked') in ('not_tested', 'condition_not_met')),
    }


def compute_ledger(model, table, *, model_sha, table_sha, events, assignment, accepted, checked_rows=None):
    """Compute `configurator.behaviour` for `model` and `table` from the configurator's own records."""
    if checked_rows is None:
        checked_rows = behaviour_check(model, table)['rows']
    prior = _prior_ledger(accepted, model_sha, table_sha)
    prior_by_id = {r['id']: r for r in prior.get('rows', []) if isinstance(r, dict) and 'id' in r} if prior else {}
    ops = model.get('operations') if isinstance(model, dict) else {}

    rows = []
    by_id = {}
    for item in checked_rows:
        rid = item['id']
        op_name = item['operation']
        answer = item['answer']
        entry = {
            'id': rid,
            'operation': op_name,
            'answer': answer,
            'implemented': bool(item.get('implemented')),
            'checked': 'not_tested',
        }
        effect = (ops.get(op_name) or {}).get('effect') if isinstance(ops, dict) else None
        if effect in ('write', 'actuate') and answer in ('rejects', 'silent'):
            entry['reason'] = WRITE_UNCERTAIN_REASON
        prev = prior_by_id.get(rid)
        if prev is not None:
            for key in ('checked', 'condition', 'evidence_kind', 'dispatches', 'reason'):
                if key in prev:
                    entry[key] = copy.deepcopy(prev[key])
        rows.append(entry)
        by_id[rid] = entry

    assigned_shas = set((assignment.get('inputs') or {}).values()) if isinstance(assignment, dict) else set()
    for event in events or ():
        if not isinstance(event, dict) or event.get('name') not in ('probe_run', 'interface_execute'):
            continue
        model_arg_sha = (event.get('argument_sha256') or {}).get('model_dir')
        if assigned_shas and model_arg_sha not in assigned_shas:
            continue
        result = event.get('result') if isinstance(event.get('result'), dict) else {}
        if result.get('evidence_kind', 'live') != 'live':
            continue
        row_info = result.get('row') if isinstance(result.get('row'), dict) else None
        row_id = row_info.get('id') if row_info else (event.get('arguments') or {}).get('row')
        if not isinstance(row_id, str) or row_id not in by_id:
            continue
        entry = by_id[row_id]
        dispatch_id = event.get('dispatch_id')
        error = result.get('error') if isinstance(result.get('error'), dict) else {}
        if error.get('code') == 'condition_not_met' or (row_info and row_info.get('mark') == 'condition_not_met'):
            if dispatch_id is not None:
                entry.setdefault('dispatches', [])
                if str(dispatch_id) not in entry['dispatches']:
                    entry['dispatches'].append(str(dispatch_id))
            if entry['checked'] != 'differed':
                entry['checked'] = 'condition_not_met'
            continue
        if not event.get('connected'):
            continue
        mark = row_info.get('mark') if row_info else None
        condition = row_info.get('condition') if row_info else None
        if mark is None:
            # Fallback for recorded events without gateway row metadata.
            op_name = entry['operation']
            sample = result
            if event.get('name') == 'probe_run' and isinstance(result.get('results'), list) and result['results']:
                sample = result['results'][-1]
            actual = read_answer(op_name, sample)
            if actual is None:
                if sample.get('ok') is False and sample.get('transport_open_attempted') is True:
                    mark = 'differed'
                else:
                    continue
            else:
                mark = 'agreed' if actual == entry['answer'] else 'differed'
            _, row_def = find_row(table, row_id)
            condition = 'not_observed' if (row_def and (row_def.get('when') or {}).get('unobservable')) else 'met'
        if mark not in ('agreed', 'differed'):
            continue
        if dispatch_id is not None:
            entry.setdefault('dispatches', [])
            if str(dispatch_id) not in entry['dispatches']:
                entry['dispatches'].append(str(dispatch_id))
        entry['evidence_kind'] = 'live'
        if condition in ('met', 'not_observed'):
            entry['condition'] = condition
        if entry['checked'] != 'differed':
            entry['checked'] = mark
        entry.pop('reason', None)

    return {
        'table': {'name': 'behaviour.json', 'sha256': table_sha},
        'model_sha256': model_sha,
        'rows': rows,
        'counts': _counts(rows),
    }


def _expected_table_sha(accepted, model_dir, model_sha):
    """Resolve `(resolved, table_sha)` for `model_dir` so `carry_ledger` matches both model and table digests."""
    original_sha = None
    if model_dir is not None:
        mdir = Path(model_dir)
        local_table = mdir / 'behaviour.json'
        if local_table.is_file():
            return True, digest(local_table)
        adapt_file = mdir / 'adaptation.json'
        if adapt_file.is_file():
            try:
                original_sha = json.loads(adapt_file.read_text(encoding='utf-8')).get('original_model_sha256')
            except (OSError, ValueError):
                original_sha = None
    if original_sha is None and model_sha is not None:
        for handoff in reversed(accepted or ()):
            if handoff.get('stage') not in ('probe', 'ground'):
                continue
            found_model = _artifact_file(handoff, 'model.json')
            if found_model is None:
                continue
            h_model_sha = found_model[1] or digest(found_model[0])
            if h_model_sha != model_sha:
                continue
            found_adapt = _artifact_file(handoff, 'adaptation.json')
            if found_adapt is not None:
                try:
                    original_sha = json.loads(found_adapt[0].read_text(encoding='utf-8')).get('original_model_sha256')
                except (OSError, ValueError):
                    original_sha = None
            break
    target_sha = original_sha or model_sha
    for handoff in reversed(accepted or ()):
        if handoff.get('stage') != 'interpret':
            continue
        bound = _configurator_notes(handoff).get('behaviour_table')
        found_model = _artifact_file(handoff, 'model.json')
        handoff_model_sha = bound.get('model_sha256') if isinstance(bound, dict) else None
        if handoff_model_sha is None and found_model is not None:
            handoff_model_sha = found_model[1] or digest(found_model[0])
        if target_sha is not None and handoff_model_sha is not None and handoff_model_sha != target_sha:
            continue
        found = _artifact_file(handoff, 'behaviour.json')
        if found is None:
            return True, None
        expected_sha = bound.get('sha256') if isinstance(bound, dict) else found[1]
        return True, expected_sha or digest(found[0])
    return False, None


def carry_ledger(accepted, model_dir=None):
    """Carry the latest matching ledger onto `emit` when both model and behaviour table digests match."""
    model_sha = None
    if model_dir is not None:
        mfile = Path(model_dir) / 'model.json'
        if mfile.is_file():
            model_sha = digest(mfile)
    resolved, expected_table_sha = _expected_table_sha(accepted, model_dir, model_sha)
    if resolved and expected_table_sha is None:
        return None
    for handoff in reversed(accepted or ()):
        if handoff.get('stage') not in ('probe', 'ground', 'emit'):
            continue
        ledger = _configurator_notes(handoff).get('behaviour')
        if not isinstance(ledger, dict):
            continue
        if model_sha is not None and ledger.get('model_sha256') != model_sha:
            continue
        if expected_table_sha is not None:
            table_info = ledger.get('table')
            if not isinstance(table_info, dict) or table_info.get('sha256') != expected_table_sha:
                continue
        return copy.deepcopy(ledger)
    return None


def status_counts(accepted):
    """Ledger counts for run status: emit's ledger when present, else the latest ledger, else None."""
    for stage_filter in (('emit',), ('ground', 'probe')):
        for handoff in reversed(accepted or ()):
            if handoff.get('stage') not in stage_filter:
                continue
            ledger = _configurator_notes(handoff).get('behaviour')
            if isinstance(ledger, dict) and isinstance(ledger.get('counts'), dict):
                return copy.deepcopy(ledger['counts'])
    return None


def not_tested_questions(ledger):
    """Open questions for rows left `not_tested` or `condition_not_met` in `ledger`."""
    if not isinstance(ledger, dict):
        return []
    out = []
    for row in ledger.get('rows') or ():
        if not isinstance(row, dict):
            continue
        if row.get('checked') in ('not_tested', 'condition_not_met'):
            suffix = f': {row["reason"]}' if row.get('reason') else ''
            out.append(f'Behaviour row {row["id"]} ({row["operation"]}, {row["answer"]}) was not tested on the device{suffix}')
    return out


def prior_device_answers(accepted):
    """Collect recorded `configurator.device_answers` from prior probe/ground handoffs as repair context."""
    found = []
    for handoff in accepted or ():
        if handoff.get('stage') not in ('probe', 'ground'):
            continue
        answers = _configurator_notes(handoff).get('device_answers')
        if isinstance(answers, list):
            found.extend(answers)
    return found


def evaluate_row_condition(table, operation, row_id, parameters, run_observation):
    """Evaluate `operation`'s rows in order before sending a live call that names `row_id`.

    `run_observation(obs)` runs one precondition-free read observation afresh and returns the
    `interface_execute` result dict. Returns `{status: 'ready', condition, false_rows, readings}` or
    `{status: 'condition_not_met', holding_row, readings, reason}`.
    """
    rows = ((table.get('operations') or {}).get(operation) or {}).get('rows') or []
    obs_cache = {}
    recorded_keys = set()
    readings = []

    def read_obs(obs):
        key = (obs['operation'], json.dumps(obs.get('parameters') or {}, sort_keys=True))
        if key not in obs_cache:
            obs_cache[key] = run_observation(obs)
        res = obs_cache[key]
        out_name = obs['output']
        ok = isinstance(res, dict) and res.get('ok') is True and out_name in (res.get('outputs') or {})
        rec_key = (key, out_name)
        if rec_key not in recorded_keys:
            recorded_keys.add(rec_key)
            entry = {
                'operation': obs['operation'],
                'parameters': copy.deepcopy(obs.get('parameters') or {}),
                'output': out_name,
                'ok': ok,
            }
            if ok:
                entry['value'] = res['outputs'][out_name]
            else:
                err = res.get('error') if isinstance(res, dict) else res
                entry['error'] = err.get('message') if isinstance(err, dict) else str(err)
            readings.append(entry)
        return ok, (res['outputs'][out_name] if ok else None)

    def check_row(row):
        """Return `'holds'`, `'unobservable'`, `'false'`, or `'error'`."""
        if not input_holds(row, parameters):
            return 'false'
        when = row.get('when') or {}
        for test in when.get('state') or ():
            ok, actual = read_obs(test['observation'])
            if not ok:
                return 'error'
            if not state_test_holds(test['operator'], actual, test['expected']):
                return 'false'
        return 'unobservable' if when.get('unobservable') else 'holds'

    false_rows = []
    passed_unobservable = []
    for idx, row in enumerate(rows):
        rid = row['id']
        verdict = check_row(row)
        if verdict == 'error':
            return {
                'status': 'condition_not_met',
                'holding_row': None,
                'readings': readings,
                'reason': f'Could not read state observation while checking row {rid}',
            }
        if rid == row_id:
            if verdict == 'false':
                false_rows.append(rid)
                holding = None
                for later in rows[idx + 1:]:
                    later_verdict = check_row(later)
                    if later_verdict == 'holds':
                        holding = later['id']
                        break
                    if later_verdict == 'false':
                        false_rows.append(later['id'])
                reason = (f'Row {row_id} condition did not hold; row {holding} holds instead'
                          if holding else f'Row {row_id} condition did not hold')
                return {
                    'status': 'condition_not_met',
                    'holding_row': holding,
                    'readings': readings,
                    'reason': reason,
                }
            condition = 'not_observed' if (verdict == 'unobservable' or passed_unobservable) else 'met'
            return {
                'status': 'ready',
                'condition': condition,
                'false_rows': sorted(false_rows),
                'readings': readings,
            }
        if verdict == 'holds':
            return {
                'status': 'condition_not_met',
                'holding_row': rid,
                'readings': readings,
                'reason': f'Earlier row {rid} holds instead of {row_id}',
            }
        if verdict == 'false':
            false_rows.append(rid)
        else:
            passed_unobservable.append(rid)
    return {
        'status': 'condition_not_met',
        'holding_row': None,
        'readings': readings,
        'reason': f'Row {row_id} was not found in operation {operation}',
    }


def evaluate_row_effects(row_def, parameters, run_observation):
    """Run each `effect` observation of `row_def` afresh and return `(results, status)`.

    `status` is `'agreed'` when every observation succeeded and matched `becomes`, `'differed'` when any
    observation succeeded with a different value, and `'inconclusive'` when no observation contradicted `becomes`
    but at least one readback failed or was unavailable.
    """
    effects = row_def.get('effect') or ()
    if not effects:
        return [], 'agreed'
    obs_cache = {}
    results = []
    any_mismatch = False
    any_unavailable = False
    params = parameters or {}
    for eff in effects:
        obs = eff['observation']
        becomes = eff['becomes']
        expected = becomes['value'] if 'value' in becomes else params.get(becomes['parameter'])
        key = (obs['operation'], json.dumps(obs.get('parameters') or {}, sort_keys=True))
        if key not in obs_cache:
            obs_cache[key] = run_observation(obs)
        res = obs_cache[key]
        out_name = obs['output']
        ok = isinstance(res, dict) and res.get('ok') is True and out_name in (res.get('outputs') or {})
        if ok:
            actual = res['outputs'][out_name]
            matched = values_equal(actual, expected)
            results.append({'observation': copy.deepcopy(obs), 'expected': expected,
                            'actual': actual, 'matched': matched})
            if not matched:
                any_mismatch = True
        else:
            err = res.get('error') if isinstance(res, dict) else res
            msg = err.get('message') if isinstance(err, dict) else str(err)
            any_unavailable = True
            results.append({'observation': copy.deepcopy(obs), 'expected': expected,
                            'actual': None, 'matched': None, 'error': msg})
    status = 'differed' if any_mismatch else ('inconclusive' if any_unavailable else 'agreed')
    return results, status

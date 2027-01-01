"""What the tool calls of a stage show about the device and the model, read from the configurator's own record of them.

The configurator records each tool call with the hashes of the model and the probe record it was given and of the files
it wrote (`dispatch_record`). From that record alone come the probe records a stage hands on, the answers the model's
behaviour table predicts, the marks of its ledger and the differences that send a model back to interpretation. A
worker's report is never asked, and no difference is a verdict on the driver (split-configurator, in
`.scratch/resolved.md`)."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from . import dispatch_outcome, handoffs
from .integrity import digest
from .supplied._files import accepted_artifact


def model_json(path):
    """A model.json read as the runtime reads it, with its strict bounded reader: the configurator judges the bytes the
    runtime executes. It accepts a byte-order mark or UTF-16 as the runtime does, and raises ValueError for a duplicate
    key, a non-finite constant or the size bound, RecursionError for nesting and OSError when it cannot read."""
    from interface_runtime.evidence import read_json_hashed
    return read_json_hashed(path, 1048576)[0]


EVIDENCE_ARGUMENTS = ('model_dir', 'probe', 'probe_json', 'replay', 'package_dir')


def argument_digests(arguments):
    """The content of each evidence path a tool is given, hashed by the configurator before dispatch; None when
    unreadable. Later checks use these, never the worker's word, for which model and record a tool used."""
    digests = {}
    for key in EVIDENCE_ARGUMENTS:
        if isinstance(arguments.get(key), str):
            try:
                digests[key] = digest(arguments[key])
            except (OSError, ValueError):
                digests[key] = None
    return digests


def ran_assigned_model(event, assignment):
    """Whether a tool ran the assigned model: the model_dir bytes the configurator hashed before dispatch are an
    input of this assignment. A model the worker wrote in its workspace is not."""
    sha = (event.get('argument_sha256') or {}).get('model_dir')
    return sha is not None and sha in set((assignment.get('inputs') or {}).values())


def result_of(event):
    return event.get('result') if isinstance(event.get('result'), dict) else {}


def _listed(results):
    return [r for r in results if isinstance(r, dict)] if isinstance(results, list) else []


def substituted(value, replacements):
    """`value` with every (old, new) substring replaced, in order, in each string it holds."""
    if isinstance(value, str):
        for old, new in replacements:
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [substituted(item, replacements) for item in value]
    return {key: substituted(item, replacements) for key, item in value.items()} if isinstance(value, dict) else value


def _probe_records(events):
    """The probe records one assignment's runs leave to hand on, from the configurator's own record of its tools.

    For each record path only the last call that wrote it counts, against the hash the configurator recorded
    when that call returned: a call that writes a path an earlier one wrote replaces the earlier record.
    That record is kept when the call answered on the owned connection, whatever model it ran; the handoff's notes
    bind each record to the digest of the model that wrote it (`record_writers`). Of the records interface_execute
    leaves, one for each call, only the newest of each operation of a model is kept, so that many calls do not become
    many inputs. Returns ({path: (sha256, event)}, oldest first, and the dispatch ids of the runs whose record a later
    run replaced)."""
    last, superseded = {}, []
    for event in events:
        probe = result_of(event).get('probe')
        if event.get('name') not in dispatch_outcome.RECORDING_TOOLS or not isinstance(probe, str):
            continue
        path = str(Path(probe).resolve())
        sha = (event.get('artifacts') or {}).get(path)
        if sha is None:
            continue
        if path in last:
            superseded.append(last.pop(path)[1].get('dispatch_id'))
        last[path] = (sha, event)
    kept = {path: (sha, event) for path, (sha, event) in last.items() if event.get('connected') is True
            and dispatch_outcome.read(event.get('name'), event.get('result')).answered}
    of = lambda event: ((event.get('argument_sha256') or {}).get('model_dir'), result_of(event).get('operation'))
    newest = {of(event): path for path, (_, event) in kept.items() if event['name'] == 'interface_execute'}
    return {path: (sha, event) for path, (sha, event) in kept.items()
            if event['name'] != 'interface_execute' or newest[of(event)] == path}, superseded


def record_writers(accepted):
    """{record sha256: digests of the models whose runs wrote it}, from the `records` the configurator bound in the
    notes of accepted handoffs. A handoff without them binds nothing."""
    writers = {}
    for handoff in accepted:
        notes = (handoff.get('notes') or {}).get('inline')
        configurator = notes.get('configurator') if isinstance(notes, dict) else None
        for record in (configurator.get('records') if isinstance(configurator, dict) else None) or []:
            if isinstance(record, dict) and isinstance(record.get('sha256'), str):
                writers.setdefault(record['sha256'], set()).add(record.get('model_sha256'))
    return writers


def _table_reading(result):
    """How the assigned model's behaviour table reads one device call, from the `row` or `predicted` its tool result
    holds (`interface_runtime.behaviour`): `('differed', row)` when the call named a row and the device did
    otherwise; `('answer', {answer, rows})` when the device answered as rows of the table say (the named row agreed,
    or it refuses as the device did and no read shows whether something changed, or rows give the answer of a call
    that named none or whose row was passed as not observed); else `(None, None)`: the table says nothing about the
    call."""
    row, predicted = result.get('row'), result.get('predicted')
    if isinstance(row, dict):
        if row.get('mark') == 'differed':
            return 'differed', row
        refused = row.get('answer') == 'rejects' and 'predicted_by' not in row
        rows = [row.get('id')] if row.get('mark') == 'agreed' or refused else row.get('predicted_by')
    else:
        row, rows = predicted, predicted.get('rows') if isinstance(predicted, dict) else None
    if isinstance(rows, list) and rows:
        return 'answer', {'answer': row.get('answer'), 'rows': rows}
    return None, None


def _live_run(event, assignment):
    """A probe_run or interface_execute of the assigned model on the device connection the configurator supplied."""
    return (event.get('name') in ('probe_run', 'interface_execute') and event.get('connected') is True
            and result_of(event).get('evidence_kind', 'live') == 'live' and ran_assigned_model(event, assignment))


def ran_assigned(event, assignment):
    """Whether a tool ran what the assignment was given: its model (`ran_assigned_model`) or, in fresh reuse, its
    package."""
    sha = (event.get('argument_sha256') or {}).get('package_dir')
    return (ran_assigned_model(event, assignment)
            or sha is not None and sha in set((assignment.get('inputs') or {}).values()))


def last_runs(events, assignment):
    """{operation: whether it worked} for each operation that the live calls among `events` ran on the device through
    the model or the package `assignment` was given, by its newest run. A run worked when it succeeded or the device
    gave an answer the model's behaviour table predicts. One that a host or operator fault ended says nothing, and
    neither does one refused before the device was contacted."""
    runs = {}
    for event in events:
        result = result_of(event)
        if (event.get('connected') is not True or result.get('evidence_kind', 'live') != 'live'
                or not ran_assigned(event, assignment)):
            continue
        operation = next((run['operation'] for run in [result, *_listed(result.get('results'))]
                          if run.get('operation')), None)
        outcome = ('succeeded' if _table_reading(result)[0] == 'answer' else
                   dispatch_outcome.read(event.get('name'), result).outcome)
        if operation is not None and outcome in ('succeeded', 'failed'):
            runs[operation] = outcome == 'succeeded'
    return runs


def _device_answers(events, assignment):
    """The rejections and silences of one assignment that the assigned model's behaviour table predicts: the
    device's answers, not differences from the model. Each is `{source, dispatch_id, operation, answer, rows}`, with
    the `probe` record the answer was written into when that record is handed on. From the configurator's own record
    of live calls of the assigned model, read as `_table_reading` reads them."""
    kept, _ = _probe_records(events)
    named = {sha: Path(path).name for path, (sha, _) in kept.items()}
    answers = []
    for event in events:
        result = result_of(event)
        reading, told = _table_reading(result) if _live_run(event, assignment) and not event.get('ok') else (None, None)
        if reading != 'answer' or told['answer'] not in ('rejects', 'silent'):
            continue
        failed = _listed(result.get('results')) if event['name'] == 'probe_run' else [result]
        probe = result.get('probe')
        sha = (event.get('artifacts') or {}).get(str(Path(probe).resolve())) if isinstance(probe, str) else None
        answers.append({'source': event['name'], 'dispatch_id': event.get('dispatch_id'),
                        'operation': next((r.get('operation') for r in reversed(failed)), None), **told,
                        **({'probe': {'name': named[sha], 'sha256': sha}} if sha in named else {})})
    return answers


def _answer_records(accepted):
    """The digests of the probe records that hold a predicted answer, from the `device_answers` the configurator
    listed in the notes of accepted handoffs: comparing such a record with its model is no difference."""
    records = set()
    for handoff in accepted:
        notes = (handoff.get('notes') or {}).get('inline')
        configurator = notes.get('configurator') if isinstance(notes, dict) else None
        for answer in (configurator.get('device_answers') if isinstance(configurator, dict) else None) or []:
            probe = answer.get('probe') if isinstance(answer, dict) else None
            if isinstance(probe, dict) and isinstance(probe.get('sha256'), str):
                records.add(probe['sha256'])
    return records


def _latest_ledger(accepted):
    """The behaviour ledger of the latest accepted handoff that has one, or None."""
    return next((ledger for ledger in (handoffs.configurator_notes(h).get('behaviour') for h in reversed(accepted))
                 if isinstance(ledger, dict)), None)


def _sha(path):
    """The digest of a file's bytes, or None when it cannot be read."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def accepted_table(accepted, model_sha256):
    """The behaviour table that the run accepted with the model whose `model.json` has this digest, or None: a package
    holds its model and no table. The latest handoff that holds both counts, in one folder or as two files, and a
    table that is no longer what the run accepted does not."""
    from interface_runtime.evidence import read_json_hashed
    for handoff in reversed(accepted):
        if accepted_artifact(handoff, 'model.json', model_sha256) is not None:
            found = accepted_artifact(handoff, 'behaviour.json')
        else:
            found = next(((Path(artifact['path']), artifact['sha256']) for artifact in handoff.get('artifacts', [])
                          if _sha(Path(artifact['path']) / 'model.json') == model_sha256
                          and (Path(artifact['path']) / 'behaviour.json').is_file()), None)
        if found is not None:
            path, expected = found
            file = path / 'behaviour.json' if path.is_dir() else path
            try:
                table, sha = read_json_hashed(file, 1048576)
                return table if digest(path, {file: sha}) == expected else None
            except (OSError, ValueError, RecursionError):
                return None
    return None


def emitted_ledger(accepted, inputs):
    """The ledger an emit handoff carries: the latest accepted one that names the model and the behaviour table
    among emit's `inputs`, by the digests of their bytes, or None. Emit may be given an earlier model than the
    latest (`stage_preparation`), and a ledger describes one model and one table."""
    given = {(_sha(Path(raw) / 'model.json'), _sha(Path(raw) / 'behaviour.json')) for raw in inputs}
    given = {pair for pair in given if None not in pair}
    for handoff in reversed(accepted):
        ledger = handoffs.configurator_notes(handoff).get('behaviour')
        table = ledger.get('table') if isinstance(ledger, dict) else None
        if isinstance(table, dict) and (ledger.get('model_sha256'), table.get('sha256')) in given:
            return ledger
    return None


def marked(ledger, events, assignment, accepted):
    """`ledger`, started from its model's offline check, with the configurator's marks: those of the latest accepted
    handoff's ledger when it names the same model and table, then those of these `events`' live calls of the assigned
    model that named a row."""
    from . import behaviour_ledger
    behaviour_ledger.carry(ledger, _latest_ledger(accepted))
    for event in events:
        report = result_of(event).get('row')
        if _live_run(event, assignment) and isinstance(report, dict):
            behaviour_ledger.mark(ledger, event.get('dispatch_id'), report)
    return ledger


def _table_of(folder):
    """The behaviour table beside a model, read with the runtime's strict bounded reader; None when the folder has
    none that can be read."""
    try:
        return model_json(Path(folder) / 'behaviour.json')
    except (OSError, ValueError, RecursionError):
        return None


def _behaviour(stage, assignment, events, accepted, tables):
    """What the behaviour table of the assigned model adds to a probe or ground stage (pilot ticket 02, parts C, E
    and F), from the configurator's own records. `tables` maps the assigned model's path to its behaviour_check
    result. Returns `(check, diff entry, notes)`, each None or empty when the stage was assigned no valid model.

    - The check, as a stage check, and its defects as one `behaviour` entry of the device diff: a defect, or a
      missing table, starts a repair. Each defect is raised once per run: one an earlier handoff's diff already
      held is an open question instead, so a table that stays wrong never spends a second repair.
    - The ledger (`behaviour_ledger`), started from the latest handoff's marks when it names the same model and
      table, with the marks of this stage's device calls that named a row. Rows left untested are an open question.
    - `behaviour_changes`, at the probe of a repaired model: the rows added, removed, changed and moved against the
      table of the interpretation before.
    - `device_answers`: the rejections and silences the table predicts (`_device_answers`).
    Nothing here stops a run."""
    from . import behaviour_ledger
    raw = next(iter(tables), None)
    if raw is None:
        return None, None, {}
    check = tables[raw]
    defects = [d for d in check.get('defects') or [] if isinstance(d, dict)]
    raised = [d for h in accepted for entry in handoffs.configurator_notes(h).get('device_diff') or []
              if isinstance(entry, dict) and entry.get('source') == 'behaviour' for d in entry.get('defects') or []]
    new, old = [d for d in defects if d not in raised], [d for d in defects if d in raised]
    entry = {'source': 'behaviour', 'model': {'name': Path(raw).name, 'sha256': assignment['inputs'][raw]},
             'defects': new} if new else None
    questions = ['The behaviour table still has a defect an earlier repair was given: ' + str(d.get('where')) + ': '
                 + str(d.get('what')) for d in old[:5]]
    if len(old) > 5:
        questions.append(f'The behaviour table still has {len(old) - 5} more defects an earlier repair was given')
    notes = {}
    ledger = behaviour_ledger.start(check)
    if ledger is not None:
        notes['behaviour'] = marked(ledger, events, assignment, accepted)
        if behaviour_ledger.untested(ledger):
            questions.append(behaviour_ledger.untested(ledger))
    interpreted = [h for h in accepted if h['stage'] == 'interpret']
    if stage == 'probe' and assignment.get('revision') and len(interpreted) > 1:
        before = next((a['path'] for a in interpreted[-2].get('artifacts', [])
                       if (Path(a['path']) / 'model.json').is_file()), None)
        notes['behaviour_changes'] = behaviour_ledger.changes(_table_of(before) if before else None, _table_of(raw))
    answers = _device_answers(events, assignment)
    if answers:
        notes['device_answers'] = answers
    if questions:
        notes['questions'] = questions
    return ({'name': 'behaviour_table', 'passed': check.get('ok') is True, **({'defects': defects} if defects else {}),
             **({'reason': 'Check did not run: ' + str(check['error'])} if check.get('error') else {})}, entry, notes)


def _device_diff(events, assignment, contracts=None, writers=None, answers=None):
    """What the assigned model got wrong, from the configurator's own record of one assignment: its validation of the
    assigned model and the tool results it observed on the device connection it supplied.

    - a `model_contract` entry: the configurator's own validation of an assigned model (`contracts` maps the input's
      path to its model_validate result) found defects. The runtime refuses such a model before any transport opens,
      so the entry is the configurator's finding about the model, never that the device did anything.
    - a probe_run or interface_execute failure of the assigned model that the runtime attributes to the model after
      the transport opened;
    - probe_diff defects over a probe record that such a run of the assigned model wrote, or that an earlier stage
      handed on when the assigned model wrote it (`writers` maps a record's digest to the digests of the models that
      wrote it, as the earlier stage's notes bound them).
    Where the assigned model has a behaviour table the tool results say how it reads each call (`_table_reading`):
    - a call that named a row and that the device answered otherwise is a difference naming the row, whether the call
      failed or succeeded;
    - a rejection or silence the table predicts is the device's answer (`_device_answers`), never a difference, and
      neither is a probe_diff over the record it was written into (`answers` holds the digests of such records that
      earlier stages handed on);
    - a write that the device refused and carried out all the same is a difference that holds the readings which show
      it (`interface_runtime.behaviour.WriteCheck`), whatever row the call named.
    Replays and records the worker supplied, other models and their records, and operator and host faults are not
    the model contradicted. Records are named by content, and only records that are handed on: an input of
    this assignment, or a record this stage hands on (a record a later run replaced is not named). Never a worker
    claim, never truth."""
    from interface_runtime.faults import classify_failure
    paths = assignment.get('inputs') or {}
    inputs = set(paths.values())
    assigned = lambda event: ran_assigned_model(event, assignment)
    def live(event):
        return (event.get('connected') is True and result_of(event).get('evidence_kind', 'live') == 'live'
                and assigned(event))
    def opened(results):
        failed = [r for r in _listed(results) if r.get('ok') is False]
        return bool(failed) and all(r.get('transport_open_attempted') is True for r in failed)
    def record_of(event):
        probe = result_of(event).get('probe')
        return (event.get('artifacts') or {}).get(str(Path(probe).resolve())) if isinstance(probe, str) else None
    kept, _ = _probe_records(events)
    # Records the diff may name: those handed on to this assignment and those this stage hands on.
    named = {sha: Path(path).name for path, sha in paths.items()}
    named.update({sha: Path(path).name for path, (sha, _) in kept.items()})
    # Records a probe_diff may compare: those handed on that the assigned model wrote, and those the assigned model's
    # runs wrote here as the device answered. A record of another model says what the device did for that model.
    handed = {sha for sha in inputs if inputs & (writers or {}).get(sha, set())}
    compared = handed | {record_of(event) for event in events
                         if live(event) and dispatch_outcome.read(event.get('name'), event.get('result')).answered}
    # A record that holds an answer the behaviour table predicts shows the device, not a defect of the model.
    answered = lambda event: (not event.get('ok') and _live_run(event, assignment)
                              and _table_reading(result_of(event))[0] == 'answer')
    compared -= set(answers or ()) | {record_of(event) for event in events if answered(event)}
    probes = [result_of(event)['probe'] for event in events if event.get('name') in dispatch_outcome.RECORDING_TOOLS
              and isinstance(result_of(event).get('probe'), str)]
    replacements = sorted(((path, Path(path).name) for path in [*paths, *probes]), key=lambda item: -len(item[0]))
    if assignment.get('workspace'):
        replacements.append((str(assignment['workspace']), '<' + str(assignment.get('stage')) + ' workspace>'))
    cite = lambda sha: {'name': named[sha], 'sha256': sha} if sha in named else None
    diff = []
    for path, validation in (contracts or {}).items():
        defects = validation.get('defects') if isinstance(validation, dict) and validation.get('ok') is not True else None
        if path in paths and isinstance(defects, list) and defects:
            diff.append(substituted({'source': 'model_contract',
                                     'model': {'name': Path(path).name, 'sha256': paths[path]},
                                     'defects': defects}, replacements))
    for event in events:
        name, result, entry = event.get('name'), result_of(event), None
        if name == 'probe_diff' and assigned(event) and isinstance(result.get('defects'), list) and result['defects']:
            shas = event.get('argument_sha256') or {}
            sha = shas.get('probe_json', shas.get('probe'))
            if sha is not None and sha in compared and result.get('source_evidence_kind', 'live') == 'live':
                entry = {'probe': cite(sha), 'defects': result['defects']}
        elif name in ('probe_run', 'interface_execute') and live(event):
            reading, told = _table_reading(result)
            failed = [r for r in _listed(result.get('results') if name == 'probe_run' else [result]) if r.get('ok') is False]
            model = (result.get('fault') == 'model' if name == 'probe_run' else
                     result.get('schema') == 'interface-result/1' and classify_failure(result) == 'model')
            error = result.get('error') if isinstance(result.get('error'), dict) else {'message': result.get('error')}
            message = result.get('error_message') or error.get('message')
            rejection = result.get('rejection') if isinstance(result.get('rejection'), dict) else {}
            what = None
            if 'carried_out' in rejection:
                what = ("The device refused the request and then showed what row '" + str(rejection['carried_out'])
                        + "' of the behaviour table says it changes: " + str(rejection.get('reason')))
            elif reading == 'differed':
                what = ("The device did not answer as row '" + str(told.get('id')) + "' of the behaviour table says"
                        + (': ' + str(message) if failed else ''))
            elif reading is None and not event.get('ok') and model and opened(failed):
                what = message
            if what is not None:
                entry = {'code': result.get('error_code') or error.get('code'), 'row': told, 'what': what,
                         'probe': cite(record_of(event)), 'failed': failed,
                         'rejection': rejection if 'carried_out' in rejection else None}
        if entry is not None:
            entry = {key: value for key, value in entry.items() if value not in (None, [])}
            diff.append(substituted({'source': name, 'dispatch_id': event.get('dispatch_id'), **entry}, replacements))
    return diff


def absent_model(folder):
    """The difference an interpretation leaves when its worker ran and left no model in `folder` behind an intact seal,
    or None when it left one: the configurator's own finding about the model, as `model_validate` answers for a folder
    without one. A `model.json` that names no operation is no model: it holds nothing to run or to correct. No device
    did anything. An interpretation that was skipped leaves none: no worker could change why."""
    path = Path(folder) / 'model.json'
    if path.is_file() and _names_an_operation(path):
        return None
    return [{'source': 'model_contract', 'model': {'name': 'model.json', 'sha256': None},
             'defects': [{'where': 'model.json', 'what': 'names no operation' if path.is_file() else 'missing'}]}]


def _names_an_operation(path):
    """Whether the `model.json` at `path` holds an operation, that is an object. A list of operations holds them in the
    wrong form, and a file the strict reader refuses may hold some: a repair corrects what the validation names."""
    try:
        model = model_json(path)
    except (OSError, ValueError, RecursionError):
        return True
    operations = model.get('operations') if isinstance(model, dict) else None
    return bool(_listed(list(operations.values()) if isinstance(operations, dict) else operations))


def observe_device(kit, stage, assignment, mine, accepted, run_dir, workspace):
    """Probe and ground evidence from the configurator's own record, for a run with or without a supplied device:
    its validation of each assigned model, every probe record of the device answering on its connection, the device
    diff and the stage's device-test note, and what the model's behaviour table adds to the stage's notes
    (`_behaviour`). Returns {artifacts, checks, dropped, records, device_diff, notes}, or a stop when bytes it
    observed changed after the tool returned."""
    from .toolkit import call_tool
    workspace = Path(workspace).resolve()
    def changed(reason):
        return {'stop':{'category':'integrity','reason':reason}}
    def unchanged(raw, expected):
        path = Path(raw).resolve()
        try:
            return path.is_relative_to(workspace) and digest(path) == expected
        except (OSError, ValueError):
            return False
    observed = [event for event in mine if event.get('ok')]
    checks, selected, dropped = [], [], []
    # The configurator validates each assigned model itself, on a copy in its own run directory, so that it
    # validates the bytes it has just hashed: a model that fails validation goes back to interpret whether or not
    # the worker ran it. (The runtime refuses such a model before opening the device.)
    contracts, tables = {}, {}
    for raw, expected in (assignment.get('inputs') or {}).items():
        if not (Path(raw) / 'model.json').is_file():
            continue
        scratch = run_dir / 'checks' / assignment['id']; scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as copied:
            model = Path(copied) / Path(raw).name
            shutil.copytree(raw, model)
            if digest(model) != expected:
                return changed('Assigned model differs from its recorded hash: ' + raw)
            validation = kit.check(call_tool, run_dir.name, stage, 'model_validate',
                                        {'run_dir': str(scratch), 'model_dir': str(model)})
            if validation.get('ok') is True and not tables:
                # The same copy's behaviour table, checked offline against the model that has just validated.
                tables[raw] = kit.check(call_tool, run_dir.name, stage, 'behaviour_check',
                                        {'run_dir': str(scratch), 'model_dir': str(model)})
        contracts[raw] = substituted(validation, [(str(model), raw)])
    if contracts:
        checks.append({'name':'executable_model_contract','passed':all(v.get('ok') is True for v in contracts.values()),
                       'models':[{'name':Path(raw).name,'sha256':assignment['inputs'][raw],'passed':v.get('ok') is True,
                                  **({'defects':v['defects']} if v.get('defects') else {}),
                                  **({'reason':'Validation did not run: ' + str(v['error'])} if v.get('error') else {})}
                                 for raw, v in contracts.items()]})
    # Every record of the device answering on the configurator's connection is handed on, whatever model ran; a
    # replay reached no device. Only the last run that wrote a record path counts: a later run replaces the record.
    # The notes bind each record to the digest of the model that wrote it, so a later stage compares a record
    # with its assigned model only when that model wrote it.
    kept, superseded = _probe_records(mine)
    records = []
    for path, (sha, event) in kept.items():
        if not Path(path).is_file():
            dropped.append({'path':path,'reason':'Observed probe record no longer exists'})
            continue
        if not unchanged(path, sha):
            return changed('Observed probe artifact changed after the tool returned')
        try:
            json.loads(Path(path).read_text(encoding='utf-8'))
        except ValueError:
            dropped.append({'path':path,'reason':'Observed probe output is not valid JSON'})
            continue
        selected.append(path)
        records.append({'name':Path(path).name,'sha256':sha,'dispatch_id':event.get('dispatch_id'),
                        'model_sha256':(event.get('argument_sha256') or {}).get('model_dir')})
    # What the assigned model got wrong, by its validation or on the device, is the diff that drives repair.
    diff = _device_diff(mine, assignment, contracts, record_writers(accepted), _answer_records(accepted))
    # The assigned model's behaviour table: its check, its ledger and the answers it predicts (`_behaviour`).
    table_check, table_defects, table_notes = _behaviour(stage, assignment, mine, accepted, tables)
    if table_check:
        checks.append(table_check)
    if table_defects:
        diff.append(table_defects)
    device = [e for e in observed if e.get('connected') is True]
    replaced = {'superseded':superseded} if superseded else {}
    if stage == 'probe':
        # Only a probe of the assigned model probes it; successful runs of other models stay visible.
        probed = [path for path in selected if kept[path][1].get('ok') is True
                  and ran_assigned_model(kept[path][1], assignment)]
        others = [e['dispatch_id'] for e in device if e['name'] in dispatch_outcome.RECORDING_TOOLS
                  and not ran_assigned_model(e, assignment)]
        checks.append({'name':'observed_probe_execution','passed':bool(probed),
                       **({'evidence':probed} if probed else {'reason':'No observed successful probe of the assigned '
                                                                        'model through the owned connection'}),
                       **({'other_model_runs':others} if others else {}), **replaced})
    else:
        # A device test runs the assigned model. Every execution is named, since only the newest record of an operation
        # is handed on. Runs of other models stay visible but test nothing that was assigned.
        ran = [e for e in device if e['name'] in dispatch_outcome.RECORDING_TOOLS]
        tested = [e['dispatch_id'] for e in ran if ran_assigned_model(e, assignment)]
        evidence = [path for path in selected if kept[path][1].get('dispatch_id') in tested]
        executions = [e['dispatch_id'] for e in ran if e['name'] == 'interface_execute' and e['dispatch_id'] in tested]
        others = [e['dispatch_id'] for e in ran if e['dispatch_id'] not in tested]
        checks.append({'name':'observed_device_test','passed':bool(evidence or executions),
                       **({'evidence':evidence} if evidence else {}), **({'executions':executions} if executions else {}),
                       **({'other_model_runs':others} if others else {}), **replaced,
                       **({} if evidence or executions else {'reason':'No observed successful device test of the assigned '
                                                                     'model through the owned connection'})})
    return {'artifacts': selected, 'checks': checks, 'dropped': dropped, 'records': records, 'device_diff': diff,
            'notes': table_notes}

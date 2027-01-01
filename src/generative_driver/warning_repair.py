"""A repair that a tester's warning starts, and the driver it may replace.

The device cannot show every fault. A level read with the wrong scale is a level all the same, so the configurator's
records hold no difference from the model and start no repair (`device_evidence`). The worker that tests the model in
ground, or the driver in fresh reuse, may see it, and then reports `needs_revision`. That report is a claim and can be
wrong, so it starts a repair and decides nothing else. The run first finishes its driver as if no one had doubted it,
and that driver stays the run's until a repaired one earns its place: what the repair changed works on the device, both
testers finish satisfied, and no operation of the finished driver is lost. Otherwise the run ends with the finished
driver, as it would have without the repair (docs/adr/0019-a-testers-warning-starts-a-repair.md)."""
from dataclasses import dataclass
import json
from pathlib import Path
import time

from . import device_evidence, device_recovery, handoffs, verdict
from .emitted_package import packages_of
from .run_store import STAGES, json_text
from .supplied._files import accepted_artifact

# The stages whose worker tests what other workers made. A probe worker's doubt starts nothing: ground tests the same
# model after it.
TESTERS = ('ground', 'reuse')
# The newest device calls of a tester go back with its claim, as many as fit in this number of characters.
CALLS_SIZE = 262144
_SHOWN = ('operation', 'ok', 'row', 'predicted', 'outputs', 'units', 'error', 'transcript', 'results',
          'before_observation', 'observation')
# The texts of a model that say what a part of it means or leaves open. The runtime does not act on them.
_TEXTS = ('description', 'uncertainties')

MEANING = ('Each entry has source tester: a worker that tested the previous candidate on the device doubts it. claim '
           'is what that worker says is wrong, and calls is the configurator\'s own record of its device calls. The '
           'record is evidence. The claim is not, and it can be wrong.')
CHECKING = ('Check each claim against the firmware, where you have it, and against what the device answered in calls. '
            'Where they bear the claim out, correct that and change nothing else. Keep every operation and its name. '
            'Where they do not, hand back the same model unchanged and say why in NOTES.md.')
TESTING = ('The operations in names are new or work otherwise than in the last driver this run finished. Run each one '
           'the effect grants allow at least once, also where its rows are already checked.')


@dataclass(frozen=True)
class Step:
    """Where a run goes instead of its next stage, and why; `progress` is what changes in the run's progress. A repair
    goes back to interpretation. A step with `restored` handoffs gives a repair up: they are those of the driver the
    run had finished before, they become its latest again, and only the verdict is left."""
    reason: str
    progress: dict
    restored: tuple = ()


def next_step(store, run_id, accepted, progress):
    """The step the run takes after the last of its `accepted` handoffs, or None when it goes on to its next stage.
    `progress` is the run's with that handoff.

    A doubt waits until the run has finished its driver and then starts a repair, while one is left. In the repair of a
    finished driver a doubt starts the next one at once, and the finished driver is put back as soon as the repaired
    one cannot replace it."""
    spec = json.loads(store.row(run_id)['spec'])
    revision, stage = progress['revision'], accepted[-1]['stage']
    first, now = finished(accepted, revision), _of_revision(accepted, revision)
    doubting = [now[tester] for tester in TESTERS if _said(now.get(tester)) == 'needs_revision']
    repairs_left = progress['repairs'] < int(spec.get('max_revisions', 2))
    if first is None:
        # Without a device nothing could bear a repair out.
        if stage != STAGES[-1] or not doubting or not repairs_left or not (spec.get('device') or spec.get('binding')):
            return None
        return _repair(doubting, 'the finished driver' if finished(accepted, revision + 1) else 'the model', progress)
    if stage == 'interpret' and _model_file(now[stage]) is None:
        why = 'The repair left no model'
    elif _same_driver(spec, first, now, stage):
        why = 'The repair handed back the same driver'
    elif doubting and repairs_left:
        return _repair(doubting, 'the repaired driver too', progress)
    elif doubting:
        why = _doubt(doubting, 'the repaired driver too')
    else:
        why = _objection(store, run_id, spec, first, now, stage)
    return put_back(accepted, revision, why) if why else None


def finished(accepted, revision):
    """The handoffs by stage of the driver the run had finished before `revision`, or None without one: the first
    revision that emitted one package and took it through fresh reuse. A later one was doubted, or it would have ended
    the run."""
    for earlier in range(revision):
        found = _of_revision(accepted, earlier)
        if 'reuse' in found and len(packages_of(found['emit'])) == 1:
            return found
    return None


def put_back(accepted, revision, reason):
    """The step that gives up the repair `revision` for the driver the run had finished before it, or None without one.
    The repairs made stay counted."""
    first = finished(accepted, revision)
    if first is None:
        return None
    return Step(reason, {'revision': first['emit'].get('revision', 0), 'next_stage': 'finalize', 'feedback': None},
                tuple({**first[stage], 'restored_at': time.time()} for stage in STAGES[1:]))


def _repair(doubting, what, progress):
    """The step back to interpretation, with the claim of each doubting worker as its feedback."""
    return Step(_doubt(doubting, what), {'revision': progress['revision'] + 1, 'next_stage': 'interpret',
                                         'repairs': progress['repairs'] + 1,
                                         'feedback': [_claim(handoff) for handoff in doubting]})


def _doubt(doubting, what):
    stages = [handoff['stage'] for handoff in doubting]
    return 'The ' + ' and '.join(stages) + (' worker doubts ' if len(stages) == 1 else ' workers doubt ') + what


def _of_revision(accepted, revision):
    """The handoffs of one revision by stage, without acquire, which all of them share."""
    return {handoff['stage']: handoff for handoff in accepted
            if handoff.get('revision', 0) == revision and handoff['stage'] != STAGES[0]}


def _worker(handoff):
    """What a handoff's notes keep of its worker: how it ended and what it reported."""
    return (((handoff or {}).get('notes') or {}).get('inline') or {}).get('worker') or {}


def _said(handoff):
    """The status a handoff's worker reported, or None when it did not end with a report."""
    worker = _worker(handoff)
    return worker.get('status') if worker.get('runtime_status') == 'completed' else None


# What a repaired driver is held to.

def _objection(store, run_id, spec, first, now, stage):
    """Why the repaired driver, of which `stage` has just handed on, cannot replace the finished one, or None as far as
    its handoffs `now` show. `first` are the finished driver's."""
    if handoffs.configurator_notes(now[stage]).get('device_diff'):
        return 'Run evidence contradicts the repaired driver'
    if stage == 'interpret':
        lost = _lost(_driver(first['emit']), _model(now[stage]))
        return 'The repair dropped ' + ', '.join(lost) if lost else None
    if stage == 'emit' and not _alike(spec, _driver(now[stage]), _model(now['interpret'])):
        return 'Emit packaged no driver of the repaired model'
    if stage != 'reuse':
        passed = lambda handoff: {check['name'] for check in handoff['checks'] if check.get('passed') is True}
        failed = sorted(passed(first[stage]) - passed(now[stage]))
        if failed:
            return 'The repaired driver did not pass ' + ', '.join(failed) + ', as the finished one did'
    # A tester is blocked by what the operator or the host did not give it, so it may be for both drivers.
    finished_test = _said(now[stage]) == 'completed'
    if stage in TESTERS and not finished_test and not _said(first[stage]) == _said(now[stage]) == 'blocked':
        return 'The ' + stage + ' worker did not finish its test of the repaired driver'
    if stage != 'reuse':
        return None
    if not _runs(store, run_id, now[stage]) and (finished_test or _runs(store, run_id, first[stage])):
        return 'The reuse worker did not run the repaired driver'
    unseen = _unseen(store, run_id, spec, first, now)
    if unseen:
        return 'No worker saw ' + ', '.join(unseen) + ', which the repair changed, work on the device'
    holds = lambda found: verdict.of_run(store, run_id, spec, list(found.values()))['equivalent'] is True
    if holds(first) and not holds(now):
        return 'The tool\'s own verdict holds for the finished driver and not for the repaired one'
    return None


def _runs(store, run_id, handoff):
    """The operations that the worker of a handoff ran on the device, and whether each worked when it last did
    (`device_evidence.last_runs`)."""
    assignment = store.assignment(handoff['assignment_id'])
    return device_evidence.last_runs(store.finished(run_id, assignment), assignment)


def _unseen(store, run_id, spec, first, now):
    """The operations the repair changed that no worker of the repair ran on the device, or that did not work when one
    last did. An operation whose effect the operator did not grant is left out, as no worker tested it in the finished
    driver either, but not when the device bore out nothing of what the repair changed."""
    runs = {**_runs(store, run_id, now['probe']), **_runs(store, run_id, now['ground']),
            **_runs(store, run_id, now['reuse'])}
    model, changed = _model(now['interpret']), _changed(spec, first, now)
    worked = {name for name, ok in runs.items() if ok}
    if worked:
        # Every run reads the identity first.
        worked.add(model['identity']['operation'])
    if worked & set(changed):
        changed = [name for name in changed if model['operations'][name]['effect'] in ('read', *spec['effects'])]
    return [name for name in changed if name not in worked]


def _same_driver(spec, first, now, stage):
    """Whether the repair hands back the finished driver. The interpreted model is the driver, and on a supplied device
    the mapping of the mission's tasks, which probe adds, is judged with it."""
    return (stage == ('probe' if spec.get('device') else 'interpret')
            and _alike(spec, _model(now['interpret']), _driver(first['emit']))
            and json_text(_tasks(now.get('probe'))) == json_text(_tasks(first['probe'])))


def _alike(spec, model, other):
    """Whether two models are the same, on a supplied device apart from their channel: probe wires each model to it."""
    apart = ('channel',) if spec.get('device') else ()
    bare = lambda value: {key: part for key, part in (value or {}).items() if key not in apart}
    return json_text(bare(model)) == json_text(bare(other))


def _changed(spec, first, now):
    """The names of the operations of the repaired driver that are new or do something else than in the finished one.
    Another format, identity or, on the operator's binding, channel changes them all. On a supplied device a task that
    is mapped otherwise changes the operation it runs."""
    before, after = _driver(first['emit']) or {}, _model(now['interpret'])
    if after is None:
        return []
    shared = ('schema', 'identity') if spec.get('device') else ('schema', 'identity', 'channel')
    earlier = before['operations'] if all(before.get(key) == after[key] for key in shared) else {}
    changed = {name for name, operation in after['operations'].items()
               if name not in earlier or _acts(operation) != _acts(earlier[name])}
    tasks = _tasks(first['probe'])
    changed |= {task['operation'] for name, task in _tasks(now.get('probe')).items() if task != tasks.get(name)}
    return sorted(changed & after['operations'].keys())


def _acts(operation):
    """What an operation of a valid model does, as text to compare: all of it but the texts about it, its parameters
    and its outputs."""
    bare = lambda part: {key: value for key, value in part.items() if key not in _TEXTS}
    return json_text({**bare(operation), **{key: {name: bare(part) for name, part in operation[key].items()}
                                            for key in ('parameters', 'outputs')}})


def _lost(before, after):
    """The names of the operations of the model `before` that `after` lacks. A model the runtime refuses lacks none
    here: probe says what is wrong with it."""
    return [] if before is None or after is None else sorted(before['operations'].keys() - after['operations'].keys())


def _model_file(handoff):
    """The model.json an interpretation handed on, on its own or in its folder, or None."""
    found = accepted_artifact(handoff, 'model.json')
    folders = [Path(artifact['path']) / 'model.json' for artifact in handoff['artifacts']]
    return found[0] if found else next((path for path in folders if path.is_file()), None)


def _model(handoff):
    """The model an interpretation handed on, or None without one that the runtime accepts."""
    from interface_runtime.engine import validate_model
    path = _model_file(handoff)
    try:
        model = device_evidence.model_json(path) if path else None
        return model if model is not None and validate_model(model)['ok'] else None
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None


def _driver(handoff):
    """The model in the one package an emit handed on, or None."""
    from interface_runtime.package import verify_package
    packages = packages_of(handoff)
    return next(iter(verify_package(packages[0]['path'])['drivers'].values()), None) if len(packages) == 1 else None


def _tasks(handoff):
    """The mission's tasks as the probe of a run on a supplied device mapped them, by name; none for any other
    handoff."""
    from .supplied.capabilities import read_mapping
    found = accepted_artifact(handoff, 'capabilities.json')
    mapping = read_mapping(found[0].read_bytes())[0] if found else None
    tasks = mapping.get('tasks') if isinstance(mapping, dict) else None
    named = lambda task: isinstance(task, dict) and isinstance(task.get('operation'), str)
    return {name: task for name, task in tasks.items() if named(task)} if isinstance(tasks, dict) else {}


# What the workers of a repair are told.

def from_testers(feedback):
    """Whether a repair's feedback is what testers claim. Otherwise it is what the configurator recorded; no repair
    gets both."""
    return bool(feedback) and all(isinstance(entry, dict) and entry.get('source') == 'tester' for entry in feedback)


def _claim(handoff):
    """The doubt of a handoff's worker as an entry of a repair's feedback."""
    worker = _worker(handoff)
    return {'source': 'tester', 'stage': handoff['stage'], 'revision': handoff.get('revision', 0),
            'assignment_id': handoff['assignment_id'],
            'claim': {'summary': worker.get('summary'), 'unresolved': worker.get('unresolved'),
                      'failed_checks': [{'name': check.get('name'), 'evidence': check.get('evidence')}
                                        for check in worker.get('checks') or () if check.get('status') == 'fail']}}


def with_calls(store, run_id, feedback):
    """A repair's `feedback` as its workers get it. Beside each claim of a tester stands the configurator's record of
    that worker's device calls, so that the claim can be checked: the newest that fit, and the number left out. An
    entry between them says where the worker had the device replaced. Other feedback is returned as it is."""
    if not from_testers(feedback):
        return feedback
    entries = []
    for entry in feedback:
        assignment = store.assignment(entry['assignment_id'])
        calls = []
        for kind, event in store.recorded(run_id, assignment, ('tool.finished', 'emulator.recovered')):
            if kind == 'tool.finished' and event.get('connected') is True and not event.get('refused_before_open'):
                calls.append(_call(event, assignment))
            elif kind == 'emulator.recovered' and event.get('actor') == 'worker':
                calls.append({'device_replaced': device_recovery.FIRST_STATE})
        shown, size = [], 0
        for call in reversed(calls):
            size += len(json_text(call))
            if size > CALLS_SIZE:
                break
            shown.insert(0, call)
        omitted = sum('tool' in call for call in calls[:len(calls) - len(shown)])
        entries.append(device_evidence.substituted(
            {**{key: value for key, value in entry.items() if key != 'assignment_id'}, 'calls': shown,
             **({'calls_omitted': omitted} if omitted else {})},
            [(assignment['workspace'], '<' + entry['stage'] + ' workspace>')]))
    return entries


def _call(event, assignment):
    """One device call as the configurator recorded it, without what only the service uses. A call of a model the
    worker wrote itself says so."""
    def shown(result):
        kept = {key: result[key] for key in _SHOWN if key in result}
        if isinstance(kept.get('results'), list):
            kept['results'] = [shown(run) for run in kept['results'] if isinstance(run, dict)]
        return kept
    return {'tool': event['name'], **({'parameters': event['parameters']} if event.get('parameters') else {}),
            **({} if device_evidence.ran_assigned(event, assignment) else {'model': 'written by the tester'}),
            **shown(device_evidence.result_of(event))}


def changed_operations(spec, accepted):
    """What the probe and ground workers of a repair are told so that the device answers for it: the names of the
    operations it changed, and to run them. They are not told the doubt, so that they judge for themselves. None when no
    finished driver stands or no operation changed."""
    revision = spec.get('_revision', 0)
    first, now = finished(accepted, revision), _of_revision(accepted, revision)
    names = _changed(spec, first, now) if first and 'interpret' in now else []
    return {'names': names, 'instructions': TESTING} if names else None

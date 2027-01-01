"""Trusted attribution of uncertain device writes, and their recovery through the device handle: the client's
provider replaces a supplied device. The configurator commits the replacement with the stage's handoff or, when the
stage's worker asks for it, at once (docs/adr/0011-what-leaves-an-effect-uncertain.md, decision 7).

It holds no password, recipe or truth and imports nothing that decrypts one or grades: the provider keeps the
replacement proof in its private journal, and the configurator receives and records only the receipt."""
import json
import threading
import time

from . import dispatch_outcome
from .device_access import SafetyError, lease_key
from .run_store import json_text

RECEIPT = 'emulator-recovery/2'
LIVE_TOOLS = ('interface_execute', 'probe_run', 'emit_test_live')
# The tool by which a worker has the device replaced, and how often the workers of one stage may ask, whether or not it
# works: a worker may send the write that fails again each time.
TOOL = 'replace_device'
LIMIT = 3
# A replacement that a worker asks for starts only while its call has this much time left, so that the worker learns of
# it: 30 seconds for the provider, and the 30 that the client waits longer for the provider's answer.
LEAST_SECONDS = 60
FIRST_STATE = ('A new device runs in place of the old one, in its first state: what earlier calls set or selected is '
               'gone. The uncertain call was not repeated.')
_CANCELLED = 'Recovery cancelled before durable reconciliation'
_UNATTRIBUTED = 'Outstanding effect requires operator reconciliation'


class _Unreplaced(Exception):
    """A replacement that was started and came to nothing: it is recorded as failed, and the effect stays uncertain."""


def _generated(event, assignment):
    """A generated call is trusted only through its assignment and owner dispatch facts."""
    configured = assignment.get('device_mcp') or {}
    proof = (event.get('result') or {}).get('mcp') or {}
    return bool(configured and event.get('connected') is True
        and proof.get('schema') == 'driver-mcp-call/1'
        and proof.get('assignment_id') == assignment['id']
        and proof.get('dispatch_id') == event.get('dispatch_id')
        and proof.get('tool_name') == event.get('name')
        and proof.get('package_sha256') == assignment.get('inputs', {}).get(configured.get('package_dir'))
        and (event.get('argument_sha256') or {}).get('package_dir') == proof.get('package_sha256')
        and all(proof.get(key) == configured.get(key) for key in ('manifest_sha256', 'catalog_sha256')))


def diagnostic_faults(finishes, assignment):
    """Other observed host/operator/unknown runtime failures still block repair."""
    faults = []
    for _, event in finishes:
        if (event.get('actor') != 'worker' or event.get('assignment_id') != assignment['id']
                or event.get('ok') is not False or (event.get('name') not in LIVE_TOOLS and not _generated(event, assignment))):
            continue
        result = event.get('result')
        # A result that is no object, or a proof that is none, proves no generated call; it is not read for one.
        generated = (isinstance(result, dict) and isinstance(result.get('mcp') or {}, dict)
                     and _generated(event, assignment))
        faults.extend(dispatch_outcome.read(event.get('name'), result, generated=generated).other_faults)
    return faults


def unresolved_outcomes(record, db, run_id, assignment):
    """Attribute every pending effect to exactly one trusted dispatch completion. `record` is the dispatch record
    that holds the run's pending effects."""
    pending = record.pending(run_id, db)
    rows = db.execute("SELECT seq,kind,payload FROM events WHERE run_id=? AND kind IN ('tool.started','tool.finished') ORDER BY seq",(run_id,)).fetchall()
    starts = {row['seq']:json.loads(row['payload']) for row in rows if row['kind']=='tool.started'}
    finishes = [(row['seq'],json.loads(row['payload'])) for row in rows if row['kind']=='tool.finished']
    faults, failed, dispatches = diagnostic_faults(finishes,assignment), [], []
    for attempt in pending:
        dispatch = str(attempt['dispatch_id'])
        dispatches.append(dispatch)
        started = starts.get(attempt['dispatch_id'],{})
        matches = [(identifier,event) for identifier,event in finishes if event.get('dispatch_id')==dispatch]
        if (attempt['actor'] != 'worker' or attempt['assignment_id'] != assignment['id']
                or started.get('effectful') is not True or started.get('actor') != attempt['actor']
                or started.get('assignment_id') != attempt['assignment_id'] or len(matches) != 1):
            faults.append('unknown')
            continue
        identifier, event = matches[0]
        if (event.get('actor') != started['actor'] or event.get('assignment_id') != started['assignment_id']
                or event.get('name') != started.get('name') or event.get('effectful') is not True
                or event.get('effects_reconciled') is not False or event.get('ok') is not False):
            faults.append('unknown')
            continue
        result = event.get('result')
        generated = _generated(event, assignment) and (result.get('mcp') or {}).get('session_id') == run_id
        reading = dispatch_outcome.read(event.get('name'), result, generated=generated)
        faults.extend(reading.pending_faults)
        failed.extend((identifier, item) for item in reading.model_failures)
    category = next((fault for fault in ('operator','host','unknown') if fault in faults),
                    'model' if pending and faults and all(fault=='model' for fault in faults) else 'unknown')
    return category, failed, dispatches


def _verified(receipt, held):
    """A receipt the configurator may commit: the provider stopped the session the run holds, confirmed, and verified a
    distinct replacement at its initial state on a new binding."""
    return (isinstance(receipt, dict) and receipt.get('schema') == RECEIPT and receipt.get('old_owner_stopped') is True
            and receipt.get('initial_state_verified') is True and bool(held.get('session_id'))
            and receipt.get('old_session_id') == held['session_id'] and isinstance(receipt.get('new_session_id'), str)
            and receipt['new_session_id'] not in ('', held['session_id']) and isinstance(receipt.get('binding'), dict)
            and bool(receipt['binding']) and receipt['binding'] != held.get('binding'))


def _effects(record, db, run_id, assignment):
    """The ids of the run's uncertain effects and of the calls that left them, when each belongs to a finished call of
    `assignment` that failed for the model. Otherwise None: a replacement settles no other effect."""
    category, failed, dispatches = unresolved_outcomes(record, db, run_id, assignment)
    if not failed or category != 'model':
        return None
    return {'unresolved_evidence_ids': sorted({str(i) for i, _ in failed}), 'unresolved_dispatch_ids': dispatches}


def _replace(controller, run_id, spec, assignment, progress, *, expires=None, store=None, **facts):
    """Have the provider replace the run's supplied device for the uncertain effects of `assignment`. The result is the
    `recovery` to commit: the assignment, the effects, `facts` and the verified receipt. `store(recovery)` commits it
    before this returns; without one the caller does. `expires` is when the caller must have its answer, more than
    30 seconds from now.

    None when no replacement settles the effects (`_effects`) or no client supplies the device, and nothing was started.
    Once one was started, anything that goes wrong raises `_Unreplaced`."""
    with controller.store.db() as db:
        effects = _effects(controller.dispatch_record, db, run_id, assignment) if spec.get('device') else None
        if effects is None:
            return None
        recovery = {'assignment_id': assignment['id'], **effects, **facts}
        controller.store.event(run_id, 'emulator.recovery_started', {**recovery, 'revision': progress['revision']}, db)
    try:
        from .device_client import open_device
        held = progress.get('device') or {}
        ends = controller.store.row(run_id)['created'] + spec['budget_seconds']
        seconds = ends - time.time()
        if expires is not None:
            # The client waits for the answer 30 seconds longer than the deadline it gives the provider.
            seconds = min(seconds, expires - time.monotonic() - 30)
        receipt = open_device(spec['device']).replace(held.get('session_id'), effects['unresolved_evidence_ids'],
                                                      effects['unresolved_dispatch_ids'],
                                                      deadline_seconds=max(0.0, seconds))
        if not _verified(receipt, held):
            raise RuntimeError('The provider\'s receipt is not a verified replacement of the run\'s device session')
        if controller._closing or controller.store.row(run_id)['cancelled'] or time.time() >= ends:
            raise RuntimeError(_CANCELLED)
        recovery['receipt'] = receipt
        if store is not None:
            store(recovery)
        return recovery
    except Exception as error:
        controller.log.error(error, step='emulator-recovery', run_id=run_id, stage=assignment.get('stage'))
        controller.store.event(run_id, 'emulator.recovery_failed', {
            'assignment_id': assignment['id'], 'reason': type(error).__name__ + ': ' + str(error)})
        raise _Unreplaced(str(error)) from error


def commit(controller, run_id, recovery, progress, db):
    """The run's `progress` with the replacement as its device, which the caller stores in the transaction `db`. There
    the lease moves from the stopped device's binding to the new one's, and the effects it replaced are settled. A run
    that was cancelled by then takes no replacement."""
    held, receipt = progress.get('device'), recovery['receipt']
    if not held:
        raise SafetyError('An emulator recovery commits only on a device the client provides')
    if held.get('binding'):
        db.execute('DELETE FROM bindings WHERE identity=? AND run_id=?', (lease_key(held['binding']), run_id))
    controller._claim_binding(receipt['binding'], run_id, db)
    controller.dispatch_record.resolve_by_replacement(run_id, db)
    # The transaction has written, so a cancel that is not seen here waits until it has ended.
    if controller._closing or db.execute('SELECT cancelled FROM runs WHERE id=?', (run_id,)).fetchone()['cancelled']:
        raise RuntimeError(_CANCELLED)
    return {**progress, 'device': {'session_id': receipt['new_session_id'], 'binding': receipt['binding'],
                                   'receipts': [*held.get('receipts', []), receipt]}}


def reconcile(controller, run_id, spec, assignment, run_dir, progress):
    """Consume trusted runtime evidence once the worker has exited, under its lease, and have the provider replace the
    run's supplied device.

    Only a write the runtime attributed to the model, after it verified the device's identity and opened it, on a
    device a client supplies (a run on an operator's bound device has none to replace), is replaced, at any
    stage. A verified replacement is returned as `recovery` for the stage's handoff to commit, in one transaction
    with the new binding and session, the cleared uncertainty and any route its device diff takes. During emit or fresh
    reuse the failed write is evidence about the frozen driver: the handoff advances, the write alone starts no repair,
    and the driver is graded after the run. This never routes the run or clears uncertainty itself: until that commit
    the failed write stays uncertain, and it is never re-executed. A provider that cannot be reached, a failed or
    cancelled replacement and an unverified receipt are recorded as a failed recovery and stop for safety. The repair
    budget plays no part: replacing the emulator is as safe with no repair left as with one."""
    with controller._lock:
        lock = controller._operations.setdefault(run_id, threading.RLock())
    with lock, controller._active_operation(run_id):
        try:
            recovery = _replace(controller, run_id, spec, assignment, progress)
        except _Unreplaced as error:
            return {'stop': {'category': 'safety', 'reason': 'Emulator recovery unverified: ' + str(error)}}
    return {'recovery': recovery} if recovery else {'stop': {'category': 'safety', 'reason': _UNATTRIBUTED}}


# The same while the worker runs, when it asks. `stage_preparation` says which worker gets the tool.

def definition(output=False):
    """The tool as a worker sees it. The server of the generated tools needs a schema of its `output`; the server of the
    kit's tools passes its result on as text, and lists none."""
    return {'name': TOOL, 'description': (
                'Have the device replaced with a new one that has the same firmware. It works only while an effect is '
                'uncertain: a write or an actuation failed, and every other one is refused until that is settled. The '
                'new device is in its first state: what earlier calls set or selected is gone. The uncertain call is '
                f'not repeated, and its result stays on record. At most {LIMIT} times in a stage.'),
            'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
            **({'outputSchema': {'type': 'object'}} if output else {}),
            'annotations': {'readOnlyHint': False, 'destructiveHint': True, 'openWorldHint': False}}


def _left(db, run_id, assignment):
    """How many replacements the stage of `assignment` has left. One that failed counts, and a stage that is resumed
    goes on counting, since the events hold it. The same stage after a repair is another one."""
    own = ('worker', assignment['stage'], assignment.get('revision', 0))
    started = (json.loads(row['payload']) for row in db.execute(
        "SELECT payload FROM events WHERE run_id=? AND kind='emulator.recovery_started'", (run_id,)))
    return LIMIT - sum((event.get('actor'), event.get('stage'), event.get('revision')) == own for event in started)


def resolves(record, run_id, assignment):
    """What ends the uncertainty for a worker that has the tool, as `dispatch_record.begin` asks for it when it refuses
    a call. It names the tool only where the tool would work."""
    def words(db):
        if _effects(record, db, run_id, assignment) is None:
            return 'the operator resolves it'
        left = _left(db, run_id, assignment)
        return (f'you have the device replaced with {TOOL} ({left} left in this stage)' if left > 0
                else f'this stage has ended: its {LIMIT} replacements are used up')
    return words


def for_worker(controller, run, assignment, arguments, expires=None):
    """The result of the tool, once the run's device is replaced for the worker of the running stage.

    One transaction holds all of it: the run's new session and binding, the binding of the worker's assignment, the
    lease, the settled effects and the event `emulator.recovered`; the journal of the device's calls says there that a
    new device began. A replacement that is refused or fails settles nothing. The caller holds the run's operation lock,
    so no call of the worker is in flight, and `expires` is when this one must have been answered."""
    run_id, stage = run['id'], assignment['stage']
    if arguments:
        raise ValueError(TOOL + ' takes no arguments')
    with controller.store.db() as db:
        left, progress = _left(db, run_id, assignment), controller.store.progress(run_id, db)
    if not run['uncertain']:
        # The number tells a worker that did not get the answer to an earlier call that the call worked.
        raise ValueError(f'No effect is uncertain, so the device is not replaced ({left} left in this stage)')
    if left <= 0:
        raise ValueError(f'The {LIMIT} replacements of this stage are used up')
    if expires is not None and expires - time.monotonic() < LEAST_SECONDS:
        raise ValueError('This call waited too long for its turn, so the device is not replaced. Call it again')

    def at_once(recovery):
        from .supplied.stages import record_replacement
        with controller.store.db() as db:
            saved = commit(controller, run_id, recovery, progress, db)
            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)', (run_id, json_text(saved)))
            db.execute('UPDATE assignments SET payload=? WHERE id=?',
                       (json_text({**assignment, 'binding': saved['device']['binding']}), assignment['id']))
            controller.store.event(run_id, 'emulator.recovered', {
                **recovery, 'revision': progress['revision'], 'repairs': progress['repairs']}, db)
            record_replacement(controller.home / 'runs' / run_id, stage, FIRST_STATE)
    try:
        recovery = _replace(controller, run_id, json.loads(run['spec']), assignment, progress, expires=expires,
                            store=at_once, actor='worker', stage=stage)
    except _Unreplaced as error:
        raise ValueError('The device was not replaced, and the effect stays uncertain: ' + str(error)) from error
    if recovery is None:
        raise ValueError(_UNATTRIBUTED)
    return {'schema': 'driver-result/1', 'operation': TOOL, 'ok': True, 'warnings': [],
            'outputs': {'device': FIRST_STATE, 'replacements_left': left - 1}}

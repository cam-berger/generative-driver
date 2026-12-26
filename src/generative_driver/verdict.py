"""The tool's own verdict on the driver a run emitted, from the configurator's records alone.

The rule asks for a replay, in the emitted package, of exchanges the configurator itself recorded from the device, of a
function beyond the identity. What the run was not allowed to do, or could not reach, is told apart from what the driver
did wrong. The verdict ends a run on the operator's binding; for a run on a supplied device it stands beside the one its
client posts, and is a claim whose errors can be counted (generality-eval ticket 06 and split-configurator, in
`.scratch/resolved.md`; docs/adr/0016-the-verdict-says-what-was-tested.md proposes a stricter rule)."""
import json
from pathlib import Path

from . import dispatch_outcome
from .device_access import is_serial_binding
from .device_evidence import result_of
from .emitted_package import (REPLAYED, SUPPLIED, frozen_package, operation_requests, packages_of,
                              recorded_live_probes)
from .handoffs import verify_handoff

NEVER_RAN = 'fresh reuse never ran a tool of the frozen package'
IDENTITY_ONLY = ('fresh reuse ran no function of the frozen package beyond its identity operation; '
                 "identity alone is not evidence of function, nor is an operation that only waits or repeats identity's requests")
UNGRANTED = ("the operator's grants permit no function of the frozen package beyond its identity operation (each needs an "
             'effect, or the reset its channel declares on open, that was not granted), so fresh reuse could not test '
             'one; that limit says nothing about the driver')
REPLAY_IDENTITY_ONLY = ('the replayed device exchanges ran no function of the frozen package beyond its identity '
                        'operation; identity alone is not evidence of function, nor is an operation that only waits '
                        "or repeats identity's requests")
REPLAY_UNGRANTED = ("the operator's grants permit no function of the frozen package beyond its identity operation "
                    '(each needs an effect, or the reset its channel declares on open, that was not granted), so no '
                    'live probe could record one; that limit says nothing about the driver')
# Why the gateway refused every connection to the run's device (`why_unreachable`). Each but UNLISTENED is an operator
# or host limit that says nothing about the driver; UNLISTENED is the candidate pipeline's own omission.
UNBOUND = ('the operator bound no device to this run, so the configurator refused every device connection: no live probe '
           'or fresh reuse could reach a device; that limit says nothing about the driver')
UNREACHABLE = ('the operator granted no reset and the bound serial device was observed resetting when opened, so the '
               'configurator refused every connection to it: no live probe or fresh reuse could reach the device; that '
               'limit says nothing about the driver')
UNHEARD = ('the operator granted no reset and no listen to the bound serial device succeeded (an operator, host or '
           'transport failure, or a listen whose result was never recorded), so the configurator refused every '
           'connection to it: no live probe or fresh reuse could reach the device; that says nothing about the driver')
UNLISTENED = ('no worker listened to the bound serial device with acquire_serial_listen, which needs no grant, and without '
              'a listen or a reset grant the configurator refuses every connection to a serial device, so fresh reuse '
              'could not reach it')


def _reset_ungranted(package, grants):
    """Whether the frozen package (`frozen_package`) has a function, but its channel resets the device on open and the
    operator's `grants` (None when not known) hold no reset: the runtime then refuses every operation of those bytes
    before it opens the device, a live probe of them included."""
    return (package is not None and grants is not None and isinstance(package.get('functions'), list)
            and bool(package['functions']) and package.get('resets_on_open') is True and 'reset' not in grants)


def _ungranted(package, grants):
    """Whether the operator's grants (`grants`, or None when not known) permit none of the frozen package's functions
    (`frozen_package`), although it has one: the gateway refuses every function whose effect is not granted, and the
    runtime refuses every operation of the package, before it opens the device, when its channel resets the device on
    open and the reset is not granted (`_reset_ungranted`)."""
    if (package is None or grants is None or not isinstance(package.get('functions'), list)
            or not isinstance(package.get('effects'), dict)):
        return False
    functions = [package['effects'].get(name) for name in package['functions']]
    return _reset_ungranted(package, grants) or bool(functions) and not any(effect in ('read', *grants) for effect in functions)


def why_unreachable(binding, state, grants):
    """Why the gateway refused every connection to the run's device (`_dispatch`), or None when it may have opened one.
    UNBOUND when the operator bound no device. For a serial `binding`, while the operator's `grants` (None when not
    known) hold no reset, by the run's binding `state` as of fresh reuse (`RunStore.binding_state`): UNREACHABLE when
    the run observed the device resetting on open; otherwise, when no listen succeeded, UNHEARD if one failed outside
    the worker's own arguments and UNLISTENED if no worker tried. Only UNLISTENED is the candidate pipeline's omission:
    listening needs no grant."""
    if not binding:
        return UNBOUND
    if grants is None or 'reset' in grants or not is_serial_binding(binding) or not isinstance(state, dict):
        return None
    if state.get('resets_on_open'):
        return UNREACHABLE
    if state.get('listened'):
        return None
    return UNHEARD if state.get('unheard') else UNLISTENED


def fresh_reuse(package, events, started=(), grants=None, unreachable=None):
    """Judge fresh reuse's live operations of a frozen package (`frozen_package`, or None when there is none), from
    the configurator's own records: `events` are tool.finished payloads and `started` tool.started payloads with
    their dispatch ids; `grants` are the run's operator grants; `unreachable` says why the gateway refused every
    connection to the run's device (`why_unreachable`), or is None. The final verdict and each reuse attempt's notes use
    this one rule.

    A call ran the frozen package when it is a generated tool call the configurator dispatched for that package: the
    `mcp` proof the gateway wrote into its result names the package, its manifest, the call's own assignment and
    dispatch, and its tool. No other call counts as a run of the frozen package.

    - It passes when every live operation succeeded (a call refused before the device was contacted is not one) and
      at least one generated call ran a function of the frozen package beyond its identity operation (an operation
      with a step that reaches the device) on the device: identity alone is not evidence of function, nor is an
      operation that only waits or repeats identity's requests.
    - It fails when the driver failed on the device (a failure is the driver's only when the call ran the frozen
      package), or when no such call ran, including when no worker listened to a serial device the gateway then kept
      from fresh reuse (UNLISTENED): listening needs no grant.
    - It is unsettled (None) when a live operation was inconclusive (an operator, host or transport fault, or a
      failure of other bytes) or was dispatched without a recorded result, or when no function ran because the
      operator's grants permit none (an effect or the reset its channel needs) or the operator's or the host's limits
      let the configurator open no connection to the device: those calls are refused before the device, which says
      nothing of the driver.

    Returns (the fresh_reuse_live_operations check, its diff entries)."""
    tools = (package or {}).get('tools') or {}
    functions = (package or {}).get('functions') or ()
    def emitted(event):
        """Whether the call ran a tool of the frozen package, by the proof the gateway wrote into its result."""
        proof = result_of(event).get('mcp')
        return (event.get('name') in tools and isinstance(proof, dict) and proof.get('schema') == 'driver-mcp-call/1'
                and proof.get('package_sha256') == package['sha256']
                and proof.get('manifest_sha256') == package['manifest_sha256']
                and proof.get('assignment_id') == event.get('assignment_id')
                and proof.get('dispatch_id') == event.get('dispatch_id')
                and proof.get('tool_name') == event.get('name'))
    def outcome_of(event):
        reading = dispatch_outcome.read(event.get('name'), event.get('result'))
        outcome, detail = reading.outcome, reading.detail
        if outcome == 'failed' and not emitted(event):
            return 'inconclusive', 'model fault outside the emitted driver'
        return outcome, detail
    def functional(event, outcome):
        """Whether the call ran, or may have run, a function of the frozen package on the device."""
        op_name = tools.get(event.get('name'))
        if outcome == 'refused' or op_name not in functions:
            return False
        params = event.get('parameters')
        if isinstance(params, dict) and package and isinstance(package.get('operations'), dict):
            op = package['operations'].get(op_name)
            own = package.get('identity_requests')
            if op is not None and isinstance(own, set) and not (operation_requests(op, params) - own):
                return False
        # A dispatch without a recorded result has no proof. It may have run the function when the configurator
        # recorded, as it dispatched the tool, the digest of the frozen package.
        return emitted(event) or (outcome == 'unresolved'
                                  and (event.get('argument_sha256') or {}).get('package_dir') == package['sha256'])
    recorded = {e.get('dispatch_id') for e in events}
    # A device dispatch without a recorded result (the tool raised after it was dispatched) is unresolved.
    rows = [(e, *outcome_of(e)) for e in events if e.get('connected') is True]
    rows += [(e, 'unresolved', None) for e in started if e.get('connected', True) is True and e.get('dispatch_id') not in recorded]
    rows.sort(key=lambda row: int(row[0]['dispatch_id']) if str(row[0].get('dispatch_id')).isdigit() else 0)
    failed = [e for e, outcome, _ in rows if outcome == 'failed']
    unsettled = [row for row in rows if row[1] in ('inconclusive', 'unresolved')]
    refused = sum(1 for _, outcome, _ in rows if outcome == 'refused')
    ran = [e for e, outcome, _ in rows if emitted(e) and outcome != 'refused']
    exercised = [e for e, outcome, _ in rows if functional(e, outcome)]
    blocked = not exercised and unreachable is not None and unreachable != UNLISTENED
    ungranted = not exercised and _ungranted(package, grants)
    check = {'id': 'fresh_reuse_live_operations',
             'passed': (False if failed else None if blocked or ungranted else False if not exercised else None if unsettled
                        else True),
             'operations': [{'dispatch_id': e.get('dispatch_id'), 'name': e.get('name'), 'ok': outcome == 'succeeded',
                             'outcome': outcome, **({'fault': detail} if detail else {}), 'emitted_package': emitted(e)}
                            for e, outcome, detail in rows],
             'basis': 'Live operations the configurator dispatched for fresh reuse on the device connection it supplied'}
    dispatch = lambda e: ' (dispatch ' + str(e.get('dispatch_id')) + ')'
    diff = [{'id': check['id'], 'reason': str(e.get('name')) + ' failed on the device' + dispatch(e)} for e in failed]
    diff += [{'id': check['id'], 'reason': str(e.get('name')) + (
        ' was inconclusive: ' + str(detail) + ', not a driver failure' if outcome == 'inconclusive' else
        ' was dispatched but its result was never recorded') + dispatch(e)} for e, outcome, detail in unsettled]
    if not exercised:
        # The rule is a generated call of a function of the frozen package itself; any other live operation is
        # judged above but is not that call.
        diff.append({'id': check['id'], 'reason': unreachable if blocked else UNGRANTED if ungranted else IDENTITY_ONLY if ran else
                     UNLISTENED if unreachable == UNLISTENED else NEVER_RAN + (
            ' (' + str(refused) + ' call' + ('s' if refused > 1 else '') + ' refused before the device was contacted)' if refused else '')})
    return check, diff


def self_evidence(accepted, events, started=(), assignments=(), grants=None, unreachable=None):
    """The tool's own verdict on a run, from the configurator's own records only, judging the emitted driver alone
    (Decision D2). It is a generic run's final verdict. A run on a supplied device records it beside the verdict its
    client posts (`own_verdict`).

    `events` are tool.finished payloads; `started` are tool.started payloads with their dispatch ids; `assignments`
    are the run's reuse assignments as {id, inputs}, with the input hashes the configurator recorded; `grants` are the
    run's operator grants; `unreachable` says why the gateway refused every connection to the run's device as of fresh
    reuse (`why_unreachable`), or is None.

    - **Equivalent:** the one emitted package passed `emit_check` replay of recorded live device exchanges, and those
      replayed exchanges include a function of the frozen package beyond its identity operation (compared by what
      reaches the device).
    - **Not equivalent:** no single package passed `emit_check` replay of live device exchanges including a function
      beyond identity (a replay of exchanges the worker supplied is not one, nor is identity alone or an operation
      that only waits or repeats identity's requests).
    - **Unscored (None):** when the one emitted package passed `emit_check` offline or replayed only identity because
      the operator's or host's limits prevented probing a function live (any `unreachable` but UNLISTENED, or
      `_ungranted`, which includes `_reset_ungranted`). No driver emitted, a candidate `emit_check` rejected offline,
      or several packages handed off is not equivalent whatever the device access.

    Fresh reuse still runs and its report (`fresh_reuse`) is recorded beside the verdict in `mission`, never in
    `checks` or `diff`.

    The frozen package is read strictly: a host failure to read it raises (a host stop that resume grades again),
    never a verdict about the driver."""
    emits = [h for h in accepted if h['stage'] == 'emit']
    emit = next((h for h in reversed(emits) if packages_of(h)), None)
    packages = packages_of(emit) if emit else []
    frozen = {'name': Path(packages[0]['path']).name, 'sha256': packages[0]['sha256']} if len(packages) == 1 else None
    check_of = lambda handoff: next((c for c in (handoff or {}).get('checks', []) if isinstance(c, dict)
                                     and c.get('name') == 'package_integrity_and_replay'), {})
    passed = frozen is not None and check_of(emit).get('passed') is True
    verified = check_of(emit).get('verified_by')
    kind = verified[0] if isinstance(verified, list) and len(verified) == 1 and isinstance(verified[0], str) else None
    reuse = next((h for h in reversed(accepted) if h['stage'] == 'reuse'), None)
    judged = {a['id'] for a in assignments if frozen is not None and frozen['sha256'] in set((a.get('inputs') or {}).values())}
    judged |= {reuse['assignment_id']} if reuse is not None else set()
    mine = lambda e: e.get('assignment_id') in judged
    package = frozen_package(packages[0], strict=True) if frozen else None
    live_probes = recorded_live_probes(events)
    evidence_sha = package.get('evidence_sha256') if package else None
    recorded_live = isinstance(evidence_sha, str) and evidence_sha in live_probes
    # Ruling 7 counts only a replay of live device exchanges recorded by the configurator itself: a replay of
    # supplied or relabelled exchanges reached no recorded device connection, and a check that recorded neither
    # establishes no replay.
    replayed = passed and kind == REPLAYED and recorded_live
    shown_kind = SUPPLIED if (passed and kind == REPLAYED and not recorded_live) else kind
    operations, live = fresh_reuse(package, [e for e in events if mine(e)], [e for e in started if mine(e)], grants,
                                   unreachable)
    mission = {**operations, 'diff': live,
               **({'reason': '; '.join(d['reason'] for d in live)} if live else {})}
    exercised = replayed and bool(package and package.get('replayed_function'))
    ungranted = _ungranted(package, grants)
    unprobed = (unreachable is not None and unreachable != UNLISTENED) or ungranted
    diff = []
    if exercised:
        equivalent, replay_passed = True, True
    elif replayed:
        if ungranted:
            equivalent, replay_passed = None, None
            diff.append({'id': 'emitted_package_replay', 'reason': REPLAY_UNGRANTED})
        else:
            equivalent, replay_passed = False, False
            diff.append({'id': 'emitted_package_replay', 'reason': REPLAY_IDENTITY_ONLY})
    else:
        if passed:
            reason = ('the emitted package passed emit_check without a replay of the recorded device exchanges'
                      + (' (' + shown_kind + ')' if shown_kind else ''))
        elif packages:
            reason = ('the emitted package has no passed emit_check' if frozen else
                      str(len(packages)) + ' emitted packages; no single driver to judge')
        else:
            # An emit hands off only packages that passed; the check counts the ones it ran emit_check on.
            latest = check_of(emits[-1] if emits else None)
            candidates = latest.get('candidates') if isinstance(latest.get('candidates'), int) else 0
            why = next((r['reason'] for r in latest.get('rejected') or [] if isinstance(r, dict) and isinstance(r.get('reason'), str)), None)
            # A package emit built whose bytes the configurator did not observe was not handed off: a driver was built.
            gone = next((r['reason'] for r in latest.get('not_handed_off') or [] if isinstance(r, dict) and isinstance(r.get('reason'), str)), None)
            reason = ('emitted package not handed off: ' + gone if not candidates and gone else 'no driver emitted' if not candidates else
                      'the emitted package did not pass emit_check' + (': ' + why if why else '') if candidates == 1 else
                      'none of the ' + str(candidates) + ' emitted packages passed emit_check')
        diff.append({'id': 'emitted_package_replay', 'reason': reason})
        if passed:
            if unreachable is not None:
                diff.append({'id': 'emitted_package_replay', 'reason': unreachable})
            elif ungranted:
                diff.append({'id': 'emitted_package_replay', 'reason': REPLAY_UNGRANTED})
        equivalent = None if unprobed and passed else False
        replay_passed = None if equivalent is None else False
    replay = {'id': 'emitted_package_replay', 'passed': replay_passed, **({'package': frozen} if frozen else {}),
              'basis': 'emit_check' + (' ' + shown_kind if shown_kind else '') + ', run by the configurator at emit'}
    return {'equivalent': equivalent, 'basis': 'self-evidence', 'checks': [replay], 'diff': diff, 'mission': mission}


def of_run(store, run_id, spec, accepted):
    """The verdict of `self_evidence` over the run's own records: its `accepted` handoffs, each hashed again
    first, its tool calls and its attempts at fresh reuse. A record that changed raises."""
    for handoff in accepted:
        verify_handoff(handoff)
    with store.db() as db:
        rows = db.execute("SELECT seq,kind,payload FROM events WHERE run_id=? AND kind IN ('tool.started','tool.finished') "
                          "ORDER BY seq", (run_id,)).fetchall()
        # Every reuse attempt, including one that stopped before its handoff and was resumed.
        reuses = db.execute("SELECT id,payload FROM assignments WHERE run_id=? AND stage='reuse'", (run_id,)).fetchall()
        marks = db.execute("SELECT seq,kind,payload FROM events WHERE run_id=? AND kind IN "
                           "('stage.assigned','stage.accepted','stage.skipped','tool.started','tool.finished','tool.refused')",
                           (run_id,)).fetchall()
    # Whether fresh reuse could reach the device is judged by the run's binding state as of its last event: an
    # operator observation recorded after it never turns a connection the gateway refused into a driver verdict.
    attempts = {row['id'] for row in reuses}
    owner = lambda row, data: data.get('id') if row['kind'] == 'stage.assigned' else data.get('assignment_id')
    until = max((row['seq'] for row in marks if owner(row, json.loads(row['payload'])) in attempts), default=None)
    binding = (spec.get('device') or spec).get('binding')
    return self_evidence(accepted, [json.loads(row['payload']) for row in rows if row['kind'] == 'tool.finished'],
                         [{**json.loads(row['payload']), 'dispatch_id': str(row['seq'])}
                          for row in rows if row['kind'] == 'tool.started'],
                         [{'id': row['id'], 'inputs': json.loads(row['payload']).get('inputs')} for row in reuses],
                         spec.get('effects'),
                         why_unreachable(binding, store.binding_state(run_id, until), spec.get('effects')))


def own_verdict(store, log, run_id):
    """What the tool itself says of the driver a run on a supplied device froze, as {equivalent, basis, diff}: the
    answer of the rule that ends a run no one grades, asked over this run's stored records (generality-eval ticket
    06 in `.scratch/resolved.md`). It is a claim of the tool, never the run's verdict, so it never stops the run.
    Where the rule cannot be asked, since a record changed or this version does not read the package, `equivalent`
    is None, as it is where the rule leaves a run unscored, and `diff` says why.

    An emit check of an earlier version did not say how it verified the package it passed. It is given here as a
    replay of recorded device exchanges, which the rule itself holds to the package's probe bytes and the live
    probes among the run's events."""
    from interface_runtime.package import verify_package
    try:
        with store.db() as db:
            accepted = [json.loads(row['payload']) for row in db.execute(
                'SELECT payload FROM handoffs WHERE run_id=? ORDER BY created', (run_id,))]
        emits = [handoff for handoff in accepted if handoff['stage'] == 'emit']
        for handoff in emits:
            handoff['checks'] = [{'verified_by': [REPLAYED], **check} for check in handoff['checks']]
        verdict = of_run(store, run_id, json.loads(store.row(run_id)['spec']), accepted)
        # An emit check passed each of these packages, so a refusal now is of its format, not of its driver.
        refused = [defect['what'] for handoff in emits for package in packages_of(handoff)
                   for defect in verify_package(package['path'])['defects']]
        if refused:
            raise ValueError(refused[0])
    except Exception as error:
        log.error(error, step='own_verdict', run_id=run_id)
        verdict = {'equivalent': None, 'basis': 'self-evidence', 'diff': [{
            'id': 'own_verdict',
            'reason': 'the rule could not be asked: ' + type(error).__name__ + ': ' + str(error)}]}
    return {key: verdict[key] for key in ('equivalent', 'basis', 'diff')}

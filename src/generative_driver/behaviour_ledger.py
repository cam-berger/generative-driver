"""The behaviour ledger: which rows of a model's behaviour table are listed, implemented and checked on the device.

Decision of the user, 2026-11-28 (`.scratch/pilot-20261127/spec.md`; ticket 02, part E, in `.scratch/resolved.md`):
the firmware's answers are tracked row by row, and the configurator computes the marks from its own records: its
`behaviour_check` of the handed-on model and table, and the `row` report of each device call it dispatched. A worker's
report never sets a mark. The ledger is `configurator.behaviour` in `stage-notes/1`. Nothing in it stops a run or
withholds a driver.

A row's `checked` is `agreed`, `differed`, `condition_not_met`, `condition_not_observed` or `not_tested`. The newest
call that tested a row wins, except that `differed` is kept until the model is repaired. Two values say why a call
did not test its row, and are recorded only while no call has tested it, the newer replacing the other:
`condition_not_met`, the device showed that another row applies, and `condition_not_observed`, the device could not
show which row applied and did otherwise (unobserved-conditions in `.scratch/resolved.md`, decision of the user,
2026-11-30). Marks belong to one model digest and one table digest: a repair that hands back the same bytes keeps
them, and other bytes start `not_tested` (decision of the user, 2026-11-28).

A row whose `when` holds `unobservable` is marked `unobservable: true`: its condition is one no read operation
reports, so only an agreeing call counts for it. The ledger keeps the marker, not the table's text for the condition,
because the ledger is in the stage notes that later workers read; `behaviour_check` reports the text. The counts and the open question name such rows, and
those whose condition was not met or could not be observed, apart from rows no call named, so that a table that
hides more conditions does not look the same as one that hides fewer (`.scratch/honest-ledger/spec.md`, ticket 01).
"""
import copy
import difflib
import json

from interface_runtime.behaviour import UNCERTAIN_WRITE

_MARKS = ('agreed', 'differed')
_CARRIED = ('checked', 'condition', 'evidence_kind', 'dispatches')
_NAMED = 40
_WHY = {'condition_not_met': 'its condition was not met', 'condition_not_observed': 'its condition could not be observed'}


def counts(rows):
    """`{listed, implemented, agreed, differed, not_tested, condition_not_met, condition_not_observed,
    unobservable_listed}`. `not_tested` counts every row no call agreed or differed on, a row whose condition was not
    met or could not be observed included; `condition_not_met` and `condition_not_observed` count those two kinds
    among them, and `unobservable_listed` counts the rows whose condition is `unobservable`, whatever their mark."""
    marked = {mark: sum(row['checked'] == mark for row in rows) for mark in _MARKS}
    return {'listed': len(rows), 'implemented': sum(row['implemented'] for row in rows), **marked,
            'not_tested': len(rows) - sum(marked.values()),
            **{kind: sum(row['checked'] == kind for row in rows) for kind in _WHY},
            'unobservable_listed': sum('unobservable' in row for row in rows)}


def start(check, writes=(), previous=None):
    """The ledger of one model and table from the configurator's own `behaviour_check` result, or None when the model
    has no table that was checked. Every listed row starts `not_tested`; a `rejects` or `silent` row of an operation
    in `writes` (those not declared `read`) says why it stays so: sending it would leave an uncertain effect
    (docs/adr/0011-what-leaves-an-effect-uncertain.md). The marks of `previous`, an earlier stage's ledger, carry
    over when it names the same model and table digests."""
    table = check.get('table') if isinstance(check, dict) else None
    if not (isinstance(table, dict) and isinstance(check.get('rows'), list)):
        return None
    rows = []
    for listed in check['rows']:
        row = {'id': listed['id'], 'operation': listed['operation'], 'answer': listed['answer'],
               'implemented': listed.get('implemented') is True, 'checked': 'not_tested'}
        if 'unobservable' in listed:
            row['unobservable'] = True
        if listed['operation'] in writes and listed['answer'] != 'accepts':
            row['reason'] = UNCERTAIN_WRITE
        rows.append(row)
    return carry({'table': table, 'model_sha256': check.get('model_sha256'), 'rows': rows, 'counts': counts(rows)},
                 previous)


def carry(ledger, previous):
    """`ledger` with the marks of `previous`, an earlier ledger, when both name the same model and table digests;
    unchanged otherwise. Returns `ledger`."""
    if not (isinstance(previous, dict) and previous.get('table') == ledger['table']
            and previous.get('model_sha256') == ledger['model_sha256']):
        return ledger
    earlier = {row.get('id'): row for row in previous.get('rows') or [] if isinstance(row, dict)}
    for row in ledger['rows']:
        row.update({key: copy.deepcopy(earlier[row['id']][key]) for key in _CARRIED
                    if row['id'] in earlier and key in earlier[row['id']]})
    ledger['counts'] = counts(ledger['rows'])
    return ledger


def mark(ledger, dispatch_id, report, evidence_kind='live'):
    """Record what one dispatched device call showed about the row it named: `report` is the `row` of its tool result
    (`interface_runtime.behaviour.row_call`). A refused row, a call that showed no answer, and a row the ledger does
    not list change nothing. A call that was not sent because another row applies, or that the device could not
    confirm (its report holds `unobserved`), says why the row is not tested and never replaces a mark."""
    if not isinstance(report, dict):
        return
    row = next((row for row in ledger['rows'] if row['id'] == report.get('id')), None)
    unmet, unseen = report.get('condition') == 'not_met', 'unobserved' in report
    if row is None or 'refused' in report or not (unmet or unseen or report.get('mark') in _MARKS):
        return
    row.setdefault('dispatches', []).append(dispatch_id)
    if unmet or unseen:
        if row['checked'] in _MARKS:
            return
        row.update(checked='condition_not_met' if unmet else 'condition_not_observed',
                   condition=report.get('condition'), evidence_kind=evidence_kind)
    elif row['checked'] != 'differed':
        row.update(checked=report['mark'], condition=report.get('condition'), evidence_kind=evidence_kind)
    ledger['counts'] = counts(ledger['rows'])


def untested(ledger):
    """The rows no device call agreed or differed on, as one open question; None when there is none, or no ledger.
    It names apart the rows no call tested, each with its reason, those whose condition was not met, and those whose
    condition could not be observed, and then which of all these have a condition no read operation reports."""
    left = [row for row in (ledger or {}).get('rows', ()) if row['checked'] not in _MARKS]
    if not left:
        return None
    named = lambda rows, why=lambda row: '': ', '.join(
        [row['id'] + (' (' + why(row) + ')' if why(row) else '') for row in rows[:_NAMED]]
        + ([f'{len(rows) - _NAMED} more'] if len(rows) > _NAMED else []))
    groups = [('no call tested', [row for row in left if row['checked'] not in _WHY], lambda row: row.get('reason') or '')]
    groups += [(_WHY[kind].replace('its condition', 'condition'), [row for row in left if row['checked'] == kind],
                lambda row: '') for kind in _WHY]
    parts = [f'{label}: ' + named(rows, why) for label, rows, why in groups if rows]
    hidden = [row for row in left if 'unobservable' in row]
    return ('Behaviour rows not tested on the device: ' + '; '.join(parts)
            + ('. Of these, rows whose condition no read operation reports (unobservable): ' + named(hidden) if hidden else ''))


def _rows(table):
    operations = table.get('operations') if isinstance(table, dict) else None
    found = {}
    for name, entry in operations.items() if isinstance(operations, dict) else ():
        for row in entry.get('rows') if isinstance(entry, dict) and isinstance(entry.get('rows'), list) else ():
            if isinstance(row, dict) and isinstance(row.get('id'), str):
                found.setdefault(row['id'], json.dumps([name, row], sort_keys=True))
    return found


def _order(table):
    """The row ids of each operation of a table, in the table's order."""
    operations = table.get('operations') if isinstance(table, dict) else None
    return {name: list(dict.fromkeys(row['id'] for row in entry['rows']
                                     if isinstance(row, dict) and isinstance(row.get('id'), str)))
            for name, entry in (operations.items() if isinstance(operations, dict) else ())
            if isinstance(entry, dict) and isinstance(entry.get('rows'), list)}


def changes(previous, current):
    """The row ids a repaired table added, removed, changed and moved against the one before it, each in its table's
    order, so that a row cannot be dropped or passed over unseen. `moved` are rows an operation kept but put in
    another order among those it kept: the first row that holds applies, so the order is part of the table. A table
    that is missing or not a table has no rows."""
    before, after = _rows(previous), _rows(current)
    then, moved = _order(previous), []
    for name, now in _order(current).items():
        kept = [identifier for identifier in now if identifier in then.get(name, ())]
        earlier = [identifier for identifier in then.get(name, ()) if identifier in kept]
        blocks = difflib.SequenceMatcher(None, earlier, kept, autojunk=False).get_matching_blocks()
        still = {identifier for block in blocks for identifier in kept[block.b:block.b + block.size]}
        moved += [identifier for identifier in kept if identifier not in still]
    return {'added': [identifier for identifier in after if identifier not in before],
            'removed': [identifier for identifier in before if identifier not in after],
            'changed': [identifier for identifier in after
                        if identifier in before and after[identifier] != before[identifier]],
            'moved': moved}

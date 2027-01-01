"""The behaviour table of an interface model (`interface-behaviour/1`) and its offline check.

Decision of the user, 2026-11-28 (pilot-20261127, in `.scratch/resolved.md`): what the firmware does when it says no is
tracked formally, not in notes. The table lists, for each operation, every answer the firmware's code can give: one
row for each condition, in the order the handler checks them, so the first row whose `when` holds applies. An answer
is `accepts`, `rejects` (a reply the model declares as an error) or `silent` (nothing before the deadline, or only the
echo and the end of the reply: run-faults ticket 10, in `.scratch/resolved.md`).

`behaviour_check` needs no device and reads no truth. It says whether the table is listed (valid against its model),
whether each row is implemented (the model's own engine, given the row's replies, reports the row's answer) and
whether an operation sends another task's command. `answer_of` reads the answer out of one execution result, the same
way wherever a row is checked. `row_call` is one device call that names a row: it reads the conditions of the row
and of those before it on the device, does not send the request when another row applies, and says whether the
device answered as the row predicts.
`predicted_answer` reads a call that named no row: which rows give the answer the device gave.
`write_check` checks a refused write: whether the kit's own reads show that nothing changed."""
import itertools
import json
import math
import re
import struct

from . import checks, meanings
from .engine import (SCHEMA as MODEL_SCHEMA, ModelError, _FORMATS, _LENGTH_FORMATS, _accepted_frames, _arguments,
                     _echo, _encode, _encoded_parts, _end_bytes, _frame_read, _only_end, validate_model)
from .qualify import (ScriptedStream, _echoed, _exchange_steps, _execute, _is_hex, _receive_bound, _reply_bytes,
                      _script, default_parameters)

SCHEMA = 'interface-behaviour/1'
ANSWERS = ('accepts', 'rejects', 'silent')
_STATE_OPERATORS = {'eq': lambda seen, wanted: seen == wanted, 'ne': lambda seen, wanted: seen != wanted}
_INPUT_OPERATORS = {**_STATE_OPERATORS,
                    'lt': lambda value, bound: value < bound, 'le': lambda value, bound: value <= bound,
                    'gt': lambda value, bound: value > bound, 'ge': lambda value, bound: value >= bound}
_ROW = ('id', 'when', 'answer', 'effect', 'replies', 'evidence_refs', 'description')
_SAID = {'accepts': 'accepts', 'rejects': 'rejects', 'silent': 'reports silence'}
_LIMIT = 64


class _Defect(ValueError):
    def __init__(self, where, what):
        super().__init__(what)
        self.where = where


def _need(condition, where, what):
    if not condition:
        raise _Defect(where, what)


def _text(value):
    return type(value) is str and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and value == value and abs(value) != float('inf')


def answer_of(result):
    """`accepts`, `rejects` or `silent` as one execution result (`interface-result/1`) shows the device answered the
    requested operation, else None. A rejection is that operation's last exchange, completed, with a reply the model
    declares as an error. Silence is that exchange without an answer, after the identity verified: it timed out with
    nothing received, or the driver failed on a whole reply that holds nothing but its end (`end_alone`). The echo of
    the request is not an answer either way
    (docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md, decision 4)."""
    if result.get('ok') is True:
        return 'accepts'
    transcript = result.get('transcript') if type(result.get('transcript')) is list else []
    last = next((entry for entry in reversed(transcript) if type(entry) is dict and entry.get('op') != 'delay'), {})
    if result.get('ok') is not False or last.get('operation') != result.get('operation'):
        return None
    if last.get('status') == 'completed' and last.get('device_rejected') is True:
        return 'rejects'
    error = result.get('error') if type(result.get('error')) is dict else {}
    received, echoed = last.get('rx_hex'), last.get('echo_bytes')
    nothing = received == '' or (type(echoed) is int and type(received) is str and len(received) == 2 * echoed)
    silent = last.get('end_alone') is True or (error.get('code') == 'timeout' and last.get('status') == 'attempted'
                                               and nothing)
    return 'silent' if silent and result.get('identity_verified') is True else None


def input_holds(row, parameters):
    """Whether the call's `parameters` meet every `input` test of a listed row. A value that is no number meets no
    test against a number."""
    def meets(test):
        value = parameters.get(test['parameter'])
        return (test['parameter'] in parameters and (_number(value) or not _number(test['value']))
                and _INPUT_OPERATORS[test['operator']](value, test['value']))
    return all(meets(test) for test in row['when'].get('input', ()))


UNCERTAIN_WRITE = 'would leave a write uncertain'
_LATER = 'the refusal answers a later exchange, so what the exchanges before it did stands'


def _status(row, parameters, reading):
    """Whether a listed row holds for a call: True, False, or None when the device cannot show it (an `unobservable`
    condition, or a state read that failed) and no test is false."""
    if not input_holds(row, parameters):
        return False
    unknown = 'unobservable' in row['when']
    for test in row['when'].get('state', ()):
        seen = reading(test['observation'])
        if 'value' not in seen:
            unknown = True
        elif not _STATE_OPERATORS[test['operator']](seen['value'], test['expected']):
            return False
    return None if unknown else True


def _may_apply(rows, parameters, reading):
    """The listed rows of an operation that may be the first whose condition holds for a call with these `parameters`,
    in order: those that `reading` does not rule out, through the first that holds for certain, where the firmware
    stops. A row is left out when a row before it, whose input tests these `parameters` meet, holds whenever it does
    (`_covers`)."""
    found = []
    for row in rows:
        status = _status(row, parameters, reading)
        if status is not False and not any(_covers(before, row, inputs_hold=True) for before in found):
            found.append(row)
        if status is True:
            break
    return found


def _not_read(observation):
    """What `_status` is told of an observation that is not made."""
    return {'observation': observation}


def _hidden(row, reading):
    """The conditions of a listed row that the device cannot show, each `{row, unobservable}` with the row's own text
    or `{row, observation, error}` for a state read that failed."""
    found = [{'row': row['id'], 'unobservable': row['when']['unobservable']}] if 'unobservable' in row['when'] else []
    for test in row['when'].get('state', ()):
        seen = reading(test['observation'])
        if 'value' not in seen and not any(entry.get('observation') == seen['observation'] for entry in found):
            found.append({'row': row['id'], 'observation': seen['observation'], 'error': seen['error']})
    return found


def _once(read):
    """`read` for one moment of a call: each read operation runs once for its arguments, however many of its outputs are
    asked for, and a read that cannot run is a failed result."""
    made = []

    def once(operation, parameters):
        for name, arguments, result in made:
            if (name, arguments) == (operation, parameters):
                return result
        try:
            result = read(operation, parameters)
        except Exception as exc:    # A read that cannot run shows nothing; it is no reason to stop the call.
            result = {'ok': False, 'error': {'message': type(exc).__name__ + ': ' + str(exc)}}
        made.append((operation, parameters, result))
        return result
    return once


def _observed(read, observation):
    """What `read` shows of an observation: `{observation, value}` or `{observation, error}`."""
    result = read(observation['operation'], observation['parameters'])
    if result.get('ok') is True:
        return {'observation': observation, 'value': result['outputs'][observation['output']]}
    return {'observation': observation, 'error': str((result.get('error') or {}).get('message'))}


def _becomes(effect, parameters):
    """The value that a listed effect gives its observation when the request holds these `parameters`."""
    becomes = effect['becomes']
    return becomes['value'] if 'value' in becomes else parameters.get(becomes['parameter'])


def _confirms(model, operation, parameters, effect, seen):
    """Whether the value `seen` of a listed effect's observation is the one that the effect gives it when the request
    of `operation` holds these `parameters`. It may come back in another form: hex digits in the other case, and a
    number that is not whole with the digits that a 32-bit float keeps."""
    value = _becomes(effect, parameters)
    if type(value) is str and type(seen) is str:
        sent = model['operations'][operation]['parameters'].get(effect['becomes'].get('parameter'), {})
        in_hex = sent.get('type') == 'bytes' or _shown_by(model, effect)['kind'] == 'hex'
        return seen.lower() == value.lower() if in_hex else seen == value
    if _number(value) and _number(seen) and not (float(value).is_integer() and float(seen).is_integer()):
        return math.isclose(seen, value, rel_tol=2 ** -23)
    return seen == value


def _shown_by(model, effect):
    """The declared output that a listed effect's observation reads."""
    return model['operations'][effect['observation']['operation']]['outputs'][effect['observation']['output']]


def _changes(row, parameters):
    """The effects of a listed accepts row that say what a request with these `parameters` changes, or None when the
    row says nothing about this request: an argument differs from the one the row is stated for, and no effect takes
    it. For such a request only the effects that take an argument count."""
    stated, taken = row['replies']['parameters'], {effect['becomes'].get('parameter') for effect in row['effect']}
    other = [name for name, value in parameters.items() if name not in stated or stated[name] != value]
    return None if not taken.issuperset(other) else [
        effect for effect in row['effect'] if not other or 'parameter' in effect['becomes']]


def _asked(model, listed, defects, operation, parameters):
    """`(rows, reason)`: the accepts rows that say what a request of `operation` with these `parameters` changes if the
    device carries it out, or no row and the reason why no reading can show that it did not. `listed` and `defects`
    are `listed_rows` of the model's table. An accepts row that the request's own arguments rule out says nothing of
    it, unless they rule out every one: the device may take a value that the table says it refuses."""
    declared, where = model['operations'][operation], 'operations.' + operation
    if declared['effect'] != 'write':
        return [], 'an actuation may have moved something, and no read shows that nothing moved'
    first = next(iter(_exchange_steps(declared)), {}).get('expect', {})
    if not {'reject_line_prefix', 'reject_prefix_hex'} & first.keys():
        return [], _LATER
    for defect in defects:
        if (defect['where'] + '.').startswith(where + '.'):
            return [], f"a row of the operation is not valid ({defect['where']}: {defect['what']})"
    listed = listed.get(operation, ())
    for row in listed:
        if row['answer'] == 'accepts' and not row['effect']:
            return [], f"row '{row['id']}' lists no effect, so no read shows whether the device carried the request out"
        if row['answer'] == 'rejects' and row['effect']:
            return [], f"row '{row['id']}' lists an effect, so the device changes something when it refuses"
    accepted = [row for row in listed if row['answer'] == 'accepts']
    rows = ([row for row in accepted if input_holds(row, parameters)]
            or [row for row in accepted if _changes(row, parameters) is not None])
    for row in rows:
        changes = _changes(row, parameters)
        if changes is None:
            return [], f"row '{row['id']}' is not stated for these arguments"
        for effect in changes:
            numeric = _shown_by(model, effect)['kind'] in meanings.NUMERIC_DECODERS
            if numeric == (type(_becomes(effect, parameters)) is str):
                return [], (f"row '{row['id']}' says that {_name(effect['observation'])} becomes "
                            f"{_becomes(effect, parameters)!r}, which is no " + ('number' if numeric else 'text'))
    return (rows, None) if rows else ([], 'no accepts row says what this request changes')


class WriteCheck:
    """The check of a refusal: whether the kit's own reads show that a write the device refuses changed nothing
    (docs/adr/0011-what-leaves-an-effect-uncertain.md, decision 6).

    `before` reads every state that the rows of the operation list as an effect before the request is sent, and `after`
    reads them again when the device refused it. `reason` says why no reading can show it, as soon as that is known, and
    is None until then. `report` is None unless the device refused the request, and then either

    - `{settled: True, readings}`: every state reads as before. Each reading is `{observation, before, after}`.
      `already_there` is the accepts row whose changes the device showed before the request, if there is one. The
      states are known then too, but not whether the device refused the request or carried it out; or
    - `{settled: False, reason, readings}`, with what was read before the reason was known, if anything.
      `carried_out` is the accepts row whose changes the device shows now and did not show before, if there is one:
      it did what it said it refused."""

    def __init__(self, model, listed, defects, operation, parameters):
        rows, self.reason = _asked(model, listed, defects, operation, parameters)
        self.report, self._readings, self._there = None, [], []
        self._changes = {row['id']: _changes(row, parameters) for row in rows}
        self._confirms = lambda effect, seen: _confirms(model, operation, parameters, effect, seen)
        for effect in (effect for row in listed.get(operation, ()) for effect in row['effect']):
            if effect['observation'] not in [seen['observation'] for seen in self._readings]:
                self._readings.append({'observation': effect['observation']})

    def before(self, read):
        """Read the states with `read(operation, parameters)`, right before each execution of the request. Returns
        `reason`."""
        self._read(_once(read), 'before')
        self._there = self._shown('before')
        return self.reason

    def after(self, results, read):
        """Read the states again when the last of `results`, the executions of the request in order, shows that the
        device refused it. Returns `report`."""
        if answer_of(results[-1]) != 'rejects':
            return None
        sent = [entry for entry in results[-1]['transcript']
                if entry['operation'] == results[-1]['operation'] and entry['op'] != 'delay']
        self.reason = self.reason or (_LATER if len(sent) > 1 else None)
        self._read(_once(read), 'after')
        # A change may be the late one of a sample before it, which the device accepted.
        carried = [] if len(results) > 1 else [row for row in self._shown('after') if row not in self._there]
        changed = [f"{_name(seen['observation'])} was {seen['before']!r} and is {seen['after']!r}"
                   for seen in self._readings if 'after' in seen and seen['after'] != seen['before']]
        self.reason = self.reason or ', '.join(changed) or None
        readings = [seen for seen in self._readings if 'before' in seen]
        self.report = {'settled': self.reason is None, **({'reason': self.reason} if self.reason else {}),
                       **({'already_there': self._there[0]} if self._there and not self.reason else {}),
                       **({'readings': readings} if readings else {}),
                       **({'carried_out': carried[0]} if carried else {})}
        return self.report

    def _read(self, read, moment):
        """Read every state, unless a reason is known, until one cannot be read."""
        for seen in self._readings if self.reason is None else ():
            found = _observed(read, seen['observation'])
            if 'error' in found:
                self.reason = f"{_name(seen['observation'])} cannot be read: {found['error']}"
                break
            seen[moment] = found['value']

    def _shown(self, moment):
        """The rows whose changes all show in the readings of this `moment`; none once a reason is known."""
        shows = lambda effect: any(seen['observation'] == effect['observation']
                                   and self._confirms(effect, seen[moment]) for seen in self._readings)
        return [row for row, changes in self._changes.items()
                if self.reason is None and all(shows(effect) for effect in changes)]


def _name(observation):
    """An observation in a sentence: its operation and output, with the arguments when it has any."""
    parameters = observation['parameters']
    return (observation['operation'] + '.' + observation['output']
            + (' for ' + json.dumps(parameters, sort_keys=True) if parameters else ''))


def _write_check(model, listed, defects, operation, parameters):
    declared = model['operations'][operation]
    try:
        _arguments(declared['parameters'], parameters)
    except ModelError:
        return None
    return None if declared['effect'] == 'read' else WriteCheck(model, listed, defects, operation, parameters)


def write_check(model, table, operation, parameters):
    """The `WriteCheck` of one request of `operation` with these `parameters`, from the behaviour `table` of the valid
    `model`. None for a read, and for arguments that the model refuses: nothing is sent."""
    return _write_check(model, *listed_rows(model, table), operation, parameters)


def _unsent(row, check):
    """Why the request of a listed row is not sent, or None: the answer that the row says the device gives would leave
    an uncertain effect. Silence always does, and a refusal does when `check`, the request's `WriteCheck`, cannot
    show that nothing changed."""
    if check is None or row['answer'] == 'accepts':
        return None
    reason = check.reason or (_LATER if len(row['replies']['steps']) > 1 else None)
    return (UNCERTAIN_WRITE if row['answer'] == 'silent' else
            UNCERTAIN_WRITE + ': ' + reason if reason else None)


def row_call(model, table, operation, parameters, identifier, read, send):
    """One device call of `operation` that names the row `identifier` of the valid `model`'s `table`:
    `(result, report)`.

    `read(operation, parameters)` runs one read observation on the device and returns its execution result;
    `send()` runs the request and returns its execution result. The rows of the operation are taken in order, as the
    firmware checks them, with input tests from `parameters` and state tests read afresh.

    - Refused, nothing sent: `result` is None and `report` is `{id, refused}`. An id the table does not hold for this
      operation, a row that is not valid or that stands after one, and a `rejects` or `silent` row of a write or
      actuate operation whose request would leave an uncertain effect (`_unsent`). Nothing is read either, unless
      only the readings before the request show that a refusal could not be checked.
    - The row does not apply, nothing sent: `result` is None and `report` is
      `{id, condition: 'not_met', holds, readings}`, where `holds` is the row that does apply, or None.
    - Sent: `report` is `{id, condition, answer, mark, readings, effects}`. `condition` is `met`, or `not_observed`
      when the row or one before it has a condition the device cannot show. `answer` is what `answer_of` reads from
      the result. `mark` is `agreed` when the device gave the row's answer and every effect of an `accepts` row read
      back as listed, `differed` when it gave another answer or an effect read back otherwise, and None when the
      result shows no answer or an effect could not be read back. Each reading is `{observation, value}` or
      `{observation, error}`; each effect is `{observation, expected, observed, agreed}` or
      `{observation, expected, error}`. When the device refused a write, `rejection` is the report of its
      `WriteCheck`, and `mark` counts it: `agreed` only when the report shows a refusal, so that it is settled and
      nothing was there already, and `differed` when the device carried the request out, which no row explains.

    A condition that is `not_observed` leaves candidate rows: the rows that may have applied instead, as far as the
    device shows. They are the rows before the named one that were passed over as not observed and, when the named
    row's own condition is not observed, the rows after it up to and including the first that holds. Their conditions
    are read before the request is sent. A candidate row explains the device when it gives the device's answer and,
    for an accepted request, none of the effects it lists reads back otherwise; its effects are read back for that,
    each observation once. When the device did not do what the named row says and a candidate row explains it, the
    call says nothing about the named row: `mark` is None, `predicted_by` names the candidate rows that explain the
    device, and `unobserved` lists each condition the device could not show, the candidate rows' included, in table
    order, as `{row, unobservable}` or `{row, observation, error}`. A difference that no candidate row explains is
    still `differed` (unobserved-conditions in `.scratch/resolved.md`, decision of the user, 2026-11-30)."""
    listed, defects = listed_rows(model, table)
    refused = lambda reason: (None, {'id': identifier, 'refused': reason})
    owner = next((name for name, rows in listed.items() if any(row['id'] == identifier for row in rows)), None)
    if owner is None:
        found = next((defect['what'] for defect in defects if defect.get('row') == identifier), None)
        return refused('the row is not valid: ' + found if found else 'the behaviour table holds no row with this id')
    if owner != operation:
        return refused(f"the row belongs to operation '{owner}'")
    rows = listed[operation]
    row = next(row for row in rows if row['id'] == identifier)
    check = _write_check(model, listed, defects, operation, parameters)
    unsent = _unsent(row, check)
    if unsent:
        return refused(unsent)
    if '_after' in row:
        return refused(f"the row at {row['_after']}, before this one, is not valid, so the table cannot say whether it "
                       'applies first')
    readings, before, after = [], _once(read), _once(read)

    def reading(observation):
        for seen in readings:
            if seen['observation'] == observation:
                return seen
        readings.append(_observed(before, observation))
        return readings[-1]

    candidates, hidden, condition = [], [], None
    for index, candidate in enumerate(rows):
        status = _status(candidate, parameters, reading)
        if candidate is row:
            if status is False:
                holds = next((later['id'] for later in rows[index + 1:]
                              if _status(later, parameters, reading) is True), None)
                return None, {'id': identifier, 'condition': 'not_met', 'holds': holds, 'readings': readings}
            condition = 'met' if status is True and not candidates else 'not_observed'
            if status is None:
                hidden.extend(_hidden(candidate, reading))
                # The rows that apply if this one does not: read now, before the request changes what they read.
                for later in rows[index + 1:]:
                    holds = _status(later, parameters, reading)
                    if holds is not False:
                        candidates.append(later['id'])
                    if holds is None:
                        hidden.extend(_hidden(later, reading))
                    if holds is True:
                        break
            break
        if status is True:
            return None, {'id': identifier, 'condition': 'not_met', 'holds': candidate['id'], 'readings': readings}
        if status is None:
            candidates.append(candidate['id'])
            hidden.extend(_hidden(candidate, reading))
    if check is not None:
        check.before(before)
        unsent = _unsent(row, check)
        if unsent:
            return refused(unsent)
    result = send()
    given, rejection = answer_of(result), None if check is None else check.after([result], after)
    carried_out = 'carried_out' in (rejection or {})

    def read_back(listed):
        """The effects a row lists, as the device shows them after an accepted request."""
        effects = []
        for effect in listed['effect']:
            found = _observed(after, effect['observation'])
            effects.append({'observation': effect['observation'], 'expected': _becomes(effect, parameters), **(
                {'error': found['error']} if 'error' in found else
                {'observed': found['value'],
                 'agreed': _confirms(model, operation, parameters, effect, found['value'])})})
        return effects

    def fits(other):
        """Whether a candidate row says what the device did: its answer and, for an accepted request, no listed effect
        that reads back otherwise. An effect that cannot be read back does not count against it."""
        return other['answer'] == given and not (
            given == 'accepts' and any(effect.get('agreed') is False for effect in read_back(other)))

    effects = read_back(row) if given == 'accepts' and row['answer'] == 'accepts' else []
    report = {'id': identifier, 'condition': condition, 'answer': given, 'mark': None, 'readings': readings,
              'effects': effects, **({} if rejection is None else {'rejection': rejection})}
    if given is not None and (given != row['answer'] or carried_out
                              or any(effect.get('agreed') is False for effect in effects)):
        explained = [other['id'] for other in rows
                     if other['id'] in candidates and not carried_out and fits(other)]
        if explained:
            report['predicted_by'], report['unobserved'] = explained, hidden
        else:
            report['mark'] = 'differed'
    elif (given == row['answer'] and all(effect.get('agreed') is True for effect in effects)
          and (rejection is None or rejection['settled'] and 'already_there' not in rejection)):
        report['mark'] = 'agreed'
    return result, report


def predicted_answer(model, table, operation, parameters, result):
    """For a call of `operation` that named no row: `{answer, rows}` when `result` shows the device rejected the
    request or stayed silent and rows of the valid `model`'s `table` give that answer for these `parameters`, else
    None. No condition is read: a row with a condition on the device may hold (`_may_apply`)."""
    given = answer_of(result)
    if given not in ('rejects', 'silent'):
        return None
    listed, _ = listed_rows(model, table)
    rows = [row['id'] for row in _may_apply(listed.get(operation, ()), parameters, _not_read)
            if row['answer'] == given]
    return {'answer': given, 'rows': rows} if rows else None


def _observation(model, source, where):
    _need(type(source) is dict and set(source) == {'operation', 'parameters', 'output'}, where,
          'an observation is exactly operation, parameters and output')
    observed = model['operations'].get(source['operation']) if type(source['operation']) is str else None
    _need(observed is not None and observed['effect'] == 'read' and not observed.get('preconditions')
          and type(source['output']) is str and source['output'] in observed['outputs'], where,
          'an observation names a read operation of the model without preconditions and one of its outputs')
    try:
        _arguments(observed['parameters'], source['parameters'])
    except ModelError as exc:
        raise _Defect(where, 'observation parameters are not arguments its operation accepts: ' + str(exc)) from None
    return observed['outputs'][source['output']]


def _value(value, decoder, where):
    try:
        meanings.check_value(value, decoder.get('value', meanings.default_value(decoder['kind'])), 'value')
    except ValueError as exc:
        raise _Defect(where, 'not a value the observed output may have: ' + str(exc)) from None


def _when(model, operation, when, where):
    _need(type(when) is dict and set(when) <= {'state', 'input', 'unobservable'}, where,
          'when holds any of state, input and unobservable')
    for key in ('state', 'input'):
        _need(key not in when or (type(when[key]) is list and 1 <= len(when[key]) <= 16), where + '.' + key,
              key + ' is a list of 1 to 16 tests')
    for index, test in enumerate(when.get('state', ())):
        loc = where + '.state.' + str(index)
        _need(type(test) is dict and set(test) == {'observation', 'operator', 'expected'}
              and type(test['operator']) is str and test['operator'] in _STATE_OPERATORS, loc,
              'a state test is exactly observation, operator (eq or ne) and expected')
        _value(test['expected'], _observation(model, test['observation'], loc + '.observation'), loc + '.expected')
    for index, test in enumerate(when.get('input', ())):
        loc = where + '.input.' + str(index)
        _need(type(test) is dict and set(test) == {'parameter', 'operator', 'value'}
              and type(test['operator']) is str and test['operator'] in _INPUT_OPERATORS
              and type(test['parameter']) is str
              and test['parameter'] in operation['parameters'], loc,
              'an input test is exactly parameter (one the operation declares), operator (lt, le, gt, ge, eq or ne) '
              'and value')
        numeric = operation['parameters'][test['parameter']]['type'] in ('integer', 'number')
        _need(_number(test['value']) if numeric else type(test['value']) is str and test['operator'] in ('eq', 'ne'),
              loc, 'a numeric parameter is compared with a finite number; a string or bytes parameter with text, '
                   'by eq or ne')
    _need('unobservable' not in when or _text(when['unobservable']), where + '.unobservable',
          'unobservable is text naming a condition no read operation reports')


def _effect(model, operation, effect, where):
    _need(type(effect) is list and len(effect) <= 16, where, 'effect is a list of at most 16 entries')
    for index, entry in enumerate(effect):
        loc = where + '.' + str(index)
        _need(type(entry) is dict and set(entry) == {'observation', 'becomes'}, loc,
              'an effect is exactly observation and becomes')
        decoder = _observation(model, entry['observation'], loc + '.observation')
        becomes = entry['becomes']
        _need(type(becomes) is dict and len(becomes) == 1 and next(iter(becomes)) in ('value', 'parameter')
              and ('value' in becomes or (type(becomes['parameter']) is str
                                          and becomes['parameter'] in operation['parameters'])), loc + '.becomes',
              'becomes is {"value": v} or {"parameter": name}, a parameter the operation declares')
        if 'value' in becomes:
            _value(becomes['value'], decoder, loc + '.becomes')


def _replies(model, operation, row, where, tested):
    replies = row.get('replies', {'steps': []} if row.get('answer') == 'silent' else None)
    _need(type(replies) is dict and 'steps' in replies and set(replies) <= {'steps', 'parameters'}
          and type(replies['steps']) is list, where, 'replies hold steps and optional parameters, as an entry of '
                                                     'replies.json does')
    exchanges = _exchange_steps(operation)
    count, answer = len(replies['steps']), row.get('answer')
    wanted = {'accepts': count == len(exchanges), 'rejects': 1 <= count <= len(exchanges),
              'silent': count < len(exchanges)}.get(answer if type(answer) is str else None, True)
    _need(wanted, where + '.steps',
          f'this operation has {len(exchanges)} exchange steps: an accepts row replies to each, a rejects row to '
          'those up to the one rejected, and a silent row to those before the one left unanswered')
    usb = model['channel']['type'] == 'usb'
    for index, (step, reply) in enumerate(zip(exchanges, replies['steps'])):
        loc = where + '.steps.' + str(index)
        if type(reply) is dict and 'echo_hex' in reply:
            # The echo the device sends back before the reply, as an entry of interface-replies/3 states it.
            _need(not usb and set(reply) in ({'echo_hex', 'lines'}, {'echo_hex', 'hex'})
                  and _is_hex(reply['echo_hex']) and reply['echo_hex'], loc,
                  'a reply after an echo is {"echo_hex": "<nonempty hexadecimal bytes>"} with either "lines" or "hex"')
            reply = _echoed(reply)[1]
        else:
            _need('echo' not in step, loc,
                  'this step declares an echo, so its reply states the echo the device sends: '
                  '{"echo_hex": "<the echo>", "lines": [...]} or {"echo_hex": "<the echo>", "hex": "..."}')
        if type(reply) is dict:
            _need(set(reply) == {'hex'} and _is_hex(reply['hex'])
                  and (bool(reply['hex']) == (_receive_bound(step['rx']) > 0) if usb else bool(reply['hex'])), loc,
                  'a binary reply is {"hex": "<hexadecimal bytes>"}')
        else:
            _need(not usb and step['rx']['mode'] not in ('frame', 'frames') and type(reply) is list
                  and 1 <= len(reply) <= 4096
                  and all(type(line) is str and line.isascii() and '\n' not in line and '\r' not in line
                          for line in reply), loc,
                  'a reply is a nonempty list of ASCII lines without terminators, or {"hex": ...} for bytes')
    parameters = replies.get('parameters', default_parameters(operation['parameters']))
    _need(type(parameters) is dict, where + '.parameters', 'parameters must be an object')
    # Input tests that are themselves wrong have their own defect.
    _need(not tested or input_holds(row, parameters), where + '.parameters',
          "these parameters do not meet the row's own input tests")
    return {'steps': replies['steps'], 'parameters': parameters}


def _listed(model, name, index, row, seen):
    """The defects of one row and, when it has none, the row as listed: its replies with their parameters filled."""
    where = f'operations.{name}.rows.{index}'
    operation = model['operations'][name]
    if type(row) is not dict or not set(row) <= set(_ROW):
        return [(where, 'a row holds ' + ', '.join(_ROW) + ' and nothing else')], None
    defects, replies = [], None
    identifier = row.get('id')
    if not (_text(identifier) and len(identifier) <= 128 and identifier == identifier.strip()):
        defects.append((where + '.id', 'id is text of at most 128 characters, not blank'))
    elif identifier in seen:
        defects.append((where + '.id', 'row id is used twice in the table'))
    else:
        seen.add(identifier)
    if row.get('answer') not in ANSWERS:
        defects.append((where + '.answer', 'answer is accepts, rejects or silent'))
    if not (type(row.get('evidence_refs')) is list and 1 <= len(row['evidence_refs']) <= 32
            and all(_text(ref) for ref in row['evidence_refs'])):
        defects.append((where + '.evidence_refs', 'evidence_refs cites the code the row was read from: 1 to 32 texts'))
    if not _text(row.get('description')):
        defects.append((where + '.description', 'description is text that is not blank'))
    tested = True
    for part in ('when', 'effect', 'replies'):
        try:
            if part == 'when':
                _when(model, operation, row.get('when'), where + '.when')
            elif part == 'effect':
                _effect(model, operation, row.get('effect', []), where + '.effect')
            else:
                replies = _replies(model, operation, row, where + '.replies', tested)
        except _Defect as defect:
            tested = tested and part != 'when'
            defects.append((defect.where, str(defect)))
    return defects, None if defects else {**row, 'effect': row.get('effect', []), 'replies': replies}


def _tests(row):
    """The state and input tests of a listed row, each as `(subject, operator, value)`: the subject is the observation
    or the parameter the test reads."""
    when = row['when']
    return ([('state' + json.dumps(test['observation'], sort_keys=True), test['operator'], test['expected'])
             for test in when.get('state', ())]
            + [('input' + test['parameter'], test['operator'], test['value']) for test in when.get('input', ())])


def _entails(have, bound, want, limit):
    """Whether every value that passes the test (`have`, `bound`) passes the test (`want`, `limit`). Bounds are
    compared as real numbers, so `gt 3` is not taken to give `ge 4`."""
    if have == 'eq':
        return _INPUT_OPERATORS[want](bound, limit)
    if have == 'ne' or want == 'eq':
        return have == want and bound == limit
    if want == 'ne':
        return _INPUT_OPERATORS[{'lt': 'ge', 'le': 'gt', 'gt': 'le', 'ge': 'lt'}[have]](limit, bound)
    if have[0] != want[0]:
        return False
    inside = (have, want) in (('le', 'lt'), ('ge', 'gt'))    # A closed end fits an open one only strictly within it.
    return _INPUT_OPERATORS[have[0] + ('t' if inside else 'e')](bound, limit)


def _covers(earlier, row, inputs_hold=False):
    """Whether the listed row `earlier` holds whenever `row` does: it has no `unobservable` condition, and each of its
    tests follows from one test of `row` on the same observation or parameter. With `inputs_hold`, the call at hand
    is known to meet the input tests of `earlier`, and only its state tests are compared. Tests are compared one
    with one: what only several tests together give is not found."""
    mine = _tests(row)
    return 'unobservable' not in earlier['when'] and all(
        any(subject == about and _entails(have, bound, want, limit) for about, have, bound in mine)
        for subject, want, limit in _tests(earlier) if not (inputs_hold and subject.startswith('input')))


def listed_rows(model, table):
    """`(rows, defects)`: the valid rows of `table` for each operation of the valid `model`, in the table's order,
    and what is wrong with the rest. A table that is not the schema lists nothing. A row never applies, and is not
    listed, when a row before it holds whenever it does (`_covers`): the firmware stops there. A listed row that
    stands after a row that is not valid names that row's place as `_after`."""
    if not (type(table) is dict and set(table) == {'schema', 'operations'} and table['schema'] == SCHEMA
            and type(table['operations']) is dict):
        return {}, [{'where': 'behaviour', 'what': 'expected {"schema": "' + SCHEMA + '", "operations": {...}}'}]
    rows, defects, seen = {}, [], set()
    for name in table['operations']:
        if name not in model['operations']:
            defects.append({'where': 'operations.' + str(name), 'what': 'not an operation of the model'})
    for name in model['operations']:
        entry = table['operations'].get(name)
        if not (type(entry) is dict and set(entry) == {'rows'} and type(entry['rows']) is list
                and 1 <= len(entry['rows']) <= _LIMIT):
            defects.append({'where': 'operations.' + name,
                            'what': f'every operation of the model needs {{"rows": [...]}} with 1 to {_LIMIT} rows'})
            continue
        rows[name], broken = [], None
        for index, row in enumerate(entry['rows']):
            found, listed = _listed(model, name, index, row, seen)
            identifier = row.get('id') if type(row) is dict and type(row.get('id')) is str else None
            defects.extend({'where': where, 'what': what, **({} if identifier is None else {'row': identifier})}
                           for where, what in found)
            first = None if listed is None else next(
                (earlier['id'] for earlier in rows[name] if _covers(earlier, listed)), None)
            if first is not None:
                defects.append({'where': f'operations.{name}.rows.{index}.when', 'row': identifier,
                                'what': f"the row never applies: row '{first}' before it holds whenever this one "
                                        'would, and the firmware stops at the first row whose condition holds'})
            elif listed is not None:
                rows[name].append({**listed, '_where': f'operations.{name}.rows.{index}',
                                   **({} if broken is None else {'_after': broken})})
            else:
                broken = broken or f'operations.{name}.rows.{index}'
    return rows, defects


def _replay(model, name, row, identity):
    """The driver's answer when the scripted device replies as `row` predicts: `(answer, result, unread)`. The
    identity operation's replies come first, as in every execution; a silent row's unanswered exchange times out.
    `unread` says the driver did not read everything the row replies with: bytes the device sent, which the next
    request would take for its reply, or a reply to an exchange the driver never reached."""
    first = model['identity']['operation']
    replies = {'operations': {first: identity, name: row['replies']}}
    script, _ = _script(model, replies, name, row['replies']['parameters'], b'\n', declared=True)
    declared = len(script)
    if row['answer'] == 'silent' or len(row['replies']['steps']) < len(_exchange_steps(model['operations'][name])):
        index = len(row['replies']['steps'])
        step = _exchange_steps(model['operations'][name])[index]
        # On a stream, the silence of a step that sends nothing follows the reply before it, as its reply would.
        script.append((b'', 'timeout', _receive_bound(step['rx']) > 0, step['rx']['mode'] == 'frame')
                      if model['channel']['type'] == 'usb' else
                      (b'', 'timeout', index > 0 and not _encode(step['tx'], row['replies']['parameters'])))
    device = ScriptedStream(script, 0)
    result = _execute(model, name, row['replies']['parameters'], device)
    state = device.state()
    unread = device.cursor < declared or not (state['serial_exhausted'] and state['stream_buffer_empty'])
    return answer_of(result), result, unread


def _candidates(text, spec):
    """The values of a parameter that its text field `text` can stand for: only values the parameter allows, so a
    search over adjacent fields follows no cut that a bound already rules out."""
    if spec['type'] == 'string':
        return [text] if text in spec['enum'] else []
    values = []
    for convert in ((int,) if spec['type'] == 'integer' else (int, float)):
        try:
            value = convert(text)
        except ValueError:
            continue
        if str(value) == text and spec['minimum'] <= value <= spec['maximum']:
            values.append(value)
    return values


def _sends(parts, specs, data, start=0, index=0, found=None):
    """Whether the request template `parts` of an operation with parameters `specs` can encode exactly `data`: its
    literal parts match in place and each argument field holds a value its parameter allows."""
    found = {} if found is None else found
    if index == len(parts):
        if start != len(data):
            return False
        arguments = {**default_parameters(specs), **found}
        try:
            _arguments(specs, arguments)
            return _encode(parts, arguments) == data
        except (ModelError, struct.error, ValueError, TypeError, KeyError):
            return False
    part = parts[index]
    if 'check' in part:
        return _sends(parts, specs, data, start + len(checks.encode(part['check'], b'', part['byteorder'])), index + 1,
                      found)
    if 'arg' not in part:
        literal = bytes.fromhex(part['hex']) if 'hex' in part else part['text'].encode('utf-8')
        return data.startswith(literal, start) and _sends(parts, specs, data, start + len(literal), index + 1, found)
    name, form = part['arg'], part['format']
    if form in _FORMATS or form in _LENGTH_FORMATS:
        code = (_FORMATS.get(form) or _LENGTH_FORMATS[form])[0]
        end = start + struct.calcsize(code)
        if end > len(data):
            return False
        value = {} if form in _LENGTH_FORMATS else {name: struct.unpack(code, data[start:end])[0]}
        if form in _FORMATS and specs[name]['type'] == 'integer' and type(value[name]) is not int:
            return False
        return _sends(parts, specs, data, end, index + 1, {**value, **found})
    longest = specs[name]['max_length'] if form == 'raw' else 64
    for end in range(start + 1, min(len(data), start + longest) + 1):
        chunk = data[start:end]
        try:
            values = [chunk.hex()] if form == 'raw' else _candidates(chunk.decode('ascii'), specs[name])
        except UnicodeDecodeError:
            break
        if any(_sends(parts, specs, data, end, index + 1, {name: value, **found}) for value in values):
            return True
    return False


_SAMPLES = 256


def _samples(specs, bounds):
    """`(samples, combinations)`: arguments to try a request template with. Each parameter takes its least and its
    greatest value, each text it may choose, and each of `bounds`, the least and greatest numbers the model's
    operations take, that lies in its range; every combination is a sample. Two ranges that meet share an end of one
    of them, so a request two operations can both send through number fields is among the combinations. At most
    `_SAMPLES` are tried, each once, each parameter's first and last choice first; `combinations` says how many
    there are."""
    choices = {}
    for name, spec in specs.items():
        if spec['type'] == 'bytes':
            values = ['00' * spec['min_length'], '00' * spec['max_length']]
        elif spec['type'] == 'string':
            values = spec['enum']
        else:
            values = [spec['minimum'], *(bound for bound in bounds if spec['minimum'] < bound < spec['maximum']
                                         and (spec['type'] == 'number' or type(bound) is int)), spec['maximum']]
        choices[name] = list(dict.fromkeys(values))
    ends = dict.fromkeys(tuple(values[end] for values in choices.values()) for end in (0, -1))
    rest = (combination for combination in itertools.product(*choices.values()) if combination not in ends)
    tried = itertools.islice(itertools.chain(ends, rest), _SAMPLES)
    return [dict(zip(choices, combination)) for combination in tried], math.prod(map(len, choices.values()))


def _other_tasks(model):
    """`(defects, inconclusive)`: a defect for each exchange before an operation's last that sends what another
    operation's last can send, and an entry for each such exchange with more argument combinations than were tried
    and no defect found among them."""
    last = {name: steps[-1] for name, operation in model['operations'].items()
            for steps in [[step for step in operation['steps'] if step['op'] == 'exchange']] if steps}
    defects, inconclusive = [], []
    bounds = sorted({spec[end] for operation in model['operations'].values()
                     for spec in operation['parameters'].values() if spec['type'] in ('integer', 'number')
                     for end in ('minimum', 'maximum')})
    for name, operation in model['operations'].items():
        for index, step in enumerate(operation['steps']):
            if step['op'] != 'exchange' or step is last.get(name):
                continue
            sent = set()
            samples, combinations = _samples(operation['parameters'], bounds)
            for arguments in samples:
                try:
                    sent.add(_encode(step['tx'], arguments))
                except (struct.error, ValueError, TypeError, KeyError):
                    continue
            other = next((other for other, request in last.items() if other != name and any(
                _sends(request['tx'], model['operations'][other]['parameters'], data) for data in sent if data)), None)
            if other is not None:
                defects.append({'where': f'operations.{name}.steps.{index}',
                                'what': f"sends the request of operation '{other}'. An operation sends the commands "
                                        'the firmware requires for its own task and nothing else: where the firmware '
                                        'rejects or ignores the request the device\'s answer is the result, and the '
                                        'caller owns the other step'})
            elif combinations > len(samples):
                inconclusive.append({'where': f'operations.{name}.steps.{index}',
                                     'what': f'tried {len(samples)} of {combinations} argument combinations and found '
                                             'no request of another operation; one among the rest is not ruled out'})
    return defects, inconclusive


def _unlisted_rejections(model, listed):
    """A defect for each rejection frame of a `frames` receive that no listed `rejects` row of its operation replies
    with at that step. A rejection frame says the firmware can refuse the request, and the table says when
    (docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md, decision 7)."""
    defects = []
    for name, rows in listed.items():
        exchange = -1
        for index, step in enumerate(model['operations'][name]['steps']):
            if step['op'] not in ('exchange', 'usb_control'):
                continue
            exchange += 1
            if step['rx']['mode'] != 'frames':
                continue
            specs = checks.frames_spec(step['rx'])
            replied = set(_accepted_frames(specs, step['expect']))
            for row in rows:
                steps = row['replies']['steps']
                last = _echoed(steps[-1])[1] if steps else None
                if row['answer'] == 'rejects' and len(steps) == exchange + 1 and type(last) is dict:
                    try:
                        replied.add(checks.select_frame(bytes.fromhex(last['hex']), specs)[0])
                    except checks.FrameError:
                        pass
            defects += [{'where': f'operations.{name}.steps.{index}.rx.frames.{frame}',
                         'what': f"no rejects row replies with this rejection frame (sync {spec['sync'].hex()}). "
                                 'List the condition under which the firmware sends it, or remove the frame'}
                        for frame, spec in enumerate(specs) if frame not in replied]
    return defects


_SIGNS = re.compile(r'((?:(?<!\w)-)?\d+(?:\.\d+)?)|\S', re.ASCII)


def _signs(value):
    """The numbers in a value and its other characters, in order and without blanks. What is no text is read as
    JSON."""
    text = value if type(value) is str else json.dumps(value, sort_keys=True)
    return [float(found[1]) if found[1] else found[0] for found in _SIGNS.finditer(text)]


def _agree(one, another, arguments):
    """Whether two sequences are equal but for the arguments of the two requests that they are about: where the one
    holds what its request gives for an argument, the other may hold what its own gives for the same. `arguments`
    holds these pairs of sequences. Every way to match them is tried, since one argument may begin like another."""
    places = [(0, 0)]
    seen = set(places)
    while places:
        at, to = places.pop()
        if (at, to) == (len(one), len(another)):
            return True
        for mine, theirs in [*arguments, (one[at:at + 1], one[at:at + 1])]:
            place = at + len(mine), to + len(theirs)
            if place not in seen and one[at:place[0]] == mine and another[to:place[1]] == theirs:
                seen.add(place)
                places.append(place)
    return False


def _same(value, row, another, other):
    """Whether a value about the listed row `row` and another about `other` are equal. Between rows stated for
    different arguments they are when they hold the same numbers and other characters but for these arguments."""
    mine, theirs = [one['replies']['parameters'] for one in (row, other)]
    if mine == theirs:
        return value == another
    return _agree(_signs(value), _signs(another),
                  [(_signs(str(mine[name])), _signs(str(theirs[name]))) for name in mine])


def _stated(step, reply):
    """The bytes of a reply that a row states for `step`, without the echo before it and, for a declared frame, without
    what follows its body: its check only repeats the rest."""
    data = _reply_bytes(step, _echoed(reply)[1])
    if step['rx']['mode'] not in ('frame', 'frames'):
        return data
    return data[:checks.frame_data_end(data, _frame_read(data, step['rx'])[1])]


def _alike(steps, row, other):
    """Whether the device answers two listed rows alike: their replies differ at most by the arguments of the request.
    A request that holds a number in binary or a check gets them back byte by byte as it sent them."""
    stated = lambda one: [_stated(step, reply) for step, reply in zip(steps, one['replies']['steps'])]
    replies = list(zip(stated(row), stated(other)))
    if all('check' not in part and part.get('format', 'ascii') == 'ascii' for step in steps for part in step['tx']):
        return all(_same(mine.decode('latin-1'), row, theirs.decode('latin-1'), other) for mine, theirs in replies)
    sent = lambda one: [part for step in steps for part in _encoded_parts(step['tx'], one['replies']['parameters'])]
    return all(_agree(mine, theirs, list(zip(sent(row), sent(other)))) for mine, theirs in replies)


def _shows(rows, steps, row, other):
    """Whether a listed accepts row shows what the request does in the accepts row `other` of the same operation.

    - `other` lists states that take an argument of the request: each holds after the row too, for its own arguments.
    - `other` lists fixed states alone, and which of them the request is for is not known: one of them holds after the
      row too, or the row switches it to another.
    - Neither row lists an effect, since no read shows what the request does: the reply has to tell, and the row shows
      less when its reply is the end alone and the reply in `other` holds more.

    A state holds after a row that lists it or, when the row lists none for that observation, names it in its
    condition. A row switches a state when it could not apply had the state it lists held before the request."""
    if not other['effect']:
        alone = lambda one: [_only_end(_stated(step, reply), step['rx'])
                             for step, reply in zip(steps, one['replies']['steps'])]
        return bool(row['effect']) or not any(mine and not theirs for mine, theirs in zip(alone(row), alone(other)))
    parameters = row['replies']['parameters']
    state = lambda effect: effect['becomes'].get('value', parameters.get(effect['becomes'].get('parameter')))

    def of(effect, entries):
        """The effects or state tests of the row that read what `effect` reads, be it for the row's own arguments."""
        return [entry for entry in entries if _same(entry['observation'], row, effect['observation'], other)]

    def holds(effect):
        seen = [state(mine) for mine in of(effect, row['effect'])] or [
            test['expected'] for test in of(effect, row['when'].get('state', ())) if test['operator'] == 'eq']
        if 'parameter' in effect['becomes']:
            return state(effect) in seen
        return any(_same(value, row, state(effect), other) for value in seen)

    def switched(effect):
        return any(row not in _may_apply(rows, parameters, lambda seen: (
            {'value': state(mine)} if seen == mine['observation'] else _not_read(seen)))
            for mine in of(effect, row['effect']))
    asked = [effect for effect in other['effect'] if 'parameter' in effect['becomes']]
    return all(map(holds, asked)) if asked else any(holds(effect) or switched(effect) for effect in other['effect'])


def _beside(row, accepted, met):
    """The accepts rows that the accepts row `row` is compared with: those that one request can meet as well. The
    request that `row` is stated for goes first: if it can meet a row that lists an effect, that says what this
    request does, and the rows that only another request can meet are left out. `met` holds, by the id of each row of
    `accepted`, the ids of the rows that the request it is stated for can meet."""
    def share(requests):
        return [other for other in accepted if other is not row
                and any({row['id'], other['id']} <= met[request['id']] for request in requests)]
    own = share([row])
    return own if any(other['effect'] for other in own) else share(accepted)


def _hidden_answers(model, listed, results):
    """A defect for each implemented accepts row of a write or an actuation whose answer the driver hides: one request
    can meet the row and another accepts row (`_beside`), the device answers that one otherwise, the driver reports
    the same success for both, and no row that the device answers like this one shows what the request does in the
    other (`_shows`). Where only the arguments decide which of two rows holds, nothing is hidden: the caller knows
    them. `results` holds the replay of each implemented row by its id."""
    defects = []
    for name, rows in listed.items():
        if model['operations'][name]['effect'] == 'read':
            continue
        steps, named = _exchange_steps(model['operations'][name]), {}
        accepted = [row for row in rows if row['answer'] == 'accepts' and row['id'] in results]
        met = {row['id']: {one['id'] for one in _may_apply(rows, row['replies']['parameters'], _not_read)}
               for row in accepted}
        reported = {row['id']: results[row['id']]['outputs'] for row in accepted}
        for row in accepted:
            alike = [like for like in accepted if _alike(steps, row, like)]
            other = next((other['id'] for other in _beside(row, accepted, met) if named.get(other['id']) != row['id']
                          and _same(reported[row['id']], row, reported[other['id']], other)
                          and not any(_shows(rows, steps, like, other) for like in alike)), None)
            if other is None:
                continue
            named[row['id']] = other
            defects.append({'where': row['_where'], 'row': row['id'],
                            'what': f"the device answers this row otherwise than row '{other}', the driver "
                                    'reports the same success for both, and this row does not show what the request '
                                    'does in the other. If the device did not carry the request out, let the step '
                                    'require the confirmation and list the row as rejects or silent. If the reply '
                                    "confirms a state that held already, list that state in the row's effect. If "
                                    'only their arguments make the replies differ, state both rows for the same '
                                    "ones. Otherwise hand the device's words on as an output"})
    return defects


def _passes_the_end_alone(model, name, row, identity, listed):
    """Whether the driver takes a reply that holds nothing but its end, behind the echo its step declares, for an
    acceptance of the exchange that a listed silent row leaves unanswered. Never where the receive rule names no end,
    nor where an accepts row states that reply: there the device accepts in this way."""
    index, parameters = len(row['replies']['steps']), row['replies']['parameters']
    step = _exchange_steps(model['operations'][name])[index]
    end = _end_bytes(step['rx'])
    if end is None or any(_only_end(_stated(step, other['replies']['steps'][index]), step['rx'])
                          for other in listed[name] if other['answer'] == 'accepts'):
        return False
    echo = _echo(step, _encoded_parts(step['tx'], parameters))
    reply = {'hex': end.hex(), **({} if echo is None else {'echo_hex': echo.hex()})}
    replies = {'steps': [*row['replies']['steps'], reply], 'parameters': parameters}
    _, result, _ = _replay(model, name, {**row, 'answer': 'accepts', 'replies': replies}, identity)
    asked = [entry for entry in result['transcript'] if entry['operation'] == name and entry['op'] != 'delay']
    return result['ok'] or len(asked) > index + 1


def _behind_request(step, reply, parameters):
    """What a stated reply holds behind the request when it begins with it, sent back on a line of its own; else
    None."""
    try:
        sent = _encode(step['tx'], parameters).strip(b'\r\n')
    except (struct.error, ValueError, TypeError, KeyError):
        return None
    data = _echoed(reply)[0] + _stated(step, reply)
    return data[len(sent):] if sent and re.match(re.escape(sent) + rb'[\r\n]', data) else None


def _undeclared_echoes(model, listed):
    """A defect for each exchange that declares no `echo` although an accepted reply to it begins with the request sent
    back and holds more than that and its end. A console sends an echo whether or not the device carries the request
    out, so a check that the echo meets takes an ignored request for a done one. Where a row states a reply without
    it, the device repeats the request as part of an answer, and there is no echo to declare."""
    defects = []
    if model['schema'] != MODEL_SCHEMA or model['channel']['type'] == 'usb':
        return defects
    for name, rows in listed.items():
        for index, step in enumerate(_exchange_steps(model['operations'][name])):
            if 'echo' in step or step['rx']['mode'] not in ('lines', 'until', 'up_to'):
                continue
            replies = [(row, _behind_request(step, row['replies']['steps'][index], row['replies']['parameters']))
                       for row in rows if index < len(row['replies']['steps'])]
            more = [row['id'] for row, rest in replies if row['answer'] == 'accepts' and rest is not None
                    and rest.strip(b'\r\n') and not _only_end(rest, step['rx'])]
            if more and all(rest is not None for _, rest in replies):
                defects.append({'where': f'operations.{name}.steps.{index}', 'row': more[0],
                                'what': 'the reply begins with the request sent back, and the step declares no echo. '
                                        'Declare it, and state it before the reply in each row: a console sends it '
                                        'whether or not the device carries the request out'})
    return defects


def behaviour_check(model, table):
    """Check a behaviour table against its model, offline: `{ok, defects, rows}`.

    - Listed: the table is valid, every operation of the model has a row, and every rejection frame of a `frames`
      receive is the reply of a `rejects` row that ends at its step. Each defect is `{where, what}`, with the `row`
      id when it has one.
    - Implemented: each listed row's `replies`, run through the model's own engine over the scripted device that
      qualification uses, give the row's answer and are read whole. `rows` holds
      `{id, operation, answer, implemented}` for each listed row, in order, with a `reason` when it is not
      implemented, the text of its `unobservable` condition when its `when` holds one, and `unsent`, why no call
      tests the row on a device, when its answer would leave an uncertain effect (`_unsent`). A row that is not
      implemented is a defect, except a `rejects` or `silent` row whose parameters the model refuses before the
      device is contacted: which values an operation sends is the model's declaration, so that row is reported and
      nothing more.
    - Told apart (run-faults ticket 10, in `.scratch/resolved.md`): what a console sends for a request that it ignores
      does not pass for an acceptance. The driver does not accept the end of a reply alone where a row says `silent`
      (`_passes_the_end_alone`), does not report the same success for answers that the device tells apart, unless the
      rows show that the request did the same (`_hidden_answers`), and declares the echo of a request where a reply
      begins with it (`_undeclared_echoes`).
    - No other task's command: an exchange before an operation's last must not send a request that another
      operation's last exchange can send. The requests are tried at the ends of the arguments' ranges; an exchange
      with more combinations than are tried is listed under `inconclusive`, which is left out when empty.

    `ok` is true when there is no defect. A model that is not valid lists no row; its own validation says why."""
    if not validate_model(model)['ok']:
        return {'ok': False, 'rows': [], 'defects': [{'where': 'model', 'what': 'the model is not valid, so its '
                                                                                    'table cannot be checked'}]}
    listed, defects = listed_rows(model, table)
    first = model['identity']['operation']
    identity = next((row['replies'] for row in listed.get(first, ()) if row['answer'] == 'accepts'), None)
    if listed and identity is None and not any(defect['where'].startswith('operations.' + first) for defect in defects):
        defects.append({'where': 'operations.' + first, 'what': 'the identity operation needs an accepts row: its '
                                                                'replies come first when any row is replayed'})
    rows, results, unlisted = [], {}, list(defects)
    for name, entries in listed.items():
        for row in entries:
            entry = {'id': row['id'], 'operation': name, 'answer': row['answer'], 'implemented': False}
            if 'unobservable' in (row.get('when') or {}):
                entry['unobservable'] = row['when']['unobservable']
            unsent = _unsent(row, _write_check(model, listed, unlisted, name, row['replies']['parameters']))
            if unsent:
                entry['unsent'] = unsent
            rows.append(entry)
            try:
                _arguments(model['operations'][name]['parameters'], row['replies']['parameters'])
            except ModelError as exc:
                entry['reason'] = ('the model refuses these parameters before the device is contacted (' + exc.where
                                   + ': ' + str(exc) + '), so the driver cannot report the device\'s answer')
                if row['answer'] == 'accepts':
                    defects.append({'where': row['_where'], 'row': row['id'],
                                    'what': 'the row says the firmware accepts the request, but ' + entry['reason']})
                continue
            if identity is None:
                entry['reason'] = 'no accepts row of the identity operation to replay before it'
                continue
            given, result, unread = _replay(model, name, row, identity)
            if given == row['answer'] == 'silent' and _passes_the_end_alone(model, name, row, identity, listed):
                entry['reason'] = 'the driver takes the end of a reply alone for an acceptance'
                defects.append({'where': row['_where'], 'row': row['id'],
                                'what': 'the row says the firmware is silent, but ' + entry['reason'] + '. A console '
                                        'sends that end for a request it ignores too: let the step require the '
                                        'confirmation, or state the end alone in an accepts row where the firmware '
                                        'accepts in this way'})
                continue
            if given == row['answer'] and not unread:
                entry['implemented'], results[row['id']] = True, result
                continue
            if given == row['answer']:
                entry['reason'] = 'the driver leaves part of the row\'s replies unread'
                defects.append({'where': row['_where'], 'row': row['id'],
                                'what': entry['reason'] + ', and the next request would take it for its reply. A '
                                        'reply\'s read bound covers everything the firmware sends for the request: '
                                        'in a lines reply, max_lines is the most lines it sends'})
                continue
            error = result.get('error') or {}
            entry['reason'] = ('with the row\'s replies the driver ' + (_SAID[given] if given else 'fails otherwise ('
                               + str(error.get('code')) + ': ' + str(error.get('message')) + ')'))
            defects.append({'where': row['_where'], 'row': row['id'],
                            'what': 'the row says the firmware ' + _SAID[row['answer']].replace('reports silence',
                                    'is silent') + ', but ' + entry['reason'] + '. A rejection is a reply the step\'s '
                                    'reject_line_prefix or reject_prefix_hex names; silence is no reply before the '
                                    'deadline, or only the echo and the end of the reply'})
    defects.extend(_hidden_answers(model, listed, results))
    defects.extend(_undeclared_echoes(model, listed))
    defects.extend(_unlisted_rejections(model, listed))
    others, inconclusive = _other_tasks(model)
    defects.extend(others)
    return {'ok': not defects, 'defects': defects, 'rows': rows,
            **({'inconclusive': inconclusive} if inconclusive else {})}

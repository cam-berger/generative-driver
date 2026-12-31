"""A request that the device ignores while its console still sends the echo and the end of the reply: what the runtime
reads in it, what the behaviour table's check says of a driver that takes it for an acceptance, and what a whole run
does with both (run-faults ticket 10, in `.scratch/resolved.md`).

The device is the invented bench shell of `reply_shape_devices`, which ignores `level <n>` while it is busy. Workers
are scripted, devices are localhost sockets and homes are temporary: no model runs and no hardware is involved."""
import copy
import unittest
from pathlib import Path

import reply_shape_devices as shell
import test_input_paths as generic
from input_path_fixtures import RunCase, sha256
from interface_runtime.behaviour import answer_of, behaviour_check
from interface_runtime.engine import execute, validate_model
from interface_runtime.evidence import check_probe, run_samples
from test_behaviour_table import behaviour, dimmer, observe, row
from worker_texts import model_document, one_line

# The receive rules a worker may read the shell by. Under `LINE` the shell ends its reply to `level <n>` with a line
# of its own, `ready`, in place of the prompt.
PROMPT = {'mode': 'lines', 'max_bytes': 256, 'end': {'prompt': '> '}, 'max_lines': 4}
LINE = {'mode': 'lines', 'max_bytes': 256, 'end': {'line_equals': 'ready'}, 'max_lines': 4}
UNTIL = {'mode': 'until', 'max_bytes': 256, 'delimiter_hex': b'> '.hex()}
COLOURED = {**UNTIL, 'delimiter_hex': b'\x1b[0m> '.hex()}
UP_TO = {'mode': 'up_to', 'max_bytes': 256}

LEVEL = observe('read_level', 'level')
REQUESTED = [{'observation': LEVEL, 'becomes': {'parameter': 'level'}}]
BUSY = {'unobservable': 'the shell is busy storing'}
WORDS = {'said': {'from': 'done', 'kind': 'line_text', 'line': 0, 'description': 'What the shell says.'}}
NUMBER = {'type': 'integer', 'minimum': 0, 'maximum': 9}


def argument(name):
    """The part of a request that sends the argument `name` as text."""
    return {'arg': name, 'format': 'ascii'}


def level_is(value):
    """As a condition the state, and as an effect the list, that says the level is `value`."""
    return ({'state': [{'observation': LEVEL, 'operator': 'eq', 'expected': value}]},
            [{'observation': LEVEL, 'becomes': {'value': value}}])


def write(rx, *, echo=True, text=None, **expect):
    """The exchange that sends `level <n>`, or the literal `text`, and reads the reply by `rx`. `expect` is what the
    driver asks of the reply; without `echo` the step leaves the echo in it."""
    parts = [{'text': 'level '}, argument('level')] if text is None else [{'text': text}]
    step = shell.command(parts, 'done', 4)
    step.update(rx=rx, expect={'reject_line_prefix': ['ERR'], **expect})
    if not echo:
        del step['echo']
    return step


def said(step, sent, *lines):
    """The shell's reply to the command `sent` as a table states it for `step`: the echo, the `lines`, the end."""
    lines = [*lines, 'ready' if step['rx'].get('end') == LINE['end'] else
             bytes.fromhex(step['rx'].get('delimiter_hex', b'> '.hex())).decode('ascii')]
    if 'echo' not in step:
        lines, echo = [sent, *lines], {}
    else:
        echo = {'echo_hex': (sent + '\r\n').encode('ascii').hex()}
    if step['rx']['mode'] != 'lines':
        return {**echo, 'hex': '\r\n'.join(lines).encode('ascii').hex()}
    return {**echo, 'lines': lines} if echo else lines


def accepts(name, step, *lines, effect=(), when=None, level=7):
    """The row `set_level.<name>`: the shell accepts `level <level>` and says `lines`."""
    parameters = {'level': level} if any('arg' in part for part in step['tx']) else {}
    return row('set_level.' + name, 'accepts', [said(step, f'level {level}', *lines)], when=when, effect=effect,
               parameters=parameters)


SILENT = row('set_level.busy', 'silent', [], when=BUSY, parameters={'level': 7})


def check(step, *rows, **operation):
    """What the check says of the shell whose write is `step`, and `operation` besides, with the table's `rows` for it:
    each defect as `(row, place, text)`."""
    model, table = shell.shell_model(), shell.shell_behaviour()
    model['operations']['set_level'].update(steps=[step], **operation)
    table['operations']['set_level']['rows'] = copy.deepcopy(list(rows))
    return defects(model, table)


def defects(model, table):
    valid = validate_model(model)
    assert valid['ok'], valid
    return [(defect.get('row'), defect['where'], defect['what'])
            for defect in behaviour_check(model, table)['defects']]


# A driver that takes the end of a reply alone for an acceptance, under each receive rule that lets a worker write one.
WRONG = {'until the prompt': write(UNTIL, contains_text='> '),
         'up to a count of bytes': write(UP_TO, contains_text='> '),
         'lines to a completion line': write(LINE, final_line_equals='ready'),
         'lines to the prompt, behind an echo it does not declare': write(PROMPT, echo=False,
                                                                          first_line_prefix='level ')}
RIGHT = {'until the prompt': write(UNTIL, contains_text='OK'),
         'up to a count of bytes': write(UP_TO, contains_text='OK'),
         'lines to a completion line': write(LINE, contains_line='OK'),
         'lines to the prompt': write(PROMPT, final_line_equals='OK')}


class ReadingTests(unittest.TestCase):
    """What one execution shows of a request the device ignored."""

    def ask(self, model, replies, operation='set_level', parameters=None):
        """The result of one call on a shell that sends `replies`, each behind the echo of its command."""
        replies = {sent: sent + b'\r\n' + reply for sent, reply in replies.items()}
        with shell.serving(shell.shell(replies=replies)) as binding:
            return execute(model, operation, {'level': 7} if parameters is None else parameters, binding=binding,
                           allow_effects=('write',))

    def with_write(self, step):
        model = shell.shell_model()
        model['operations']['set_level']['steps'] = [step]
        return model

    def test_10_D1_the_echo_and_the_end_of_a_reply_alone_are_silence_and_one_more_line_is_not(self):
        for title, end in (('until the prompt', b'> '), ('lines to the prompt', b'> '),
                           ('lines to a completion line', b'ready\r\n')):
            model = self.with_write(RIGHT[title])
            for reply, answer in ((b'', 'silent'), (b'\r\n', 'silent'), (b'BUSY\r\n', None), (b'OK\r\n', 'accepts'),
                                  (b'ERR range\r\n', 'rejects')):
                with self.subTest(rule=title, before_the_end=reply):
                    result = self.ask(model, {b'level 7': reply + end})
                    self.assertEqual(answer_of(result), answer, result)
                    self.assertEqual(result['transcript'][-1].get('end_alone'), True if answer == 'silent' else None)

    def test_10_D1_before_the_identity_is_verified_the_end_alone_is_no_answer(self):
        for operation, parameters in (('identify', {}), ('set_level', {'level': 7})):
            with self.subTest(operation=operation):
                result = self.ask(shell.shell_model(), {b'id': b'> '}, operation, parameters)
                self.assertIs(result['identity_verified'], False, result)
                self.assertIsNone(answer_of(result))

    def test_10_D1_a_completion_line_with_more_than_its_rule_names_is_an_answer_the_model_does_not_know(self):
        # The rule names the first word alone, so `stored BUSY` says something and `stored` says nothing.
        model = self.with_write(write({**LINE, 'end': {'line_token': 'stored'}}, final_line_equals='stored 7'))
        self.assertIsNone(answer_of(self.ask(model, {b'level 7': b'stored BUSY\r\n'})))
        self.assertEqual(answer_of(self.ask(model, {b'level 7': b'stored\r\n'})), 'silent')

    def test_10_D1_a_reading_that_finds_nothing_in_the_end_alone_is_silence_too(self):
        model = shell.shell_model()
        operation = model['operations']['read_level']
        operation['steps'][0]['rx'] = UNTIL
        del operation['steps'][0]['expect']
        confirmed = {**WORDS['said'], 'from': 'level', 'value': {'type': 'string', 'enum': ['OK']}}
        for title, output in (('no number', operation['outputs']['level']), ('no value it may have', confirmed)):
            with self.subTest(reading=title):
                operation['outputs'] = {'level': output}
                self.assertEqual(answer_of(self.ask(model, {b'level': b'> '}, 'read_level', {})), 'silent')

    def test_10_D1_an_operation_that_fails_on_an_earlier_reply_was_answered(self):
        # Its last exchange ends at the prompt alone, as the driver expects; what fails is the reading before it.
        model = shell.shell_model()
        operation = model['operations']['read_level']
        query = {**operation['steps'][0], 'rx': UNTIL}
        del query['expect']
        operation['steps'] = [query, {**write(UNTIL, text='quiet', contains_text='> '), 'capture': 'quiet'}]
        for besides in ({}, {'quiet': {'from': 'quiet', 'kind': 'hex'}}):    # An output that reads the prompt alone.
            with self.subTest(outputs_besides=list(besides)):
                operation['outputs'] = {**operation['outputs'], **besides}
                result = self.ask(model, {b'level': b'level=unknown\r\nOK\r\n> ', b'quiet': b'> '}, 'read_level', {})
                self.assertEqual((result['ok'], result['transcript'][-1]['step']), (False, 1), result)
                self.assertIsNone(answer_of(result))

    def test_10_D1_a_delay_after_the_last_exchange_does_not_hide_its_silence(self):
        model = shell.shell_model()
        steps = model['operations']['read_level']['steps']
        steps[0]['rx'] = UNTIL
        del steps[0]['expect']
        steps.append({'op': 'delay', 'ms': 1})
        self.assertEqual(answer_of(self.ask(model, {b'level': b'> '}, 'read_level', {})), 'silent')

    def test_10_D3_a_record_made_before_this_change_is_the_record_made_now_and_replays(self):
        # What the runtime before `end_alone` recorded of a write that a shell confirms with its prompt alone.
        model = self.with_write(WRONG['until the prompt'])
        entry = lambda operation, sent, reply: {
            'operation': operation, 'step': 0, 'op': 'exchange', 'tx_hex': (sent + b'\r').hex(),
            'rx_hex': (sent + b'\r\n' + reply).hex(), 'status': 'completed', 'dispatched': True,
            'echo_bytes': len(sent) + 2}
        exchanged = lambda sent, reply, rx: {
            'tx_hex': (sent + b'\r').hex(), 'rx': rx, 'timeout_ms': 2000, 'echo_hex': (sent + b'\r\n').hex(),
            'rx_hex': (sent + b'\r\n' + reply).hex()}
        banner = b'bench-shell 2\r\nOK\r\n> '
        earlier = {
            'ok': True, 'evidence_kind': 'live', 'timing_policy': 'real',
            'results': [{'schema': 'interface-result/1', 'operation': 'set_level', 'ok': True, 'outputs': {},
                         'units': {}, 'identity_verified': True,
                         'transcript': [entry('identify', b'id', banner), entry('set_level', b'level 7', b'> ')]}],
            'transactions': [exchanged(b'id', banner, {**PROMPT, 'max_lines': 2}), exchanged(b'level 7', b'> ', UNTIL)]}
        with shell.serving(shell.shell(replies={b'level 7': b'level 7\r\n> '})) as binding:
            now = run_samples(model, 'set_level', {'level': 7}, binding=binding, allow_effects=['write'])
        self.assertEqual(now, earlier)
        record = {'schema': 'interface-probe/1', 'model_sha256': 'its digest', 'operation': 'set_level',
                  'parameters': {'level': 7}, 'allow_effects': ['write'], **earlier}
        found = check_probe(model, record, 'its digest')
        self.assertEqual((found['ok'], found['defects']), (True, []))


def cells(spec, first, *rows):
    """What the check says of a shell that keeps a level in each of its cells, which a request names by the argument
    `cell` of the kind `spec`: the names of the rows it finds at fault. `first` is a cell, and `rows` are those of the
    write, `cell <cell> <level>`, each as `stored` makes it."""
    model, table = shell.shell_model(), shell.shell_behaviour()
    read, store = model['operations']['read_level'], model['operations']['set_level']
    read['steps'] = [shell.command([{'text': 'cell '}, argument('cell')], 'level', 2, first_line_prefix='level=')]
    store['steps'] = [shell.command([{'text': 'cell '}, argument('cell'), {'text': ' '}, argument('level')],
                                    'done', 2)]
    read['parameters'], store['parameters'] = {'cell': spec}, {'cell': spec, 'level': NUMBER}
    table['operations']['read_level']['rows'][0]['replies'] = {
        'parameters': {'cell': first}, 'steps': [shell.said(f'cell {first}', 'level=4', 'OK')]}
    table['operations']['set_level']['rows'] = list(rows)
    return [name for name, _, _ in defects(model, table)]


def stored(name, cell, level, *lines, when=None, at=None, becomes=None):
    """The row `set_level.<name>` of that shell: it says `lines` to `cell <cell> <level>`, and the cell `at`, else the
    one of the request, holds the level that `becomes` gives, else the one of the request."""
    effect = {'observation': {**LEVEL, 'parameters': {'cell': cell if at is None else at}},
              'becomes': becomes or {'parameter': 'level'}}
    return row('set_level.' + name, 'accepts', [shell.said(f'cell {cell} {level}', *lines)], when=when,
               effect=[effect], parameters={'cell': cell, 'level': level})


def pump(reply, *codes, level=9, **step):
    """What the check says of the pump when it answers a write by `reply(level, code)`: with the first of `codes` and
    for the level `level` while its panel is locked, which changes nothing, else with the second and for the level 7.
    `step` changes the exchange. The result is the names of the rows at fault."""
    model, table = shell.pump_model(), shell.pump_behaviour()
    exchange = model['operations']['set_level']['steps'][0]
    rows = table['operations']['set_level']['rows']
    del rows[1:]
    if step:    # Another reply has neither the bytes that `match` compares nor the pump's refusal, which is a frame.
        exchange.update(step)
        del exchange['match'], rows[:]
    answers = lambda name, level, code, **of: row('set_level.' + name, 'accepts', [{'hex': reply(level, code).hex()}],
                                                  parameters={'level': level}, **of)
    rows += [answers('locked', level, codes[0], when={'unobservable': 'the panel is locked'}),
             answers('ok', 7, codes[1], effect=REQUESTED)]
    return [name for name, _, _ in defects(model, table)]


class ToldApartTests(unittest.TestCase):
    """Two rows that the device answers otherwise, and a driver that reports the same success for both."""

    def test_10_D4_a_driver_that_reports_an_ignored_write_as_done_is_a_defect_under_every_receive_rule(self):
        _, stays = level_is(40)
        for title, step in WRONG.items():
            for effect in ((), stays):    # The row lists nothing, or a state that holds anyway.
                with self.subTest(rule=title, effect=effect):
                    found = check(step, accepts('busy', step, when=BUSY, effect=effect),
                                  accepts('ok', step, 'OK', effect=REQUESTED))
                    [told] = [what for name, where, what in found if where == 'operations.set_level.rows.0']
                    self.assertIn("row 'set_level.ok'", told)
                    for way_out in ('require the confirmation', "row's effect", 'as an output'):
                        self.assertIn(way_out, told)
                    # Only the echo that the step leaves in its reply is a defect besides, of the step (D7).
                    others = [where for _, where, _ in found if where != 'operations.set_level.rows.0']
                    self.assertEqual(others, [] if 'echo' in step else ['operations.set_level.steps.0'])

    def test_10_D4_where_no_read_shows_the_effect_the_end_alone_against_more_is_a_defect(self):
        for title in ('until the prompt', 'lines to a completion line'):
            step = WRONG[title]
            with self.subTest(rule=title):
                found = check(step, accepts('busy', step, when=BUSY), accepts('ok', step, 'OK'))
                self.assertEqual([name for name, _, _ in found], ['set_level.busy'], found)

    def test_10_D4_a_state_that_held_already_is_no_effect_also_where_the_request_sets_a_fixed_value(self):
        step = write(UNTIL, text='level 0', contains_text='> ')
        _, stays = level_is(40)
        _, off = level_is(0)
        found = check(step, accepts('busy', step, when=BUSY, effect=stays, level=0),
                      accepts('ok', step, 'OK', effect=off, level=0), parameters={})
        self.assertEqual([name for name, _, _ in found], ['set_level.busy'], found)

    def test_10_D4_a_number_that_is_another_argument_by_chance_does_not_hide_the_level_that_stayed(self):
        # The ignored write shows the level that stays, 1, which is also the channel of the request.
        step = shell.command([{'text': 'level '}, argument('channel'), {'text': ' '}, argument('level')], 'done', 2,
                             first_line_prefix='level=')
        stated = lambda name, level, **of: row(
            'set_level.' + name, 'accepts', [said(step, 'level 1 7', f'level={level}', 'OK')], **of,
            parameters={'channel': 1, 'level': 7})
        found = check(step, stated('busy', 1, when=BUSY), stated('ok', 7, effect=REQUESTED),
                      parameters={'channel': NUMBER, 'level': NUMBER})
        self.assertEqual([name for name, _, _ in found], ['set_level.busy'], found)

    def test_10_D4_a_value_other_than_the_requested_one_that_the_driver_does_not_report_is_a_defect(self):
        step = RIGHT['until the prompt']
        another = {'state': [{'observation': LEVEL, 'operator': 'ne', 'expected': 7}]}
        for says in ({'when': BUSY, 'effect': level_is(50)[1]}, {'when': another}):
            with self.subTest(**says):
                found = check(step, accepts('limited', step, 'LIMITED', 'OK', **says),
                              accepts('ok', step, 'OK', effect=REQUESTED))
                self.assertEqual([name for name, _, _ in found], ['set_level.limited'], found)

    def test_10_D4_a_state_that_the_request_does_not_ask_for_does_not_stand_in_for_the_one_it_does(self):
        # Both rows list that the shell keeps its mode, and only one that it stores the level.
        step = WRONG['until the prompt']
        model, table = shell.shell_model(), shell.shell_behaviour()
        model['operations']['read_mode'] = {**copy.deepcopy(model['operations']['read_level']), 'outputs': {
            'mode': {'from': 'level', 'kind': 'kv_number', 'key': 'mode='}}}
        model['operations']['read_mode']['steps'][0]['tx'][0]['text'] = 'mode'
        model['operations']['read_mode']['steps'][0]['expect']['first_line_prefix'] = 'mode='
        model['provenance'].append({'item': 'operations.read_mode', 'source': 'an invented device'})
        model['operations']['set_level']['steps'] = [step]
        keeps = [{'observation': observe('read_mode', 'mode'), 'becomes': {'value': 1}}]
        table['operations']['read_mode'] = {'rows': [
            row('read_mode.ok', 'accepts', [shell.said('mode', 'mode=1', 'OK')])]}
        table['operations']['set_level']['rows'] = [accepts('busy', step, when=BUSY, effect=keeps),
                                                    accepts('ok', step, 'OK', effect=[*keeps, *REQUESTED])]
        self.assertEqual([name for name, _, _ in defects(model, table)], ['set_level.busy'])

    def test_10_D4_and_D5_rows_stated_for_different_arguments_compare_word_by_word(self):
        # The zero of the prompt's colour is no argument, although one row is stated for level 0.
        rows = lambda step, *busy: (accepts('busy', step, *busy, when=BUSY, level=0),
                                    accepts('ok', step, 'level=7.0', effect=REQUESTED))
        wrong, right = write(COLOURED, contains_text='> '), write(COLOURED, contains_text='level=')
        self.assertEqual([name for name, _, _ in check(wrong, *rows(wrong))], ['set_level.busy'])
        self.assertEqual([name for name, _, _ in check(right, *rows(right, 'BUSY level=0'))], ['set_level.busy'])
        self.assertEqual(check(right, *rows(right, 'level=0.0')), [])

    def test_10_D4_a_number_that_another_argument_gives_does_not_stand_in_for_the_requested_one(self):
        for title, locked in (
                ('the cell', stored('locked', 2, 5, 'LOCKED', 'OK', when=BUSY, at=5)),
                ('the level', stored('locked', 2, 1, 'LOCKED', 'OK', when=BUSY, becomes={'value': 2}))):
            with self.subTest(another=title):
                self.assertEqual(cells(NUMBER, 1, locked, stored('ok', 1, 7, 'OK')), ['set_level.locked'])

    def test_10_D4_a_code_that_the_driver_does_not_read_tells_the_rows_of_a_binary_request_apart(self):
        coded = {'rx': {'mode': 'exact', 'length': 2}, 'expect': {'prefix_hex': '52'}}
        framed = {'rx': {'mode': 'frame', 'sync_hex': 'c121', 'length': 7, 'max_bytes': 7, 'check': shell.CHECK},
                  'expect': {'prefix_hex': 'c12100'}}
        for title, reply, step in (
                ('a code alone', lambda level, code: bytes([0x52, code]), coded),
                ('the level and a code in a frame', lambda level, code: shell.framed(f'c121{level:04x}{code:02x}'),
                 framed)):
            for level in (7, 9):    # Stated for the same request, and for another.
                with self.subTest(reply=title, level=level):
                    self.assertEqual(pump(reply, 0, 1, level=level, **step), ['set_level.locked'])
                    self.assertEqual(pump(reply, 1, 1, level=level, **step), [])

    def test_10_D4_rows_stated_for_the_same_request_differ_by_any_byte_and_any_name(self):
        start = {'op': 'exchange', 'timeout_ms': 200, 'capture': 'done', 'tx': [{'hex': '52'}],
                 'rx': {'mode': 'exact', 'length': 2}, 'expect': {'prefix_hex': '52'}}
        rows = [row('set_level.' + name, 'accepts', [{'hex': reply}], when=when, effect=effect, parameters={})
                for name, reply, when, effect in (('locked', '5209', BUSY, ()), ('ok', '5220', None, level_is(100)[1]))]
        self.assertEqual([name for name, _, _ in check(start, *rows, parameters={})], ['set_level.locked'])
        names = {'type': 'string', 'enum': ['ch1', 'ch 1']}
        self.assertEqual(cells(names, 'ch1', stored('locked', 'ch1', 5, 'LOCKED', 'OK', when=BUSY, at='ch 1'),
                               stored('ok', 'ch1', 5, 'OK')), ['set_level.locked'])

    def test_10_D4_a_row_whose_own_request_no_other_row_carries_out_is_compared_with_what_others_do(self):
        # Both rows are stated for a level that the shell refuses at any other time.
        step = WRONG['until the prompt']
        above, up_to = [{'input': [{'parameter': 'level', 'operator': operator, 'value': 100}]}
                        for operator in ('gt', 'le')]
        rows = [accepts('busy', step, when=BUSY, level=150),
                accepts('locked', step, 'LOCKED', when={'unobservable': 'the panel is locked'}, level=150),
                row('set_level.high', 'rejects', [said(step, 'level 150', 'ERR range')], when=above,
                    parameters={'level': 150}), accepts('ok', step, 'OK', when=up_to, effect=REQUESTED)]
        self.assertEqual([name for name, _, _ in check(step, *rows)], ['set_level.busy', 'set_level.locked'])

    def test_10_D5_rows_that_the_device_or_the_arguments_do_not_leave_hidden_are_no_defect(self):
        right, any_reply = RIGHT['until the prompt'], WRONG['until the prompt']
        ok = accepts('ok', right, 'OK', effect=REQUESTED)
        holds, requested = level_is(7)
        cases = {
            'the device answers both alike': (right, [accepts('busy', right, 'OK', when=BUSY), ok]),
            'alike but for the argument it repeats': (right, [
                accepts('busy', right, 'level=  9', 'LED-9', 'OK', when=BUSY, level=9),
                accepts('ok', right, 'level=100', 'LED-100', 'OK', effect=REQUESTED, level=100)]),
            'the argument tells the rows apart': (right, [
                accepts('off', right, 'OFF', 'OK', level=0,
                        when={'input': [{'parameter': 'level', 'operator': 'eq', 'value': 0}]}), ok]),
            'the row lists the requested state': (right, [
                accepts('same', right, 'UNCHANGED', 'OK', when=BUSY, effect=REQUESTED), ok]),
            'the row lists it as a value': (right, [
                accepts('same', right, 'UNCHANGED', 'OK', when=BUSY, effect=requested), ok]),
            'the condition names the requested state': (right, [
                accepts('same', right, 'UNCHANGED', 'OK', when=holds), ok]),
            'the device answers it as one it carried out': (right, [
                accepts('busy', right, 'OK', when=BUSY),
                accepts('same', right, 'UNCHANGED', 'OK', when=holds, effect=REQUESTED), ok]),
            'the end alone is the only acceptance': (any_reply, [accepts('ok', any_reply, effect=REQUESTED)])}
        for title, (step, rows) in cases.items():
            with self.subTest(case=title):
                self.assertEqual(check(step, *rows), [])

    def test_10_D5_a_driver_that_hands_on_what_the_device_says_hides_nothing(self):
        step = WRONG['until the prompt']
        rows = accepts('busy', step, 'BUSY', when=BUSY), accepts('ok', step, 'OK', effect=REQUESTED)
        self.assertEqual([name for name, _, _ in check(step, *rows)], ['set_level.busy'])
        self.assertEqual(check(step, *rows, outputs=WORDS), [])

    def test_10_D5_a_read_changes_nothing_that_its_rows_could_tell_apart(self):
        step = WRONG['until the prompt']
        rows = accepts('busy', step, when=BUSY), accepts('ok', step, 'OK')
        self.assertEqual([name for name, _, _ in check(step, *rows)], ['set_level.busy'])
        self.assertEqual(check(step, *rows, effect='read'), [])

    def test_10_D5_one_request_that_switches_a_state_either_way_is_carried_out_in_both_rows(self):
        step = write(UNTIL, text='level toggle', contains_text='OK')
        on, off = level_is(100), level_is(0)
        rows = (accepts('off', step, 'OFF', 'OK', when=on[0], effect=off[1], level='toggle'),
                accepts('on', step, 'ON', 'OK', effect=on[1], level='toggle'))
        self.assertEqual(check(step, *rows, parameters={}), [])

    def test_10_D5_a_row_is_compared_with_what_the_device_does_for_its_own_request(self):
        # The shell names the state it switches to, and does so too while its panel is locked and nothing changes.
        step, switch = RIGHT['until the prompt'], {'level': {'type': 'string', 'enum': ['on', 'off']}}
        rows = [accepts(state, step, state.upper(), 'OK', level=state, effect=level_is(level)[1],
                        when={'input': [{'parameter': 'level', 'operator': 'eq', 'value': state}]})
                for state, level in (('on', 100), ('off', 0))]
        for says, found in (('ON', []), ('LOCKED', ['set_level.locked'])):
            with self.subTest(says=says):
                locked = accepts('locked', step, says, 'OK', when=BUSY, level='on')
                self.assertEqual([name for name, _, _ in check(step, locked, *rows, parameters=switch)], found)

    def test_10_D5_rows_that_store_what_each_request_asks_where_it_asks_show_the_same(self):
        names = {'type': 'string', 'enum': ['ch1', 'ch2']}
        for spec, (one, another) in ((NUMBER, (1, 2)), (names, ('ch1', 'ch2'))):
            for title, same, ok in (('as the argument', {}, {}),
                                    ('as its value', {'becomes': {'value': 5}}, {'becomes': {'value': 7}})):
                with self.subTest(cells=(one, another), level=title):
                    self.assertEqual(cells(spec, one, stored('same', another, 5, 'UNCHANGED', 'OK', when=BUSY, **same),
                                           stored('ok', one, 7, 'OK', **ok)), [])

    def test_10_D5_an_argument_that_begins_like_another_does_not_take_its_place(self):
        # The shell confirms `level <port> <pin>` with the pin, also while its panel is locked and nothing changes.
        step = {**shell.command([{'text': 'level '}, argument('port'), {'text': ' '}, argument('pin')], 'done', 4),
                'rx': UNTIL, 'expect': {'contains_text': 'OK'}}
        spec = {'port': {'type': 'string', 'enum': ['A', 'B']}, 'pin': {'type': 'string', 'enum': ['A1', 'B2']}}

        def confirmed(name, stated, **of):
            sent = f"level {stated['port']} {stated['pin']}"
            return row('set_level.' + name, 'accepts', [said(step, sent, stated['pin'], 'OK')], parameters=stated, **of)
        for one, another in (({'port': 'A', 'pin': 'A1'}, {'port': 'B', 'pin': 'B2'}),
                             ({'pin': 'A1', 'port': 'A'}, {'pin': 'B2', 'port': 'B'})):
            with self.subTest(order=list(one)):
                self.assertEqual(check(step, confirmed('locked', one, when=BUSY),
                                       confirmed('ok', another, effect=level_is(100)[1]), parameters=spec), [])

    def test_10_D5_a_binary_reply_that_repeats_the_request_differs_only_by_its_argument(self):
        # The pump confirms a write also while its panel is locked and nothing changes.
        again = lambda level, _: shell.framed(f'c1200010{level:04x}')
        text = lambda level, _: shell.framed(f'#{level}'.encode('ascii').hex())
        checked = {'check': 'crc16_ccitt_false', 'over_parts': [0, 2], 'byteorder': 'big'}
        for title, reply, step in (
                ('a frame', again, {}),
                ('a count of bytes', again, {'rx': {'mode': 'exact', 'length': 8}, 'expect': {'prefix_hex': 'c120'}}),
                ('no check', lambda level, _: bytes([0x52, 0, level]), {
                    'tx': [{'hex': '52'}, {'arg': 'level', 'format': 'u16be'}], 'rx': {'mode': 'exact', 'length': 3},
                    'expect': {'prefix_hex': '52'}}),
                ('text under a check', text, {
                    'tx': [{'text': '#'}, argument('level'), checked], 'rx': UP_TO, 'expect': {'prefix_hex': '23'}})):
            with self.subTest(reply=title):
                self.assertEqual(pump(reply, 0, 0, **step), [])


class SilentRowTests(unittest.TestCase):
    """A row that says the firmware gives no answer, and a driver that takes the end of a reply alone for one."""

    def test_10_D6_a_silent_row_whose_driver_accepts_the_end_alone_is_a_defect(self):
        for title in ('until the prompt', 'lines to a completion line'):
            with self.subTest(rule=title):
                wrong, right = WRONG[title], RIGHT[title]
                [(name, where, what)] = check(wrong, SILENT, accepts('ok', wrong, 'OK', effect=REQUESTED))
                self.assertEqual((name, where), ('set_level.busy', 'operations.set_level.rows.0'))
                self.assertIn('the end of a reply alone', what)
                self.assertEqual(check(right, SILENT, accepts('ok', right, 'OK', effect=REQUESTED)), [])

    def test_10_D6_an_accepts_row_that_states_the_end_alone_says_how_the_device_accepts(self):
        step = WRONG['until the prompt']
        self.assertEqual(check(step, SILENT, accepts('ok', step, effect=REQUESTED)), [])

    def test_10_D6_a_driver_that_goes_on_after_the_end_alone_accepts_it(self):
        def found(**expect):
            model, table = shell.shell_model(), shell.shell_behaviour()
            unlock, store = write(UNTIL, text='unlock', **expect), write(UNTIL, contains_text='OK')
            model['operations']['set_level']['steps'] = [{**unlock, 'capture': 'unlocked'}, store]
            table['operations']['set_level']['rows'] = [SILENT, row(
                'set_level.ok', 'accepts', [said(unlock, 'unlock', 'UNLOCKED'), said(store, 'level 7', 'OK')],
                parameters={'level': 7}, effect=REQUESTED)]
            return [name for name, _, _ in defects(model, table)]
        self.assertEqual(found(contains_text='> '), ['set_level.busy'])
        self.assertEqual(found(contains_text='UNLOCKED'), [])


class UndeclaredEchoTests(unittest.TestCase):
    """A reply that begins with the request sent back, and a step that does not say so."""

    def test_10_D7_a_step_that_leaves_the_echo_in_a_reply_with_more_is_a_defect(self):
        for title, rx, expect in (('lines to the prompt', PROMPT, {'final_line_equals': 'OK'}),
                                  ('until the prompt', UNTIL, {'contains_text': 'OK'}),
                                  ('up to a count of bytes', UP_TO, {'contains_text': 'OK'})):
            with self.subTest(rule=title):
                step = write(rx, echo=False, **expect)
                [(name, where, what)] = check(step, accepts('ok', step, 'OK', effect=REQUESTED))
                self.assertEqual((name, where), ('set_level.ok', 'operations.set_level.steps.0'))
                self.assertIn('declares no echo', what)
                declared = write(rx, **expect)
                self.assertEqual(check(declared, accepts('ok', declared, 'OK', effect=REQUESTED)), [])
                # A row may say itself that the shell sends an echo. The step still does not.
                stated = check(step, accepts('ok', declared, 'OK', effect=REQUESTED))
                self.assertEqual([place for _, place, _ in stated], ['operations.set_level.steps.0'])

    def test_10_D7_a_request_sent_back_as_the_whole_confirmation_is_no_echo_to_declare(self):
        step = write(PROMPT, echo=False, first_line_prefix='level ')
        self.assertEqual(check(step, accepts('ok', step, effect=REQUESTED)), [])

    def test_10_D7_a_device_that_refuses_without_the_request_sends_it_back_as_an_answer(self):
        step = write(PROMPT, echo=False, final_line_equals='OK')
        high = {'input': [{'parameter': 'level', 'operator': 'gt', 'value': 100}]}
        ok = accepts('ok', step, 'OK', effect=REQUESTED)
        refusal = lambda *lines: row('set_level.high', 'rejects', [[*lines, 'ERR range', '> ']], when=high,
                                     parameters={'level': 101})
        self.assertEqual(check(step, refusal(), ok), [])
        self.assertEqual([where for _, where, _ in check(step, refusal('level 101'), ok)],
                         ['operations.set_level.steps.0'])

    def test_10_D7_a_model_of_an_earlier_format_is_not_asked_for_an_echo_it_cannot_declare(self):
        table = behaviour()
        table['operations']['read_mode']['rows'][0]['replies']['steps'] = [['MODE?', 'MODE=0', 'OK']]
        for tag, places in (('interface-model/7', []), ('interface-model/8', []),
                            ('interface-model/9', ['operations.read_mode.steps.0'])):
            with self.subTest(format=tag):
                self.assertEqual([where for _, where, _ in defects({**dimmer(), 'schema': tag}, table)], places)


class RunTests(RunCase):
    """Whole runs on the shell while it is busy: it sends the echo and the prompt for the commands it ignores."""

    def go(self, pairs, ignored, **work):
        """Run scripted workers whose interpreter hands on the next `(model, table)` of `pairs` each time it is asked,
        on a shell that ignores the command `ignored`. Returns the result and the level the shell holds afterwards."""
        (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)
        pairs, state = list(pairs), {'level': 40}

        def acquire(worker):
            for path in worker.task['inputs']:
                worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                            expected_sha256=sha256(Path(path).read_bytes()))

        def interpret(worker):
            model, table = pairs.pop(0)
            worker.write('model.json', model)
            worker.write('behaviour.json', table)

        def probe(worker):
            worker.tool('probe_run', model_dir=str(generic.given_model(worker)), operation='identify', n=1)
        with shell.serving(shell.shell(state, {ignored: ignored + b'\r\n> '})) as binding:
            result = self.run_with({'acquire': acquire, 'interpret': interpret, 'probe': probe, 'emit': generic.emit,
                                    **work}, binding=binding, effects=['read', 'write'],
                                   inputs={'firmware.bin': str(self.root / 'firmware.bin')})
        return result, state['level']

    def test_10_D2_a_read_the_device_drops_as_a_row_says_starts_no_repair(self):
        model, table, seen = shell.shell_model(), shell.shell_behaviour(), []
        table['operations']['read_level']['rows'].insert(0, row('read_level.busy', 'silent', [], when=BUSY))

        def ground(worker):
            for named in ({}, {'row': 'read_level.busy'}):
                seen.append(worker.tool('interface_execute', model_dir=str(generic.given_model(worker)),
                                        operation='read_level', **named))
        result, _ = self.go([(model, table)], b'level', ground=ground)
        self.assertEqual(result['status'], 'completed', result)
        unnamed, named = seen
        self.assertEqual((unnamed['ok'], unnamed['predicted']),
                         (False, {'answer': 'silent', 'rows': ['read_level.busy']}), unnamed)
        self.assertEqual((named['row']['answer'], named['row']['mark']), ('silent', 'agreed'), named)
        self.assertEqual(self.events('run.revision'), [])

    def test_10_D8_a_driver_that_takes_the_prompt_alone_for_an_acceptance_goes_back_and_its_successor_tells(self):
        def pair(step, busy):
            model, table = shell.shell_model(), shell.shell_behaviour()
            model['operations']['set_level']['steps'] = [step]
            table['operations']['set_level']['rows'] = [busy, accepts('ok', step, 'OK', effect=REQUESTED)]
            return model, table
        wrong, right, seen = WRONG['until the prompt'], RIGHT['until the prompt'], []

        def ground(worker):
            seen.append(worker.tool('interface_execute', model_dir=str(generic.given_model(worker)),
                                    operation='set_level', parameters={'level': 7}))
        result, level = self.go([pair(wrong, accepts('busy', wrong, when=BUSY)), pair(right, SILENT)], b'level 7',
                                ground=ground)
        [revision] = self.events('run.revision')
        self.assertEqual([defect['row'] for told in revision['data']['feedback'] for defect in told['defects']],
                         ['set_level.busy'], revision)
        [got] = seen
        self.assertEqual((got['ok'], got['predicted'], level),
                         (False, {'answer': 'silent', 'rows': ['set_level.busy']}, 40), got)
        # A write reported as failed leaves an uncertain effect, so the run now waits for the operator (ADR 0011).
        self.assertEqual((result['status'], result['outcome_category']), ('blocked', 'safety'), result)


class TextTests(unittest.TestCase):
    def test_10_D9_each_text_that_says_what_silent_means_says_it_of_the_end_alone_too(self):
        from generative_driver.toolkit import resources_root
        meaning = ('`silent`: the firmware gives no answer. Nothing comes back before the deadline, or only the echo '
                   'and the end of the reply. The step still requires the confirmation. Where the firmware answers a '
                   'request it ignored exactly as one it carried out, the row is `accepts` without an effect.')
        texts = {'the model document': model_document(),
                 'the interpretation skill': resources_root() / 'toolchain/skills/interpret-interface/SKILL.md'}
        for name, path in texts.items():
            with self.subTest(text=name):
                self.assertIn(meaning, one_line(path.read_text(encoding='utf-8')))
        context = one_line((Path(__file__).resolve().parents[1] / 'CONTEXT.md').read_text(encoding='utf-8'))
        self.assertIn('Nothing comes back before the deadline, or only the echo and the end of the reply.', context)

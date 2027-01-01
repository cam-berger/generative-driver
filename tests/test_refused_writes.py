"""A write that the device refuses: when the kit's own reads show that nothing changed, so that nothing stays uncertain,
and when they cannot show it (docs/adr/0011-what-leaves-an-effect-uncertain.md, decision 6; run-faults ticket 11, in
`.scratch/resolved.md`).

The device is the made-up dimmer of `test_behaviour_table`, which refuses a level below 10. In the runs it is a gauge
or a thermometer with a setting. Workers are scripted, devices are localhost sockets and homes are temporary: no model
runs and no hardware is involved."""
import hashlib
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_behaviour_table as made_up
import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver.device_evidence import accepted_table
from generative_driver.dispatch_outcome import read
from generative_driver.emitted_package import request_digest
from generative_driver.integrity import digest
from input_path_fixtures import RunCase, sha256
from interface_runtime.behaviour import behaviour_check, write_check
from line_device import line_device
from supplied_device import SuppliedDevice
from test_behaviour_table import Firmware, LEVEL, MODE, behaviour, command, dimmer, observe, query, row

# What the dimmer sees of a refused level that is checked: the reading before, the request, the reading after.
CHECKED = [b'ID', b'LEVEL?', b'ID', b'SET 5', b'ID', b'LEVEL?']
UNCHECKED = [b'ID', b'SET 5']


class Refusing(Firmware):
    """The dimmer, whose level can be read while it runs. `does` says which level it holds after it refused one: the
    level it had, by default."""

    def __init__(self, does=None, faults=(), **more):
        super().__init__(faults=('answers while running', *faults), **more)
        self.does = does

    def get(self, line):
        reply = super().get(line)
        if reply == b'SET FAIL\n' and self.does is not None:
            self.level = self.does(int(line[4:]))
        return reply


def level_rows(*rows):
    """The dimmer's table with these rows for `set_level`."""
    return behaviour(set_level={'rows': list(rows)})


LOW = row('set_level.low', 'rejects', [['SET FAIL']], parameters={'level': 9},
          when={'input': [{'parameter': 'level', 'operator': 'lt', 'value': 10}]})
STORED = [{'observation': LEVEL, 'becomes': {'parameter': 'level'}}]
OK = row('set_level.ok', 'accepts', [['SET DONE']], parameters={'level': 40}, effect=STORED)


def only(value):
    return {'input': [{'parameter': 'level', 'operator': 'eq', 'value': value}]}


class RefusedCase(unittest.TestCase):
    """Calls of a tool on the made-up dimmer."""

    call = made_up.RowCallTests.call

    def refused(self, firmware, name=None, *, operation='set_level', tool='interface_execute', **more):
        """The result of a call that the device does not accept, by default `set_level` with a level it refuses, and
        whether the call leaves an uncertain effect. `name` is the row the call names, if any."""
        more = {'table': behaviour(), 'parameters': {'level': 5}, **more}
        result = self.call(firmware, operation, name, tool=tool, **more)
        self.assertFalse(result['ok'], result)
        return result, read(tool, result).leaves_uncertain

    def assertSettled(self, told, already_there=None):
        """The refusal leaves nothing uncertain. `already_there` is the row whose changes the device showed before the
        request, if there is one."""
        result, uncertain = told
        report = result['rejection']
        self.assertEqual((report['settled'], report.get('already_there'), report.get('carried_out'), uncertain),
                         (True, already_there, None, False), result)

    def assertUnsettled(self, told, *words, seen=CHECKED):
        """The refusal leaves its effect uncertain, for a reason that holds `words`, and the device saw `seen`."""
        result, uncertain = told
        self.assertEqual((result['rejection']['settled'], uncertain, self.seen), (False, True, seen), result)
        for word in words:
            self.assertIn(word, result['rejection']['reason'])


class CheckTests(RefusedCase):
    """A call that names no row, as its reads show it."""

    def test_11_W1_a_refused_write_that_changed_nothing_leaves_nothing_uncertain(self):
        for tool in ('interface_execute', 'probe_run'):
            with self.subTest(tool=tool):
                result, uncertain = self.refused(Refusing(), tool=tool)
                self.assertEqual(result['rejection'], {'settled': True, 'readings': [
                    {'observation': LEVEL, 'before': 20, 'after': 20}]}, result)
                self.assertEqual((uncertain, self.seen), (False, CHECKED))
                self.assertEqual(result['predicted'], {'answer': 'rejects',
                                                       'rows': ['set_level.running', 'set_level.low']})

    def test_11_W1_the_record_of_the_call_holds_the_request_alone(self):
        result, _ = self.refused(Refusing())
        self.assertEqual([bytes.fromhex(sent['tx_hex']) for sent in result['transactions']], [b'ID\n', b'SET 5\n'])

    def test_11_W1_an_accepted_write_is_read_before_it_alone_and_has_nothing_to_check(self):
        result = self.call(Refusing(), 'set_level', None, table=behaviour(), parameters={'level': 40})
        self.assertTrue(result['ok'], result)
        self.assertNotIn('rejection', result)
        self.assertEqual(self.seen, [b'ID', b'LEVEL?', b'ID', b'SET 40'])

    def test_11_W1_a_device_that_restarts_when_opened_is_read_on_the_connection_of_the_request(self):
        # A restart puts the level back, so a reading on a connection of its own would show no change at all.
        from interface_runtime import evidence, transports
        opened, model = [], dimmer()
        model['channel'] = {'type': 'uart', 'baudrate': 115200, 'resets_on_open': True}
        for tool in ('interface_execute', 'probe_run'):
            for does, settled in ((None, True), (lambda level: level, False)):
                firmware = Refusing(does)

                def restart_and_open(channel, binding):
                    opened.append(channel['type'])
                    firmware.level = 20
                    return transports._Stream(socket.create_connection((binding['host'], binding['port']), timeout=5),
                                              'tcp')
                with self.subTest(tool=tool, settled=settled), \
                        patch.object(transports, 'open_transport', restart_and_open), \
                        patch.object(evidence, 'open_transport', restart_and_open):
                    opened.clear()
                    result, uncertain = self.refused(firmware, tool=tool, model=model,
                                                     allow_effects=['write', 'reset'])
                    self.assertEqual((result['rejection']['settled'], uncertain), (settled, not settled), result)
                    self.assertEqual((opened, self.seen), (['uart'], CHECKED))
                    if tool == 'interface_execute':
                        self.assertEqual([bytes.fromhex(sent['tx_hex']) for sent in result['transactions']],
                                         [b'ID\n', b'SET 5\n'])

    def test_11_W1_a_value_that_every_accepts_row_rules_out_is_compared_with_what_it_would_have_set(self):
        table = level_rows(LOW, {**OK, 'when': {'input': [{'parameter': 'level', 'operator': 'ge', 'value': 10}]}})
        self.assertSettled(self.refused(Refusing(), table=table))
        result, uncertain = self.refused(Refusing(lambda level: level), table=table)
        self.assertEqual((result['rejection']['carried_out'], uncertain), ('set_level.ok', True), result)

    def test_11_W1_a_refusal_of_what_the_device_shows_already_leaves_nothing_uncertain(self):
        # Refused or carried out, the device holds level 5: the readings cannot tell which, and the next write does not
        # need to know.
        for tool in ('interface_execute', 'probe_run'):
            with self.subTest(tool=tool):
                result, uncertain = self.refused(Refusing(level=5), tool=tool)
                self.assertEqual(result['rejection'], {'settled': True, 'already_there': 'set_level.ok', 'readings': [
                    {'observation': LEVEL, 'before': 5, 'after': 5}]}, result)
                self.assertEqual((uncertain, self.seen), (False, CHECKED))
                self.assertIn('predicted', result)

    def test_11_W3_a_refusal_of_what_the_device_showed_already_stays_uncertain_when_something_changed(self):
        told = self.refused(Refusing(lambda level: 10, level=5))
        self.assertUnsettled(told, 'read_level.level was 5.0 and is 10.0')
        self.assertLessEqual(told[0]['rejection'].keys(), {'settled', 'reason', 'readings'})
        # One row's change was there before. The other's is there now, so the device carried that one out.
        idle = {'state': [{'observation': MODE, 'operator': 'eq', 'expected': 2}]}
        stopped = row('set_level.stopped', 'accepts', [['SET DONE']], when=idle, parameters={'level': 5},
                      effect=[{'observation': MODE, 'becomes': {'value': 0}}])
        result, uncertain = self.refused(Refusing(lambda level: level), table=level_rows(LOW, stopped, OK))
        self.assertEqual((result['rejection']['carried_out'], uncertain), ('set_level.ok', True), result)

    def test_11_W1_a_row_is_there_already_only_when_all_that_it_changes_is(self):
        both = [*STORED, {'observation': MODE, 'becomes': {'value': 1}}]
        self.assertSettled(self.refused(Refusing(mode=1, faults=('locked',)), parameters={'level': 40},
                                        table=level_rows({**OK, 'effect': both})))
        # The row states the mode for level 40. Of level 5 it says only that the level becomes 5, which is there.
        self.assertSettled(self.refused(Refusing(level=5), table=level_rows({**OK, 'effect': both})), 'set_level.ok')

    def test_11_W1_a_row_for_another_argument_says_nothing_of_the_call(self):
        table = level_rows(row('set_level.dark', 'accepts', [['SET DONE']], when=only(20), parameters={'level': 20},
                               effect=[{'observation': LEVEL, 'becomes': {'value': 20}}]),
                           row('set_level.bright', 'accepts', [['SET DONE']], when=only(90), parameters={'level': 90},
                               effect=[{'observation': LEVEL, 'becomes': {'value': 90}}]))
        locked = lambda: Refusing(faults=('locked',))
        self.assertSettled(self.refused(locked(), table=table, parameters={'level': 90}))
        self.assertSettled(self.refused(locked(), table=table, parameters={'level': 20}), 'set_level.dark')
        self.assertUnsettled(self.refused(locked(), table=table, parameters={'level': 50}), 'no accepts row',
                             seen=[b'ID', b'SET 50'])

    def test_11_W2_a_write_refused_at_a_later_exchange_stays_uncertain(self):
        class Armed(Refusing):
            def get(self, line):
                return b'ARM DONE\n' if line == b'ARM' else super().get(line)
        model, table = dimmer(), level_rows(
            {**LOW, 'replies': {'steps': [['ARM DONE'], ['SET FAIL']], 'parameters': {'level': 9}}},
            {**OK, 'replies': {'steps': [['ARM DONE'], ['SET DONE']], 'parameters': {'level': 40}}})
        [arm] = command('ARM')['steps']
        model['operations']['set_level']['steps'].insert(0, {**arm, 'capture': 'armed'})
        self.assertUnsettled(self.refused(Armed(), model=model, table=table), 'later exchange',
                             seen=[b'ID', b'LEVEL?', b'ID', b'ARM', b'SET 5'])

    def test_11_W3_a_refused_write_that_the_device_carried_out_stays_uncertain_and_is_not_predicted(self):
        told = self.refused(Refusing(lambda level: level))
        self.assertUnsettled(told, 'read_level.level was 20.0 and is 5.0')
        result, _ = told
        self.assertEqual((result['rejection']['carried_out'], result['rejection']['readings']),
                         ('set_level.ok', [{'observation': LEVEL, 'before': 20, 'after': 5}]))
        self.assertNotIn('predicted', result)

    def test_11_W3_a_refused_write_that_changed_something_else_stays_uncertain(self):
        # The device sets the least level it takes in place of the one requested, and says that it refused.
        told = self.refused(Refusing(lambda level: 10))
        self.assertUnsettled(told, 'read_level.level was 20.0 and is 10.0')
        self.assertNotIn('carried_out', told[0]['rejection'])

    def test_11_W3_a_change_that_only_a_row_for_other_values_lists_leaves_the_write_uncertain(self):
        # The table says that a level from 50 on also enters mode 1, and the device enters it for level 5.
        bright = row('set_level.bright', 'accepts', [['SET DONE']], parameters={'level': 90},
                     when={'input': [{'parameter': 'level', 'operator': 'ge', 'value': 50}]},
                     effect=[*STORED, {'observation': MODE, 'becomes': {'value': 1}}])

        class Switched(Refusing):
            def get(self, line):
                self.mode = 1 if line == b'SET 5' else self.mode
                return super().get(line)
        told = self.refused(Switched(), table=level_rows(LOW, bright, OK))
        both = [b'ID', b'LEVEL?', b'ID', b'MODE?']
        self.assertUnsettled(told, 'read_mode.mode was 0.0 and is 1.0', seen=[*both, b'ID', b'SET 5', *both])
        self.assertNotIn('carried_out', told[0]['rejection'])

    def test_11_W3_a_change_that_cannot_be_read_leaves_the_write_uncertain(self):
        self.assertUnsettled(self.refused(Refusing(faults=('level query fails',))), 'read_level.level', 'be read',
                             seen=[b'ID', b'LEVEL?', b'ID', b'SET 5'])

        class Silenced(Refusing):
            """The level cannot be read any more once the device refused a level."""
            def get(self, line):
                if line == b'SET 5':
                    self.faults = ('level query fails',)
                return super().get(line)
        self.assertUnsettled(self.refused(Silenced()), 'read_level.level', 'be read')

    def test_11_W3_a_table_that_does_not_say_what_the_request_changes_leaves_it_uncertain(self):
        kept = {'observation': LEVEL, 'becomes': {'value': 20}}
        cases = (
            # (what the table lacks, the table, a word of the reason)
            ('a table', False, 'no accepts row'),
            ('an accepts row', level_rows(LOW), 'no accepts row'),
            ('an effect in one of its accepts rows', level_rows(LOW, row(
                'set_level.held', 'accepts', [['SET DONE']], parameters={'level': 40},
                when={'state': [{'observation': MODE, 'operator': 'eq', 'expected': 2}]}), OK), "'set_level.held'"),
            ('valid rows', level_rows({**LOW, 'evidence_refs': []}, OK), 'operations.set_level.rows.0'),
            ('a refusal that changes nothing', level_rows({**LOW, 'effect': [kept]}, OK), "'set_level.low'"))
        for lacks, table, word in cases:
            with self.subTest(lacks=lacks):
                self.assertUnsettled(self.refused(Refusing(), table=table), word, seen=UNCHECKED)

    def test_11_W3_a_row_stated_for_another_argument_does_not_say_what_this_request_changes(self):
        # The table says what a level does to output 0, and the call sets output 1.
        model = dimmer()
        model['operations']['set_level'] = command('SET', parameters={
            'output': {'type': 'integer', 'minimum': 0, 'maximum': 1},
            'level': {'type': 'integer', 'minimum': 0, 'maximum': 100}})
        [step] = model['operations']['set_level']['steps']
        step['tx'] = [{'text': 'SET '}, {'arg': 'level', 'format': 'ascii'}, {'arg': 'output', 'format': 'ascii'},
                      {'text': '\n'}]
        table = level_rows({**OK, 'replies': {'steps': [['SET DONE']], 'parameters': {'output': 0, 'level': 40}}})
        locked = lambda: Refusing(faults=('locked',))
        self.assertSettled(self.refused(locked(), model=model, table=table, parameters={'output': 0, 'level': 5}))
        self.assertUnsettled(self.refused(locked(), model=model, table=table, parameters={'output': 1, 'level': 5}),
                             'these arguments', seen=[b'ID', b'SET 51'])

    def test_11_W4_a_refused_actuation_stays_uncertain(self):
        model, table = dimmer(go=command('GO', effect='actuate')), behaviour(go={'rows': [
            row('go.ok', 'accepts', [['GO DONE']], effect=[{'observation': MODE, 'becomes': {'value': 1}}])]})
        replies = {b'ID': b'DIMMER 1\nOK\n', b'MODE?': b'MODE=0\nOK\n', b'GO': b'GO FAIL\n'}
        self.assertUnsettled(self.refused(replies, operation='go', model=model, table=table, parameters={},
                                          allow_effects=['actuate']), 'moved', seen=[b'ID', b'GO'])

    def test_11_W4_silence_and_an_answer_the_model_does_not_declare_stay_uncertain(self):
        replies = {b'ID': b'DIMMER 1\nOK\n', b'LEVEL?': b'LEVEL=20\nOK\n', b'SET 6': b'SET MAYBE\n'}
        for level, answer in ((5, 'none'), (6, 'one the model does not declare')):
            with self.subTest(answer=answer):
                result, uncertain = self.refused(replies, parameters={'level': level})
                self.assertTrue(uncertain, result)
                self.assertNotIn('rejection', result)

    def test_11_a_write_that_cannot_be_refused_or_is_not_sent_is_not_read_before(self):
        model = dimmer()
        model['operations']['set_level']['steps'][0].update(
            rx={'mode': 'until', 'delimiter_hex': '0a', 'max_bytes': 128}, expect={'equals_hex': b'SET DONE\n'.hex()})
        for why, seen, more in (('no declared rejection', UNCHECKED, {'model': model}),
                                ('no grant', [], {'allow_effects': []}),
                                ('no value the model takes', [], {'parameters': {'level': 'five'}})):
            with self.subTest(why=why):
                result, _ = self.refused(Refusing(), **more)
                self.assertNotIn('rejection', result)
                self.assertEqual(self.seen, seen)

    def test_11_W1_each_sample_of_a_probe_is_read_before_it(self):
        self.assertSettled(self.refused(Refusing(), tool='probe_run', n=3))
        self.assertEqual(self.seen, CHECKED)

        class Once(Refusing):
            """It takes level 40 once. `slow` names what it stores late: only when a level is refused."""
            def __init__(self, slow=False):
                super().__init__()
                self.slow, self.asked = slow, 0

            def get(self, line):
                if line != b'SET 40':
                    return super().get(line)
                self.asked += 1
                self.level = 40 if not self.slow or self.asked > 1 else self.level
                return b'SET DONE\n' if self.asked == 1 else b'SET FAIL\n'
        sample = [b'ID', b'LEVEL?', b'ID', b'SET 40']
        told = self.refused(Once(), tool='probe_run', n=3, parameters={'level': 40})
        self.assertSettled(told, 'set_level.ok')
        self.assertEqual(self.seen, [*sample, *sample, b'ID', b'LEVEL?'])
        self.assertEqual([seen['before'] for seen in told[0]['rejection']['readings']], [40])
        self.assertEqual([result['ok'] for result in told[0]['results']], [True, False])
        # What the accepted sample did late is not what the refused one did.
        told = self.refused(Once(slow=True), tool='probe_run', n=3, parameters={'level': 40})
        self.assertUnsettled(told, 'read_level.level was 20.0 and is 40.0', seen=[*sample, *sample, b'ID', b'LEVEL?'])
        self.assertNotIn('carried_out', told[0]['rejection'])

    def test_11_the_record_of_a_probe_holds_its_samples_alone(self):
        from interface_runtime import evidence, transports
        for channel, grants in ((dimmer()['channel'], ['write']),
                                ({'type': 'uart', 'baudrate': 115200, 'resets_on_open': True}, ['write', 'reset'])):
            model, asked, seen = {**dimmer(), 'channel': channel}, ('set_level', {'level': 40}), []
            opened = lambda channel, binding: transports._Stream(
                socket.create_connection((binding['host'], binding['port']), timeout=5), 'tcp')
            with self.subTest(channel=channel['type']), line_device(Refusing(), seen) as binding, \
                    patch.object(transports, 'open_transport', opened), \
                    patch.object(evidence, 'open_transport', opened):
                live = evidence.run_samples(model, *asked, n=2, binding=binding, allow_effects=grants,
                                            check=write_check(model, behaviour(), *asked))
                self.assertEqual((live['ok'], seen), (True, [b'ID', b'LEVEL?', b'ID', b'SET 40'] * 2), live)
                self.assertEqual([bytes.fromhex(sent['tx_hex']) for sent in live['transactions']],
                                 [b'ID\n', b'SET 40\n'] * 2)
                replay = {'schema': 'interface-replay/1', 'transactions': live['transactions']}
                self.assertTrue(evidence.run_samples(model, *asked, n=2, allow_effects=grants, replay=replay)['ok'])


class Holding(Firmware):
    """The dimmer with one more setting, which `HOLD` sets and `HELD?` shows. `shows` says in which form, `stores`
    whether it takes the setting, and `says` how it answers `HOLD`."""

    def __init__(self, held, shows=lambda held: b'HELD=' + held + b'\nOK\n', stores=True, says=b'FAIL'):
        super().__init__()
        self.held, self.shows, self.stores, self.says = held, shows, stores, says

    def get(self, line):
        if line == b'HELD?':
            return self.shows(self.held)
        if line.startswith(b'HOLD '):
            self.held = line[5:] if self.stores else self.held
            return b'HOLD ' + self.says + b'\n'
        return super().get(line)


def holding(value, output=None, send='ascii'):
    """The dimmer's model with `HOLD`, whose parameter `value` has this schema and goes out as `send` says, and with
    `HELD?`, which gives `output`: by default the number it shows."""
    model = dimmer(read_held=query('HELD?', 'HELD='), hold=command('HOLD', parameters={'value': value}))
    model['operations']['hold']['steps'][0]['tx'][1]['format'] = send
    model['operations']['read_held']['outputs'] = {
        'held': {'from': 'reply', **(output or {'kind': 'kv_number', 'key': 'HELD='})}}
    return model


def held(stated):
    """The dimmer's table with the row that says that `HOLD` sets what `HELD?` shows, stated for one value."""
    return behaviour(hold={'rows': [row('hold.ok', 'accepts', [['HOLD DONE']], parameters={'value': stated}, effect=[
        {'observation': observe('read_held', 'held'), 'becomes': {'parameter': 'value'}}])]})


TWO_BYTES = {'type': 'bytes', 'min_length': 2, 'max_length': 2}


class FormTests(RefusedCase):
    """A value that the device shows in another form than the request gave it."""

    def forms(self):
        """`(what comes back, the model, its table, the parameters, what the device holds then, what it held before, how
        it shows what it holds)`."""
        def binary(value, send):
            """The model whose `HELD?` gets two bytes back, given as hex digits."""
            model = holding(value, {'kind': 'hex'}, send)
            [asks] = model['operations']['read_held']['steps']
            asks['rx'] = {'mode': 'exact', 'length': 2}
            del asks['expect']
            return model
        line = Holding(b'').shows
        tenths = holding({'type': 'number', 'minimum': 0, 'maximum': 100},
                         {'kind': 'kv_number', 'key': 'HELD=', 'scale': 0.1})
        return (('hex digits in lower case', binary(TWO_BYTES, 'raw'), held('0102'), {'value': 'ABCD'},
                 b'\xab\xcd', b'\x01\x02', lambda held: held),
                ('hex digits in lower case for a text', binary({'type': 'string', 'enum': ['ABCD', '0102']}, 'ascii'),
                 held('0102'), {'value': 'ABCD'}, b'ABCD', b'0102', lambda held: bytes.fromhex(held.decode())),
                ('hex digits in upper case', holding(TWO_BYTES, {'kind': 'kv_text', 'key': 'HELD='}, 'raw'),
                 held('0102'), {'value': 'abcd'}, b'\xab\xcd', b'\x01\x02',
                 lambda held: line(held.hex().upper().encode())),
                ('21.900000000000002 for 21.9', tenths, held(20), {'value': 21.9}, b'21.9', b'20',
                 lambda held: line(str(round(float(held) * 10)).encode())))

    def test_11_W3_a_value_in_another_form_is_the_one_that_was_requested(self):
        for form, model, table, parameters, same, other, shows in self.forms():
            about = {'operation': 'hold', 'model': model, 'table': table, 'parameters': parameters}
            with self.subTest(form=form, device='holds it already'):
                self.assertSettled(self.refused(Holding(same, shows, stores=False), **about), 'hold.ok')
            with self.subTest(form=form, device='refuses it and sets it'):
                result, uncertain = self.refused(Holding(other, shows), **about)
                self.assertEqual((result['rejection'].get('carried_out'), uncertain), ('hold.ok', True), result)
            with self.subTest(form=form, device='refuses it'):
                self.assertSettled(self.refused(Holding(other, shows, stores=False), **about))
            with self.subTest(form=form, device='accepts it'):
                result = self.call(Holding(other, shows, says=b'DONE'), 'hold', 'hold.ok', model=model, table=table,
                                   parameters=parameters)
                self.assertEqual((result['ok'], result['row']['mark']), (True, 'agreed'), result)

    def test_11_whole_numbers_and_texts_are_compared_as_they_are(self):
        text = {'type': 'string', 'enum': ['abcd', 'ef']}
        for value, output, before, requested in (
                ({'type': 'integer', 'minimum': 0, 'maximum': 2 ** 31}, None, b'2000000001', 2000000002),
                (text, {'kind': 'kv_text', 'key': 'HELD='}, b'ABCD', 'abcd')):
            with self.subTest(requested=requested):
                self.assertSettled(self.refused(
                    Holding(before, stores=False), operation='hold', model=holding(value, output),
                    table=held(value.get('enum', [5])[-1]), parameters={'value': requested}))

    def test_11_W3_a_number_against_a_text_says_nothing(self):
        text = {'type': 'string', 'enum': ['high', 'low']}
        for why, model, stated, requested in (
                ("'high', which is no number", holding(text), 'low', 'high'),
                ('5, which is no text', holding({'type': 'integer', 'minimum': 0, 'maximum': 9},
                                                {'kind': 'kv_text', 'key': 'HELD='}), 4, 5)):
            with self.subTest(why=why):
                self.assertUnsettled(
                    self.refused(Holding(b'1', stores=False), operation='hold', model=model, table=held(stated),
                                 parameters={'value': requested}),
                    "row 'hold.ok' says that read_held.held becomes " + why,
                    seen=[b'ID', b'HOLD ' + str(requested).encode()])


class NamedRowTests(RefusedCase):
    """A call that names a `rejects` row of a write."""

    def test_11_a_refusal_row_of_a_write_is_sent_and_marked_when_its_refusal_can_be_checked(self):
        for title, does, settled, mark in (('changes nothing', None, True, 'agreed'),
                                           ('carries the request out', lambda level: level, False, 'differed'),
                                           ('changes something else', lambda level: 10, False, None)):
            with self.subTest(device=title):
                result, uncertain = self.refused(Refusing(does), 'set_level.low')
                self.assertEqual((result['row']['condition'], result['row']['answer'], result['row']['mark']),
                                 ('met', 'rejects', mark), result)
                self.assertEqual((result['rejection']['settled'], uncertain), (settled, not settled), result)
                self.assertEqual(self.seen, [b'ID', b'MODE?', *CHECKED])

    def test_11_W1_a_refusal_row_is_not_marked_when_what_the_request_changes_is_there_already(self):
        # The model reads a refusal. Had it misread an acceptance, the readings would be the same.
        told = self.refused(Refusing(level=5), 'set_level.low')
        self.assertSettled(told, 'set_level.ok')
        self.assertEqual(self.seen, [b'ID', b'MODE?', *CHECKED])
        report = told[0]['row']
        self.assertEqual((report['condition'], report['answer'], report['mark']), ('met', 'rejects', None), report)
        # An accepts row that the device refuses is not what the device does, whatever it showed before.
        told = self.refused(Refusing(level=40, faults=('locked',)), 'set_level.ok', parameters={'level': 40})
        self.assertSettled(told, 'set_level.ok')
        self.assertEqual((told[0]['row']['answer'], told[0]['row']['mark']), ('rejects', 'differed'), told[0])

    def test_11_a_refusal_row_of_a_write_that_the_device_accepts_is_marked_differed(self):
        class Lenient(Refusing):
            def get(self, line):
                self.level = 5 if line == b'SET 5' else self.level
                return b'SET DONE\n' if line == b'SET 5' else super().get(line)
        result = self.call(Lenient(), 'set_level', 'set_level.low', table=behaviour(), parameters={'level': 5})
        self.assertEqual((result['ok'], result['row']['answer'], result['row']['mark']), (True, 'accepts', 'differed'))

    def test_11_a_refusal_row_is_not_sent_when_its_refusal_could_not_be_checked(self):
        later = {**LOW, 'replies': {'steps': [['ARM DONE'], ['SET FAIL']], 'parameters': {'level': 9}}}
        armed = dimmer()
        [arm] = command('ARM')['steps']
        armed['operations']['set_level']['steps'].insert(0, {**arm, 'capture': 'armed'})
        read_first = [b'ID', b'MODE?', b'ID', b'LEVEL?']
        cases = (
            # (why, device, table, model, what the device saw, a word of the reason)
            ('an accepts row lists no effect', Refusing(), level_rows(LOW, {**OK, 'effect': []}), None, [],
             "'set_level.ok'"),
            ('the refusal is of a later exchange', Refusing(), level_rows(later, {
                **OK, 'replies': {'steps': [['ARM DONE'], ['SET DONE']], 'parameters': {'level': 40}}}), armed, [],
             'later exchange'),
            ('the level cannot be read', Refusing(faults=('level query fails',)), behaviour(), None, read_first,
             'be read'))
        for why, firmware, table, model, seen, word in cases:
            with self.subTest(why=why):
                result, uncertain = self.refused(firmware, 'set_level.low', table=table, model=model)
                self.assertEqual((result['transport_open_attempted'], uncertain), (False, False), result)
                self.assertTrue(result['row']['refused'].startswith('would leave a write uncertain: '), result)
                self.assertIn(word, result['row']['refused'])
                self.assertEqual(self.seen, seen)

    def test_11_a_refused_accepts_row_is_checked_too(self):
        told = self.refused(Refusing(faults=('locked',)), 'set_level.ok', parameters={'level': 40})
        self.assertSettled(told)
        self.assertEqual((told[0]['row']['answer'], told[0]['row']['mark']), ('rejects', 'differed'), told[0])

    def test_11_a_refusal_that_was_carried_out_is_explained_by_no_row(self):
        # The row before the named one holds a condition the device cannot show, and it rejects. It says that nothing
        # changes, so it does not explain a level that changed.
        locked = row('set_level.locked', 'rejects', [['SET FAIL']], parameters={'level': 40},
                     when={'unobservable': 'the lock flag at 0x20000010'})
        for does, mark, explained in ((None, None, ['set_level.locked']), (lambda level: level, 'differed', None)):
            with self.subTest(mark=mark):
                result, _ = self.refused(Refusing(does, faults=('locked',)), 'set_level.ok',
                                         table=level_rows(locked, OK), parameters={'level': 40})
                self.assertEqual((result['row']['mark'], result['row'].get('predicted_by')), (mark, explained), result)

    def test_11_the_offline_check_says_which_rows_of_a_write_are_never_sent(self):
        unsent = lambda table: {entry['id']: entry['unsent'] for entry in behaviour_check(dimmer(), table)['rows']
                                if 'unsent' in entry}
        self.assertEqual(unsent(behaviour()), {'sleep.running': 'would leave a write uncertain'})
        told = unsent(level_rows(LOW, {**OK, 'effect': []}))
        self.assertEqual(sorted(told), ['set_level.low', 'sleep.running'])
        self.assertIn("'set_level.ok' lists no effect", told['set_level.low'])


class PackageTests(unittest.TestCase):
    """An operation of a package, whose model came with a behaviour table that the package does not hold."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def package(self, name, model, binding):
        """The folder of a package made from `model`, after one recorded reading of the device's level."""
        from generative_driver.toolkit import call_tool
        folder = self.root / name / 'model'
        folder.mkdir(parents=True)
        (folder / 'model.json').write_text(json.dumps(model), encoding='utf-8')
        common = {'run_dir': str(self.root / name / 'run'), 'model_dir': str(folder)}
        probe = call_tool('probe_run', {**common, 'operation': 'read_level', 'binding': binding})
        return call_tool('emit_package', {**common, 'probe': probe['probe']})['package_dir']

    def ran(self, package, binding, **more):
        from generative_driver._toolchain.interface import run_child
        return run_child(package, 'set_level', {'level': 5}, binding, ['write'], **more)['stdout_json']

    def test_11_W1_a_generated_call_is_checked_with_the_table_of_its_model(self):
        for number, (does, level, settled) in enumerate(((None, 20, True), (None, 5, True),
                                                         (lambda level: level, 20, False))):
            firmware, seen = Refusing(does, level=level), []
            with self.subTest(level=level, settled=settled), line_device(firmware, seen) as binding:
                package = self.package(str(number), dimmer(), binding)
                del seen[:]
                result = self.ran(package, binding, table=behaviour())
                self.assertEqual((result['ok'], result['rejection']['settled']), (False, settled), result)
                self.assertEqual(seen, CHECKED)
                self.assertEqual([bytes.fromhex(sent['tx_hex']) for sent in result['transactions']],
                                 [b'ID\n', b'SET 5\n'])
                self.assertIs(read('dimmer_set_level', result, generated=True).leaves_uncertain, not settled)
                del seen[:]
                plain = self.ran(package, binding)
                self.assertNotIn('rejection', plain)
                self.assertTrue(read('dimmer_set_level', plain, generated=True).leaves_uncertain)
                self.assertEqual(seen, UNCHECKED)

    def test_11_a_precondition_is_read_right_before_the_request_that_it_guards(self):
        model, seen = dimmer(), []
        model['operations']['set_level']['preconditions'] = [
            {'id': 'idle', 'description': 'Only when idle.', 'observation': MODE, 'operator': 'eq', 'expected': 0}]
        for mode, asked, after in ((0, [b'ID', b'MODE?', b'ID', b'SET 5'], [b'ID', b'LEVEL?']),
                                   (1, [b'ID', b'MODE?'], [])):
            with self.subTest(mode=mode), line_device(Refusing(mode=mode), seen) as binding:
                package = self.package(f'mode-{mode}', model, binding)
                del seen[:]
                result = self.ran(package, binding, table=behaviour())
                self.assertEqual(seen, [b'ID', b'LEVEL?', *asked, *after], result)
                self.assertEqual([bytes.fromhex(sent['tx_hex']) for sent in result['transactions']],
                                 [line + b'\n' for line in asked])
                self.assertEqual('rejection' in result, mode == 0)

    def test_11_a_replay_has_no_device_to_read(self):
        seen = []
        with line_device(Refusing(), seen) as binding:
            package = self.package('replayed', dimmer(), binding)
            live = self.ran(package, binding)
            del seen[:]
            replay = {'schema': 'interface-replay/1', 'transactions': live['transactions']}
            result = self.ran(package, None, replay=replay, table=behaviour())
        self.assertEqual((result['error'], seen), (live['error'], []))
        self.assertNotIn('rejection', result)


class AcceptedTableTests(unittest.TestCase):
    """The table that a package's call is checked with: the one the run accepted together with the package's model."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def handoff(self, name, model, table=None, *, folder):
        """An accepted handoff that holds a model and, if given, its table: in one folder, or as two files under the
        names that the configurator gives its copies."""
        place = self.root / name
        place.mkdir()
        files = {'model.json': model, **({} if table is None else {'behaviour.json': table})}
        paths = [place / (file if folder else f'{number}-{file}') for number, file in enumerate(files)]
        for path, text in zip(paths, files.values()):
            path.write_text(text, encoding='utf-8')
        return {'stage': 'probe', 'artifacts': [{'path': str(path), 'sha256': digest(path)}
                                                for path in ([place] if folder else paths)]}

    def test_11_the_latest_table_accepted_with_the_model_of_the_package_is_found(self):
        for folder in (True, False):
            with self.subTest(folder=folder):
                sort = 'folder' if folder else 'files'
                accepted = [self.handoff(sort + '-1', '{"a": 1}', '{"t": 1}', folder=folder),
                            self.handoff(sort + '-2', '{"a": 1}', '{"t": 2}', folder=folder),
                            self.handoff(sort + '-3', '{"a": 1}', folder=folder),
                            self.handoff(sort + '-4', '{"b": 1}', '{"t": 4}', folder=folder), {'stage': 'emit'}]
                found = lambda model: accepted_table(accepted, hashlib.sha256(model.encode()).hexdigest())
                self.assertEqual([found(model) for model in ('{"a": 1}', '{"b": 1}', '{"c": 1}')],
                                 [{'t': 2}, {'t': 4}, None])

    def test_11_a_table_that_is_not_what_the_run_accepted_is_none(self):
        for folder in (True, False):
            for text in ('{"t": 9}', None):
                with self.subTest(folder=folder, now=text):
                    handoff = self.handoff(f'changed-{folder}-{text is None}', '{"a": 1}', '{"t": 1}', folder=folder)
                    [table] = (self.root / f'changed-{folder}-{text is None}').glob('*behaviour.json')
                    table.unlink() if text is None else table.write_text(text, encoding='utf-8')
                    self.assertIsNone(accepted_table([handoff], hashlib.sha256(b'{"a": 1}').hexdigest()))

    def test_11_a_table_that_is_replaced_while_it_is_read_is_none(self):
        from interface_runtime import evidence
        for folder in (True, False):
            handoff = self.handoff(f'replaced-{folder}', '{"a": 1}', '{"t": 1}', folder=folder)
            [table] = (self.root / f'replaced-{folder}').glob('*behaviour.json')
            reads = evidence.read_json_hashed

            def replaced(path, *limit):
                if Path(path) != table:
                    return reads(path, *limit)
                table.write_text('{"t": 9}', encoding='utf-8')
                try:
                    return reads(path, *limit)
                finally:
                    table.write_text('{"t": 1}', encoding='utf-8')
            with self.subTest(folder=folder), patch.object(evidence, 'read_json_hashed', replaced):
                self.assertIsNone(accepted_table([handoff], hashlib.sha256(b'{"a": 1}').hexdigest()))


class RequestTests(unittest.TestCase):
    """What makes two calls the same request, so that one is not sent after the device refused the other."""

    def test_11_W5_the_same_bytes_in_the_same_order_are_the_same_request(self):
        def asks(*words, **more):
            return {**command('SET'), 'steps': [step for word in words for step in command(word, **more)['steps']]}
        number = {'parameters': {'level': {'type': 'integer', 'minimum': 0, 'maximum': 9}}}
        for what, one, other, same in (
                ('another order', (asks('ARM', 'FUSE', 'GO'), {}), (asks('FUSE', 'ARM', 'GO'), {}), False),
                ('a command sent twice', (asks('ARM', 'GO'), {}), (asks('ARM', 'ARM', 'GO'), {}), False),
                ('another value', (asks('SET', **number), {'level': 5}), (asks('SET', **number), {'level': 6}), False),
                ('the value as a fixed text', (asks('SET', **number), {'level': 5}), (asks('SET 5'), {}), True)):
            with self.subTest(what=what):
                self.assertIs(request_digest(*one) == request_digest(*other), same)


class Settable(dict):
    """The replies of a line device with a level, which a line `W` with a number sets and the line `query` shows. It
    answers `done` to a level that it takes. It answers `ERR` to a level above 50, to the one that it holds already
    and, unless it holds 10, to level 40."""

    def __init__(self, replies, query, shows, done=b'OK'):
        super().__init__(replies)
        self.query, self.shows, self.done, self.level = query, shows, done, 42

    def get(self, line, default=None):
        if line == self.query:
            return self.shows % self.level
        if not line.startswith(b'W'):
            return super().get(line, default)
        level = int(line[1:])
        if level > 50 or level == self.level or (level == 40 and self.level != 10):
            return b'ERR\n'
        self.level = level
        return self.done + b'\n'


REFUSED_BEFORE = ('The device refused this request before in this stage and has accepted no other write or actuation '
                  'since, so it is not sent again; nothing was dispatched')


class RefusedInARun:
    """One scripted run on each path, on a device with a level: writes that it refuses in probe, in ground and in fresh
    reuse."""
    # The levels that each stage asks for, and what comes of each. The last is the first level of the device again.
    asked = ((99, 'refused'), (42, 'refused'), (40, 'refused'), (40, REFUSED_BEFORE), (10, 'accepted'),
             (40, 'accepted'), (42, 'accepted'))

    def interpret(self, worker, confirms='OK', refusals=('ERR',)):
        """Write the model and the table of the device. The model takes the line `confirms` for the acceptance, and a
        line that starts with one of `refusals` for a refusal."""
        model, table = {**self.model(), 'schema': 'interface-model/9'}, self.table()
        step = supplied._exchange('', 'reply', expect={'prefix_hex': confirms.encode().hex(),
                                                       'reject_line_prefix': list(refusals)})
        number = {'type': 'integer', 'minimum': 0, 'maximum': 100}
        model['operations']['set_level'] = {
            'effect': 'write', 'outputs': {}, 'parameters': {'level': number},
            'steps': [{**step, 'tx': [{'text': 'W'}, {'arg': 'level', 'format': 'ascii'}, {'text': '\n'}]}]}
        model['provenance'].append({'item': 'operations.set_level', 'source': 'the supplied firmware'})
        operation, output = self.shown
        table['operations']['set_level'] = {'rows': [
            row('set_level.high', 'rejects', [['ERR']], parameters={'level': 99},
                when={'input': [{'parameter': 'level', 'operator': 'gt', 'value': 50}]}),
            row('set_level.held', 'rejects', [['ERR']], parameters={'level': 40},
                when={'unobservable': 'the level that the device holds'}),
            row('set_level.ok', 'accepts', [[confirms]], parameters={'level': 10},
                effect=[{'observation': observe(operation, output), 'becomes': {'parameter': 'level'}}])]}
        worker.write('model.json', model)
        worker.write('behaviour.json', table)

    def test_11_W1_W5_and_W6_a_run_goes_on_after_refused_writes(self):
        told = {}

        def ask(stage, call):
            told[stage] = [call(number, level) for number, (level, _) in enumerate(self.asked)]

        def model_call(worker):
            folder = self.model_dir(worker)
            return lambda number, level: worker.tool('interface_execute', model_dir=folder, operation='set_level',
                                                     parameters={'level': level})

        def reuse(worker):
            tools = worker.controller.call('mcp_tools', worker.identity)['tools']
            name = next(tool['name'] for tool in tools if tool['name'].endswith('set_level'))

            def call(number, level):
                request = {**worker.identity, 'name': name, 'arguments': {'level': level},
                           'request_id': 'level-' + str(number)}
                try:
                    return worker.controller.call('mcp_tool', request)
                except ValueError as refusal:
                    return refusal
            ask('reuse', call)

        def probe(worker):
            self.probe(worker)
            ask('probe', model_call(worker))
        result = self.go(interpret=self.interpret, probe=probe, ground=lambda worker: ask('ground', model_call(worker)),
                         reuse=reuse)
        came = lambda answer: ({True: 'accepted', False: 'refused'}[answer['ok']] if isinstance(answer, dict) else
                               str(answer))
        for stage in ('probe', 'ground', 'reuse'):
            with self.subTest(stage=stage):
                self.assertEqual([came(answer) for answer in told.get(stage, ())], [comes for _, comes in self.asked])
        self.assertEqual((result['status'], result['uncertain_effect']), ('completed', False), result)
        self.assertEqual([request.stage for request, _ in self.launched],
                         ['acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse'])
        # The device saw every request but the one that it had refused right before, and no stage left it anything to
        # recover.
        self.assertEqual([line for line in self.lines() if line.startswith(b'W')],
                         [b'W99', b'W42', b'W40', b'W10', b'W40', b'W42'] * 3)
        self.assertEqual(self.events('emulator.recovered', 'run.revision'), [])
        # The kit read that no refusal changed anything, and that the device held level 42 before the request. It told
        # the fresh worker only that the device refused.
        checks = [(True, None), (True, 'set_level.ok'), (True, None)]
        for stage in ('probe', 'ground', 'reuse'):
            kept = [event['data']['result']['rejection'] for event in self.events('tool.finished')
                    if event['data']['stage'] == stage and event['data']['result'].get('rejection')]
            self.assertEqual([(check['settled'], check.get('already_there')) for check in kept], checks, stage)
        self.assertEqual([answer for answer in told['reuse'] if 'rejection' in str(answer)], [])


class SettableGauge(SuppliedDevice):
    """The gauge, whose level can be set. A replaced gauge holds its first level again."""

    def __init__(self, directory, done=b'OK', **options):
        self.done = done
        super().__init__(directory, **options)

    def _new_session(self):
        self.replies = Settable(supplied.GAUGE, b'L?', b'L:%d\n', self.done)
        super()._new_session()


class SuppliedRunTests(RefusedInARun, supplied.ScriptedCase):
    """On a device a client supplies."""
    shown = ('level', 'level')
    model, table = staticmethod(supplied.gauge_model), staticmethod(supplied.gauge_table)
    probe = staticmethod(supplied.probe)

    def model_dir(self, worker):
        return worker.task['context']['model_dir']

    def settable(self, done=b'OK'):
        gauge = SettableGauge(self.root / 'settable', done, units={'gauge': 'percent'}, values={'gauge': 42},
                              conditions=supplied.CATALOG)
        self.addCleanup(gauge.close)
        return gauge

    def go(self, **workers):
        self.gauge = self.settable()
        return self.run_with({**supplied.WORKERS, **workers},
                             **self.supplied(self.gauge, effects=['read', 'write']))

    def lines(self):
        return self.gauge.lines

    def test_11_W3_a_model_that_calls_the_acceptance_a_refusal_goes_back_with_the_readings_that_show_it(self):
        gauge, defects = self.settable(done=b'DONE'), []

        def interpret(worker):
            """The first model calls `DONE` a refusal; the repaired one knows it for the confirmation."""
            told = worker.workspace / 'DEFECTS.json'
            defects.append(json.loads(told.read_text(encoding='utf-8')) if told.is_file() else None)
            self.interpret(worker, **({'refusals': ('DONE', 'ERR')} if len(defects) == 1 else {'confirms': 'DONE'}))

        def probe(worker):
            self.probe(worker)
            told.append(worker.tool('interface_execute', model_dir=self.model_dir(worker), operation='set_level',
                                    parameters={'level': 10}))
        told = []
        result = self.run_with({**supplied.WORKERS, 'interpret': interpret, 'probe': probe},
                               **self.supplied(gauge, effects=['read', 'write']))
        self.assertEqual((result['status'], result['uncertain_effect']), ('completed', False), result)
        self.assertEqual([(call['ok'], call.get('rejection', {}).get('carried_out')) for call in told],
                         [(False, 'set_level.ok'), (True, None)], told)
        # What the first model did not know leaves its write uncertain, so the next stage gets a replaced device.
        self.assertEqual(len(gauge.sent('replace')), 1)
        self.assertIsNone(defects[0])
        [entry] = [entry for entry in defects[1] if 'rejection' in entry]
        self.assertEqual([(seen['before'], seen['after']) for seen in entry['rejection']['readings']], [(42, 10)])
        self.assertIn("row 'set_level.ok'", entry['what'])


class OperatorsRunTests(RefusedInARun, RunCase):
    """On the operator's binding, where an uncertain effect stops the run."""
    shown = ('measure', 'temperature')
    model = staticmethod(generic.model)
    probe = staticmethod(generic.probe_each)

    def table(self):
        return generic.table(generic.model())

    def model_dir(self, worker):
        return str(generic.given_model(worker))

    def go(self, **workers):
        (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)
        self.seen = []

        def acquire(worker):
            for path in worker.task['inputs']:
                worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                            expected_sha256=sha256(Path(path).read_bytes()))
        with line_device(Settable({b'ID?': b'DEMO-42\n'}, b'T', b'T:%d\n'), self.seen) as binding:
            return self.run_with({'acquire': acquire, 'emit': generic.emit, **workers}, binding=binding,
                                 effects=['read', 'write'], inputs={'firmware.bin': str(self.root / 'firmware.bin')})

    def lines(self):
        return self.seen


if __name__ == '__main__':
    unittest.main()

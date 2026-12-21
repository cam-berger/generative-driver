"""Line replies whose value follows a key and a blank, sits in a delimited list, or has a blank line around it, read
through the runtime's public seams.

The device is the stand-in modem of `tests/v250_modem.py`: ITU-T V.250 framing and the example replies of 3GPP TS
27.007, on a localhost TCP socket. No hardware is involved.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path

from interface_runtime.engine import execute, validate_model
import v250_modem
from v250_modem import PIN_REQUIRED, REPLIES, information, lines, model, operation


def reading(decoder, command, guard, replies=None, most=4):
    """The result of an operation that sends `command` to the stand-in modem and decodes `value` with `decoder`."""
    candidate = model(read=operation(lines(command, 'reply', most, {'line_prefix_present': guard}),
                                     {'value': {'from': 'reply', **decoder}}, 'A read of one value.'))
    with v250_modem.serving(replies) as binding:
        return execute(candidate, 'read', binding=binding)


def defect(candidate):
    """What validation says of a model it refuses."""
    checked = validate_model(candidate)
    return None if checked['ok'] else checked['defects'][0]['where'] + ': ' + checked['defects'][0]['what']


def with_output(decoder):
    candidate = model()
    candidate['operations']['read_signal']['outputs'] = {'value': {'from': 'signal', **decoder}}
    return candidate


def with_receive(**rx):
    candidate = model()
    candidate['operations']['read_signal']['steps'][0]['rx'].update(rx)
    return candidate


class KeyedValueTests(unittest.TestCase):
    """Gap 1: a number that follows its key after a blank, as in `+CPAS: 5`."""

    def test_a_number_or_text_that_follows_its_key_after_a_blank_is_read(self):
        for decoder, request, prefix, value in (
                ({'kind': 'kv_number', 'key': '+CPAS:', 'skip_blank': True}, 'AT+CPAS', '+CPAS:', 5),
                ({'kind': 'kv_text', 'key': '+COPS:', 'skip_blank': True}, 'AT+COPS?', '+COPS:', '0,0,"RADIOLINJA"')):
            with self.subTest(decoder['kind']):
                result = reading(decoder, request, prefix)
                self.assertTrue(result['ok'], result)
                self.assertEqual(result['outputs'], {'value': value})

    def test_a_number_directly_after_its_key_is_read_with_or_without_skip_blank(self):
        replies = {**REPLIES, b'AT+CPAS': information('+CPAS:5')}
        for extra in ({}, {'skip_blank': True}, {'skip_blank': False}):
            with self.subTest(extra=extra):
                result = reading({'kind': 'kv_number', 'key': '+CPAS:', **extra}, 'AT+CPAS', '+CPAS:', replies)
                self.assertEqual(result['outputs'], {'value': 5}, result)

    def test_without_skip_blank_a_key_alone_in_its_token_still_has_no_number(self):
        for extra in ({}, {'skip_blank': False}):
            with self.subTest(extra=extra):
                result = reading({'kind': 'kv_number', 'key': '+CPAS:', **extra}, 'AT+CPAS', '+CPAS:')
                self.assertEqual((result['ok'], result['error']['code'], result['error']['message']),
                                 (False, 'execution_error', 'invalid ASCII number'))

    def test_the_blank_does_not_reach_into_the_next_line(self):
        # The key stands alone on its line: `OK`, or a number on a later line, is not its value.
        for later in ('OK', '7'):
            with self.subTest(later=later):
                replies = {**REPLIES, b'AT+CPAS': b'\r\n+CPAS:\r\n' + later.encode() + b'\r\n\r\nOK\r\n'}
                result = reading({'kind': 'kv_number', 'key': '+CPAS:', 'skip_blank': True}, 'AT+CPAS', '+CPAS:',
                                 replies)
                self.assertEqual((result['ok'], result['error']['message']), (False, 'invalid ASCII number'))

    def test_a_number_at_the_start_of_a_prefixed_line_is_read(self):
        for prefix in ('+CPAS:', '+CPAS: '):
            with self.subTest(prefix=prefix):
                result = reading({'kind': 'line_number', 'line_prefix': prefix, 'scale': 2, 'offset_value': 1},
                                 'AT+CPAS', '+CPAS:')
                self.assertEqual(result['outputs'], {'value': 11}, result)

    def test_a_prefixed_line_without_a_number_fails_the_operation(self):
        result = reading({'kind': 'line_number', 'line_prefix': '+COPS: 0,0,'}, 'AT+COPS?', '+COPS:')
        self.assertEqual((result['ok'], result['error']['code'], result['error']['fault']),
                         (False, 'execution_error', 'model'))


class ListFieldTests(unittest.TestCase):
    """Gap 2: the nth field of a delimited list, as the 99 of `+CSQ: 20,99`."""

    def test_each_field_of_a_comma_list_is_read_by_its_index(self):
        for index, expected in ((0, 20), (1, 99)):
            for decoder in ({'kind': 'line_number', 'line_prefix': '+CSQ:'},
                            {'kind': 'kv_number', 'key': '+CSQ:', 'skip_blank': True}):
                with self.subTest(index=index, kind=decoder['kind']):
                    result = reading({**decoder, 'delimiter': ',', 'index': index}, 'AT+CSQ', '+CSQ:')
                    self.assertEqual(result['outputs'], {'value': expected}, result)

    def test_a_field_far_down_a_long_list_is_read(self):
        for index, expected in ((0, 1), (9, 3), (14, 5)):
            with self.subTest(index=index):
                result = reading({'kind': 'line_number', 'line_prefix': '+CIND:', 'delimiter': ',', 'index': index},
                                 'AT+CDIS?;+CIND?', '+CIND:')
                self.assertEqual(result['outputs'], {'value': expected}, result)

    def test_a_text_field_is_returned_as_the_device_wrote_it(self):
        result = reading({'kind': 'line_text', 'line_prefix': '+COPS:', 'delimiter': ',', 'index': 2},
                         'AT+COPS?', '+COPS:')
        self.assertEqual(result['outputs'], {'value': '"RADIOLINJA"'}, result)

    def test_a_quoted_field_loses_its_quotes_and_keeps_what_they_hold(self):
        entry = {'kind': 'line_text', 'line_prefix': '+CPBR:', 'delimiter': ',', 'quote': '"'}
        display = {'kind': 'line_text', 'line_prefix': '+CDIS:', 'delimiter': ',', 'quote': '"'}
        for decoder, command, guard, index, expected in (
                (entry, 'AT+CPBR=1,99', '+CPBR:', 1, '931123456'), (entry, 'AT+CPBR=1,99', '+CPBR:', 3, 'Ilkka'),
                (entry, 'AT+CPBR=1,99', '+CPBR:', 2, '129'),
                (display, 'AT+CDIS?;+CIND?', '+CDIS:', 0, ''), (display, 'AT+CDIS?;+CIND?', '+CDIS:', 2, ' 12345'),
                (display, 'AT+CDIS?;+CIND?', '+CDIS:', 4, 'Memory')):
            with self.subTest(command=command, index=index):
                result = reading({**decoder, 'index': index}, command, guard, most=5)
                self.assertEqual(result['outputs'], {'value': expected}, result)

    def test_a_number_in_a_quoted_field_is_read(self):
        result = reading({'kind': 'line_number', 'line_prefix': '+CPBR:', 'delimiter': ',', 'index': 1, 'quote': '"'},
                         'AT+CPBR=1,99', '+CPBR:', most=5)
        self.assertEqual(result['outputs'], {'value': 931123456}, result)

    def test_a_delimiter_inside_quotes_does_not_split_the_field(self):
        # TS 27.007, 8.15: the example of <time>, a quoted text that holds the list's own delimiter.
        replies = {**REPLIES, b'AT+CCLK?': information('+CCLK: "94/05/06,22:10:00+08"')}
        decoder = {'kind': 'line_text', 'line_prefix': '+CCLK:', 'delimiter': ',', 'index': 0}
        quoted = reading({**decoder, 'quote': '"'}, 'AT+CCLK?', '+CCLK:', replies)
        self.assertEqual(quoted['outputs'], {'value': '94/05/06,22:10:00+08'}, quoted)
        plain = reading(decoder, 'AT+CCLK?', '+CCLK:', replies)
        self.assertEqual(plain['outputs'], {'value': '"94/05/06'}, plain)

    def test_a_field_that_no_one_pair_of_quotes_holds_whole_is_returned_as_written(self):
        decoder = {'kind': 'line_text', 'line_prefix': '+X:', 'delimiter': ',', 'index': 1, 'quote': '"'}
        for field, expected in (('"A"-"B"', '"A"-"B"'), ('"A""B"', '"A""B"'), ('"A"x', '"A"x'), ('x"A"', 'x"A"'),
                                ('"A,B"', 'A,B'), ('""', ''), (' "A" ', 'A')):
            with self.subTest(field=field):
                replies = {**REPLIES, b'AT+X?': information('+X: 1,' + field + ',2')}
                result = reading(decoder, 'AT+X?', '+X:', replies)
                self.assertEqual(result['outputs'], {'value': expected}, result)

    def test_a_field_the_reply_does_not_hold_fails_the_operation(self):
        result = reading({'kind': 'line_number', 'line_prefix': '+CSQ:', 'delimiter': ',', 'index': 2},
                         'AT+CSQ', '+CSQ:')
        self.assertEqual((result['ok'], result['outputs'], result['error']['code'], result['error']['fault']),
                         (False, {}, 'execution_error', 'model'))
        self.assertIn('field 2', result['error']['message'])

    def test_a_quote_that_does_not_close_fails_the_operation(self):
        replies = {**REPLIES, b'AT+COPS?': information('+COPS: 0,0,"RADIOLINJA')}
        result = reading({'kind': 'line_text', 'line_prefix': '+COPS:', 'delimiter': ',', 'index': 2, 'quote': '"'},
                         'AT+COPS?', '+COPS:', replies)
        self.assertEqual((result['ok'], result['error']['code']), (False, 'execution_error'))

    def test_a_field_of_a_keyed_token_is_read(self):
        # The form the document's own `kv_number` example has: `T:33.58/0.00`.
        replies = {**REPLIES, b'AT+CPAS': information('+CPAS: 5 T:33.58/0.00')}
        result = reading({'kind': 'kv_number', 'key': 'T:', 'delimiter': '/', 'index': 1}, 'AT+CPAS', '+CPAS:',
                         replies)
        self.assertEqual(result['outputs'], {'value': 0}, result)

    def test_a_line_is_read_by_its_index_where_no_key_starts_it(self):
        for index, expected in ((0, 'GSM Phone 1234'), (1, 'OK')):
            with self.subTest(index=index):
                result = reading({'kind': 'line_text', 'line': index}, 'AT+CGMM', 'GSM')
                self.assertEqual(result['outputs'], {'value': expected}, result)
        missing = reading({'kind': 'line_text', 'line': 2}, 'AT+CGMM', 'GSM')
        self.assertEqual((missing['ok'], missing['error']['code']), (False, 'execution_error'))


class DecoderValidationTests(unittest.TestCase):
    def test_the_stand_in_model_is_valid(self):
        self.assertEqual(validate_model(model()), {'ok': True, 'defects': [], 'checks_run': ['interface-model/8']})

    def test_a_field_is_named_by_a_delimiter_and_an_index_together(self):
        line = {'kind': 'line_number', 'line_prefix': '+CSQ:'}
        for extra, what in (({'delimiter': ','}, 'delimiter and index'), ({'index': 1}, 'delimiter and index'),
                            ({'quote': '"'}, 'quote'), ({'delimiter': ',', 'index': -1}, 'integer in [0, 4095]'),
                            ({'delimiter': ',', 'index': 4096}, 'integer in [0, 4095]'),
                            ({'delimiter': ',', 'index': 1.0}, 'integer in [0, 4095]'),
                            ({'delimiter': '', 'index': 1}, 'printable ASCII'),
                            ({'delimiter': '\t', 'index': 1}, 'printable ASCII'),
                            ({'delimiter': ',' * 9, 'index': 1}, 'delimiter'),
                            ({'delimiter': ',', 'index': 1, 'quote': '""'}, 'quote'),
                            ({'delimiter': ',', 'index': 1, 'quote': ','}, 'quote'),
                            ({'delimiter': ',', 'index': 1, 'quote': ' '}, 'quote')):
            with self.subTest(extra=extra):
                self.assertIn(what, defect(with_output({**line, **extra})) or 'valid')

    def test_a_line_decoder_names_its_line_by_a_prefix_or_by_an_index(self):
        for kind in ('line_text', 'line_number'):
            for extra, what in (({}, 'line_prefix or line'), ({'line_prefix': '+CSQ:', 'line': 0}, 'line_prefix or line'),
                                ({'line': -1}, 'integer in [0, 4095]'), ({'line': True}, 'integer in [0, 4095]')):
                with self.subTest(kind=kind, extra=extra):
                    self.assertIn(what, defect(with_output({'kind': kind, **extra})) or 'valid')
            self.assertIsNone(defect(with_output({'kind': kind, 'line': 0})))

    def test_skip_blank_is_a_boolean_of_the_keyed_decoders(self):
        self.assertIn('skip_blank must be boolean',
                      defect(with_output({'kind': 'kv_number', 'key': '+CSQ:', 'skip_blank': 1})))
        self.assertIn('unknown fields',
                      defect(with_output({'kind': 'line_number', 'line_prefix': '+CSQ:', 'skip_blank': True})))
        self.assertIn('unknown fields', defect(with_output({'kind': 'utf8', 'delimiter': ',', 'index': 0})))

    def test_the_scale_and_offset_of_a_number_read_from_text_are_finite_numbers(self):
        for decoder in ({'kind': 'kv_number', 'key': '+CSQ:', 'skip_blank': True},
                        {'kind': 'line_number', 'line_prefix': '+CSQ:'}):
            for name in ('scale', 'offset_value'):
                for value in ('2', True, None, [1]):
                    with self.subTest(kind=decoder['kind'], name=name, value=value):
                        self.assertIn('numeric transform must be finite',
                                      defect(with_output({**decoder, name: value})) or 'valid')
                self.assertIsNone(defect(with_output({**decoder, name: 0.5})))

    def test_a_line_number_is_a_number_to_the_meaning_rules(self):
        number = {'kind': 'line_number', 'line_prefix': '+CSQ:'}
        self.assertIsNone(defect(with_output({**number, 'value': {'type': 'integer', 'minimum': 0, 'maximum': 99}})))
        self.assertIn('integer or number', defect(with_output({**number, 'value': {'type': 'string'}})))
        from interface_runtime.meanings import advice
        self.assertIn('operations.read_signal.outputs.value has no unit and no unit_not_stated uncertainty',
                      advice(with_output(number)))

    def test_a_reading_outside_the_value_its_model_states_is_refused(self):
        candidate = model()
        candidate['operations']['read_signal']['outputs']['rssi']['value'] = {'type': 'integer', 'maximum': 19}
        with v250_modem.serving() as binding:
            result = execute(candidate, 'read_signal', binding=binding)
        self.assertEqual((result['ok'], result['error']['code'], result['invalid_outputs']),
                         (False, 'output_schema_violation', {'rssi': 20, 'ber': 99}))


class BlankLineTests(unittest.TestCase):
    """Gap 3: a reply with a blank line before each of its lines."""

    def until(self, **rx):
        step = {'op': 'exchange', 'tx': [{'text': 'AT\r'}],
                'rx': {'mode': 'until', 'delimiter_hex': '0a', 'max_bytes': 64, **rx},
                'timeout_ms': 500, 'capture': 'result', 'expect': {'equals_hex': b'OK\r\n'.hex()}}
        return model(attend=operation(step, {'result': {'from': 'result', 'kind': 'utf8', 'strip': True},
                                             'bytes': {'from': 'result', 'kind': 'hex'}}, 'Ask for attention.'))

    def test_until_passes_over_the_blank_line_before_the_reply(self):
        seen = []
        with v250_modem.serving(seen=seen) as binding:
            result = execute(self.until(skip_blank_lines=True), 'attend', binding=binding)
            again = execute(self.until(skip_blank_lines=True), 'attend', binding=binding)
        self.assertTrue(result['ok'], result)
        # Expectations and decoders see the reply without its blank line; the transcript keeps every byte read.
        self.assertEqual(result['outputs'], {'result': 'OK', 'bytes': b'OK\r\n'.hex()})
        self.assertEqual(result['transcript'][-1]['rx_hex'], b'\r\nOK\r\n'.hex())
        self.assertEqual(again['outputs'], result['outputs'])
        self.assertEqual(seen, [b'AT+CGMM', b'AT', b'AT+CGMM', b'AT'])

    def test_until_passes_over_several_blank_lines_and_either_line_end(self):
        for reply, delimiter in ((b'\r\n\r\n\r\nOK\r\n', '0a'), (b'\n\nOK\r\n', '0a'), (b'\r\n\r\nOK\r\n', '0d0a'),
                                 (b'\n\r\nOK\r\n', '0d0a'), (b'\r\n\n\nOK\r\n', '0d0a'), (b'\nOK\r\n', '0d0a')):
            with self.subTest(reply=reply, delimiter=delimiter):
                with v250_modem.serving({**REPLIES, b'AT': reply}) as binding:
                    result = execute(self.until(skip_blank_lines=True, delimiter_hex=delimiter), 'attend',
                                     binding=binding)
                self.assertEqual((result['ok'], result['outputs'].get('result')), (True, 'OK'), result)
                self.assertEqual(result['transcript'][-1]['rx_hex'], reply.hex())

    def test_a_blank_line_of_the_other_line_end_leaves_nothing_for_the_next_request(self):
        seen = []
        with v250_modem.serving({**REPLIES, b'AT': b'\n\r\nOK\r\n'}, seen=seen) as binding:
            first = execute(self.until(skip_blank_lines=True, delimiter_hex='0d0a'), 'attend', binding=binding)
            again = execute(self.until(skip_blank_lines=True, delimiter_hex='0d0a'), 'attend', binding=binding)
        for result in (first, again):
            self.assertEqual((result['ok'], result['outputs'].get('bytes')), (True, b'OK\r\n'.hex()), result)
            self.assertEqual(result['transcript'][-1]['rx_hex'], b'\n\r\nOK\r\n'.hex())

    def test_until_without_the_option_still_returns_the_blank_line_alone(self):
        for extra in ({}, {'skip_blank_lines': False}):
            with self.subTest(extra=extra), v250_modem.serving() as binding:
                result = execute(self.until(**extra), 'attend', binding=binding)
            self.assertEqual((result['ok'], result['error']['message']), (False, 'response expectation mismatch'))
            self.assertEqual(result['transcript'][-1]['rx_hex'], b'\r\n'.hex())

    def test_blank_lines_alone_are_no_reply(self):
        with v250_modem.serving({**REPLIES, b'AT': b'\r\n\r\n'}) as binding:
            result = execute(self.until(skip_blank_lines=True), 'attend', binding=binding)
        self.assertEqual((result['ok'], result['error']['code']), (False, 'timeout'))
        self.assertEqual(result['transcript'][-1]['rx_hex'], b'\r\n\r\n'.hex())

    def test_blank_lines_count_against_the_byte_bound(self):
        with v250_modem.serving({**REPLIES, b'AT': b'\r\n' * 40 + b'OK\r\n'}) as binding:
            result = execute(self.until(skip_blank_lines=True), 'attend', binding=binding)
        self.assertEqual((result['ok'], result['error']['code']), (False, 'limit'))

    def test_a_lines_read_neither_counts_nor_shows_its_blank_lines(self):
        step = lines('AT+CPAS', 'activity', 2, {'first_line_prefix': '+CPAS: '})
        candidate = model(read=operation(step, {'text': {'from': 'activity', 'kind': 'utf8'},
                                                'bytes': {'from': 'activity', 'kind': 'hex'}}, 'Read the activity.'))
        with v250_modem.serving() as binding:
            result = execute(candidate, 'read', binding=binding)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['outputs'], {'text': '+CPAS: 5\r\nOK\r\n', 'bytes': b'+CPAS: 5\r\nOK\r\n'.hex()})
        self.assertEqual(result['transcript'][-1]['rx_hex'], b'\r\n+CPAS: 5\r\n\r\nOK\r\n'.hex())

    def test_more_lines_than_the_bound_are_a_limit_and_without_the_option_blank_lines_count(self):
        # Without the option, the blank lines before `+CPAS: 5` and `OK` count against its bound of two.
        uncounted = lines('AT+CPAS', 'activity', 2, {'line_prefix_present': '+CPAS: '}, skip_blank_lines=False)
        uncounted['timeout_ms'] = 300
        for label, step, capture in (
                ('blank lines without the option', uncounted, 'activity'),
                ('more lines than the bound', lines('AT+CPBR=1,99', 'entries', 3, {'first_line_prefix': '+CPBR: '}),
                 'entries')):
            candidate = model(read=operation(step, {'text': {'from': capture, 'kind': 'utf8'}}, 'Read the lines.'))
            with self.subTest(label), v250_modem.serving() as binding:
                result = execute(candidate, 'read', binding=binding)
                self.assertEqual((result['ok'], result['error']['code']), (False, 'limit'))

    def test_the_declared_newline_holds_for_blank_lines_too(self):
        step = lines('AT+CPAS', 'activity', 2, {'first_line_prefix': '+CPAS: '}, newline='crlf')
        candidate = model(read=operation(step, {'text': {'from': 'activity', 'kind': 'utf8'}}, 'Read the activity.'))
        with v250_modem.serving({**REPLIES, b'AT+CPAS': b'\n+CPAS: 5\r\n\r\nOK\r\n'}) as binding:
            result = execute(candidate, 'read', binding=binding)
        self.assertEqual((result['ok'], result['error']['code']), (False, 'framing'))


class RejectionTests(unittest.TestCase):
    """Gap 3: a rejection that is the whole reply of a request whose other reply has more lines."""

    def refused(self, timeout_ms=2000, drop=(), **rx):
        """The result of a read the modem refuses, the seconds it took, the commands the modem saw and the seconds
        of the step's deadline."""
        candidate = model()
        step = candidate['operations']['read_operator']['steps'][0]
        step['rx'].update(rx)
        for option in drop:
            del step['rx'][option]
        step['timeout_ms'] = timeout_ms
        replies = {**REPLIES, b'AT+COPS?': information(result=PIN_REQUIRED)}
        seen = []
        with v250_modem.serving(replies, seen) as binding:
            started = time.monotonic()
            result = execute(candidate, 'read_operator', binding=binding)
            return result, time.monotonic() - started, seen, timeout_ms / 1000

    def assertRejected(self, result, seen):
        self.assertEqual((result['ok'], result['outputs'], result['error']['code'], result['error']['fault']),
                         (False, {}, 'execution_error', 'model'))
        entry = result['transcript'][-1]
        self.assertEqual((entry['status'], entry.get('device_rejected'), entry['rx_hex']),
                         ('completed', True, information(result=PIN_REQUIRED).hex()))
        self.assertEqual(seen, [b'AT+CGMM', b'AT+COPS?'])    # Never retried.

    def test_a_rejection_that_ends_the_reply_is_returned_at_once(self):
        result, seconds, seen, timeout = self.refused()
        self.assertRejected(result, seen)
        self.assertLess(seconds, timeout / 2)

    def test_without_end_on_reject_the_read_still_waits_for_the_lines_that_may_follow(self):
        for drop, extra in ((('end_on_reject',), {}), ((), {'end_on_reject': False})):
            with self.subTest(drop=drop, extra=extra):
                result, seconds, seen, timeout = self.refused(timeout_ms=300, drop=drop, **extra)
                self.assertRejected(result, seen)
                # The deadline and this measurement are read from one clock, which on Windows before Python 3.13
                # moves in steps of about 16 ms: a read that waited out its deadline can measure one step short.
                self.assertGreaterEqual(seconds, timeout - time.get_clock_info('monotonic').resolution)

    def test_a_line_after_the_rejection_is_not_part_of_a_reply_that_ends_on_it(self):
        from interface_runtime.evidence import ReplayFactory
        candidate = model()
        step = candidate['operations']['read_operator']['steps'][0]
        identity = candidate['operations']['identify']['steps'][0]

        def replayed(reply):
            trace = [{'tx_hex': b'AT+CGMM\r'.hex(), 'rx_hex': REPLIES[b'AT+CGMM'].hex(), 'rx': identity['rx'],
                      'timeout_ms': identity['timeout_ms']},
                     {'tx_hex': b'AT+COPS?\r'.hex(), 'rx_hex': reply.hex(), 'rx': step['rx'],
                      'timeout_ms': step['timeout_ms']}]
            return execute(candidate, 'read_operator',
                           transport_factory=ReplayFactory({'schema': 'interface-replay/1', 'transactions': trace}))
        alone = replayed(information(result=PIN_REQUIRED))
        self.assertEqual((alone['error']['message'], alone['transcript'][-1].get('device_rejected')),
                         ('response expectation mismatch', True))
        for reply in (b'\r\nERROR\r\n\r\nOK\r\n', b'\r\nOK\r\n\r\nERROR\r\n'):
            with self.subTest(reply=reply):
                followed = replayed(reply)
                self.assertEqual((followed['ok'], followed['error']['message']),
                                 (False, 'reply must end at its first completion or rejection line'))


class FramingValidationTests(unittest.TestCase):
    def test_the_receive_options_are_booleans_of_their_modes(self):
        self.assertIn('skip_blank_lines must be boolean', defect(with_receive(skip_blank_lines='yes')))
        self.assertIn('end_on_reject must be boolean', defect(with_receive(end_on_reject=1)))
        until = model()
        rx = until['operations']['read_signal']['steps'][0]['rx']
        rx.clear()
        rx.update(mode='until', delimiter_hex='0a', max_bytes=64, skip_blank_lines=True)
        self.assertIsNone(defect(until))
        rx['end_on_reject'] = True
        self.assertIn('unknown', defect(until))
        del rx['end_on_reject']
        for delimiter in ('0d', '3b0a', '0a0a', '00'):
            with self.subTest(delimiter=delimiter):
                rx['delimiter_hex'] = delimiter
                self.assertIn('skip_blank_lines needs delimiter_hex 0a or 0d0a', defect(until))
        rx.update(mode='up_to')
        del rx['delimiter_hex']
        self.assertIn('unknown', defect(until))

    def test_the_transport_refuses_what_validation_refuses(self):
        from interface_runtime.transports import TransportError, _request
        for rx in ({'mode': 'until', 'delimiter_hex': '0d', 'max_bytes': 64, 'skip_blank_lines': True},
                   {'mode': 'until', 'delimiter_hex': '0a', 'max_bytes': 64, 'skip_blank_lines': 1},
                   {'mode': 'lines', 'max_bytes': 64, 'end': {'line_equals': 'OK'}, 'end_on_reject': 'yes'},
                   {'mode': 'up_to', 'max_bytes': 64, 'skip_blank_lines': True}):
            with self.subTest(rx=rx), self.assertRaises(TransportError):
                _request(b'', rx, 100, ('exact', 'until', 'up_to', 'lines', 'frame'))


class FormatTests(unittest.TestCase):
    """The additions belong to `interface-model/8`; a model tagged `interface-model/7` is read as before."""

    def test_both_formats_are_read_and_each_check_names_the_format_it_read(self):
        from test_rejection_framing import line_model
        earlier = line_model()
        self.assertEqual(earlier['schema'], 'interface-model/7')
        self.assertEqual(validate_model(earlier), {'ok': True, 'defects': [], 'checks_run': ['interface-model/7']})
        self.assertEqual(validate_model(dict(earlier, schema='interface-model/8')),
                         {'ok': True, 'defects': [], 'checks_run': ['interface-model/8']})

    def test_any_other_format_is_refused_and_the_reason_names_the_formats_read(self):
        from interface_runtime.engine import format_refusal
        for tag in ('interface-model/6', 'interface-model/10', None):
            with self.subTest(tag=tag):
                refused = dict(model(), schema=tag)
                reason = ('model format is not one this kit knows: ' + repr(tag)
                          + '; it reads interface-model/9, interface-model/8 and interface-model/7')
                self.assertEqual(format_refusal(refused), reason)
                self.assertEqual(validate_model(refused)['defects'], [{'where': 'schema', 'what': reason}])

    def earlier(self):
        """A model of the earlier format: the stand-in modem's identity and signal read, as that format can state
        them."""
        candidate = model()
        for name in ('read_activity', 'read_operator'):
            del candidate['operations'][name]
        for name, capture in (('identify', 'model'), ('read_signal', 'signal')):
            step = candidate['operations'][name]['steps'][0]
            del step['rx']['skip_blank_lines'], step['rx']['end_on_reject']
            step['rx']['max_lines'] = 4
            step['expect'].pop('first_line_prefix', None)
            candidate['operations'][name]['outputs'] = {'text': {'from': capture, 'kind': 'utf8'}}
        candidate['provenance'] = [entry for entry in candidate['provenance']
                                   if entry['item'].split('.')[1] in candidate['operations']]
        candidate['schema'] = 'interface-model/7'
        return candidate

    def test_a_model_of_the_earlier_format_runs_as_before(self):
        candidate = self.earlier()
        self.assertIsNone(defect(candidate))
        with v250_modem.serving() as binding:
            result = execute(candidate, 'read_signal', binding=binding)
        self.assertEqual((result['ok'], result['outputs']), (True, {'text': '\r\n+CSQ: 20,99\r\n\r\nOK\r\n'}), result)

    def test_a_model_of_the_earlier_format_that_uses_an_addition_is_refused_by_its_name(self):
        needs = ' needs interface-model/8; this model names interface-model/7'
        for decoder, addition in (
                ({'kind': 'kv_number', 'key': '+CSQ:', 'skip_blank': True}, 'skip_blank'),
                ({'kind': 'kv_number', 'key': '+CSQ:', 'skip_blank': False}, 'skip_blank'),
                ({'kind': 'line_number', 'line_prefix': '+CSQ:'}, 'decoder line_number'),
                ({'kind': 'line_text', 'line_prefix': '+CSQ:', 'delimiter': ',', 'index': 1}, 'delimiter'),
                ({'kind': 'line_text', 'line': 0}, 'line')):
            with self.subTest(decoder=decoder):
                candidate = self.earlier()
                candidate['operations']['read_signal']['outputs'] = {'value': {'from': 'signal', **decoder}}
                self.assertEqual(defect(candidate), 'operations.read_signal.outputs.value: ' + addition + needs)
                self.assertIsNone(defect(dict(candidate, schema='interface-model/8')))
        for option in ('skip_blank_lines', 'end_on_reject'):
            for value in (True, False):
                with self.subTest(option=option, value=value):
                    candidate = self.earlier()
                    candidate['operations']['read_signal']['steps'][0]['rx'][option] = value
                    self.assertEqual(defect(candidate), 'operations.read_signal.steps.0.rx: ' + option + needs)
                    self.assertIsNone(defect(dict(candidate, schema='interface-model/8')))

    def test_a_refused_model_is_not_sent_to_the_device(self):
        candidate = self.earlier()
        candidate['operations']['read_signal']['steps'][0]['rx']['skip_blank_lines'] = True
        seen = []
        with v250_modem.serving(seen=seen) as binding:
            result = execute(candidate, 'read_signal', binding=binding)
        self.assertEqual((result['ok'], result['error']['code'], result['transport_open_attempted'], seen),
                         (False, 'validation_error', False, []))


class EvidenceTests(unittest.TestCase):
    """The stand-in model through the kit's own checks: qualification, the behaviour table, and a live probe that
    replays."""

    def folder(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / 'model.json').write_text(json.dumps(model()), encoding='utf-8')
        (root / 'replies.json').write_text(json.dumps(v250_modem.predicted_replies()), encoding='utf-8')
        (root / 'behaviour.json').write_text(json.dumps(v250_modem.behaviour()), encoding='utf-8')
        return root

    def test_the_model_qualifies_complete_and_in_fragments_under_both_line_ends_and_every_fault(self):
        from generative_driver.toolkit import call_tool
        root = self.folder()
        result = call_tool('model_qualify', {'run_dir': str(root / 'run'), 'model_dir': str(root),
                                             'replies': str(root / 'replies.json')})
        self.assertTrue(result['ok'], result)
        report = json.loads(Path(result['report']).read_text(encoding='utf-8'))
        self.assertTrue(report['all_supplied_qualify'], report['not_qualified'])
        self.assertEqual(report['qualified'], sorted(model()['operations']))
        for name, suite in report['operations'].items():
            for framing, variant in suite['variants'].items():
                errors = [case for case in variant['negatives'] if case['fault'] == 'error']
                self.assertTrue(errors and all(case['negative_pass'] for case in errors), (name, framing, errors))
                self.assertEqual(variant['guard_gaps'], [], (name, framing))

    def test_a_rejection_row_is_implemented_by_a_read_that_ends_on_it(self):
        from interface_runtime.behaviour import behaviour_check
        checked = behaviour_check(model(), v250_modem.behaviour())
        self.assertTrue(checked['ok'], checked['defects'])
        rows = {row['id']: (row['answer'], row['implemented']) for row in checked['rows']}
        self.assertEqual(rows['read_operator.pin'], ('rejects', True))
        self.assertTrue(all(implemented for _, implemented in rows.values()), rows)
        waiting = model()
        del waiting['operations']['read_operator']['steps'][0]['rx']['end_on_reject']
        self.assertTrue(behaviour_check(waiting, v250_modem.behaviour())['ok'])
        # A row that says more follows the rejection contradicts the step: the driver would leave it unread.
        longer = v250_modem.behaviour()
        [row] = [row for row in longer['operations']['read_operator']['rows'] if row['id'] == 'read_operator.pin']
        row['replies']['steps'][-1] += ['', 'OK']
        said = {row['id']: (row['implemented'], row.get('reason'))
                for row in behaviour_check(model(), longer)['rows']}
        self.assertEqual(said['read_operator.pin'], (False, "the driver leaves part of the row's replies unread"))

    def test_a_live_probe_of_each_operation_replays_to_the_same_results(self):
        from interface_runtime.evidence import check_probe, run_samples
        import hashlib
        candidate = model()
        sha = hashlib.sha256(json.dumps(candidate).encode()).hexdigest()
        expected = {'identify': {'model': 'GSM Phone 1234'}, 'read_activity': {'status': 5},
                    'read_signal': {'rssi': 20, 'ber': 99}, 'read_operator': {'mode': 0, 'name': 'RADIOLINJA'}}
        with v250_modem.serving() as binding:
            for name, outputs in expected.items():
                with self.subTest(operation=name):
                    live = run_samples(candidate, name, n=2, binding=binding)
                    self.assertTrue(live['ok'], live)
                    self.assertEqual([result['outputs'] for result in live['results']], [outputs, outputs])
                    probe = {'schema': 'interface-probe/1', 'model_sha256': sha, 'operation': name, 'parameters': {},
                             'allow_effects': [], **live}
                    replayed = check_probe(candidate, json.loads(json.dumps(probe)), sha)
                    self.assertEqual((replayed['ok'], replayed['defects']), (True, []))
                    self.assertEqual(replayed['results'], live['results'])


if __name__ == '__main__':
    unittest.main()

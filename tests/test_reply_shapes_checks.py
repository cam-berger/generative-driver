"""The offline checks of replies of several frames, replies after an echo and replies that end at a prompt: the
qualifier and the behaviour check over their scripted device (.scratch/reply-shapes/spec.md, tickets 05, 07 and 08).

The models and predicted replies are those of the invented dosing pump and bench shell of
`tests/reply_shape_devices.py`. Scripted evidence: no device answers here.
"""
import copy
import json
import re
import unittest

from interface_runtime import checks
from interface_runtime.behaviour import behaviour_check
from interface_runtime.engine import validate_model
from interface_runtime.qualify import QualifyError, qualify, summary
import reply_shape_devices as devices
from reply_shape_devices import framed


def cases(report, operation, framing, phase='operation'):
    """The applicable negative cases of one operation's variant, by fault, for the faults that land on `phase`."""
    variant = report['operations'][operation]['variants'][framing]
    return {case['fault']: case for case in variant['negatives']
            if case['fault_phase'] == phase and case['applicable']}


def gaps(report, operation):
    return {framing: variant['guard_gaps'] for framing, variant in report['operations'][operation]['variants'].items()}


class FramesCheckTests(unittest.TestCase):
    def test_05_F7_a_frames_write_with_a_match_qualifies_and_its_rejection_frame_is_read_whole(self):
        report = qualify(devices.pump_model(), devices.pump_replies())
        self.assertEqual(report['qualified'], ['identify', 'set_level'], gaps(report, 'set_level'))
        write = cases(report, 'set_level', 'BINARY')
        self.assertEqual(sorted(write), ['bad_sync', 'corrupt_check', 'disconnect', 'error:1', 'mutate:c120',
                                         'timeout', 'truncated', 'unrelated'])
        self.assertTrue(all(case['negative_pass'] for case in write.values()), write)
        self.assertEqual({fault: write[fault]['error']['code'] for fault in ('bad_sync', 'corrupt_check', 'error:1')},
                         {'bad_sync': 'framing', 'corrupt_check': 'integrity', 'error:1': 'execution_error'})
        positives = report['operations']['set_level']['variants']['BINARY']['positives']
        self.assertEqual([(case['chunk_bytes'], case['positive_pass']) for case in positives],
                         [(size, True) for size in (0, 1, 2, 7, 16, 32, 64)])

    def test_05_F7_a_reject_prefix_that_states_a_whole_rejection_frame_keeps_its_case(self):
        model = devices.pump_model()
        model['operations']['set_level']['steps'][0]['expect']['reject_prefix_hex'] = [framed('c1a003').hex()]
        report = qualify(model, devices.pump_replies())
        self.assertEqual(report['qualified'], ['identify', 'set_level'], gaps(report, 'set_level'))
        case = cases(report, 'set_level', 'BINARY')['error:1']
        self.assertEqual((case['negative_pass'], case['error']['code']), (True, 'execution_error'))

    def test_05_F7_a_reject_prefix_that_states_bytes_before_a_length_field_keeps_its_case(self):
        # The refusal here is `c2`, a code, a length and a check, and the entry names the code before the length.
        model = devices.pump_model()
        step = model['operations']['read_level']['steps'][0]
        step['rx']['frames'][1] = {'sync_hex': 'c2', 'check': devices.CHECK,
                                   'length': {'offset': 2, 'size': 1, 'byteorder': 'big', 'add': 5}}
        step['expect']['reject_prefix_hex'] = ['c290']
        self.assertTrue(validate_model(model)['ok'])
        case = cases(qualify(model, devices.pump_replies()), 'read_level', 'BINARY')['error:1']
        self.assertEqual((case['negative_pass'], case['error']['code']), (True, 'execution_error'))

    def test_05_F7_a_rejection_frame_whose_check_starts_beyond_its_length_field_keeps_its_case(self):
        # The least frame of this shape has four bytes: with three, the check has no place after the byte it starts at.
        model = devices.pump_model()
        step = model['operations']['read_level']['steps'][0]
        step['rx']['frames'][1] = {'sync_hex': 'bb', 'length': {'offset': 1, 'size': 1, 'byteorder': 'big', 'add': 0},
                                   'check': {'algorithm': 'sum8', 'from': 3, 'byteorder': 'big'}}
        step['expect']['reject_prefix_hex'] = ['bb']
        self.assertTrue(validate_model(model)['ok'])
        case = cases(qualify(model, devices.pump_replies()), 'read_level', 'BINARY')['error:1']
        self.assertEqual((case['negative_pass'], case['error']['code']), (True, 'execution_error'))

    def test_05_F7_a_reject_prefix_whose_length_field_exceeds_the_bound_fails_its_case(self):
        # The header says 65540 bytes where 65536 are allowed. The lengths the declaration admits are billions of
        # pairs of a body and a padding length; none is tried for a header that already settles both.
        model = devices.pump_model()
        step = model['operations']['read_level']['steps'][0]
        step['rx']['max_bytes'] = 65536
        step['rx']['frames'][1] = {'sync_hex': 'bb', 'length': {
            'offset': 1, 'size': 4, 'byteorder': 'big', 'add': 5, 'body_mask': 65535,
            'padding': {'shift': 16, 'mask': 65535, 'max_bytes': 65535}}}
        step['expect']['reject_prefix_hex'] = ['bb0000ffff']
        self.assertTrue(validate_model(model)['ok'])
        case = cases(qualify(model, devices.pump_replies()), 'read_level', 'BINARY')['error:1']
        self.assertEqual((case['negative_pass'], case['note']),
                         (False, 'no well-formed frame 1 starts with the reject prefix bb0000ffff'))

    def test_05_F7_a_reject_prefix_that_no_frame_starts_with_fails_its_case(self):
        # Five bytes of a five-byte frame whose check is wrong: the reader could never take it for a rejection.
        model = devices.pump_model()
        model['operations']['set_level']['steps'][0]['expect']['reject_prefix_hex'] = ['c1a0030000']
        report = qualify(model, devices.pump_replies())
        self.assertEqual(report['not_qualified'], ['read_level', 'set_level'])
        self.assertEqual(gaps(report, 'set_level'), {'BINARY': ['operation:error:1']})
        case = cases(report, 'set_level', 'BINARY')['error:1']
        self.assertEqual((case['negative_pass'], case['note']),
                         (False, 'no well-formed frame 1 starts with the reject prefix c1a0030000'))
        self.assertIn('guard gaps: operation:error:1 (no well-formed frame 1 starts with the reject prefix '
                      'c1a0030000)', summary(report))

    def test_05_F7_a_rejection_with_the_accepted_frames_sync_has_its_case_too(self):
        model = devices.pump_model()
        model['operations']['set_level']['steps'][0]['expect']['reject_prefix_hex'] = ['c1a0', 'c120ff']
        report = qualify(model, devices.pump_replies())
        self.assertEqual(report['qualified'], ['identify', 'set_level'], gaps(report, 'set_level'))
        write = cases(report, 'set_level', 'BINARY')
        self.assertEqual({fault: (write[fault]['negative_pass'], write[fault]['error']['message'])
                          for fault in ('error:0', 'error:1')},
                         {'error:0': (True, 'response expectation mismatch'),
                          'error:1': (True, 'response expectation mismatch')})
        # A frame that no entry names is no declared rejection: the accepted frame of the read has no such case.
        self.assertEqual([fault for fault in cases(report, 'read_level', 'BINARY') if fault.startswith('error')],
                         ['error:1'])

    def test_05_F7_without_the_match_a_write_whose_acceptance_repeats_the_request_is_unguarded(self):
        unmatched = devices.pump_model()
        del unmatched['operations']['set_level']['steps'][0]['match']
        report = qualify(unmatched, devices.pump_replies())
        self.assertEqual(gaps(report, 'set_level'), {'BINARY': ['operation:unrelated']})

    def test_05_F7_a_fixed_length_has_no_length_field_to_spoil(self):
        report = qualify(devices.pump_model(), devices.pump_replies())
        self.assertNotIn('bad_length', cases(report, 'identify', 'BINARY', 'identity'))
        self.assertIn('bad_length', cases(report, 'read_level', 'BINARY'))

    def test_05_F7_a_read_that_is_data_alone_still_shows_the_unrelated_gap(self):
        # Open as `.scratch/modbus-rtu` ticket 03, the owner's choice: no literal can pin a reply that is data alone.
        report = qualify(devices.pump_model(), devices.pump_replies())
        self.assertEqual(report['not_qualified'], ['read_level'])
        self.assertEqual(gaps(report, 'read_level'), {'BINARY': ['operation:unrelated']})

    def test_05_F8_every_row_of_the_pump_is_implemented(self):
        checked = behaviour_check(devices.pump_model(), devices.pump_behaviour())
        self.assertEqual(checked['defects'], [])
        self.assertEqual([(entry['id'], entry['implemented']) for entry in checked['rows']],
                         [('identify.ok', True), ('read_level.unloaded', True), ('read_level.ok', True),
                          ('set_level.range', True), ('set_level.ok', True)])

    def test_05_F8_a_rejection_frame_that_no_rejects_row_replies_with_is_reported(self):
        table = devices.pump_behaviour()
        del table['operations']['set_level']['rows'][0]
        checked = behaviour_check(devices.pump_model(), table)
        self.assertEqual(checked['defects'], [{
            'where': 'operations.set_level.steps.0.rx.frames.1',
            'what': 'no rejects row replies with this rejection frame (sync c1a0). List the condition under which '
                    'the firmware sends it, or remove the frame'}])
        # A rejects row that replies with another frame does not list it.
        other = devices.pump_behaviour()
        other['operations']['read_level']['rows'][0]['replies']['steps'] = [{'hex': framed('c110020000').hex()}]
        wheres = [found['where'] for found in behaviour_check(devices.pump_model(), other)['defects']]
        self.assertIn('operations.read_level.steps.0.rx.frames.1', wheres)


def tried(spec, prefix):
    """Whether some body length and padding length give a frame that the reader accepts and that starts with
    `prefix`: every pair in turn, the bytes that the prefix leaves open zero."""
    gap, content = prefix[len(spec['sync']):spec['offset']], prefix[spec['header']:]
    for pad in range(spec['max'] + 1):
        for size in range(spec['max'] + 1):
            try:
                frame = checks.build_frame(spec, (content + bytes(size))[:size], (content[size:] + bytes(pad))[:pad],
                                           gap=gap)
                checks.verify_frame(frame, spec)
            except (checks.CheckError, checks.FrameError):
                continue
            if frame.startswith(prefix):
                return True
    return False


class FrameStartingTests(unittest.TestCase):
    """The frame that the qualifier sends for a reject prefix (`checks.frame_starting`), on declarations small enough
    to try every length: a fixed length, a length field after other bytes, end bytes, a check that starts beyond the
    header, a masked field with padding in each byte order, and a field that counts one byte more than the frame."""

    SUM = {'algorithm': 'sum8', 'from': 3, 'byteorder': 'big'}
    DECLARATIONS = (
        (8, {'sync_hex': 'c1a0', 'length': 5, 'check': devices.CHECK}),
        (9, {'sync_hex': 'c110', 'length': {'offset': 2, 'size': 1, 'byteorder': 'big', 'add': 5},
             'check': devices.CHECK}),
        (8, {'sync_hex': 'aa', 'length': {'offset': 2, 'size': 1, 'byteorder': 'big', 'add': 4}, 'end_hex': '0d'}),
        (6, {'sync_hex': 'bb', 'length': {'offset': 1, 'size': 1, 'byteorder': 'big', 'add': 0}, 'check': SUM}),
        (9, {'sync_hex': 'bb', 'length': {'offset': 1, 'size': 2, 'byteorder': 'big', 'add': 0},
             'check': {**SUM, 'from': 5}}),
        (10, {'sync_hex': 'bb', 'length': {'offset': 1, 'size': 2, 'byteorder': 'little', 'add': 3, 'body_mask': 15,
                                           'padding': {'shift': 4, 'mask': 3, 'max_bytes': 2}}}),
        (10, {'sync_hex': 'd0', 'length': {'offset': 1, 'size': 2, 'byteorder': 'big', 'add': 4, 'body_mask': 255,
                                           'padding': {'shift': 8, 'mask': 7, 'max_bytes': 3}},
              'check': {'algorithm': 'xor8', 'from': 0, 'byteorder': 'big'}}),
        (7, {'sync_hex': 'c3', 'length': {'offset': 1, 'size': 1, 'byteorder': 'big', 'add': -1}}))

    def frames(self, spec):
        """Frames of `spec` that the reader accepts, of every length it admits, their open bytes zero or `a5`."""
        found = set()
        for fill in (b'\x00', b'\xa5'):
            for pad in range(spec['max'] + 1):
                for size in range(spec['max'] + 1):
                    try:
                        frame = checks.build_frame(spec, fill * size, fill * pad, gap=fill * 8)
                        found.add(checks.verify_frame(frame, spec))
                    except (checks.CheckError, checks.FrameError):
                        continue
        return found

    def test_05_F7_a_frame_starts_with_a_prefix_exactly_when_trying_every_length_finds_one(self):
        for maximum, fields in self.DECLARATIONS:
            spec = checks.frames_spec({'mode': 'frames', 'max_bytes': maximum, 'frames': [fields]})[0]
            frames = self.frames(spec)
            self.assertGreater(len(frames), 1, fields)
            starts = {frame[:cut] for frame in frames for cut in range(len(frame) + 1)}
            # Each start of a frame, the same with its last byte changed in three ways, and with one byte more.
            others = ({start[:-1] + bytes([start[-1] ^ flip]) for start in starts if start for flip in (1, 0x20, 0x41)}
                      | {start + b'\x07' for start in starts})
            for prefix in sorted(starts | others):
                with self.subTest(fields=fields, prefix=prefix.hex()):
                    found = checks.frame_starting(spec, prefix)
                    if prefix in starts:
                        self.assertIsNotNone(found)
                    self.assertEqual(found is not None, tried(spec, prefix))
                    if found is not None:
                        self.assertTrue(found.startswith(prefix), found.hex())
                        self.assertEqual(checks.verify_frame(found, spec), found)


def refusal(model, replies):
    with unittest.TestCase().assertRaises(QualifyError) as raised:
        qualify(model, replies)
    return str(raised.exception)


class EchoCheckTests(unittest.TestCase):
    """The qualifier and the behaviour check send the echo that the replies predict, never the model's own."""

    def test_07_E5_the_shell_qualifies_on_the_echo_its_replies_predict(self):
        report = qualify(devices.shell_model(), devices.shell_replies())
        self.assertEqual(report['qualified'], ['identify', 'read_level', 'set_level'],
                         {name: gaps(report, name) for name in report['not_qualified']})
        for framing in ('LF', 'CRLF'):
            for phase, operation in (('identity', 'identify'), ('operation', 'set_level')):
                with self.subTest(framing=framing, phase=phase):
                    found = cases(report, operation, framing, phase)
                    self.assertEqual({fault: (found[fault]['negative_pass'], found[fault]['error']['code'])
                                      for fault in ('echo_changed', 'echo_missing')},
                                     {'echo_changed': (True, 'echo_mismatch'), 'echo_missing': (True, 'echo_mismatch')})

    def test_07_E5_a_model_whose_echo_differs_from_the_predicted_one_does_not_qualify(self):
        model = devices.shell_model()
        for operation in model['operations'].values():
            operation['steps'][0]['echo']['then_hex'] = '0a'
        report = qualify(model, devices.shell_replies())
        self.assertEqual(report['qualified'], [])
        positives = report['operations']['identify']['variants']['LF']['positives']
        self.assertEqual({(case['positive_pass'], case['error']['code']) for case in positives},
                         {(False, 'echo_mismatch')})

    def test_07_E5_an_echo_that_is_read_as_a_reply_line_is_a_guard_gap(self):
        model = devices.shell_model()
        for operation in model['operations'].values():
            step = operation['steps'][0]
            del step['echo']
            step['rx']['max_lines'] += 1
            step['expect'].pop('first_line_prefix', None)
        report = qualify(model, devices.shell_replies())
        self.assertEqual(report['qualified'], [])
        self.assertEqual(gaps(report, 'identify'), {framing: ['identity:echo_changed', 'identity:echo_missing']
                                                    for framing in ('LF', 'CRLF')})

    def test_07_E5_a_step_that_declares_an_echo_needs_a_predicted_one(self):
        plain = devices.shell_replies()
        plain['operations']['identify']['steps'] = [['bench-shell 2', 'OK', '> ']]
        self.assertEqual(refusal(devices.shell_model(), plain),
                         'the reply to \'identify\' step 0 needs the echo its step declares: '
                         '{"echo_hex": "<the echo>", "lines": [...]} or {"echo_hex": "<the echo>", "hex": "..."}')
        earlier = {**devices.shell_replies(), 'schema': 'interface-replies/2'}
        self.assertEqual(refusal(devices.shell_model(), earlier), 'a reply with echo_hex requires interface-replies/3')
        for name, reply in (('no echo', {'echo_hex': '', 'lines': ['OK', '> ']}),
                            ('both forms', {'echo_hex': '69640d0a', 'lines': ['OK', '> '], 'hex': '00'}),
                            ('neither form', {'echo_hex': '69640d0a'}),
                            ('not hexadecimal', {'echo_hex': 'id', 'lines': ['OK', '> ']})):
            with self.subTest(name):
                wrong = devices.shell_replies()
                wrong['operations']['identify']['steps'] = [reply]
                self.assertEqual(refusal(devices.shell_model(), wrong),
                                 'a reply after an echo is {"echo_hex": "<nonempty hexadecimal bytes>"} with either '
                                 '"lines" or "hex"')

    def test_07_E5_a_binary_reply_after_an_echo_qualifies(self):
        model = devices.pump_model(write=False)
        step = model['operations']['identify']['steps'][0]
        step['echo'] = {'over_parts': [0, len(step['tx'])]}
        replies = devices.pump_replies(write=False)
        request = framed('c1100000')
        replies['operations']['identify']['steps'] = [
            {'echo_hex': request.hex(), **replies['operations']['identify']['steps'][0]}]
        replies['schema'] = 'interface-replies/3'
        report = qualify(model, replies)
        self.assertIn('identify', report['qualified'], gaps(report, 'identify'))
        found = cases(report, 'identify', 'BINARY', 'identity')
        self.assertEqual({fault: found[fault]['negative_pass'] for fault in ('echo_changed', 'echo_missing')},
                         {'echo_changed': True, 'echo_missing': True})

    def test_07_E5_every_row_of_the_shell_is_implemented(self):
        checked = behaviour_check(devices.shell_model(), devices.shell_behaviour())
        self.assertEqual(checked['defects'], [])
        self.assertEqual([(entry['id'], entry['implemented']) for entry in checked['rows']],
                         [('identify.ok', True), ('read_level.ok', True), ('set_level.range', True),
                          ('set_level.ok', True)])

    def test_07_E5_a_row_that_predicts_another_echo_is_not_implemented(self):
        table = devices.shell_behaviour()
        table['operations']['read_level']['rows'][0]['replies']['steps'] = [devices.said('levle', 'level=40', 'OK')]
        checked = behaviour_check(devices.shell_model(), table)
        rows = {entry['id']: entry['implemented'] for entry in checked['rows']}
        self.assertEqual((rows['read_level.ok'], rows['identify.ok']), (False, True), checked)


class PromptCheckTests(unittest.TestCase):
    """The scripted device sends the prompt as a shell does: last, with no line end."""

    def test_08_P3_the_prompt_is_sent_with_no_line_end_whole_and_in_pieces(self):
        report = qualify(devices.shell_model(), devices.shell_replies())
        sent = {'LF': len(b'id\r\nbench-shell 2\nOK\n> '), 'CRLF': len(b'id\r\nbench-shell 2\r\nOK\r\n> ')}
        for framing, count in sent.items():
            with self.subTest(framing=framing):
                positives = report['operations']['identify']['variants'][framing]['positives']
                self.assertEqual([(case['chunk_bytes'], case['positive_pass'], case['state']['response_bytes'])
                                  for case in positives],
                                 [(size, True, count) for size in (0, 1, 2, 7, 16, 32, 64)])
                self.assertEqual(positives[0]['outputs'], {'banner': 'bench-shell 2'})

    def test_08_P3_a_rejection_is_read_through_its_prompt(self):
        report = qualify(devices.shell_model(), devices.shell_replies())
        for framing in ('LF', 'CRLF'):
            with self.subTest(framing=framing):
                found = cases(report, 'set_level', framing)
                self.assertEqual((found['error']['negative_pass'], found['error']['error']['code']),
                                 (True, 'execution_error'))
                # A reply whose prompt never comes is no reply.
                self.assertEqual((found['missing_completion']['negative_pass'],
                                  found['missing_completion']['error']['code']), (True, 'timeout'))

    def test_08_P3_a_model_that_ends_at_the_last_line_leaves_the_prompt_unread(self):
        model = devices.shell_model()
        for operation in model['operations'].values():
            operation['steps'][0]['rx']['end'] = {'line_equals': 'OK'}
        report = qualify(model, devices.shell_replies())
        self.assertEqual(report['qualified'], [])
        positives = report['operations']['identify']['variants']['LF']['positives']
        self.assertEqual({(case['engine_ok'], case['consumed']) for case in positives}, {(True, False)})


def shown_exchanges():
    """Every whole exchange step the model document shows in a JSON block."""
    from worker_texts import model_document
    steps = []
    for block in re.findall(r'```json\n(.*?)```', model_document().read_text(encoding='utf-8'), re.S):
        try:
            step = json.loads(block)
        except ValueError:
            continue
        if isinstance(step, dict) and step.get('op') == 'exchange':
            steps.append(step)
    return steps


class ManualTests(unittest.TestCase):
    """The model document states each addition under its tag, and what it shows is what the tools accept."""

    def test_09_M1_the_manual_states_each_addition_and_what_is_still_unsupported(self):
        from generative_driver.toolkit import list_tools, resources_root
        from worker_texts import model_document
        text = model_document().read_text(encoding='utf-8')
        for stated in ('`frames` *(9)*', '### One of several frames', '### An echo of the request',
                       '### A reply that ends at a prompt', '`interface-replies/3`', '`echo_hex`', '`echo_mismatch`',
                       '`echo_changed`', '`echo_missing`', '`echo_bytes`', '`over_parts`', '`then_hex`'):
            self.assertIn(stated, text)
        unsupported = ' '.join(text.split('## Unsupported')[1].split())
        self.assertNotIn('the echo of a request are not told apart', unsupported)
        for kept in ('Record unsupported behavior; do not approximate it.', 'line editing', 'only silence ends',
                     'starts with the prompt'):
            self.assertIn(kept, unsupported)
        # What a worker reads beside the document names the reply form of an echo too.
        root = resources_root()
        for name in ('interpret_tasks/HANDLER.md', 'toolchain/skills/interpret-interface/SKILL.md'):
            with self.subTest(name=name):
                brief = (root / name).read_text(encoding='utf-8')
                self.assertRegex(brief, r'`/3`|interface-replies/3')
        described = {tool['name']: tool['description'] for tool in list_tools()}
        self.assertIn('interface-replies/3', described['model_qualify'])

    def test_09_M1_every_exchange_the_manual_shows_validates_in_a_model(self):
        steps = shown_exchanges()
        shown = {('frames' if step['rx']['mode'] == 'frames' else None, 'echo' if 'echo' in step else None,
                  'prompt' if 'prompt' in step['rx'].get('end', {}) else None) for step in steps}
        self.assertLessEqual({'frames', 'echo', 'prompt'}, {name for names in shown for name in names})
        for index, step in enumerate(steps):
            with self.subTest(step=index):
                model = devices.shell_model(write=False)
                parameters = {part['arg']: ({'type': 'bytes', 'min_length': 1, 'max_length': 8}
                                            if part.get('format', '').startswith(('raw', 'length'))
                                            else {'type': 'integer', 'minimum': 0, 'maximum': 999})
                              for part in step['tx'] if 'arg' in part}
                model['operations']['shown'] = {'effect': 'write', 'parameters': parameters, 'steps': [step],
                                                'outputs': {}}
                model['provenance'].append({'item': 'operations.shown', 'source': 'INTERFACE_MODEL.md'})
                checked = validate_model(model)
                self.assertTrue(checked['ok'], checked['defects'])

    def test_09_M1_the_replies_the_manual_shows_qualify_the_shell_steps_it_shows(self):
        from worker_texts import model_document
        steps = {step['capture']: step for step in shown_exchanges() if 'echo' in step}
        model = devices.shell_model()
        model['operations']['identify']['steps'] = [steps['banner']]
        model['operations']['set_level']['steps'] = [steps['done']]
        del model['operations']['read_level']
        model['provenance'] = [entry for entry in model['provenance'] if entry['item'] != 'operations.read_level']
        text = model_document().read_text(encoding='utf-8')
        [shown] = [json.loads(block) for block in re.findall(r'```json\n(.*?)```', text, re.S) if 'echo_hex' in block]
        report = qualify(model, {'schema': 'interface-replies/3', 'operations': shown})
        self.assertEqual(report['qualified'], ['identify', 'set_level'],
                         {name: gaps(report, name) for name in report['not_qualified']})


if __name__ == '__main__':
    unittest.main()

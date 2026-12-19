"""Replies of several frames, replies after an echo and replies that end at a prompt, read through the runtime's
public seams (docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md, .scratch/reply-shapes/spec.md).

The devices are the invented dosing pump and bench shell of `tests/reply_shape_devices.py`, each on a localhost TCP
socket. No hardware is involved.
"""
import copy
import unittest

from interface_runtime.engine import execute, validate_model
import reply_shape_devices as devices
import v250_modem


def defect(candidate):
    """What validation says of a model it refuses."""
    checked = validate_model(candidate)
    return None if checked['ok'] else checked['defects'][0]['where'] + ': ' + checked['defects'][0]['what']


def earlier_model():
    """A model that uses nothing a later tag added."""
    return {'schema': 'interface-model/7', 'device': {'name': 'Invented gauge'}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'identify'},
            'operations': {'identify': {'effect': 'read', 'parameters': {}, 'outputs': {}, 'steps': [
                {'op': 'exchange', 'tx': [{'text': 'ID?\n'}], 'timeout_ms': 500,
                 'rx': {'mode': 'until', 'delimiter_hex': '0a', 'max_bytes': 32},
                 'expect': {'equals_hex': b'GAUGE\n'.hex()}}]}},
            'provenance': [{'item': 'operations.identify', 'source': 'invented for this test'}]}


class TagTests(unittest.TestCase):
    """The additions belong to `interface-model/9`; models tagged 8 and 7 are read as before."""

    def test_03_T1_models_tagged_9_8_and_7_validate_and_name_the_tag_they_were_read_as(self):
        for tag, candidate in (('interface-model/9', v250_modem.model()), ('interface-model/8', v250_modem.model()),
                               ('interface-model/9', earlier_model()), ('interface-model/8', earlier_model()),
                               ('interface-model/7', earlier_model())):
            with self.subTest(tag=tag):
                self.assertEqual(validate_model(dict(candidate, schema=tag)),
                                 {'ok': True, 'defects': [], 'checks_run': [tag]})

    def test_03_T1_another_tag_is_refused_with_the_three_tags_read(self):
        for tag in ('interface-model/6', 'interface-model/10', None):
            with self.subTest(tag=tag):
                self.assertEqual(defect(dict(earlier_model(), schema=tag)),
                                 'schema: model format is not one this kit knows: ' + repr(tag)
                                 + '; it reads interface-model/9, interface-model/8 and interface-model/7')

    def test_03_T1_an_addition_of_8_is_still_refused_under_7_by_its_own_tag(self):
        self.assertEqual(defect(dict(v250_modem.model(), schema='interface-model/7')),
                         'operations.identify.steps.0.rx: skip_blank_lines needs interface-model/8; this model names '
                         'interface-model/7')


if __name__ == '__main__':
    unittest.main()

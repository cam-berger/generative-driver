"""The named checksums of `interface_runtime.checks` against the values their catalogue publishes.

A model names an algorithm, and the name stands for a set of CRC parameters. The published check value, the CRC of the
ASCII bytes "123456789", says whether those are the right parameters (dead-code, in `.scratch/resolved.md`)."""
import unittest

from interface_runtime import checks


class PublishedCheckValueTests(unittest.TestCase):
    def test_dead_code_D3_each_named_crc_gives_the_check_value_its_catalogue_publishes(self):
        for name, preset in checks.PRESETS.items():
            with self.subTest(name):
                self.assertEqual(checks.compute(name, checks.CHECK_INPUT), preset['check'])


if __name__ == '__main__':
    unittest.main()

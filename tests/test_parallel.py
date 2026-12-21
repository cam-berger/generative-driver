"""`tests/parallel.py`, the runner that runs the suite in parallel worker processes (test-speed ticket 01, in
`.scratch/resolved.md`): run as a child process on a folder of invented test modules, a copy of the runner beside
them, as it is run on this folder."""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parent / 'parallel.py'


class RunnerCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        shutil.copy(RUNNER, self.folder / 'parallel.py')
        # The invented tests note what ran, and where, each note a file of its own: on Windows two processes that
        # append to one file at once can write over each other's line.
        self.module('notes', '''
            import os, uuid
            from pathlib import Path
            def note(*words):
                folder = Path(__file__).with_name('notes')
                folder.mkdir(exist_ok=True)
                (folder / uuid.uuid4().hex).write_text(' '.join(words + (str(os.getpid()),)), encoding='utf-8')
            ''')

    def notes(self):
        """The notes the invented tests wrote, each as its words, the last the process id."""
        return [path.read_text(encoding='utf-8').split() for path in (self.folder / 'notes').iterdir()]

    def module(self, name, source):
        (self.folder / (name + '.py')).write_text(textwrap.dedent(source), encoding='utf-8')

    def run_tests(self, *arguments, path=None):
        """The runner's exit status and what it wrote, run from another folder than its own, with `path` as its
        PYTHONPATH when given."""
        environment = {key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}
        if path is not None:
            environment['PYTHONPATH'] = str(path)
        completed = subprocess.run([sys.executable, str(self.folder / 'parallel.py'), *arguments],
                                   cwd=self.folder.parent, env=environment, capture_output=True, text=True, timeout=120)
        return completed.returncode, completed.stdout + completed.stderr


class RunnerTests(RunnerCase):
    def test_every_test_of_every_module_runs_once_and_a_run_without_failures_exits_0(self):
        # `unittest` discovers `test*.py`, so the third module, without an underscore, is found too.
        names = ('test_m0', 'test_m1', 'testm2')
        for name in names:
            self.module(name, '''
                import unittest
                from notes import note
                class Tests(unittest.TestCase):
                    def test_a(self):
                        note(self.id())
                    def test_b(self):
                        self.test_a()
                    @unittest.skip('not here')
                    def test_c(self):
                        pass
                ''')
        code, output = self.run_tests('-j', '3')
        self.assertEqual(code, 0, output)
        ran = sorted(test_id for test_id, _ in self.notes())
        self.assertEqual(ran, sorted(name + '.Tests.test_' + test for name in names for test in 'ab'))
        self.assertIn('Ran 9 tests in ', output)
        self.assertIn('OK (skipped=3)', output)

    def test_a_failure_and_an_error_are_shown_with_what_the_test_printed_and_the_run_exits_1(self):
        self.module('test_bad', '''
            import unittest
            class Tests(unittest.TestCase):
                def test_fails(self):
                    print('printed before failing')
                    self.assertEqual(1, 2)
                def test_errs(self):
                    raise KeyError('missing')
                def test_passes(self):
                    print('printed by a passing test')
                def test_subtests(self):
                    for value in (1, 2):
                        with self.subTest(value=value):
                            self.assertEqual(value, 1)
            ''')
        code, output = self.run_tests()
        self.assertEqual(code, 1, output)
        self.assertIn('FAIL: test_fails (test_bad.Tests.test_fails)', output)
        self.assertIn('AssertionError: 1 != 2', output)
        self.assertIn('printed before failing', output)
        self.assertNotIn('printed by a passing test', output)
        self.assertIn('ERROR: test_errs (test_bad.Tests.test_errs)', output)
        self.assertIn("KeyError: 'missing'", output)
        self.assertIn('FAIL: test_subtests (test_bad.Tests.test_subtests) (value=2)', output)
        self.assertIn('Ran 4 tests in ', output)
        self.assertIn('FAILED (failures=2, errors=1)', output)

    def test_a_worker_that_ends_during_a_test_reports_it_as_an_error_and_the_others_still_run(self):
        self.module('test_exit', '''
            import os, unittest
            class Tests(unittest.TestCase):
                def test_ends_the_process(self):
                    os._exit(3)
            ''')
        self.module('test_fine', '''
            import unittest
            class Tests(unittest.TestCase):
                def test_one(self):
                    pass
                def test_two(self):
                    pass
            ''')
        code, output = self.run_tests('-j', '1', '-v')
        self.assertEqual(code, 1, output)
        self.assertIn('ERROR: test_exit.Tests.test_ends_the_process', output)
        self.assertIn('exit status 3', output)
        self.assertIn('test_one (test_fine.Tests.test_one) ... ok', output)
        self.assertIn('test_two (test_fine.Tests.test_two) ... ok', output)
        self.assertIn('FAILED (errors=1)', output)

    def test_a_class_or_module_with_a_fixture_of_its_own_runs_in_one_worker_and_sets_up_once(self):
        self.module('test_fixtures', '''
            import unittest
            from notes import note
            class Shared(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    note('class')
                def test_1(self): note('test')
                def test_2(self): note('test')
                def test_3(self): note('test')
            ''')
        self.module('test_module_fixture', '''
            import unittest
            from notes import note
            def setUpModule():
                note('module')
            class First(unittest.TestCase):
                def test_1(self):
                    note('module-test')
            class Second(First):
                pass
            ''')
        code, output = self.run_tests('-j', '4')
        self.assertEqual(code, 0, output)
        lines = self.notes()
        by_kind = {}
        for kind, pid in lines:
            by_kind.setdefault(kind, []).append(pid)
        self.assertEqual(len(by_kind['class']), 1, lines)
        self.assertEqual(len(by_kind['test']), 3, lines)
        self.assertEqual(set(by_kind['test']), set(by_kind['class']), lines)
        self.assertEqual(len(by_kind['module']), 1, lines)
        self.assertEqual(len(by_kind['module-test']), 2, lines)
        self.assertEqual(set(by_kind['module-test']), set(by_kind['module']), lines)

    def test_an_error_in_a_fixture_fails_the_run_though_no_test_ran_and_a_skipped_class_does_not(self):
        self.module('test_set_up_fails', '''
            import unittest
            class Tests(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise RuntimeError('the fixture broke')
                def test_one(self):
                    pass
            ''')
        self.module('test_set_up_skips', '''
            import unittest
            class Tests(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise unittest.SkipTest('not here')
                def test_one(self):
                    pass
            ''')
        code, output = self.run_tests('test_set_up_fails')
        self.assertEqual(code, 1, output)
        self.assertIn('setUpClass (test_set_up_fails.Tests)', output)
        self.assertIn('the fixture broke', output)
        self.assertIn('FAILED (errors=1)', output)
        code, output = self.run_tests('test_set_up_skips')
        self.assertEqual(code, 0, output)
        self.assertIn('OK (skipped=1)', output)

    def test_a_worker_that_ends_before_it_connects_ends_the_run_with_an_error(self):
        # Python imports `sitecustomize` from PYTHONPATH as it starts: this one ends each worker there.
        site = self.folder / 'site'
        site.mkdir()
        (site / 'sitecustomize.py').write_text("import os, sys\nif '--worker' in sys.argv:\n    os._exit(7)\n",
                                               encoding='utf-8')
        self.module('test_fine', '''
            import unittest
            class Tests(unittest.TestCase):
                def test_one(self):
                    pass
            ''')
        code, output = self.run_tests(path=site)
        self.assertEqual(code, 1, output)
        self.assertIn('A worker process ended before it connected, with exit status 7', output)

    def test_a_module_that_cannot_be_imported_is_an_error(self):
        self.module('test_broken', 'import no_such_module_anywhere\n')
        self.module('test_fine', '''
            import unittest
            class Tests(unittest.TestCase):
                def test_one(self):
                    pass
            ''')
        # Named, or under a pattern that names none of its tests, it is still the error `python -m unittest` gives.
        for arguments in ((), ('test_broken',), ('test_broken.Tests.test_one',), ('-k', 'one')):
            with self.subTest(arguments=arguments):
                code, output = self.run_tests(*arguments)
                self.assertEqual(code, 1, output)
                self.assertIn('ERROR: test_broken', output)
                self.assertIn('no_such_module_anywhere', output)
                self.assertIn('FAILED (errors=1)', output)

    def test_names_and_patterns_select_tests_as_unittest_names_and_matches_them(self):
        self.module('test_pick', '''
            import unittest
            class One(unittest.TestCase):
                def test_alpha(self): pass
                def test_beta(self): pass
            class Two(unittest.TestCase):
                def test_alpha(self): pass
            ''')
        self.module('test_other', '''
            import unittest
            class Tests(unittest.TestCase):
                def test_alpha(self): pass
            ''')
        for arguments, ran in ((('test_pick',), 3), (('test_pick.One',), 2), (('test_pick.One.test_beta',), 1),
                               (('-k', 'alpha'), 3), (('-k', '*Two*'), 1), (('test_pick', '-k', 'alpha'), 2)):
            with self.subTest(arguments=arguments):
                code, output = self.run_tests(*arguments)
                self.assertEqual(code, 0, output)
                self.assertIn('Ran %d test%s in ' % (ran, '' if ran == 1 else 's'), output)
        code, output = self.run_tests('test_nothing_by_this_name')
        self.assertEqual(code, 5, output)
        self.assertIn('NO TESTS RAN', output)


if __name__ == '__main__':
    unittest.main()

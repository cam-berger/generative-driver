"""Run the suite's tests in parallel worker processes and report them as `python -m unittest discover -s tests` does.

Serially the suite takes about nine minutes on Linux and up to twenty-eight on the Windows runners, about half of
it spent waiting on child processes, sockets and timers (test-speed ticket 01, in `.scratch/resolved.md`). This runner
discovers the same tests and hands them to worker processes one at a time, as each worker becomes free, so no test
waits behind another's slow one. A class or module with a fixture of its own (`setUpClass`, `setUpModule` or their
tear-downs) goes to one worker whole, so the fixture runs once, as it does serially.

Each worker is a new interpreter started as this file, so its import path begins with this folder, as `unittest`
discovery gives it. What a test prints is held and shown with its failure, as `python -m unittest -b` does. A worker
that ends during a test reports that test as an error and is replaced.

    python tests/parallel.py [-j N] [-v] [-k PATTERN] [--durations N] [NAME ...]

A NAME selects tests as `python -m unittest` names them: `test_serve`, `test_serve.ServingTests` or one test."""
import argparse
import collections
import fnmatch
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import unittest
from multiprocessing.connection import Client, Listener, wait
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEY = '_GENERATIVE_DRIVER_PARALLEL_KEY'
LINE = '=' * 70
RULE = '-' * 70


def discover():
    """Every test `unittest` discovers in this folder, in its order."""
    def flatten(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from flatten(item)
            else:
                yield item
    return list(flatten(unittest.TestLoader().discover(str(HERE), pattern='test*.py', top_level_dir=str(HERE))))


def _failed_import(test):
    """True when `test` stands for a module `unittest` could not import: it reports the import error when it runs."""
    return type(test).__name__ == '_FailedTest'


def _has_fixture(test):
    """The name of the module or class whose fixture `test` shares, or None when it shares none."""
    cls = type(test)
    module = sys.modules.get(cls.__module__)
    if any(callable(getattr(module, name, None)) for name in ('setUpModule', 'tearDownModule')):
        return cls.__module__
    if any(getattr(cls, name).__func__ is not getattr(unittest.TestCase, name).__func__
           for name in ('setUpClass', 'tearDownClass')):
        return cls.__module__ + '.' + cls.__qualname__
    return None


def units(tests):
    """`tests` grouped into the lists of test ids a worker runs together: one test alone, unless its class or module
    has a fixture of its own, which keeps all of that class's or module's tests together. The larger units come first,
    so that none of them is left to start last."""
    grouped = {}
    for test in tests:
        grouped.setdefault(_has_fixture(test) or test.id(), []).append(test.id())
    return sorted(grouped.values(), key=len, reverse=True)


def selected(tests, names, patterns):
    """The tests among `tests` that a NAME names (all of them when none is given) and that match a `-k` pattern, as
    `python -m unittest -k` matches one: a pattern with a wildcard by `fnmatch`, any other as a substring. A module
    that cannot be imported stands for the tests it holds: a NAME of the module or of anything in it selects its error,
    and no `-k` pattern hides it, as none hides it from `python -m unittest -k`."""
    def named(test):
        if _failed_import(test):
            # Its id is `unittest.loader._FailedTest.<module>`; the module's name is its method's.
            module = test._testMethodName
            return any(name == module or name.startswith(module + '.') or module.startswith(name + '.')
                       for name in names)
        return any(test.id() == name or test.id().startswith(name + '.') for name in names)

    def matching(test):
        return _failed_import(test) or any(
            fnmatch.fnmatchcase(test.id(), pattern if '*' in pattern else '*' + pattern + '*') for pattern in patterns)
    return [test for test in tests if (not names or named(test)) and (not patterns or matching(test))]


class Record(unittest.TestResult):
    """The outcome of each test of one unit, with what it printed held as `unittest -b` holds it."""

    def __init__(self):
        super().__init__()
        self.buffer = True
        self.outcomes, self.durations, self._started = [], [], {}

    def startTest(self, test):
        self._started[test.id()] = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.durations.append((str(test), time.perf_counter() - self._started.pop(test.id(), time.perf_counter())))

    def _add(self, test, outcome, detail=''):
        self.outcomes.append({'test': str(test), 'outcome': outcome, 'detail': detail})

    def addSuccess(self, test):
        super().addSuccess(test)
        self._add(test, 'ok')

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._add(test, 'FAIL', self.failures[-1][1])

    def addError(self, test, err):
        super().addError(test, err)
        self._add(test, 'ERROR', self.errors[-1][1])

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            failed = issubclass(err[0], test.failureException)
            self._add(subtest, 'FAIL' if failed else 'ERROR', (self.failures if failed else self.errors)[-1][1])

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._add(test, 'skipped', reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._add(test, 'expected failure')

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._add(test, 'unexpected success')


def run_unit(tests, ids):
    """What running the tests `ids` names, of `tests` by id, as one suite gives: the tests run, outcomes, durations."""
    record = Record()
    unittest.TestSuite(tests[test_id] for test_id in ids).run(record)
    return {'run': record.testsRun, 'outcomes': record.outcomes, 'durations': record.durations}


def work(address):
    """A worker: connect to the runner at `address`, then run each unit it sends until it sends none."""
    with Client(address, authkey=bytes.fromhex(os.environ.pop(KEY))) as runner:
        tests = {test.id(): test for test in discover()}
        runner.send(None)
        while (ids := runner.recv()) is not None:
            runner.send(run_unit(tests, ids))


class Workers:
    """Worker processes, each with its connection and the unit it runs, replaced when one ends during a unit."""

    def __init__(self):
        self.key = secrets.token_bytes(32)
        self.listener = Listener(authkey=self.key)
        self.running = {}  # connection -> (process, unit or None)

    def start(self):
        """Start a worker and wait until it connects; a worker that ends before it connects is an error."""
        environment = {**os.environ, KEY: self.key.hex()}
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--worker',
                                    str(self.listener.address)], env=environment)
        # `Listener.accept` has no timeout, so it waits in a thread while this one watches the process.
        accepted = queue.SimpleQueue()

        def accept():
            try:
                accepted.put(self.listener.accept())
            except BaseException as error:
                accepted.put(error)
        threading.Thread(target=accept, daemon=True).start()
        while True:
            ended = process.poll() is not None
            try:
                connection = accepted.get(timeout=1 if ended else .1)
            except queue.Empty:
                if ended:
                    raise RuntimeError('A worker process ended before it connected, with exit status '
                                       + str(process.returncode)) from None
                continue
            if isinstance(connection, BaseException):
                process.kill()
                raise connection
            self.running[connection] = (process, None)
            return

    def give(self, connection, unit):
        process, _ = self.running[connection]
        self.running[connection] = (process, unit)
        connection.send(unit)

    def stop(self):
        for connection in self.running:
            try:
                connection.send(None)
            except OSError:
                pass
        for connection, (process, _) in self.running.items():
            try:
                process.wait(30)
            except subprocess.TimeoutExpired:
                process.kill()
            connection.close()
        self.listener.close()


class Report:
    """What the runner shows: one mark or line per test as it ends, then the failures, durations and totals."""

    MARKS = {'ok': '.', 'FAIL': 'F', 'ERROR': 'E', 'skipped': 's', 'expected failure': 'x', 'unexpected success': 'u'}

    def __init__(self, verbose):
        self.verbose, self.run, self.durations = verbose, 0, []
        self.counts, self.problems = collections.Counter(), []

    def add(self, result):
        self.run += result['run']
        self.durations += result['durations']
        for outcome in result['outcomes']:
            kind = outcome['outcome']
            self.counts[kind] += 1
            if kind in ('FAIL', 'ERROR'):
                self.problems.append(outcome)
            if self.verbose:
                detail = ' ' + repr(outcome['detail']) if kind == 'skipped' else ''
                print(outcome['test'] + ' ... ' + kind + detail, file=sys.stderr, flush=True)
            else:
                print(self.MARKS[kind], end='', file=sys.stderr, flush=True)

    def crashed(self, unit, code):
        """A worker ended with `code` while it ran `unit`: each test of it that reported nothing is an error."""
        self.add({'run': len(unit), 'durations': [], 'outcomes': [
            {'test': test_id, 'outcome': 'ERROR',
             'detail': 'The worker process ended with exit status ' + str(code) + ' while it ran this unit: '
                       + ', '.join(unit) + '\n'} for test_id in unit]})

    def finish(self, seconds, slowest):
        """Print the failures, the `slowest` durations and the totals, and return the exit status `python -m unittest`
        gives: 1 when a test failed, an error was reported (in a fixture too) or a test passed that was expected to
        fail; else 5 when no test ran and none was skipped; else 0."""
        stream = sys.stderr
        if not self.verbose:
            print(file=stream)
        for problem in self.problems:
            print(LINE + '\n' + problem['outcome'] + ': ' + problem['test'] + '\n' + RULE + '\n' + problem['detail'],
                  file=stream)
        if slowest is not None:
            print('\nSlowest test durations\n' + RULE, file=stream)
            for name, elapsed in sorted(self.durations, key=lambda item: -item[1])[:slowest or None]:
                print('%-10s %s' % ('%.3fs' % elapsed, name), file=stream)
        print(RULE + '\nRan %d test%s in %.3fs\n' % (self.run, '' if self.run == 1 else 's', seconds), file=stream)
        failed = self.counts['FAIL'] + self.counts['ERROR'] + self.counts['unexpected success']
        details = [(label, self.counts[kind]) for label, kind in (
            ('failures', 'FAIL'), ('errors', 'ERROR'), ('skipped', 'skipped'),
            ('expected failures', 'expected failure'), ('unexpected successes', 'unexpected success'))
            if self.counts[kind]]
        summary = ', '.join(label + '=' + str(count) for label, count in details)
        status = 1 if failed else 5 if not self.run and not self.counts['skipped'] else 0
        verdict = {1: 'FAILED', 5: 'NO TESTS RAN', 0: 'OK'}[status]
        print(verdict + (' (' + summary + ')' if summary else ''), file=stream)
        return status


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run the tests in parallel worker processes.')
    parser.add_argument('names', nargs='*', metavar='NAME', help='a test module, class or method, as unittest names it')
    # On Linux and macOS most of a test's time is spent waiting on a child process, a socket or a timer, so twice as
    # many workers as processors keeps them busy. On Windows the processors are the bound: eight workers on the four
    # of a Windows runner ran tests 3 to 30 times slower than one at a time (test-speed ticket 01).
    parser.add_argument('-j', '--jobs', type=int, default=(os.cpu_count() or 1) * (1 if sys.platform == 'win32' else 2),
                        help='worker processes (default: twice the processors, as many on Windows)')
    parser.add_argument('-v', '--verbose', action='store_true', help='one line for each test')
    parser.add_argument('-k', dest='patterns', action='append', default=[], help='only tests matching this pattern')
    parser.add_argument('--durations', type=int, metavar='N', help='show the N slowest tests (0 for all)')
    parser.add_argument('--worker', metavar='ADDRESS', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        return work(args.worker)
    started = time.perf_counter()
    tests = selected(discover(), args.names, args.patterns)
    report = Report(args.verbose)
    # A module that cannot be imported is discovered as a test that reports the import error: it runs here.
    failed_imports = [test for test in tests if _failed_import(test)]
    if failed_imports:
        report.add(run_unit({test.id(): test for test in failed_imports}, [test.id() for test in failed_imports]))
    pending = collections.deque(units([test for test in tests if not _failed_import(test)]))
    if pending:
        workers = Workers()
        try:
            for _ in range(max(1, min(args.jobs, len(pending)))):
                workers.start()
            while workers.running and (pending or any(unit for _, unit in workers.running.values())):
                for connection in wait(list(workers.running)):
                    process, unit = workers.running[connection]
                    try:
                        result = connection.recv()
                    except (EOFError, OSError):
                        del workers.running[connection]
                        connection.close()
                        code = process.wait()
                        if not unit:
                            raise RuntimeError('A worker process ended before it ran a test, with exit status '
                                               + str(code))
                        report.crashed(unit, code)
                        if pending:
                            workers.start()
                        continue
                    if result is not None:
                        report.add(result)
                    if pending:
                        workers.give(connection, pending.popleft())
                    else:
                        workers.running[connection] = (process, None)
        finally:
            workers.stop()
    return report.finish(time.perf_counter() - started, args.durations)


if __name__ == '__main__':
    sys.exit(main())

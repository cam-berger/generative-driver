"""The kit analysis: the firmware analysis the configurator makes once per run before interpretation, its fallback, its
index and what the single interpret worker gets of it.

A stand-in analyzer, canned images and scripted workers in temporary homes; no Ghidra, Java, model or device."""
import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from interpret_task_fixtures import (FUNCTIONS, SINGLE_MODEL, RunCase, cortex_m_image, elf_image, events, export_files,
                                     gone, interpret_notes, launches, many_functions, option, scripted_worker, seen,
                                     set_mode, stopped, until, unmapped_image)


def two_program_image(offset, handlers=3):
    """The canned Cortex-M image, then a second vector table at file `offset` with a reset vector and `handlers`
    further handlers, each pointing at Thumb code just after that table."""
    image = bytearray(cortex_m_image()) + bytearray(offset + 0x400 - 0x800)
    base = 0x08000000 + offset
    struct.pack_into('<2I', image, offset, 0x20002000, base + 0x101)
    for index in range(handlers):
        struct.pack_into('<I', image, offset + 4 * (2 + index), base + 0x141 + 0x20 * index)
    image[offset + 0x100:offset + 0x200] = b'\x00\xbf' * 0x80
    return bytes(image)


class KitAnalysisCase(RunCase):
    """A run of the kit analysis, in a temporary home."""


class MadeTests(KitAnalysisCase):
    def test_06_B1_makes_the_analysis_of_a_raw_cortex_m_image_before_the_first_interpret_worker(self):
        controller, run, ghidra, worker = self.start(cortex_m_image())
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        order = [event['kind'] for event in events(controller, run, 'kit_analysis.started', 'kit_analysis.finished',
                                                     'stage.assigned')
                 if event['kind'] != 'stage.assigned' or event['data']['stage'] == 'interpret']
        self.assertEqual(order, ['kit_analysis.started', 'kit_analysis.finished', 'stage.assigned'])
        # The existing helper ran the stand-in once, with the loading the map check decided.
        launch, = launches(ghidra)
        argv = launch['argv']
        self.assertEqual((option(argv, '-processor'), option(argv, '-loader'), option(argv, '-loader-baseAddr'),
                          option(argv, '-preScript'), option(argv, '-postScript')),
                         ('ARM:LE:32:Cortex', 'BinaryLoader', '08000000', 'SeedCortexM.java', 'ExportDecomp.java'))
        # The helper's working folders are a fresh folder under the system temporary folder.
        self.assertTrue(Path(argv[0]).is_relative_to(Path(tempfile.gettempdir()).resolve()), argv[0])
        finished, = self.finished(controller, run)
        self.assertTrue(finished['made'], finished)
        # The export, the helper's log and the decision are kept in the run's folder, outside every workspace.
        folder = self.run_dir(controller, run) / finished['folder']
        decision = json.loads((folder / 'decision.json').read_text(encoding='utf-8'))
        self.assertEqual({key: decision[key] for key in ('processor', 'loader', 'load_address')},
                         {'processor': 'ARM:LE:32:Cortex', 'loader': 'BinaryLoader', 'load_address': '0x08000000'})
        self.assertIn('vector table', decision['why'])
        self.assertTrue((folder / 'export' / 'functions.tsv').is_file())
        self.assertIn('Import succeeded',
                      (folder / 'helper-log' / 'analyzeHeadless.stdout').read_text(encoding='utf-8'))
        workspaces = [Path(event['data']['workspace']) for event in events(controller, run, 'stage.assigned')]
        self.assertFalse(any(folder.is_relative_to(w) or w.is_relative_to(folder) for w in workspaces))

    def test_06_B1_loads_an_elf_whose_machine_type_the_kit_maps_with_ghidras_elf_loader(self):
        for index, (image, processor) in enumerate([(elf_image(40), 'ARM:LE:32:v8'),
                                                    (elf_image(183, bits=64, vaddr=0x40000000), 'AARCH64:LE:64:v8A'),
                                                    (elf_image(94, vaddr=0x40080000), 'Xtensa:LE:32:default'),
                                                    # 04-M1: AVR and MSP430 ELFs are 32-bit little-endian files.
                                                    (elf_image(83, vaddr=0), 'avr8:LE:16:default'),
                                                    (elf_image(105, vaddr=0xC000), 'TI_MSP430:LE:16:default'),
                                                    # 02-K1: the one RV32 language Ghidra 12.2 ships.
                                                    (elf_image(243, vaddr=0x42000000), 'RISCV:LE:32:default')]):
            with self.subTest(processor=processor):
                root = self.root / str(index)
                controller, run, ghidra, _ = self.start(image, name='firmware.elf', root=root, home=root / 'home')
                until(lambda: self.finished(controller, run))
                controller.call('cancel', run)
                finished, = self.finished(controller, run)
                self.assertTrue(finished['made'], finished)
                launch, = launches(ghidra)
                self.assertEqual((option(launch['argv'], '-processor'), option(launch['argv'], '-loader')),
                                 (processor, 'ElfLoader'))
                decision = json.loads((self.run_dir(controller, run) / finished['folder'] / 'decision.json')
                                      .read_text(encoding='utf-8'))
                self.assertEqual((decision['processor'], decision['loader']), (processor, 'ElfLoader'))
                self.assertIn('ELF', decision['why'])
                # 04-M2: the reason names the machine and the language.
                self.assertIn('machine type %d' % struct.unpack_from('<H', image, 18)[0], decision['why'])
                self.assertIn(processor, decision['why'])

    def test_01_V1_a_raw_image_is_seeded_at_every_vector_of_its_table_in_table_order(self):
        image = bytearray(cortex_m_image())
        # Entries 2 and 3 share a handler; entry 17, an interrupt, has its own, which nothing else reaches.
        struct.pack_into('<I', image, 4 * 17, 0x08000141)
        controller, run, ghidra, _ = self.start(bytes(image))
        until(lambda: self.finished(controller, run))
        controller.call('cancel', run)
        finished, = self.finished(controller, run)
        folder = self.run_dir(controller, run) / finished['folder']
        decision = json.loads((folder / 'decision.json').read_text(encoding='utf-8'))
        program, = decision['programs']
        self.assertEqual(program, {'vector_file_offset': '0x0', 'load_base': '0x08000000', 'role': 'first',
                                   'seeds': ['0x08000100', '0x08000180', '0x08000140'], 'seeds_skipped': 0})
        # The script is given the table's address, never a handler's: it derives the seeds itself.
        argv = launches(ghidra)[0]['argv']
        at = argv.index('-preScript')
        self.assertEqual(argv[at:at + 3], ['-preScript', 'SeedCortexM.java', '0x08000000'])
        self.assertEqual(argv[at + 3], '-postScript')

    def test_01_V2_a_vector_outside_the_image_is_left_out_and_counted(self):
        from generative_driver import kit_analysis
        image = bytearray(cortex_m_image())
        struct.pack_into('<I', image, 4 * 4, 0x08100001)   # in flash, past the end of this 2 KiB image
        struct.pack_into('<I', image, 4 * 9, 0x1234ABC0)   # an even word among the system vectors, as a checksum is
        decision, why = kit_analysis._decide(bytes(image))
        self.assertIsNone(why)
        program, = decision['programs']
        self.assertEqual((program['seeds'], program['seeds_skipped']), (['0x08000100', '0x08000180'], 1))

    def test_01_V1_the_table_ends_where_data_that_is_not_a_vector_begins(self):
        from generative_driver import kit_analysis
        image = bytearray(cortex_m_image())
        struct.pack_into('<3I', image, 4 * 20, 0x08000141, 0xDEADBEE0, 0x08000161)  # a vector, data, an odd word
        program, = kit_analysis._decide(bytes(image))[0]['programs']
        self.assertEqual(program['seeds'], ['0x08000100', '0x08000180', '0x08000140'])

    def test_02_P1_P4_a_later_table_past_64_kib_is_a_second_seeded_program(self):
        from generative_driver import kit_analysis
        decision, why = kit_analysis._decide(two_program_image(0x10000))
        self.assertIsNone(why)
        first, later = decision['programs']
        self.assertEqual((first['role'], first['vector_file_offset'], first['seeds']),
                         ('first', '0x0', ['0x08000100', '0x08000180']))
        self.assertEqual(later, {'vector_file_offset': '0x10000', 'load_base': '0x08000000', 'role': 'later',
                                 'seeds': ['0x08010100', '0x08010140', '0x08010160', '0x08010180'],
                                 'seeds_skipped': 0})
        self.assertEqual(decision['prescript_arguments'], ['0x08000000', '0x08010000'])
        self.assertEqual(decision['later_candidates'], [])
        self.assertIn('0x08000000', decision['why'])
        self.assertIn('later program', decision['why'])
        self.assertIn('0x08010000', decision['why'])

    def test_02_P2_a_later_table_is_found_at_128_byte_alignment_only(self):
        from generative_driver import kit_analysis
        for offset, found in ((0x10040, False), (0x10080, True), (0x10100, True)):
            with self.subTest(offset=hex(offset)):
                programs = kit_analysis._decide(two_program_image(offset))[0]['programs']
                self.assertEqual([p['vector_file_offset'] for p in programs[1:]], [hex(offset)] if found else [])

    def test_02_P3_random_bytes_after_the_first_program_are_not_a_later_program(self):
        import random
        from generative_driver import kit_analysis
        image = cortex_m_image() + random.Random(20261204).randbytes(1 << 20)
        decision, why = kit_analysis._decide(image)
        self.assertIsNone(why)
        self.assertEqual([p['role'] for p in decision['programs']], ['first'])
        self.assertEqual(decision['later_candidates'], [])

    def test_02_P5_a_sparse_later_table_is_only_a_candidate_until_the_operator_names_it(self):
        from generative_driver import kit_analysis
        image = two_program_image(0x10000, handlers=1)
        decision, _ = kit_analysis._decide(image)
        self.assertEqual([p['role'] for p in decision['programs']], ['first'])
        self.assertEqual(decision['later_candidates'],
                         [{'vector_file_offset': '0x10000', 'vector_load_address': '0x08010000', 'handlers': 1}])
        self.assertEqual(decision['prescript_arguments'], ['0x08000000'])
        named, _ = kit_analysis._decide(image, vector_tables=['0x08010000'])
        later = named['programs'][1]
        self.assertEqual((later['role'], later['named_by'], later['seeds']),
                         ('later', 'operator', ['0x08010100', '0x08010140']))
        self.assertEqual(named['prescript_arguments'], ['0x08000000', '0x08010000'])
        self.assertEqual(named['later_candidates'], [])
        refused, why = kit_analysis._decide(image, vector_tables=['0x08020000'])
        self.assertIsNone(refused)
        self.assertIn('0x08020000', why)

    def test_02_P5_a_start_refuses_vector_tables_that_are_not_addresses(self):
        from generative_driver.start_request import _vector_tables
        for bad in ('0x08010000', ['table'], [-4], [0x08010002], [True]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'vector_tables'):
                _vector_tables({'vector_tables': bad})
        self.assertEqual(_vector_tables({'vector_tables': ['0x08010000', 0x08020000]}),
                         ['0x08010000', '0x08020000'])
        self.assertIsNone(_vector_tables({}))

    def test_06_B1_a_home_whose_path_has_a_space_still_gets_the_analysis(self):
        controller, run, ghidra, _ = self.start(cortex_m_image(), home='Application Support/home')
        self.assertIn(' ', str(controller.home))
        until(lambda: self.finished(controller, run))
        finished, = self.finished(controller, run)
        self.assertTrue(finished['made'], finished)
        launch, = launches(ghidra)
        self.assertNotRegex(launch['argv'][0], r'\s')

    def test_06_B1_every_later_interpret_worker_reuses_the_one_analysis_on_resume_and_repair(self):
        image = cortex_m_image()
        folder = self.root / 'worker'
        # The first interpret worker exits with an error, which stops the run after the analysis was made.
        command = scripted_worker(folder, single=SINGLE_MODEL, exit_error='single')
        diff = [{'source': 'probe_diff', 'dispatch_id': '1', 'defects': [{'where': 'operations.identify.steps.0',
                                                                          'what': 'the device answered DEMO-43'}]}]
        controller, run, ghidra, _ = self.start(image, worker=command,
                                                diffs=lambda revision: diff if revision == 0 else None)
        self.assertEqual(stopped(controller, run)['status'], 'failed')
        scripted_worker(folder, single=SINGLE_MODEL)
        controller.call('resume', run)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        # A failed attempt, its resume and the repair after probe: three interpret workers, one analysis.
        self.assertEqual(len(seen(folder, 'single')), 3)
        self.assertEqual(len(launches(ghidra)), 1)
        self.assertEqual(len(events(controller, run, 'kit_analysis.started')), 1)
        self.assertEqual([h['revision'] for h in result['accepted_handoffs'] if h['stage'] == 'interpret'], [0, 1])


def without_strings(image):
    """The canned image without its strings, so that nothing in it shows the map check where it loads."""
    return image[:0x400] + b'\xff' * 0x400 + image[0x800:]


class RecordedAddressTests(unittest.TestCase):
    """A raw image is decided where its acquisition recorded that it loads, not where the map check guesses
    (`firmware-acquisition` ticket 01, and F6 of `analysis-front-end` ticket 03)."""

    def test_01_A8_an_image_is_decided_at_the_address_its_acquisition_recorded(self):
        from generative_driver import kit_analysis
        image = without_strings(cortex_m_image())
        undecided, why = kit_analysis._decide(image)
        self.assertIsNone(undecided)
        self.assertIn('no decisive mapping', why)
        decision, why = kit_analysis._decide(image, load_address='0x08000000')
        self.assertIsNone(why)
        self.assertEqual((decision['processor'], decision['loader'], decision['load_address'],
                          decision['prescript_arguments']),
                         ('ARM:LE:32:Cortex', 'BinaryLoader', '0x08000000', ['0x08000000']))
        self.assertEqual(decision['programs'], [{'vector_file_offset': '0x0', 'load_base': '0x08000000',
                                                 'role': 'first', 'seeds': ['0x08000100', '0x08000180'],
                                                 'seeds_skipped': 0}])
        self.assertIn('its acquisition recorded', decision['why'])

    def test_01_A8_the_first_program_may_stand_behind_a_loader(self):
        # As in an RP2040: 256 bytes of a second-stage loader, and the vector table behind them. The same words also
        # stand in the loader, where the processor takes no table: a table's address is a multiple of 128.
        from generative_driver import kit_analysis
        image = bytearray(b'\x42' * 0x100 + bytes(0x700))
        for at in (0x44, 0x100):
            struct.pack_into('<8I', image, at, 0x20042000, 0x10000201, 0x10000241, 0x10000281, 0x100002C1, 0x100002C1,
                             0, 0)
        image[0x200:0x400] = b'\x00\xbf' * 0x100
        self.assertIsNone(kit_analysis._decide(bytes(image))[0])
        decision, why = kit_analysis._decide(bytes(image), load_address='0x10000000')
        self.assertIsNone(why)
        self.assertEqual((decision['load_address'], decision['prescript_arguments']), ('0x10000000', ['0x10000100']))
        program, = decision['programs']
        self.assertEqual((program['role'], program['vector_file_offset'], program['seeds']),
                         ('first', '0x100', ['0x10000200', '0x10000240', '0x10000280', '0x100002c0']))

    def test_01_A8_the_first_program_is_the_one_at_the_first_byte_however_its_code_begins(self):
        # `movw r0, #0` holds a zero halfword, which a later table's reset handler may not have.
        from generative_driver import kit_analysis
        image = bytearray(two_program_image(0x10000))
        image[0x100:0x104] = bytes.fromhex('40f20000')
        decision, why = kit_analysis._decide(bytes(image), load_address='0x08000000')
        self.assertIsNone(why)
        self.assertEqual([(program['role'], program['vector_file_offset']) for program in decision['programs']],
                         [('first', '0x0'), ('later', '0x10000')])

    def test_01_A8_later_programs_are_found_and_named_as_without_a_record(self):
        from generative_driver import kit_analysis
        for handlers, options in ((3, {}), (1, {}), (1, {'vector_tables': ['0x08010000']})):
            with self.subTest(handlers=handlers, **options):
                image = two_program_image(0x10000, handlers=handlers)
                guessed, _ = kit_analysis._decide(image, **options)
                recorded, why = kit_analysis._decide(image, load_address='0x08000000', **options)
                self.assertIsNone(why)
                self.assertEqual({key: value for key, value in recorded.items() if key != 'why'},
                                 {key: value for key, value in guessed.items() if key != 'why'})
        refused, why = kit_analysis._decide(image, load_address='0x08000000', vector_tables=['0x08020000'])
        self.assertIsNone(refused)
        self.assertIn('0x08020000', why)

    def test_01_A8_an_operator_who_names_the_first_program_too_changes_nothing(self):
        from generative_driver import kit_analysis
        image = two_program_image(0x10000)
        for recorded in ({}, {'load_address': '0x08000000'}):
            with self.subTest(**recorded):
                unnamed, _ = kit_analysis._decide(image, **recorded)
                named, why = kit_analysis._decide(image, vector_tables=['0x08000000'], **recorded)
                self.assertIsNone(why)
                self.assertEqual(named, unnamed)

    def test_01_A8_where_no_vector_table_fits_the_recorded_address_the_map_check_decides_as_before(self):
        # An STM32 shows its flash at 0 too, and a program may be built for that address.
        from generative_driver import kit_analysis
        decision, why = kit_analysis._decide(cortex_m_image(), load_address='0x00020000')
        self.assertIsNone(why)
        self.assertEqual(decision['load_address'], '0x08000000')
        self.assertIn('0x00020000', decision['why'])
        undecided, why = kit_analysis._decide(unmapped_image(), load_address='0x00020000')
        self.assertIsNone(undecided)
        self.assertIn('0x00020000', why)
        self.assertIn('the Cortex-M map check found no vector table', why)
        # An ELF places its own segments.
        self.assertEqual(kit_analysis._decide(elf_image(40), load_address='0x00020000'),
                         kit_analysis._decide(elf_image(40)))


class StopTests(KitAnalysisCase):
    def hanging(self, controller, run, ghidra):
        """The stand-in analyzer's process id once it hangs."""
        pid = until(lambda: (Path(ghidra) / 'hanging.pid').is_file() and (Path(ghidra) / 'hanging.pid').read_text())
        return int(pid)

    def test_06_B1_a_cancel_stops_the_analysis_and_every_process_it_started_and_a_resume_makes_it_again(self):
        controller, run, ghidra, worker = self.start(cortex_m_image(), mode='hang')
        pid = self.hanging(controller, run, ghidra)
        controller.call('cancel', run)
        self.assertTrue(gone(pid), 'the stand-in analyzer outlived the cancel')
        status = stopped(controller, run)
        self.assertEqual(status['status'], 'cancelled')
        # No fallback: no interpret worker started.
        self.assertFalse([e for e in events(controller, run, 'stage.assigned') if e['data']['stage'] == 'interpret'])
        self.assertEqual([f.get('stopped') for f in self.finished(controller, run)], ['cancelled'])
        (Path(ghidra) / 'hanging.pid').unlink()
        set_mode(ghidra, 'ok')
        controller.call('resume', run)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(len(launches(ghidra)), 2)
        self.assertTrue(self.finished(controller, run)[-1]['made'])

    def test_06_B1_a_shutdown_stops_the_analysis_and_every_process_it_started_without_falling_back(self):
        image = cortex_m_image()
        controller, run, ghidra, worker = self.start(image, mode='hang')
        pid = self.hanging(controller, run, ghidra)
        self.assertTrue(controller.close())
        self.assertTrue(gone(pid), 'the stand-in analyzer outlived the shutdown')
        self.assertFalse([e for e in events(controller, run, 'stage.assigned') if e['data']['stage'] == 'interpret'])
        self.assertEqual([f.get('stopped') for f in self.finished(controller, run)], ['shutdown'])
        # The next service finds the run stopped by the shutdown; a resume makes the analysis again.
        set_mode(ghidra, 'ok')
        restarted = self.controller(image=image)
        self.assertEqual(restarted.call('status', run)['status'], 'blocked')
        restarted.call('resume', run)
        result = stopped(restarted, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(len(launches(ghidra)), 2)

    def test_06_B1_the_analysis_stops_when_the_runs_budget_runs_out(self):
        controller, run, ghidra, worker = self.start(cortex_m_image(), mode='hang', budget_seconds=6)
        pid = self.hanging(controller, run, ghidra)
        status = stopped(controller, run, seconds=30)
        self.assertEqual((status['status'], status['outcome_category']), ('blocked', 'operator'), status)
        self.assertIn('budget', status['reason'])
        self.assertTrue(gone(pid), 'the stand-in analyzer outlived the budget')
        self.assertFalse([e for e in events(controller, run, 'stage.assigned') if e['data']['stage'] == 'interpret'])


class FallbackTests(KitAnalysisCase):
    def fell_back(self, result, folder, cause, revision=None):
        """The interpret notes' account of the analysis, after checking that it was not made for `cause` and that the
        single worker got the analysis kit and no index."""
        self.assertEqual(result['status'], 'completed', result)
        kit = interpret_notes(result, revision)['configurator']['interpretation']['kit_analysis']
        self.assertEqual((kit['made'], kit['cause']), (False, cause), kit)
        single = seen(folder, 'single')[-1]
        self.assertTrue({'ghidra_run.py', 'ExportDecomp.java', 'SeedCortexM.java', 'ANALYSIS_TOOLS.json'}
                        <= set(single['files']), single['files'])
        self.assertNotIn('ANALYSIS_INDEX.json', single['files'])
        self.assertNotIn('kit_analysis', single['TASKS.json'])
        return kit

    def test_06_B2_without_ghidra_or_java_named_interpretation_goes_on_with_the_analysis_kit(self):
        controller, run, _, folder = self.start(cortex_m_image(), named=False)
        kit = self.fell_back(stopped(controller, run), folder, 'not_named')
        self.assertIn('not named', kit['reason'])
        self.assertFalse(events(controller, run, 'kit_analysis.started'))

    def test_06_B2_an_image_whose_loading_cannot_be_decided_is_interpreted_without_the_analysis(self):
        cases = [('firmware.bin', unmapped_image(), 'no vector table'),
                 ('firmware.bin', cortex_m_image(header=0x200), 'not at the first byte'),
                 ('firmware.elf', elf_image(62, bits=64), 'machine type 62'),
                 # 02-K2: only 32-bit little-endian RISC-V is mapped.
                 ('firmware.elf', elf_image(243, bits=64), 'machine type 243 (64-bit'),
                 ('firmware.elf', elf_image(243, little=False), 'machine type 243 (32-bit, big')]
        for index, (name, image, why) in enumerate(cases):
            with self.subTest(why=why):
                root = self.root / str(index)
                controller, run, ghidra, folder = self.start(image, name=name, root=root, home=root / 'home')
                kit = self.fell_back(stopped(controller, run), folder, 'undecided')
                self.assertIn(why, kit['reason'])
                self.assertEqual(launches(ghidra), [])

    def test_06_B2_a_helper_failure_is_recorded_once_and_every_later_attempt_falls_back_with_its_cause(self):
        diff = [{'source': 'probe_diff', 'dispatch_id': '1', 'defects': [{'where': 'operations.identify.steps.0',
                                                                          'what': 'the device answered DEMO-43'}]}]
        controller, run, ghidra, folder = self.start(cortex_m_image(), mode='fail',
                                                     diffs=lambda revision: diff if revision == 0 else None)
        result = stopped(controller, run)
        for revision in (0, 1):
            kit = self.fell_back(result, folder, 'helper_failed', revision)
            self.assertTrue(any('Import failed' in line for line in kit['reported']), kit)
        self.assertEqual(len(seen(folder, 'single')), 2)
        self.assertEqual(len(launches(ghidra)), 1)

    def test_06_B2_a_helper_that_runs_out_of_time_is_stopped_and_interpretation_goes_on(self):
        with patch('generative_driver.kit_analysis.HELPER_TIMEOUT_SECONDS', 2):
            controller, run, ghidra, folder = self.start(cortex_m_image(), mode='hang')
            pid = int(until(lambda: (Path(ghidra) / 'hanging.pid').is_file()
                            and (Path(ghidra) / 'hanging.pid').read_text()))
            result = stopped(controller, run)
        self.assertTrue(gone(pid), 'the stand-in analyzer outlived its limit')
        kit = self.fell_back(result, folder, 'timeout')
        self.assertTrue(any('timed out' in line for line in kit['reported']), kit)


class IndexTests(KitAnalysisCase):
    def index_of(self, controller, run):
        """The bytes of the run's ANALYSIS_INDEX.json, kept beside its export."""
        finished = until(lambda: self.finished(controller, run))[0]
        self.assertTrue(finished['made'], finished)
        return (self.run_dir(controller, run) / finished['folder'] / 'ANALYSIS_INDEX.json').read_bytes()

    def test_06_B3_the_index_lists_each_function_and_ranks_dispatcher_candidates_with_their_evidence(self):
        controller, run, _, _ = self.start(cortex_m_image())
        raw = self.index_of(controller, run)
        index = json.loads(raw)
        functions = {entry['address']: entry for entry in index['functions']}
        self.assertEqual(sorted(functions), sorted(address for address, _, _ in FUNCTIONS))
        dispatch = functions['08000200']
        self.assertEqual((dispatch['name'], dispatch['callers'], dispatch['callees']),
                         ('dispatch', ['08000140'], ['08000300', '08000340']))
        self.assertEqual(dispatch['decompiled_bytes'], len(export_files()['function_08000200.c'].encode('utf-8')))
        self.assertEqual([string['value'] for string in dispatch['strings']], ['ID?', 'T'])
        self.assertEqual(dispatch['switch_tables'], [{'switch_address': '08000210', 'cases': [
            {'value': '0x49', 'target': '08000220'}, {'value': '0x54', 'target': '08000240'}]}])
        self.assertEqual(functions['08000400']['callers'], ['08000300', '08000340'])
        # Ranked, each with the evidence that ranked it: the dispatcher's two cases and two commands before the menu's
        # two cases.
        ranked = index['dispatcher_candidates']
        self.assertEqual([candidate['function'] for candidate in ranked], ['08000200', '08000500'])
        evidence = ranked[0]['evidence']
        self.assertEqual([(s['value'], s['functions']) for s in evidence['command_strings']],
                         [('ID?', ['08000200']), ('T', ['08000200'])])
        self.assertEqual(evidence['switch_tables'], dispatch['switch_tables'])
        self.assertEqual(ranked[1]['evidence']['command_strings'], [])
        self.assertIsNone(index['omitted'])
        # The same export always gives the same bytes.
        again = self.root / 'again'
        controller, run, _, _ = self.start(cortex_m_image(), root=again, home=again / 'home')
        self.assertEqual(self.index_of(controller, run), raw)

    def test_06_B3_the_index_stays_within_its_bound_and_says_what_it_left_out(self):
        with patch('generative_driver.analysis_index.INDEX_MAX_BYTES', 20000):
            controller, run, _, _ = self.start(cortex_m_image(), export=many_functions(400))
            raw = self.index_of(controller, run)
        self.assertLessEqual(len(raw), 20000)
        index = json.loads(raw)
        self.assertTrue(0 < len(index['functions']) < 400, len(index['functions']))
        omitted = index['omitted']
        self.assertEqual(omitted['functions'], 400 - len(index['functions']), omitted)
        self.assertIn('20000 bytes', omitted['rule'])


class IncompleteTests(KitAnalysisCase):
    def account(self, result):
        return interpret_notes(result)['configurator']['interpretation']['kit_analysis']

    def test_01_V4_a_handler_the_analysis_has_no_function_for_is_named_to_the_worker_and_in_the_notes(self):
        without = export_files([function for function in FUNCTIONS if function[0] != '08000180'])
        for name, export, lost in (('complete', None, []), ('incomplete', without, ['0x08000180'])):
            with self.subTest(name):
                root = self.root / name
                controller, run, _, folder = self.start(cortex_m_image(), export=export, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                finished, = self.finished(controller, run)
                self.assertEqual((finished['made'], finished['handlers_without_function']), (True, lost))
                self.assertEqual(self.account(result)['handlers_without_function'], lost)
                # The worker reads of it only when there is something to look at.
                single, = seen(folder, 'single')
                entry = single['TASKS.json']['kit_analysis']
                self.assertEqual(entry.get('handlers_without_function', []), lost)
                self.assertEqual('handlers_without_function' in entry['instructions'], bool(lost))

    def test_01_V5_a_script_that_ended_with_an_error_is_told_in_the_notes_though_the_analysis_is_made(self):
        for mode, reported in (('ok', []), ('script_error', ["log has 'SCRIPT ERROR'"])):
            with self.subTest(mode):
                root = self.root / mode
                controller, run, _, _ = self.start(cortex_m_image(), mode=mode, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                finished, = self.finished(controller, run)
                self.assertEqual((finished['made'], finished['reported']), (True, reported))
                self.assertEqual(self.account(result)['reported'], reported)


class SingleWorkerTests(KitAnalysisCase):
    def test_06_B4_the_single_worker_gets_the_analysis_as_sealed_inputs_and_how_the_image_was_loaded(self):
        controller, run, ghidra, folder = self.start(cortex_m_image())
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        single, = seen(folder, 'single')
        assigned, = [e['data'] for e in events(controller, run, 'stage.assigned') if e['data']['stage'] == 'interpret']
        sealed = {Path(path).relative_to(assigned['workspace']).as_posix() for path in assigned['inputs']}
        # The index and the export, sealed, and the analysis kit still supplied.
        self.assertTrue({'ANALYSIS_INDEX.json', 'analysis/functions.tsv', 'analysis/function_08000200.c',
                         'analysis/strings.tsv', 'ghidra_run.py', 'ANALYSIS_TOOLS.json'} <= sealed, sealed)
        self.assertTrue({'ANALYSIS_INDEX.json', 'analysis/functions.tsv'} <= set(single['files']))
        finished, = self.finished(controller, run)
        kept = self.run_dir(controller, run) / finished['folder'] / 'ANALYSIS_INDEX.json'
        self.assertEqual(single['index_sha256'], hashlib.sha256(kept.read_bytes()).hexdigest())
        # TASKS.json says that the analysis is made, how the image was loaded and when to rerun the kit.
        entry = single['TASKS.json']['kit_analysis']
        self.assertEqual({key: entry['loading'][key] for key in ('processor', 'loader', 'load_address')},
                         {'processor': 'ARM:LE:32:Cortex', 'loader': 'BinaryLoader', 'load_address': '0x08000000'})
        for words in ('ANALYSIS_INDEX.json', 'analysis/', 'only if', 'contradicts'):
            self.assertIn(words, entry['instructions'])
        # The export is not part of the worker's frozen output.
        handoff, = [h for h in result['accepted_handoffs'] if h['stage'] == 'interpret']
        frozen = Path(handoff['artifacts'][0]['path'])
        self.assertTrue((frozen / 'model.json').is_file())
        self.assertEqual([p.name for p in frozen.iterdir() if p.name in ('analysis', 'ANALYSIS_INDEX.json')], [])


if __name__ == '__main__':
    unittest.main()

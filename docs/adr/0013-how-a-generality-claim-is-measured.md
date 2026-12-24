# 13. How a generality claim is measured

Status: Accepted, 2026-12-24, before any registered run. The owner accepted the revision of 2026-12-23 with each choice
as recommended.

The kit has been measured on devices from one generator, on an emulator, one run per device:

- 2026-11-27, the pilot: 1 of 5 drivers equivalent.
- 2026-11-30, the rerun at `0fd81e0`: 10 of 10. Five of the ten were the pilot devices the fixes of PRs 49 and 50 were
  designed from, so five were held out. Five of five gives a two-sided 95% Clopper-Pearson interval (the exact interval
  for a share) of 0.48 to 1.00.
- 2026-12-17 to 19, development suites on more device types, the last at `2e149be`. Their counts are in the benchmark's
  report and are not repeated here, so the figure above is not the kit's current pass rate.

All three were development runs, and each set has since shaped the kit (PRs 49, 50, 52 and 64). A grading rule (scales
the firmware never uses are not required) was set after the pilot's results were seen. Runs on physical devices have no
record in this repository. So no generality claim can be made yet.

This record fixes how one is measured, before the first run that could support it. It governs the evaluation, not the
kit: benchmark and corpus code stay outside this repository, as the pilot rules require.

## Decision

1. **A claim names its system, its input and its population.** It reads: "system S, given X, made an equivalent driver
   for k of n devices drawn from population P, 95% interval a to b". S is the kit's commit, the worker runtime with the
   version it reported, the model, its effort, the budget, the granted effects and the analysis tools' versions. X is
   firmware, documents or both. P is described in **cells**: a cell is one value on each of the axes instruction set and
   image format; build (compiler and optimisation); host-interface kind (as ADR 0014 names them); transport and
   framing; state (stateless, modal, history-dependent). A figure over several cells says nothing about any one of them.
2. **Where the devices come from decides what a result supports.**

   | Devices | Sample | What the result supports |
   | --- | --- | --- |
   | **Known types**: drawn by the generator, of types the kit was developed on | device | The pass rate over what that generator revision draws for them |
   | **Sealed types**: drawn by the generator, of types that no one who designs kit changes, person or agent, has seen | type | How many new types work; five devices of one type are one sample |
   | **Real firmware**: unmodified images the kit's authors did not write, drawn at random from a written list of every image that meets stated criteria | image | The pass rate over that list |
   | **Curated**: picked by hand, physical devices included | none | Each device's own result, with its record; no rate and no interval |

   Each rate covers only devices that can be admitted (decision 9). A result on generated devices is never a claim about
   real firmware. The word "general" is used only with the count of sealed types or real images beside it. A model may
   already know an image whose source is public, so the report counts those images apart.
3. **The device is the sample, and one registered run on each gives the headline**: the share of drawn devices whose
   registered run ended in an equivalent driver, with its Clopper-Pearson interval over devices. This estimates what a
   user meets, the chance that one run on another device of P works. Runs on one device are not independent, so they
   never add to n, and two builds of one design are one device.

   Repeats answer another question: does the same device give the same result twice? Ten of the drawn devices, picked at
   random before any run, run a second time, and every real image runs three times, since images are few. Agreement is
   printed beside the headline and never changes it.

   **Supported** is said only when the interval's lower end is at least 0.8; any other result is printed as numbers
   alone. A release draws at least 30 devices of known types, in equal numbers per type, so one failure still leaves the
   word in reach, and beside them five devices of at least one sealed type. Each type's count is listed without a word.
   The lower end, by devices and failures:

   | Devices | None fails | One | Two | Three |
   | --- | --- | --- | --- | --- |
   | 5 | 0.48 | 0.28 | 0.15 | 0.05 |
   | 17 | **0.80** | 0.71 | 0.64 | 0.57 |
   | 30 | **0.88** | **0.83** | 0.78 | 0.73 |
   | 41 | **0.91** | **0.87** | **0.83** | **0.80** |
4. **The kit is frozen before its test devices are drawn.** Everything run before 2026-12-24, when this record was
   accepted, is development material, which failure analysis, tickets and changes may use. A **release** freezes the
   kit's commit, writes its registration (decision 5) and only then draws, with the registration's SHA-256 as the seed.
   So a later change of the kit or the rules draws other devices. This guards against convenience, not fraud: before the
   commit, an author could try several registrations and keep the one whose devices look easy.

   A generated test set is spent by its release. Its devices are then opened, their failures studied, and they join the
   development material, sealed types included; the next release draws anew. Real images cannot be drawn anew, so they
   stay sealed: only counts leave that set, and each report says how many releases have used it.
5. **The rules come first, and every registration is reported.** The registration states the system, the population with
   its numbers per type, the grading rules, when a sealed type counts as working, and each comparison to be made. Its
   hash is committed to this repository before the draw. Beside it goes the result, or why the release was abandoned,
   whatever it showed. An analysis thought of later is labelled exploratory. A rule changed later gives a second,
   labelled grade beside the registered one.
6. **A gain is measured on a draw of its own.** A change that claims a higher pass rate is compared on devices drawn for
   that comparison. Each runs once with the change and once without, and an exact two-sided sign test counts the devices
   whose result changed; six, all for the better, are the fewest that reach p < 0.05. A release's test set is never used
   for this. A change that claims only to be correct needs its tests and no ablation.
7. **False claims are counted.** Every graded run records the kit's own verdict beside the grader's, and the report
   gives the share of the kit's `equivalent` verdicts that the grader rejects, with its interval. On a physical device
   the kit's verdict is the only one there is (ADR 0016). A
   [scripted run](../../.scratch/generality-eval/experiment/results.txt) on the path such a device takes ends "Final
   verdict: equivalent" for a driver that reads 7 where the device's level is 42. How often that happens with real
   workers is unknown, because a graded run records `pending` in the verdict's place. A **negative control**, a device
   the kit should refuse (cell N), must end with the kit saying so.
8. **Every registered run counts.** An equivalent driver is the only pass. A driver that is not equivalent, a driver
   without a valid mapping of the mission's tasks, no driver, a refusal and a spent budget are failures, each counted
   under its own name. A **fault** is a stop whose recorded cause lies outside the system, such as an account limit, a
   provider outage or a host that went down. It is decided from the run's record before grading and listed, and the
   device runs again. A third fault on one device counts as a failure.
9. **A device is admitted before it counts.** Without any run of the kit, its reference driver passes the grader, named
   wrong drivers fail it, and each required answer has been derived, by hand or by a script, from what a worker is
   given. A device that is refused is replaced before any run, and the report counts it with the reason. None is refused
   because the kit's model cannot express it: that is a failure (decision 8). No worker can reach the answer key, the
   generator or another run's records. The kit does not isolate what its workers read (`AGENTS.md`), so the benchmark
   enforces this with file permissions or a separate machine, not with an instruction.

## Choices

1. **Generated devices support a claim about their generator (recommended, chosen).** They are the only devices that can
   be drawn in numbers now, and the claim names the generator. *Alternative:* real firmware only, as this record first
   said; no claim is then possible until a real corpus exists.
2. **One registered run per device, repeats beside it (recommended, chosen).** Thirty runs on thirty devices never say
   less about the pass rate than three on each of ten, and say as much only if every device passes equally often.
   *Alternative:* three runs on every device, with "passes all three" as the headline. That is stricter, triples the
   cost of a device, and depends on the number three: a device that passes 80% of its runs passes all three with
   probability 0.51.
3. **"Supported" from a lower end of 0.8 (recommended, chosen).** Met by 17 of 17 or 29 of 30. A kit whose true rate is
   under 0.8 earns the word in at most one release of forty. One that works 95% of the time earns it from 30 devices a
   little over half the time, and from 41 devices in 85%. *Alternatives:* 0.5, met by 6 of 6, which says only "more
   often than not"; 0.9, which needs 36 of 36.
4. **A spent generated test set is opened (recommended, chosen).** Its failures are what the next change learns from,
   and a new draw costs only its runs. *Alternative:* sealed for good, as this record first said.
5. **A sealed type in every release (recommended, chosen).** It costs the benchmark one new device type a release, and
   it is the only generated evidence about types nobody tuned for. *Alternative:* known types only, and no use of
   "general".

## Consequences

- The generator is enough for the first claim. Real images come second and no longer hold it up.
- The 2026-11-30 result is restated as: "one cell (Cortex-M raw image, generated command dispatcher, UART line protocol
  over TCP); 5 held-out devices, one run each, 5 equivalent, 95% interval 0.48 to 1.00; not registered". It is not
  quoted as "10 of 10".
- A finished run took about 1 M tokens and five minutes in December. A release is 45 runs (30 devices, five of a sealed
  type, ten repeats): about 45 M tokens and four hours. A comparison on 30 devices is 60 runs. If no device turns from
  pass to fail, it finds a change that turns 30% of them from fail to pass nine times in ten, and one that turns 20%
  little more than half the time. If one device in twenty turns the other way, by the change or by chance, it finds them
  57% and 24% of the time; about 60 devices then find the first nine times in ten.
- Bad results are published with the good ones.
- A verdict of the kit alone, on a physical device too, is not counted as an equivalent driver. Such a device needs a
  check that does not come from the kit: the vendor's software or a reference instrument.

The figures come from [two scripts and their recorded output](../../.scratch/generality-eval/experiment/results.txt).
Sources: Miller 2024 ([arXiv 2411.00640](https://arxiv.org/abs/2411.00640)) on related samples, repeated answers and
paired comparisons; Yao et al. 2024 ([arXiv 2406.12045](https://arxiv.org/abs/2406.12045)) on the chance of passing
every one of k trials; Dwork et al. 2015 ([arXiv 1506.02629](https://arxiv.org/abs/1506.02629)) on reusing a held-out
set.

## Workstream `generality-eval`

The corpus, runner and grader live with the benchmark, outside this repository. Ticket 06 was the one change to the kit
and is built; ticket 01's provider is a client of `docs/client-interface.md`. The pilot rules still hold: no corpus
device, firmware or command word in kit text or tests.

### Registrations

None yet. Each release adds one line: date, the registration's SHA-256, kit commit, population, result.

### Cells of real firmware

The real list covers cells A to D together, and each cell's count is listed without a word. The images named are
candidates for the criteria to find, not choices. A **corpus entry** is one image with its provenance, licence, cell,
emulator recipe, mission and answer key.

| Cell | ISA / format | Interface kind | Transport / framing | Candidates |
| --- | --- | --- | --- | --- |
| A | Cortex-M raw | dispatcher | UART text lines | command shells |
| B | AVR, Intel HEX | dispatcher, realtime bytes | UART text lines | grbl and two Arduino command-shell sketches |
| C | Cortex-M ELF | registration table | UART text lines | Zephyr shell sample, FreeRTOS+CLI demo |
| D | Cortex-M raw | protocol library | Modbus RTU frames with CRC | by the criteria of `modbus-rtu` ticket 01 |
| E | ESP32-C3 ELF | registration table | UART text lines | ESP-IDF console example |
| F | Cortex-M raw with bootloader | dispatcher | UART frames | an application behind a small bootloader |
| G | Cortex-M raw | register file | I2C (bus bridge) | STM32 HAL I2C slave example, two others |
| N (negative control) | any | interpreted | UART text lines | MicroPython REPL |

Cells E and G depend on esp-riscv-images (resolved, `.scratch/resolved.md`) and `supplied-transports`.

### Interfaces

1. **Emulated device provider** for a real image. Implements the control endpoint's six requests (`status`, `observe`,
   `select_condition`, `set_running`, `replace`, `release`) over Renode (or QEMU): `set_running` pauses and resumes the
   emulation; `observe` reads named memory or peripheral values the corpus entry declares as instrument readings;
   `replace` restarts the machine from its snapshot and verifies the initial state; the binding is the emulated UART's
   TCP socket (or a bus bridge for cell G).
2. **Corpus manifest** `corpus-entry/1`: `{id, cell, firmware {path, sha256, origin, licence, source_public}, emulator
   {kind, recipe, snapshot}, instrument {units}, mission, answer_key_ref, list_sha256, split}`. The answer key stays in
   the evaluator's vault; the manifest names it only by reference.
3. **Registration** `release-registration/1`: one JSON file, `{system, given, population, grading_rules,
   sealed_type_works, repeats, comparisons}`. It names the sealed type, so it stays with the benchmark until the release
   has run. The report then carries it in full, and anyone can check the hash.
4. **Report** `generality-report/1`: the claim of decision 1 for each population; counts per type and cell; every
   generated device with its outcome (decision 8), tokens and minutes, and for sealed images the counts alone; faults;
   agreement of the repeats; the kit's verdict against the grader's; the share of rows `condition_not_observed` (from
   `honest-ledger`).
5. **Own verdict** on a graded run: `own_verdict` in the run's `progress`, a claim of the kit and never the run's
   verdict. For runs made before it was recorded, `stored_verdicts.py`, beside the scripts of the experiment, asks the
   rule over the records a service holds and counts its answers against the grader's.

### Tickets

1. [Emulated device provider for real firmware](generality-eval-01-emulated-device-provider.md)
2. [Corpus of real firmware](generality-eval-02-corpus-manifest.md)
3. [Register, then draw](generality-eval-03-split-and-preregister.md)
4. [Release runner and report](generality-eval-04-release-runner-and-report.md)
5. [Compare two revisions](generality-eval-05-compare-two-revisions.md)
6. Record the kit's own verdict on graded runs: resolved, see
   [resolved work](../../.scratch/resolved.md#generality-eval-ticket-06)

Order: 03 and 04 give the first release, from the generator alone; 05 after 04. 01 and 02 together, at any time, for the
first release with real images.

### Check after

The first registered release, reported as `generality-report/1` with its line under Registrations, and the 2026-11-30
result quoted beside it only in the form the consequences give.

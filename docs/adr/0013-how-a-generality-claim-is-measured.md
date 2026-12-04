# 13. How a generality claim is measured

Status: Proposed, 2026-12-04.

The kit has been measured on devices from one generator, served as a UART byte stream over TCP, one run per device.
The 2026-11-27 pilot gave 1 of 5 equivalent drivers; the 2026-11-30 rerun gave 10 of 10. Five of those ten were the
pilot devices the fixes of PRs 49, 50 and 52 were designed from, so only five were held out. Five of five gives a
two-sided 95% Clopper-Pearson interval of about 0.48 to 1.00. A grading rule (scales the firmware never uses are not
required) was set after the pilot's results were seen. None of this can support a statement about firmware families,
buses or protocols the generator does not produce.

This ADR fixes how any statement of generality is measured, before the corpus that will measure it exists. It
governs the evaluation, not the kit: benchmark and corpus code stay outside this repository, as the pilot rules
require.

## Decision

1. **A claim names its population as cells.** A cell is one value on each of these axes: instruction set and image
   format; build (compiler and optimisation); host-interface kind (as ADR 0014 names them); transport and framing;
   state (stateless, modal, history-dependent). A result is reported per cell. No result is reported as "general"
   without naming the cells it covers.
2. **Real firmware is required in every claimed cell.** Each claimed cell holds at least three unmodified firmware
   images that the kit's authors did not write, run under emulation (Renode or QEMU) or on hardware. Generated
   devices may be added to a cell; they never make up a cell alone.
3. **Seeds, with the device as the sampling unit.** Every device runs exactly three times with the same kit revision,
   model and budget. Runs on one device are not independent samples: a device may pass or fail on every seed. A cell
   therefore reports (a) the share of devices that pass on every seed, with its two-sided 95% Clopper-Pearson interval
   over devices, as the headline; (b) the device-level pass rate, the mean over devices of each device's pass fraction,
   with the spread of a bootstrap that resamples devices and keeps each device's seeds together, labelled descriptive
   and never as a confidence interval, since at a few devices it is degenerate whenever all devices agree; (c) seed
   variability: the per-device pass counts and the number of devices with mixed outcomes; and (d) the median and
   range of tokens per run. The Clopper-Pearson interval supports a claim about a population only under a sampling design: the
   population is written down first as inclusion criteria for the cell (for example, every image in named public
   sources, up to a stated date, that meets the cell's axis values), the sampling frame is the full enumeration of
   images meeting those criteria, not a shortlist, and devices are drawn from it by a recorded seeded random draw. The
   criteria, frame and draw are committed with the corpus, and the claim names that population, no wider. A cell
   whose devices were hand-picked, or drawn from a shortlist, reports the same numbers labelled descriptive of the
   tested corpus, and no claim about the cell is made from them.
4. **Development and test sets are separate.** Each cell's devices are split before any run into a development set
   and a test set. Failure analysis, tickets and prompt changes may use the development set only. The test set is run
   once per kit release and is never opened for diagnosis; a ticket may cite its aggregate numbers, never a device,
   transcript or command word from it.
5. **Grading rules are pre-registered.** The grading rules for a release are committed, with a hash, before its
   test-set runs. A rule changed afterwards produces a separately labelled regrade; the headline result is the one
   graded under the pre-registered rules.
6. **Changes are ablated.** A change that claims a gain is run on the test set with and without it, each with the
   seeds of decision 3, before the gain is stated.
7. **Negative controls.** At least one cell is chosen where the kit is expected to fail (for example, interpreted
   firmware). A run there must end with the kit saying it could not interpret, not with an equivalent verdict.

## Choices

1. **Clopper-Pearson over devices as the headline, a descriptive cluster bootstrap beside it (recommended).** Exact
   and conservative at the few devices a cell has, and never counts seeds as extra devices. *Alternative:* a beta-binomial
   or mixed-effects model of device and seed, which separates the two sources of variance but needs more devices per
   cell to fit.
2. **Exactly three seeds for every device and revision (recommended).** Enough to see whether a device passes
   sometimes or always, at three times the cost; one count keeps the all-seeds headline comparable, since a device
   that passes 80% of runs passes all of three with probability 0.51 and all of five with 0.33. *Alternative:* five
   seeds everywhere, at higher cost.
3. **At least three real images per claimed cell (recommended).** The smallest number at which one atypical image
   cannot carry a cell. *Alternative:* five, at higher curation cost.

## Consequences

- The 2026-11-30 result is restated as: "one cell (Cortex-M raw image, generated command dispatcher, UART line
  protocol over TCP); 5 held-out devices, 1 run each, 5 equivalent, 95% CI 0.48 to 1.00".
- The corpus and runner live with the benchmark, outside this repository. The kit's part is a device provider for
  emulated firmware (`.scratch/generality-eval/issues/01`), which is a client of `docs/client-interface.md`.
- Running a release costs about 3 runs × devices × cells; at the rerun's 1 to 3 M tokens per run this is the main
  cost of the decision, and the reason for decision 4's once-per-release rule.

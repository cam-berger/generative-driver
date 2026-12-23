# Release runner and report

Status: needs-triage
Blocked by: 03, 06

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 4. On the registered
system, run every drawn device once and then the repeats of decision 3; grade under the registered rules; write
`generality-report/1`.

## Behaviours to test first

On scripted outcomes, without a model. The intervals are those of `.scratch/generality-eval/experiment/intervals.py`.

- G1. 29 of 30 devices equivalent prints "29 of 30, 0.83 to 1.00, supported". 26 of 30 prints "26 of 30, 0.69 to 0.96"
  and no word.
- G1b. A repeat that differs from its device's registered run changes the agreement and not the headline.
- G1c. No device is left out: while a drawn device has no outcome, the report names it and prints no headline.
- G2. A verdict under other rules than the registered ones is not counted. The run is graded again under the registered
  ones, and both verdicts are listed.
- G2b. A curated device is listed with its result, and no rate or interval is printed for it.
- G3. Each type's and each cell's count is printed without a word, and sealed types as "k of m sealed types".
- G4. One run of each outcome of decision 8 is counted under its own name, and only the equivalent driver is a pass. An
  account limit is a fault, and its device runs again; a third fault is a failure, and so is a spent budget. The cause
  is read from the run's recorded `reason`: the kit's category `host` covers a crash of the runtime and an account limit
  alike.
- G5. A two-by-two table sets the kit's own verdict (ticket 06) against the grader's, and names each device where the
  kit said `equivalent` and the grader did not.
- G6. A release whose runs observed two versions of the runtime prints both, with the count under each.
- G7. A run's minutes leave out the time it stood still, and its tokens include those from before a resume.

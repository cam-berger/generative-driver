# Register, then draw

Status: ready-for-human
Blocked by: ADR 0013 accepted

## What to build

[ADR 0013](0013-how-a-generality-claim-is-measured.md#workstream-generality-eval) interface 3, first for a release
from the generator. If the benchmark already keeps a pre-registration, bring it to this form and do not start a second.

The registration is one JSON file:

| Field | Holds |
| --- | --- |
| `system` | Kit commit, runtime, model, effort, budget, granted effects, versions of the analysis tools |
| `given` | `firmware`, `documents` or `both` |
| `population` | The generator's revision and its `types`, each `{id, devices, sealed}`; for real images, the list's SHA-256 and how many are drawn |
| `grading_rules` | The rules in full, the scaling rule of 2026-11-28 among them, stated as a rule |
| `sealed_type_works` | How many of a sealed type's devices must pass for the type to count, for example 4 of 5 |
| `repeats` | How many generated devices run a second time: ten in a release, none in a comparison |
| `comparisons` | Each comparison the report will make; may be empty |

**Order.** Commit the generator with its sealed type, and freeze the kit. Write the registration. Commit its hash to the
Registrations section of ADR 0013. Draw. Admit each device. Run.

**Draw.** `h` is the SHA-256 of the registration's bytes, in lowercase hex. Device `i` of type `t`, counted from 0, has
as its seed the SHA-256 of the UTF-8 text `h:t:i`; a generator that takes a shorter seed reads its first bytes,
big-endian. Real images are the first on the list in the order of the SHA-256 of `h:image:<the image's SHA-256>`; a
registration cannot ask for more of them than the list holds. A device that is not admitted is replaced, before any run,
by the next index of its type, and an image by the next in its order. The report counts them with the reasons, names the
generated ones, and says how many images are missing if the list runs out. The devices that run twice are the first
`repeats` of the admitted ones, in the order of the SHA-256 of `h:repeat:t:i`.

This guards against convenience, not fraud: someone could write several registrations and commit the one whose devices
look easy. A public source of randomness read after the commit would close that; it is not proposed.

## Behaviours to test first

- R1. For the registration `{"schema":"release-registration/1"}` and one line feed, `h` is
  `0cc021b340bd274c0d3deaa83345332441c78c84b3706b1b1f4af1017fe0161c`, and device 0 of type `demo-a` has the seed
  `9a21d9c450dd141528bc3fbd7f5fe50b3dd15b7e2e828a92d52f186246881f7c`.
- R2. One registration draws the same devices each time, byte for byte. One changed byte changes every seed.
- R3. The draw is refused while the registration's hash is not in the record on the main branch, or when the installed
  kit is not the registered commit.
- R4. A device that is not admitted is replaced by the next index of its type, and an image by the next in its order.
  Each is counted with its reason, and so is the number missing once the list has run out.
- R5. A registration that asks for more images than its list holds is refused when it is written, before its hash can
  reach the record.

## Done when

The first registration's hash stands in ADR 0013 before its draw, and the benchmark refuses a release run without one.

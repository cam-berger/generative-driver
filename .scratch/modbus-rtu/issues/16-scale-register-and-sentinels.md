# Scale from another register, and values that mean "not implemented"

Status: needs-info
Blocked by: 07

Seams: runtime (decoders), `INTERFACE_MODEL.md`.

## Problem

Two features of published register maps have no place in ticket 07 (research note, section 4):

- A value whose scale is a power of ten held in another register, so one output needs two items.
- A fixed value that means "not implemented" or "no reading", which a decoder would otherwise return as a very large or
  very negative number.

Neither is designed here. A design fitted to the one document that was read would be a sample of one, and that document
is development material.

## Needed before triage

- A corpus entry that uses either feature (ADR 0013), so that the need is measured and not assumed.
- For the scale: whether an output may name a second capture as its exponent, and what the output is when that capture
  holds the "not implemented" value.
- For the fixed values: whether the output is absent, null with a stated reason, or an error of the call, and how a
  `value` rule and the behaviour table state it.

Until then a model returns such an item as the raw integer, with an uncertainty that says so.

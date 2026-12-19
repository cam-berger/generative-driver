# The mapping check says where the file fails

Status: ready-for-agent

Seams: supplied stages (`capabilities.read_mapping`, the workspace helper, the probe stage's check).

## What to build

Interface 2 of the spec.

## Behaviours to test first

- M1. Bytes that are not UTF-8 are refused with the offset of the first.
- M2. A byte order mark is refused as that.
- M3. Text that is not JSON is refused with line, column and the parser's message.
- M4. The workspace helper and the probe stage's check give the same reason for the same bytes.

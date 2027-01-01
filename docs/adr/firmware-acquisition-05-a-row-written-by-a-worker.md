# A row written by a worker

Status: ready-for-agent
Blocked by: 04

Seams: configurator (the worker's tool, the operator's approval, the reading), client interface and CLI (approval).

Workstream [`firmware-acquisition`](0020-one-reader-with-a-table-of-methods.md#workstream-firmware-acquisition).

## Problem

A table knows the loaders that someone wrote rows for. For any other the manual is usually there, and reading it is
what the acquire worker can do. What such a worker writes is sent to the operator's device, so the operator decides.

## What to build

- The acquire worker gets a tool that takes a `model` row and the pages of the acquired document that state it. The
  check of ticket 04 runs first, and its defects go back to the worker.
- A row that passes is shown to the operator: every byte that it can send, in order, what it expects back, and the
  pages. The approval names the row's SHA-256. A changed row needs a new one.
- After the approval the configurator reads with the row as with any other, under the run's leases and grants. Without
  one nothing is sent, and the run goes on without this source.
- An approved row is kept in the home folder with the run that made it and the label of its evidence. The operator
  decides whether later runs may use it.

## Behaviours to test first

- W1. A row that fails its check goes back to the worker with the defects, and the operator does not see it.
- W2. Before the approval nothing is sent to the device. Afterwards only the row with the approved hash is used.
- W3. A worker cannot propose a `program` row, or a model with another effect than `read`.
- W4. Without an approval the run goes on and its notes say which source waits for one.
- W5. A scripted worker writes the row of a loader that the table does not know, and the image read with it from an
  emulator is the one that was loaded.

The claim that a model can write such a row from a document alone needs a model run, which the owner starts.

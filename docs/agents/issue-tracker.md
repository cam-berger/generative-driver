# Issue tracker: Local Markdown

Tickets and decision records for this repo live as Markdown files in one folder, `docs/adr/`, listed in its
[index](../adr/README.md). There is no other tickets folder and there are no spec files.

## Conventions

- A decision record is `docs/adr/<NNNN>-<slug>.md`, numbered after the last one.
- A ticket is one file, `docs/adr/<workstream>-<NN>-<slug>.md`, numbered from `01` within its workstream, never a single combined tickets file. The workstream slug names the feature.
- A workstream has no spec file. Its terms, numbered interfaces, ticket order and rules are a ``## Workstream `<workstream>` `` section at the end of the decision record it builds. A workstream that needs no decision record states them in its first ticket. Either way each ticket says what it builds.
- Triage state is recorded as a `Status:` line near the top of each ticket (see `triage-labels.md` for the role strings)
- Comments and conversation history append to the bottom of the file under a `## Comments` heading
- A resolved ticket leaves the folder in the pull request that resolves it. What was built, where it landed, the user's decisions and what it left open become an entry of `.scratch/resolved.md`, which code and tests cite by name, such as "reply-shapes ticket 07". When a workstream's last ticket is resolved, its section leaves the decision record the same way. A finding that is still open goes to `.scratch/open-notes/noticed.md`.
- `.scratch/` holds those two files and the scripts and recorded output of experiments, `.scratch/<workstream>/experiment/`. Nothing else goes there.
- A new record, workstream or ticket is added to the index in the same change.

## When a skill says "publish to the issue tracker"

Create a new ticket file in `docs/adr/`. Where a skill would write a spec or a PRD, write a decision record with a workstream section, or state the design in the tickets.

## When a skill says "fetch the relevant ticket"

Read the file at the referenced path. The user will normally pass the path, or the workstream and the ticket number.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a file with one **child** file per ticket.

- **Map**: `docs/adr/<effort>-map.md` (the Notes / Decisions-so-far / Fog body).
- **Child ticket**: `docs/adr/<effort>-NN-<slug>.md`, numbered from `01`, with the question in the body. A `Type:` line records the ticket type (`research`/`prototype`/`grilling`/`task`); a `Status:` line records `claimed`/`resolved`.
- **Blocking**: a `Blocked by: NN, NN` line near the top. A ticket is unblocked when every ticket it lists is resolved: its file says so, or has left the folder for `.scratch/resolved.md`.
- **Frontier**: scan `docs/adr/<effort>-NN-*.md` for files that are open, unblocked, and unclaimed; first by number wins.
- **Claim**: set `Status: claimed` and save before any work.
- **Resolve**: append the answer under an `## Answer` heading, set `Status: resolved`, then append a context pointer (gist + link) to the map's Decisions-so-far. A resolved child stays beside its map until the effort ends; then the map and its children leave the folder together, as resolved tickets do.

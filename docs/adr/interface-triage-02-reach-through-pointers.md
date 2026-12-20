# Reach handlers through pointers

Status: needs-triage
Blocked by: 01

Seams: configurator (`analysis_index.Export.nearest`, `interpret_tasks` excerpts).

## Behaviours to test first

- R1. A handler reached only through a registration pair appears in the registering command's `CODE.c`.
- R2. A function reached only through a pointer table appears after direct callees, nearest first.
- R3. The excerpt's first comment lists functions reached indirectly apart from direct callees.

# Design philosophy

Why this skill is shaped the way it is (sibling of the weldb skill).

**Deterministic over clever.** Cut lengths are point arithmetic; weld
numbers are file order; dimension ids are coordinate hashes. Same input,
same output, every time -- fabrication data must be reproducible, and an
agent must never "estimate" a length a welder will cut steel to.

**Lossless by construction.** The parser keeps every source line verbatim;
anything it does not understand round-trips untouched. A PCF that passed
through these tools is still valid input for every other PCF consumer.

**One process, many results.** Scripts accept many files and directories,
and each invocation produces all derived artifacts at once (PDF + weld CSV
+ dims sidecar). Agent-to-script round trips are the expensive resource;
batch everything.

**Derived data comes from the layout pass, not from re-parsing output.**
Weld page positions are captured by the exact code that draws the weld
dots. There is no second measurement to drift out of sync.

**The human owns judgement calls.** North direction, view quadrant, split
points, dimension text -- the tools infer a starting point and persist the
human's override so it survives regeneration.

**Sources are read-only; deletion is archiving.** Shops lose money when a
source spool file is clobbered. Every destructive-looking operation is a
copy or a move.

**Welds are the product.** Every drawing exists so welds can be located,
numbered, tracked, and pushed to QC systems. If a change would make weld
positions ambiguous or unstable, it is wrong.

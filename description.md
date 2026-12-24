---
name: pcf2isometric
version: 0.3.1
license: MIT
requires: [fpdf2]
---
Parse, inspect, split, merge and render Piping Component Files from Plant 3D,
Revit tools and Isogen-class CAD systems. Takes one or more .pcf files or a
CAD export folder. Produces single-line isometric PDFs with dimensions, a bill
of materials, a cut list and weld symbols, plus weld CSVs with page x/y
coordinates in millimetres from the top-left corner. Supports not-to-scale
drawing layout without changing measured cut lengths, optional grouped cuts,
jacketed piping overlays (`--jacket`), field-fit cut allowances (`--ffw-allow`),
field-fit-as-shop relabeling (`--ffw-as-shop`), socket-weld cut pull-back
(`--sw-pullback`), title-block revision/date flags (`--rev-desc`, `--date`),
and a warning if tables or notes spill onto more than one page. On crowded
drawings, it looks for a clear placement before drawing a callout that
would hide another callout or weld mark, and warns if no clear placement
is found. Includes a
Python PCF library; fpdf2 is required for PDF rendering only.

When to use: a user asks to turn a .pcf file into a piping iso or PDF, get
pipe cut lengths or a grouped cut list, split or merge spools, check a CAD
export folder for changes, or get weld locations from a PCF for weld-map upload.
Use a PDF weld-mapping workflow instead when the only input is an existing
isometric PDF or scan; this skill does not extract welds or reconstruct PCF
geometry from a PDF.

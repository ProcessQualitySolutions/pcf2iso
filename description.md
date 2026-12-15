---
name: pcf2isometric
version: 0.1.0
license: MIT
requires: [fpdf2]
---
Parse, inspect, split, merge and render Piping Component Files (PCF), the pipe
spool format exported by Plant 3D, Revit tools and Isogen-class systems. Takes
one or more .pcf files or a CAD export folder. Produces single-line isometric
PDF drawings with a BOM, cut list and weld markers, deterministic cut lengths
that account for weld gaps, split or merged PCF files, and CSVs of welds with
their positions on the page. The Python library is bundled; only PDF output
needs fpdf2.

When to use: the user works with .pcf files or pipe spools: computing cut
lengths, drawing isometrics, splitting a line into sheets or spools, merging
spools, checking a CAD export folder for revised files, or capturing weld
positions for upload to a QC system.

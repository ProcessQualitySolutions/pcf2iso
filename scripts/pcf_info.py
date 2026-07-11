"""Summarise one or more PCF files: pipelines, components, welds, open ends.

This is the reconnaissance tool -- run it first on any unfamiliar PCF. It
answers, in one invocation over many files: what units, which pipelines and
spools, which component types, how many welds of each kind, what nominal
sizes, and where the open (unconnected) line ends are.

Examples:
    python pcf_info.py job/source/                # every PCF in the folder
    python pcf_info.py A.pcf B.pcf --json         # machine-readable
"""

from __future__ import annotations

import argparse
import json
from collections import Counter

from _common import collect_pcf_files, load_or_exit

from pcf import bore_to_nps, derive_welds, format_nps, open_ends  # noqa: E402
from pcf.geometry import bounding_box, direction_name, sub  # noqa: E402


def summarise(path) -> dict:
    doc = load_or_exit(path)
    comps = doc.real_components()

    type_tally = Counter(c.type for c in comps)
    bores = Counter()
    for comp in comps:
        if comp.bore is not None:
            bores[format_nps(bore_to_nps(comp.bore, doc.units_bore))] += 1

    welds = derive_welds(doc)
    weld_tally = Counter(w.label for w in welds)

    spools = sorted({s for c in comps if (s := c.get("SPOOL-IDENTIFIER"))})

    ends = []
    for comp, pt in open_ends(doc):
        ends.append({
            "component": comp.type,
            "description": comp.description,
            "at": [pt.x, pt.y, pt.z],
            "bore": pt.bore,
            "connection": pt.connection_type,
        })

    pts = [p.xyz for c in comps for p in c.all_points()]
    box = bounding_box(pts)

    return {
        "file": str(path),
        "units": {"co_ords": doc.units_coords, "bore": doc.units_bore},
        "pipelines": [p.reference for p in doc.pipelines],
        "spools": spools,
        "component_count": len(comps),
        "components": dict(sorted(type_tally.items())),
        "sizes": dict(sorted(bores.items())),
        "welds": {"total": len(welds), **dict(sorted(weld_tally.items()))},
        "open_ends": ends,
        "extent": None if box is None else {
            "min": list(box[0]), "max": list(box[1]),
            "diagonal_direction": direction_name(sub(box[1], box[0])),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", help=".pcf files or directories")
    parser.add_argument("--json", action="store_true", help="emit JSON to stdout")
    args = parser.parse_args(argv)

    summaries = [summarise(path) for path in collect_pcf_files(args.paths)]

    if args.json:
        print(json.dumps(summaries, indent=2))
        return 0

    for s in summaries:
        print(f"\n=== {s['file']}")
        print(f"units: coords={s['units']['co_ords']} bore={s['units']['bore']}")
        print(f"pipelines ({len(s['pipelines'])}): {', '.join(s['pipelines'][:6])}"
              + (" ..." if len(s['pipelines']) > 6 else ""))
        if s["spools"]:
            print(f"spools ({len(s['spools'])}): {', '.join(s['spools'][:6])}"
                  + (" ..." if len(s['spools']) > 6 else ""))
        print(f"components ({s['component_count']}): "
              + ", ".join(f"{t}x{n}" for t, n in s["components"].items()))
        print(f"sizes: {', '.join(f'{k} ({v})' for k, v in s['sizes'].items())}")
        weld_bits = ", ".join(f"{k}={v}" for k, v in s["welds"].items() if k != "total")
        print(f"welds: {s['welds']['total']} ({weld_bits})")
        print(f"open ends: {len(s['open_ends'])}")
        for end in s["open_ends"][:8]:
            x, y, z = end["at"]
            print(f"  - {end['component']} @ ({x:.3f}, {y:.3f}, {z:.3f})"
                  f" bore={end['bore']} conn={end['connection']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

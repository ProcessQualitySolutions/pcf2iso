"""Opt-in isometric sheet themes, weld-mark variants, and CAD annotation layers.

Keeps ``sheet_theme="classic"`` 100% untouched as the pcf2iso default while
offering authentic industry-style sheet layouts as opt-in flags:

  - ``classic``      Standard pcf2iso sheet (default, unchanged)
  - ``isogen``       ISOGEN / refinery shop style: borderless monospace SHOP +
                     FIELD MATERIAL tables, full-width bottom revision &
                     engineering metadata strip, PRIORITY/T/A callout boxes,
                     and TIE-IN diamond
  - ``refinery_ta``  Turnaround / maintenance style: heavy border, boxed
                     FABRICATION ITEMS + FIELD ITEMS grid tables, circled N
                     arrow, GENERAL NOTES strip, and T/A project stamp
  - ``euro_grid``    European / SmartPlant A2 style: alphanumeric A-H / 1-12
                     outer grid frame, top-right boxed BILL OF MATERIAL,
                     right-side SUPPORT TYPES & spec notes, bottom-left
                     SPECIAL NOTES, and compact bottom-right title block

All synthetic metadata uses generic procedural identifiers (zero proprietary
client names).
"""
from __future__ import annotations

import hashlib
import math
import random
from datetime import date as _date
from pathlib import Path
from typing import Any

from .units import format_feet_inches

SHEET_THEMES: tuple[str, ...] = ("classic", "isogen", "refinery_ta", "euro_grid")
WELD_MARK_STYLES: tuple[str, ...] = ("default", "small_dot", "tick", "square")


def _rng_for(seed_text: str) -> random.Random:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _fit(pdf: Any, text: str, max_w: float) -> str:
    raw = str(text or "").strip()
    if not raw or max_w <= 2.0:
        return ""
    if pdf.get_string_width(raw) <= max_w:
        return raw
    out = ""
    for ch in raw:
        if pdf.get_string_width(out + ch + "..") > max_w:
            break
        out += ch
    return (out + "..") if out else raw[:1]


def theme_layout_regions(
    theme: str,
    page_w: float,
    page_h: float,
    show_bom: bool,
) -> tuple[float, float, float, tuple[float, float, float, float]]:
    """Return ``(border, bom_w, title_h, draw_region)`` for the requested theme."""
    if theme == "euro_grid":
        border = 11.0  # room for A-H / 1-12 alphanumeric grid margin
        bom_w = page_w * 0.30 if show_bom else page_w * 0.24
        title_h = page_h * 0.14
        draw_region = (
            border + 2.5,
            border + 2.5,
            page_w - 2 * border - bom_w - 5.0,
            page_h - 2 * border - title_h - 5.0,
        )
        return border, bom_w, title_h, draw_region

    if theme == "isogen":
        border = 7.0
        bom_w = page_w * 0.30 if show_bom else 0.0
        title_h = page_h * 0.145
        draw_region = (
            border + 3.0,
            border + 3.0,
            page_w - 2 * border - bom_w - 6.0,
            page_h - 2 * border - title_h - 8.0,
        )
        return border, bom_w, title_h, draw_region

    if theme == "refinery_ta":
        border = 7.0
        bom_w = page_w * 0.31 if show_bom else 0.0
        title_h = page_h * 0.15
        draw_region = (
            border + 3.0,
            border + 3.0,
            page_w - 2 * border - bom_w - 6.0,
            page_h - 2 * border - title_h - 6.0,
        )
        return border, bom_w, title_h, draw_region

    # classic (unchanged pcf2iso defaults)
    border = 6.0
    bom_w = page_w * 0.24 if show_bom else 0.0
    title_h = page_h * 0.16
    draw_region = (
        border + 2.0,
        border + 2.0,
        page_w - 2 * border - bom_w - 4.0,
        page_h - 2 * border - title_h - 4.0,
    )
    return border, bom_w, title_h, draw_region


def apply_spool_viewport(
    draw_region: tuple[float, float, float, float],
    spool_scale: float,
    offset_x: float,
    offset_y: float,
) -> tuple[float, float, float, float]:
    """Scale and shift the piping viewport inside ``draw_region`` safely."""
    rx, ry, rw, rh = draw_region
    sc = max(0.50, min(1.05, float(spool_scale)))
    ox = max(-0.25, min(0.25, float(offset_x)))
    oy = max(-0.25, min(0.25, float(offset_y)))
    if abs(sc - 1.0) < 1e-4 and abs(ox) < 1e-4 and abs(oy) < 1e-4:
        return draw_region
    nw = rw * sc
    nh = rh * sc
    cx = rx + rw * (0.5 + ox)
    cy = ry + rh * (0.5 + oy)
    nx = max(rx, min(rx + rw - nw, cx - nw / 2.0))
    ny = max(ry, min(ry + rh - nh, cy - nh / 2.0))
    return (nx, ny, nw, nh)


# ---------------------------------------------------------------------------
# Borders & North Arrows
# ---------------------------------------------------------------------------

def draw_themed_border(canvas: Any, theme: str, page_w: float, page_h: float, border: float) -> None:
    pdf = canvas.pdf
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    if theme == "euro_grid":
        outer = 4.0
        inner = border
        pdf.set_line_width(0.35)
        pdf.rect(outer, outer, page_w - 2 * outer, page_h - 2 * outer)
        pdf.set_line_width(0.55)
        pdf.rect(inner, inner, page_w - 2 * inner, page_h - 2 * inner)

        # 12 columns (1..12) along top & bottom margins
        cols = 12
        col_w = (page_w - 2 * inner) / cols
        pdf.set_line_width(0.25)
        pdf.set_font("Helvetica", size=6.5)
        for c in range(cols):
            cx = inner + c * col_w
            if c > 0:
                pdf.line(cx, outer, cx, inner)
                pdf.line(cx, page_h - inner, cx, page_h - outer)
            lbl = str(c + 1)
            tw = pdf.get_string_width(lbl)
            pdf.text(cx + (col_w - tw) / 2.0, (outer + inner) / 2.0 + 1.2, lbl)
            pdf.text(cx + (col_w - tw) / 2.0, page_h - (outer + inner) / 2.0 + 1.2, lbl)

        # 8 rows (A..H) along left & right margins
        rows = 8
        row_h = (page_h - 2 * inner) / rows
        for r in range(rows):
            ry = inner + r * row_h
            if r > 0:
                pdf.line(outer, ry, inner, ry)
                pdf.line(page_w - inner, ry, page_w - outer, ry)
            lbl = chr(ord("A") + r)
            tw = pdf.get_string_width(lbl)
            pdf.text((outer + inner - tw) / 2.0, ry + row_h / 2.0 + 1.2, lbl)
            pdf.text(page_w - (outer + inner + tw) / 2.0, ry + row_h / 2.0 + 1.2, lbl)
        return

    if theme == "refinery_ta":
        pdf.set_line_width(0.85)
        pdf.rect(border, border, page_w - 2 * border, page_h - 2 * border)
        return

    if theme == "isogen":
        pdf.set_line_width(0.45)
        pdf.rect(border, border, page_w - 2 * border, page_h - 2 * border)
        pdf.set_line_width(0.2)
        pdf.rect(border + 1.2, border + 1.2, page_w - 2 * border - 2.4, page_h - 2 * border - 2.4)
        return

    # classic fallback
    pdf.set_line_width(0.7)
    pdf.rect(border, border, page_w - 2 * border, page_h - 2 * border)
    pdf.set_line_width(0.25)
    pdf.rect(border - 1.6, border - 1.6, page_w - 2 * border + 3.2, page_h - 2 * border + 3.2)


def draw_themed_north_arrow(canvas: Any, theme: str, proj: Any, at: tuple[float, float]) -> None:
    pdf = canvas.pdf
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    angle = math.radians(proj.north_arrow_angle())
    dx, dy = math.cos(angle), -math.sin(angle)

    if theme == "refinery_ta":
        cx, cy = at[0] + 6.0, at[1] + 2.0
        r = 8.5
        pdf.set_line_width(0.55)
        pdf.ellipse(cx - r, cy - r, 2 * r, 2 * r)
        pdf.set_font("Helvetica", style="B", size=14.0)
        tw = pdf.get_string_width("N")
        pdf.text(cx - tw / 2.0, cy + 2.4, "N")
        # Bold directional notch on circle rim
        ax, ay = cx + dx * (r + 3.0), cy + dy * (r + 3.0)
        pdf.set_line_width(0.7)
        pdf.line(cx + dx * r, cy + dy * r, ax, ay)
        return

    if theme == "euro_grid":
        bx, by = at[0] - 2.0, at[1] - 6.0
        bw, bh = 20.0, 11.0
        pdf.set_line_width(0.35)
        pdf.rect(bx, by, bw, bh)
        pdf.set_font("Helvetica", style="B", size=11.0)
        pdf.text(bx + 3.0, by + 7.5, "N")
        sx, sy = bx + 11.0, by + 7.2
        ex, ey = sx + dx * 6.5, sy + dy * 6.5
        pdf.set_line_width(0.55)
        pdf.line(sx, sy, ex, ey)
        return

    if theme == "isogen":
        sx, sy = at[0], at[1] + 3.0
        ex, ey = sx + dx * 10.0, sy + dy * 10.0
        pdf.set_line_width(0.45)
        pdf.line(sx, sy, ex, ey)
        pdf.set_font("Courier", size=8.0)
        pdf.text(ex + dx * 2.5 - 1.5, ey + dy * 2.5 + 1.5, "N")
        return


# ---------------------------------------------------------------------------
# Themed BOM Panels
# ---------------------------------------------------------------------------

def _classify_bom_section(row: dict[str, Any]) -> str:
    cls = str(row.get("class") or "").upper()
    desc = str(row.get("description") or "").upper()
    if cls == "PIPE":
        return "PIPE"
    if "FLANGE" in desc or cls == "FLANGE":
        return "FLANGES"
    if "VALVE" in desc or cls == "VALVE":
        return "VALVES"
    if "GASKET" in desc:
        return "GASKETS"
    if "BOLT" in desc or "STUD" in desc:
        return "BOLTS"
    return "FITTINGS"


def draw_themed_bom_panel(
    canvas: Any,
    theme: str,
    bom_rows: dict[Any, dict[str, Any]],
    welds: list[Any],
    doc: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    show_weld_summary: bool,
    seed_text: str,
) -> bool:
    """Render theme-authentic BOM panel. Returns True if truncated."""
    pdf = canvas.pdf
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    rng = _rng_for(f"{seed_text}:{theme}:bom")

    def _item_key(r: dict[str, Any]):
        s = str(r.get("item") or "")
        return (0, int(s), s) if s.isdigit() else (1, 0, s)

    rows = sorted(bom_rows.values(), key=_item_key)
    truncated = False

    if theme == "isogen":
        # Borderless Courier monospace SHOP MATERIAL + FIELD MATERIAL tables
        cursor = y + 3.5
        pdf.set_font("Courier", style="B", size=6.2)
        pdf.text(x + w * 0.28, cursor, "SHOP MATERIAL")
        pdf.set_line_width(0.2)
        pdf.line(x + w * 0.28, cursor + 0.8, x + w * 0.28 + 20.0, cursor + 0.8)
        cursor += 4.2

        c_pt = x + 1.0
        c_cat = x + 7.5
        c_desc = x + 16.5
        c_sz = x + w - 34.0
        c_code = x + w - 23.0
        c_qty = x + w - 9.5

        pdf.set_font("Courier", size=4.8)
        pdf.text(c_pt, cursor, "PT")
        pdf.text(c_cat, cursor, "FAB")
        pdf.text(c_desc, cursor, "COMPONENT DESCRIPTION")
        pdf.text(c_sz, cursor, "SIZE")
        pdf.text(c_code, cursor, "ITEM CODE")
        pdf.text(c_qty, cursor, "QTY")
        cursor += 2.2
        pdf.text(c_pt, cursor, "NO")
        pdf.text(c_cat, cursor, "CAT")
        pdf.text(c_sz, cursor, "(IN)")
        cursor += 1.2
        pdf.line(x + 0.5, cursor, x + w - 1.0, cursor)
        cursor += 2.8

        grouped: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault(_classify_bom_section(r), []).append(r)

        for sec in ("PIPE", "FITTINGS", "FLANGES", "VALVES"):
            sec_rows = grouped.get(sec)
            if not sec_rows:
                continue
            if cursor > y + h - 38.0:
                truncated = True
                break
            pdf.set_font("Courier", style="B", size=5.2)
            pdf.text(c_desc, cursor, sec)
            cursor += 2.8
            pdf.set_font("Courier", size=5.0)
            for r in sec_rows:
                if cursor > y + h - 36.0:
                    truncated = True
                    break
                qty = format_feet_inches(r["length_in"]) if r["class"] == "PIPE" else str(r["qty"])
                icode = f"{rng.randint(510000, 599999)}"
                pdf.text(c_pt, cursor, str(r["item"])[:4])
                pdf.text(c_cat, cursor, "S01")
                pdf.text(c_desc, cursor, _fit(pdf, r["description"].upper(), c_sz - c_desc - 2.0))
                pdf.text(c_sz, cursor, str(r["nps"])[:6])
                pdf.text(c_code, cursor, icode)
                pdf.text(c_qty, cursor, qty[:8])
                cursor += 3.0
            cursor += 1.2

        # Realistic FIELD MATERIAL section below (gaskets / bolts / supports)
        if cursor < y + h - 24.0:
            cursor += 3.0
            pdf.set_font("Courier", style="B", size=6.2)
            pdf.text(x + w * 0.28, cursor, "FIELD MATERIAL")
            pdf.line(x + w * 0.28, cursor + 0.8, x + w * 0.28 + 21.5, cursor + 0.8)
            cursor += 4.2
            pdf.set_font("Courier", size=4.8)
            pdf.text(c_pt, cursor, "PT NO")
            pdf.text(c_desc, cursor, "COMPONENT DESCRIPTION")
            pdf.text(c_sz, cursor, "SIZE")
            pdf.text(c_qty, cursor, "QTY")
            cursor += 1.2
            pdf.line(x + 0.5, cursor, x + w - 1.0, cursor)
            cursor += 3.0
            next_id = len(rows) + 1
            nps0 = str(rows[0]["nps"]) if rows else "2"
            field_items = [
                (next_id, "GASKET 150# 304SS SP WND GRAPHITE", nps0, "2"),
                (next_id + 1, "STUD-BOLT A193 GR B7 W/ 2H NUTS", "5/8", "8"),
                (next_id + 2, "PIPE U-BOLT GUIDE - CARBON STEEL", nps0, "1"),
            ]
            pdf.set_font("Courier", size=4.9)
            for pid, fdesc, fsz, fqty in field_items:
                if cursor > y + h - 14.0:
                    break
                pdf.text(c_pt, cursor, str(pid))
                pdf.text(c_cat, cursor, "FAS")
                pdf.text(c_desc, cursor, _fit(pdf, fdesc, c_sz - c_desc - 2.0))
                pdf.text(c_sz, cursor, fsz)
                pdf.text(c_qty, cursor, fqty)
                cursor += 3.0

        # Priority / Turnaround boxes near bottom-right above title block
        box_y = y + h - 12.0
        pdf.set_line_width(0.35)
        pdf.rect(x + 2.0, box_y, w * 0.42, 8.5)
        pdf.rect(x + 2.0 + w * 0.44, box_y, w * 0.48, 8.5)
        pdf.set_font("Helvetica", size=9.5)
        pdf.text(x + 5.0, box_y + 6.0, f"PRIORITY {rng.randint(1, 4)}")
        pdf.text(x + 5.0 + w * 0.44, box_y + 6.0, f"PRE {rng.choice(['2025', '2026', '2027'])} T/A")

    elif theme == "refinery_ta":
        # Heavy boxed FABRICATION ITEMS + FIELD ITEMS grid tables
        cursor = y + 2.0
        col_ws = [w * 0.11, w * 0.12, w * 0.13, w * 0.64]
        col_xs = [x, x + col_ws[0], x + col_ws[0] + col_ws[1], x + col_ws[0] + col_ws[1] + col_ws[2]]

        pdf.set_line_width(0.45)
        pdf.rect(x, cursor, w, 5.5)
        pdf.set_font("Helvetica", style="B", size=7.2)
        tw = pdf.get_string_width("FABRICATION ITEMS")
        pdf.text(x + (w - tw) / 2.0, cursor + 3.9, "FABRICATION ITEMS")
        cursor += 5.5

        pdf.set_line_width(0.3)
        hdr_h = 4.6
        pdf.rect(x, cursor, w, hdr_h)
        pdf.set_font("Helvetica", style="B", size=5.5)
        for cx, cw, htxt in zip(col_xs, col_ws, ("ID", "QTY", "ND", "DESCRIPTION")):
            pdf.line(cx, cursor, cx, cursor + hdr_h)
            pdf.text(cx + 1.5, cursor + 3.2, htxt)
        cursor += hdr_h

        row_h = 4.4
        pdf.set_font("Helvetica", size=5.1)
        for r in rows:
            if cursor + row_h > y + h - 42.0:
                truncated = True
                break
            qty = format_feet_inches(r["length_in"]) if r["class"] == "PIPE" else str(r["qty"])
            pdf.rect(x, cursor, w, row_h)
            for cx in col_xs[1:]:
                pdf.line(cx, cursor, cx, cursor + row_h)
            pdf.text(col_xs[0] + 1.5, cursor + 3.0, str(r["item"])[:5])
            pdf.text(col_xs[1] + 1.5, cursor + 3.0, qty[:8])
            pdf.text(col_xs[2] + 1.5, cursor + 3.0, f'{r["nps"]}"'[:6])
            pdf.text(col_xs[3] + 1.5, cursor + 3.0, _fit(pdf, r["description"].upper(), col_ws[3] - 3.0))
            cursor += row_h

        # FIELD ITEMS boxed table
        cursor += 5.5
        if cursor < y + h - 28.0:
            pdf.set_line_width(0.45)
            pdf.rect(x, cursor, w, 5.5)
            pdf.set_font("Helvetica", style="B", size=7.2)
            tw = pdf.get_string_width("FIELD ITEMS")
            pdf.text(x + (w - tw) / 2.0, cursor + 3.9, "FIELD ITEMS")
            cursor += 5.5
            pdf.set_line_width(0.3)
            pdf.rect(x, cursor, w, hdr_h)
            pdf.set_font("Helvetica", style="B", size=5.5)
            for cx, htxt in zip(col_xs, ("ID", "QTY", "ND", "DESCRIPTION")):
                pdf.line(cx, cursor, cx, cursor + hdr_h)
                pdf.text(cx + 1.5, cursor + 3.2, htxt)
            cursor += hdr_h
            pdf.set_font("Helvetica", size=5.0)
            nps0 = str(rows[0]["nps"]) if rows else "4"
            for idx_f, (fqty, fnd, fdesc) in enumerate((
                ("16", '3/4"', "STUD BOLT - CR-MO (A193 GR B7) W/ HEAVY HEX NUTS"),
                ("2", f'{nps0}"', "GASKET - CL 150, 304 SS, SPW GRAPHITE FILLER"),
            ), start=len(rows) + 1):
                if cursor + row_h > y + h - 20.0:
                    break
                pdf.rect(x, cursor, w, row_h)
                for cx in col_xs[1:]:
                    pdf.line(cx, cursor, cx, cursor + row_h)
                pdf.text(col_xs[0] + 1.5, cursor + 3.0, str(idx_f))
                pdf.text(col_xs[1] + 1.5, cursor + 3.0, fqty)
                pdf.text(col_xs[2] + 1.5, cursor + 3.0, fnd)
                pdf.text(col_xs[3] + 1.5, cursor + 3.0, _fit(pdf, fdesc, col_ws[3] - 3.0))
                cursor += row_h

        # Right-side NOTES + boxed Turnaround stamp at bottom of BOM column
        stamp_y = y + h - 18.0
        pdf.set_font("Helvetica", size=5.2)
        pdf.text(x + 2.0, stamp_y - 7.0, "NOTES:")
        pdf.text(x + 4.0, stamp_y - 4.0, "1. FIELD VERIFY DIMENSIONS PRIOR TO FABRICATION")
        pdf.text(x + 4.0, stamp_y - 1.2, "2. PIPING SHALL BE INSTALLED FREE DRAINING")
        pdf.set_line_width(0.45)
        pdf.rect(x + w * 0.35, stamp_y + 1.0, w * 0.63, 14.0)
        pdf.set_font("Helvetica", style="B", size=11.0)
        pdf.text(x + w * 0.44, stamp_y + 7.5, f"T/A {rng.choice(['2025', '2026', '2027'])}")
        pdf.set_font("Helvetica", size=9.0)
        pdf.text(x + w * 0.41, stamp_y + 13.0, f"EJN {rng.randint(10, 29)}-{rng.randint(100, 999)}A")

    elif theme == "euro_grid":
        # Boxed BILL OF MATERIAL + SUPPORT TYPES legend + boilerplate notes
        cursor = y
        col_ws = [w * 0.08, w * 0.14, w * 0.12, w * 0.16, w * 0.50]
        col_xs = [
            x,
            x + col_ws[0],
            x + col_ws[0] + col_ws[1],
            x + col_ws[0] + col_ws[1] + col_ws[2],
            x + col_ws[0] + col_ws[1] + col_ws[2] + col_ws[3],
        ]
        pdf.set_line_width(0.3)
        pdf.rect(x, cursor, w, 4.5)
        pdf.set_font("Helvetica", style="B", size=6.0)
        tw = pdf.get_string_width("BILL OF MATERIAL")
        pdf.text(x + (w - tw) / 2.0, cursor + 3.2, "BILL OF MATERIAL")
        cursor += 4.5

        hdr_h = 4.0
        pdf.rect(x, cursor, w, hdr_h)
        pdf.set_font("Helvetica", style="B", size=5.0)
        for cx, htxt in zip(col_xs, ("ID", "QTY", "ND", "PART NO", "DESCRIPTION")):
            pdf.line(cx, cursor, cx, cursor + hdr_h)
            pdf.text(cx + 1.0, cursor + 2.8, htxt)
        cursor += hdr_h

        row_h = 4.5
        pdf.set_font("Helvetica", size=4.8)
        for r in rows:
            if cursor + row_h > y + h - 46.0:
                truncated = True
                break
            qty = format_feet_inches(r["length_in"]) if r["class"] == "PIPE" else str(r["qty"])
            pno = f"{'PIA' if r['class'] == 'PIPE' else 'EB'}{rng.randint(100, 999)}W"
            pdf.rect(x, cursor, w, row_h)
            for cx in col_xs[1:]:
                pdf.line(cx, cursor, cx, cursor + row_h)
            pdf.text(col_xs[0] + 1.0, cursor + 3.0, str(r["item"])[:4])
            pdf.text(col_xs[1] + 1.0, cursor + 3.0, qty[:9])
            pdf.text(col_xs[2] + 1.0, cursor + 3.0, f'{r["nps"]}"'[:6])
            pdf.text(col_xs[3] + 1.0, cursor + 3.0, pno[:8])
            pdf.text(col_xs[4] + 1.0, cursor + 3.0, _fit(pdf, r["description"].upper(), col_ws[4] - 2.0))
            cursor += row_h

        # SUPPORT TYPES + engineering fabrication paragraph near bottom of right panel
        ny = y + h - 40.0
        pdf.set_font("Helvetica", style="B", size=5.8)
        pdf.text(x + 1.5, ny, "SUPPORT TYPES:")
        pdf.set_font("Helvetica", size=4.8)
        for i_s, stxt in enumerate(("AS   Anchor", "GS   Guided support", "SS   Sliding support")):
            pdf.text(x + 1.5, ny + 3.2 + i_s * 2.6, stxt)
        para = (
            "Before prefabrication or fabrication of this pipeline, the indicated dimensions "
            "and angles have to be checked and corrected if necessary by the piping installation "
            "contractor. Material of bolts and gaskets are described in the pipeclasses."
        )
        # Wrap boilerplate paragraph cleanly
        py_cur = ny + 12.5
        cur_line = ""
        for word in para.split():
            cand = f"{cur_line} {word}".strip()
            if pdf.get_string_width(cand) <= w - 3.0:
                cur_line = cand
            else:
                pdf.text(x + 1.5, py_cur, cur_line)
                py_cur += 2.6
                cur_line = word
        if cur_line:
            pdf.text(x + 1.5, py_cur, cur_line)

        # Mini revision grid table right above title block
        rev_y = y + h - 13.0
        pdf.set_line_width(0.25)
        for rr in range(4):
            pdf.rect(x, rev_y + rr * 3.0, w, 3.0)
        pdf.line(x + 12.0, rev_y, x + 12.0, rev_y + 12.0)
        pdf.line(x + 30.0, rev_y, x + 30.0, rev_y + 12.0)
        pdf.set_font("Helvetica", size=4.6)
        pdf.text(x + 1.5, rev_y + 11.2, "REV.: a")

    # Optional weld summary footer (ONLY if show_weld_summary=True)
    if show_weld_summary and welds:
        counts: dict[str, int] = {}
        for weld in welds:
            counts[weld.label] = counts.get(weld.label, 0) + 1
        summary = "  ".join(f"{label}: {n}" for label, n in sorted(counts.items()))
        pdf.set_font("Helvetica", size=5.5)
        pdf.text(x + 2.0, y + h - 1.5, f"WELDS - {summary}")

    return truncated


# ---------------------------------------------------------------------------
# Themed Title Blocks
# ---------------------------------------------------------------------------

def draw_themed_title_block(
    canvas: Any,
    theme: str,
    doc: Any,
    options: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    seed_text: str,
) -> None:
    pdf = canvas.pdf
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    rng = _rng_for(f"{seed_text}:{theme}:title")
    pipe_ref = ", ".join(p.reference for p in doc.pipelines[:2]) or (options.drawing_no or "LINE-101")
    printed_date = options.date or _date.today().strftime("%m/%d/%y")
    unit_no = f"{rng.randint(1, 14):02d}"
    rev_str = str(options.revision or "0")

    if theme in ("isogen", "refinery_ta"):
        # Full-width refinery engineering strip:
        #   top row: general notes
        #   bottom row: REVISIONS | COMPANY EMBLEM | REFERENCE | PIPING ISOMETRIC grid
        notes_h = h * 0.28
        main_y = y + notes_h
        main_h = h - notes_h

        pdf.set_line_width(0.45)
        pdf.line(x, main_y, x + w, main_y)
        pdf.set_font("Helvetica", size=4.3)
        pdf.text(x + 2.0, y + 3.2, "GENERAL NOTES:")
        pdf.text(x + 2.0, y + 6.2, "A. SEE UNIT PIPING LINE LIST FOR MINIMUM TEST PRESSURES AND REMARKS.")
        pdf.text(x + w * 0.34, y + 6.2, "B. ALL FABRICATION SHALL BE PERFORMED IN ACCORDANCE WITH ASME B31.3.")
        pdf.text(x + w * 0.68, y + 6.2, "C. ALL SEAL WELDING & NDE PER PROJECT PIPING SPECIFICATION.")

        # 4 horizontal segments across main_y..y+h
        w_rev = w * 0.34
        w_logo = w * 0.16
        w_ref = w * 0.14
        w_iso = w - w_rev - w_logo - w_ref

        x_logo = x + w_rev
        x_ref = x_logo + w_logo
        x_iso = x_ref + w_ref

        pdf.set_line_width(0.4)
        for sx in (x_logo, x_ref, x_iso):
            pdf.line(sx, main_y, sx, y + h)

        # 1) REVISIONS table
        pdf.set_line_width(0.25)
        pdf.line(x, main_y + 4.5, x_logo, main_y + 4.5)
        pdf.set_font("Helvetica", style="B", size=5.2)
        for rx_off, rlbl in ((1.5, "NO."), (10.0, "DATE"), (24.0, "BY"), (38.0, "REVISIONS"), (w_rev - 22.0, "CHK"), (w_rev - 11.0, "APP")):
            pdf.text(x + rx_off, main_y + 3.3, rlbl)
        pdf.set_font("Helvetica", size=5.0)
        for idx_r, (rno, rdesc) in enumerate(((rev_str, "ISSUED FOR CONSTRUCTION"), ("0", "ISSUED FOR REVIEW"))):
            ry_row = main_y + 4.5 + (idx_r + 1) * 5.2
            if ry_row < y + h:
                pdf.line(x, ry_row, x_logo, ry_row)
                pdf.text(x + 2.0, ry_row - 1.4, rno)
                pdf.text(x + 10.0, ry_row - 1.4, printed_date[:8])
                pdf.text(x + 24.0, ry_row - 1.4, "ENG")
                pdf.text(x + 38.0, ry_row - 1.4, rdesc)

        # 2) Generic synthetic company emblem block
        pdf.set_font("Helvetica", style="B", size=8.5)
        comp_name = (options.company_lines[0] if options.company_lines else (options.project or "PROCESS PLANT ENG."))
        pdf.text(x_logo + 4.0, main_y + main_h * 0.48, _fit(pdf, comp_name, w_logo - 8.0))
        pdf.set_font("Helvetica", size=5.5)
        pdf.text(x_logo + 4.0, main_y + main_h * 0.72, "INDUSTRIAL PIPING DIV.")

        # 3) REFERENCE block
        pdf.set_font("Helvetica", style="B", size=5.5)
        pdf.text(x_ref + 4.0, main_y + 3.5, "REFERENCE")
        pdf.line(x_ref, main_y + 4.5, x_iso, main_y + 4.5)
        pdf.set_font("Helvetica", size=4.8)
        for ri, rline in enumerate((
            f"P&ID: D{unit_no}-{rng.randint(100, 999)}",
            f"SHT: {rng.randint(1, 20):02d}A",
            f"MODEL: P{unit_no}0{rng.randint(10, 99)}PN",
            "REF: N/A",
        )):
            ry_l = main_y + 8.0 + ri * 4.2
            if ry_l < y + h - 1.0:
                pdf.text(x_ref + 2.0, ry_l, rline)

        # 4) PIPING ISOMETRIC multi-cell metadata grid
        pdf.set_font("Helvetica", style="B", size=6.2)
        tw = pdf.get_string_width("PIPING ISOMETRIC")
        pdf.text(x_iso + (w_iso - tw) / 2.0, main_y + 3.6, "PIPING ISOMETRIC")
        pdf.line(x_iso, main_y + 4.5, x + w, main_y + 4.5)

        grid_rows = 4
        gh = (y + h - (main_y + 4.5)) / grid_rows
        pdf.set_line_width(0.22)
        cells = [
            (f"FAB TYPE: SHOP", f"WORK PKG: 18P{unit_no}E{rng.randint(100,999)}", f"TEST PRESS: {rng.choice([150, 300, 450])} PSI"),
            (f"UNIT: {unit_no}", f"DATE: {printed_date}", f"DES TEMP: {rng.choice([150, 250, 400])} F"),
            (f"CONTRACTOR: SYNTHETIC ENG", f"PWHT: N", f"DES PRESS: {rng.choice([100, 175, 285])} PSI"),
            (f"PROJECT: {options.project or 'PLANT-MOD'}", f"LINE: {_fit(pdf, pipe_ref, w_iso * 0.38)}", f"SHT: 01  REV: {rev_str}"),
        ]
        for gr_i, (c1, c2, c3) in enumerate(cells):
            gy = main_y + 4.5 + gr_i * gh
            if gr_i > 0:
                pdf.line(x_iso, gy, x + w, gy)
            pdf.line(x_iso + w_iso * 0.34, gy, x_iso + w_iso * 0.34, gy + gh)
            pdf.line(x_iso + w_iso * 0.72, gy, x_iso + w_iso * 0.72, gy + gh)
            pdf.set_font("Helvetica", size=4.9)
            pdf.text(x_iso + 1.5, gy + gh * 0.68, _fit(pdf, c1, w_iso * 0.32))
            pdf.text(x_iso + w_iso * 0.34 + 1.5, gy + gh * 0.68, _fit(pdf, c2, w_iso * 0.36))
            pdf.text(x_iso + w_iso * 0.72 + 1.5, gy + gh * 0.68, _fit(pdf, c3, w_iso * 0.26))
        return

    if theme == "euro_grid":
        # Bottom-left SPECIAL NOTES + bottom-center metadata + bottom-right PIPELINENUMBER block
        pdf.set_line_width(0.35)
        pdf.set_font("Helvetica", style="B", size=5.4)
        pdf.text(x + 2.0, y + 3.0, "SPECIAL NOTES:")
        pdf.set_font("Helvetica", size=4.8)
        for ni, ntxt in enumerate((
            "1. All dimensions are in ft-inch only, unless otherwise specified.",
            "2. All brought-out item dimensions must be cross-verified on site.",
            "3. Valve handle orientation shall be decided at site for ease of operation.",
            "4. Support spacing per project pipe support standard.",
        )):
            pdf.text(x + 2.0, y + 6.5 + ni * 3.0, ntxt)

        # Center-right process box + right pipeline title block
        bx = x + w * 0.44
        bw = w * 0.56
        pdf.rect(bx, y + 3.0, bw, h - 3.0)
        mid_x = bx + bw * 0.36
        pdf.line(mid_x, y + 3.0, mid_x, y + h)

        # Left sub-grid (FLUID CODE / TEMP / PRESS)
        pdf.set_font("Helvetica", size=4.6)
        meta_rows = [
            ("FLUID CODE", "PRO", "NON DESTR. TEST", "10% RT"),
            ("NOM. OPERATING TEMP", "220 F", "P&ID NUMBER", f"{rng.randint(1000, 9999)}"),
            ("TS (DESIGN TEMP)", "290 F", "PIPING SPEC.", "150S1"),
            ("PS (DESIGN PRESS)", "150 PSI", "INSULATION SPEC.", "1.5C"),
        ]
        mrh = (h - 3.0) / len(meta_rows)
        for mi, (k1, v1, k2, v2) in enumerate(meta_rows):
            my = y + 3.0 + mi * mrh
            if mi > 0:
                pdf.line(bx, my, mid_x, my)
            pdf.text(bx + 1.0, my + mrh * 0.68, f"{k1}: {v1}")
            pdf.text(bx + (mid_x - bx) * 0.52, my + mrh * 0.68, f"{k2}: {v2}")

        # Right sub-block: PROJECT + big PIPELINENUMBER
        rx_title = mid_x
        rw_title = bx + bw - mid_x
        split_y = y + 3.0 + (h - 3.0) * 0.42
        pdf.line(rx_title, split_y, bx + bw, split_y)
        pdf.set_font("Helvetica", size=4.6)
        pdf.text(rx_title + 2.0, y + 6.0, "PROJECT:")
        pdf.set_font("Helvetica", style="B", size=8.5)
        pdf.text(rx_title + 2.0, y + 11.5, _fit(pdf, options.project or "SYNTHETIC PROCESS UNIT", rw_title - 26.0))
        pdf.set_font("Helvetica", size=4.6)
        pdf.text(rx_title + 2.0, split_y + 3.2, "PIPELINENUMBER:")
        pdf.set_font("Helvetica", style="B", size=9.5)
        pdf.text(rx_title + 4.0, split_y + 10.5, _fit(pdf, pipe_ref, rw_title - 8.0))
        pdf.set_font("Helvetica", size=4.8)
        pdf.text(rx_title + 2.0, y + h - 1.8, f"SCALE: N.T.S.   DRAWN: {printed_date}   SHEET: 1 / 1   REV: {rev_str}")
        return


# ---------------------------------------------------------------------------
# Weld Mark Style Variants
# ---------------------------------------------------------------------------

def draw_styled_weld_symbol(
    canvas: Any,
    style: str,
    proj: Any,
    weld: Any,
    dot: tuple[float, float],
    along: tuple[float, float] | None,
    across: tuple[float, float] | None,
) -> bool:
    """Draw a non-default weld mark style. Returns True if handled, False for default."""
    if style == "default":
        return False
    pdf = canvas.pdf
    pdf.set_draw_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)

    if style == "small_dot":
        if weld.joint == "SW" and across is not None:
            # Tiny ISOGEN-style socket tick + micro dot
            p1 = (dot[0] - across[0] * 0.85, dot[1] - across[1] * 0.85)
            p2 = (dot[0] + across[0] * 0.85, dot[1] + across[1] * 0.85)
            canvas.line(p1, p2, width=0.35, record=False)
            canvas.dot(dot, r=0.42)
        else:
            canvas.dot(dot, r=0.48)
        return True

    if style == "tick":
        ax = across if across is not None else (0.0, 1.0)
        half = 1.05 if weld.joint == "SW" else 0.9
        p1 = (dot[0] - ax[0] * half, dot[1] - ax[1] * half)
        p2 = (dot[0] + ax[0] * half, dot[1] + ax[1] * half)
        canvas.line(p1, p2, width=0.4, record=False)
        return True

    if style == "square":
        s = 0.75
        pdf.set_line_width(0.32)
        pdf.rect(dot[0] - s, dot[1] - s, 2 * s, 2 * s)
        return True

    return False


# ---------------------------------------------------------------------------
# Optional Realistic CAD Clutter & Redlines (Collision-Aware Around Welds)
# ---------------------------------------------------------------------------

def _far_from_welds(pt: tuple[float, float], weld_dots: list[tuple[float, float]], min_d: float = 12.0) -> bool:
    for wx, wy in weld_dots:
        if math.hypot(pt[0] - wx, pt[1] - wy) < min_d:
            return False
    return True


def draw_cad_clutter(
    canvas: Any,
    theme: str,
    draw_region: tuple[float, float, float, float],
    anchors: dict[int, tuple[float, float]],
    weld_dots: list[tuple[float, float]],
    welds: list[Any],
    seed_text: str,
) -> None:
    """Add realistic non-weld piping CAD annotations (hanger tags, CONT. ON notes, FW labels, rev triangles)."""
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:{theme}:clutter")
    rx, ry, rw, rh = draw_region
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)

    # 1) Small "FW" text right next to field welds (common on real refinery isos)
    pdf.set_font("Helvetica", size=4.8)
    for w, dot in zip(welds, weld_dots):
        if str(getattr(w, "label", "")).upper() in ("FW", "FFW"):
            pdf.text(dot[0] + 2.2, dot[1] - 1.8, "FW")

    # 2) 2-4 pipe support / hanger callout boxes pointing to non-weld pipe anchors
    cand_anchors = [pt for pt in anchors.values() if _far_from_welds(pt, weld_dots, min_d=9.0)]
    rng.shuffle(cand_anchors)
    n_supports = min(len(cand_anchors), rng.randint(2, 4))
    placed_boxes: list[tuple[float, float, float, float]] = []

    for i in range(n_supports):
        ax, ay = cand_anchors[i]
        dx = rng.choice([-1, 1]) * rng.uniform(16.0, 28.0)
        dy = rng.choice([-1, 1]) * rng.uniform(10.0, 20.0)
        if theme == "euro_grid":
            tag = f"51-{rng.randint(5100, 5199)}-HANGER-{i + 1:02d}-{rng.choice(['GS', 'SS', 'AS'])}"
            bw, bh = 32.0, 4.4
        else:
            tag = f"S{rng.randint(2, 9)} / 5U8G-{rng.choice(['2', '3', '4', '6'])}\""
            bw, bh = 20.0, 4.4
        bx = max(rx + 3.0, min(rx + rw - bw - 3.0, ax + dx - bw / 2.0))
        by = max(ry + 3.0, min(ry + rh - bh - 3.0, ay + dy - bh / 2.0))
        if not _far_from_welds((bx + bw / 2.0, by + bh / 2.0), weld_dots, min_d=14.0):
            continue
        if any(not (bx + bw + 2 < ox or ox + ow + 2 < bx or by + bh + 2 < oy or oy + oh + 2 < by)
               for ox, oy, ow, oh in placed_boxes):
            continue
        placed_boxes.append((bx, by, bw, bh))
        pdf.set_line_width(0.25)
        pdf.line(ax, ay, bx + bw / 2.0, by + bh / 2.0)
        pdf.set_fill_color(255, 255, 255)
        pdf.rect(bx, by, bw, bh, style="DF")
        pdf.set_font("Helvetica", size=4.7)
        tw = pdf.get_string_width(tag)
        pdf.text(bx + max(1.0, (bw - tw) / 2.0), by + 3.0, _fit(pdf, tag, bw - 2.0))

    # 3) 1-2 continuation text blocks near edges of drawing region (avoiding welds)
    cont_spots = [
        (rx + 6.0, ry + rh * 0.25),
        (rx + rw - 42.0, ry + rh * 0.72),
        (rx + 8.0, ry + rh * 0.78),
    ]
    rng.shuffle(cont_spots)
    for cx, cy in cont_spots[:rng.randint(1, 2)]:
        if not _far_from_welds((cx + 15.0, cy + 6.0), weld_dots, min_d=20.0):
            continue
        pdf.set_font("Courier" if theme == "isogen" else "Helvetica", size=4.8)
        lines = [
            "CONT. ON ISO",
            f'LINE: {rng.choice(["2", "3", "4", "6"])}"-A2-{rng.randint(10, 99)}-{rng.randint(1000, 9999)}',
            f"N {rng.randint(100, 499)}'-{rng.randint(0, 11)}\"  E {rng.randint(100, 499)}'-{rng.randint(0, 11)}\"",
            f"EL. +{rng.randint(100, 620)}'-{rng.randint(1, 11)} {rng.choice(['1/4', '1/2', '3/16'])}\"",
        ]
        for li, ltxt in enumerate(lines):
            pdf.text(cx, cy + li * 2.7, ltxt)

    # 4) Revision triangle badge (common on refinery rev-1/rev-2 drawings)
    if theme in ("isogen", "refinery_ta"):
        tx, ty = rx + rw * rng.uniform(0.18, 0.78), ry + rh * rng.uniform(0.15, 0.80)
        if _far_from_welds((tx, ty), weld_dots, min_d=14.0):
            r = 3.2
            pdf.set_line_width(0.35)
            pdf.line(tx, ty - r, tx - r, ty + r * 0.8)
            pdf.line(tx - r, ty + r * 0.8, tx + r, ty + r * 0.8)
            pdf.line(tx + r, ty + r * 0.8, tx, ty - r)
            pdf.set_font("Helvetica", size=5.0)
            pdf.text(tx - 0.9, ty + 1.8, str(rng.randint(1, 3)))


def draw_cad_redlines(
    canvas: Any,
    draw_region: tuple[float, float, float, float],
    weld_dots: list[tuple[float, float]],
    seed_text: str,
) -> None:
    """Draw 1-2 realistic red/yellow engineering RFI redline callouts cleanly away from welds."""
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:redlines")
    rx, ry, rw, rh = draw_region

    # Top-left MECH REDLINE header stamp (cleanly above outer border like real T/A exports)
    pdf.set_text_color(195, 25, 25)
    pdf.set_font("Courier", style="B", size=5.5)
    pdf.text(rx, max(3.5, ry - 5.2), f"MECH REDLINE by: ENG-{rng.randint(10, 99)}   date: 2026-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}")

    # Pick a clear spot in upper-right or lower-right of draw_region for yellow/red RFI box
    bw, bh = 44.0, 12.0
    candidates = [
        (rx + rw - bw - 6.0, ry + 10.0),
        (rx + rw - bw - 6.0, ry + rh - bh - 10.0),
        (rx + 10.0, ry + rh - bh - 10.0),
    ]
    rng.shuffle(candidates)
    for bx, by in candidates:
        if _far_from_welds((bx + bw / 2.0, by + bh / 2.0), weld_dots, min_d=24.0):
            pdf.set_draw_color(210, 20, 20)
            pdf.set_fill_color(255, 245, 130)
            pdf.set_line_width(0.6)
            pdf.rect(bx, by, bw, bh, style="DF")
            pdf.set_text_color(185, 15, 15)
            pdf.set_font("Helvetica", style="B", size=5.8)
            msg = rng.choice([
                "STD WALL FITTING IS ACCEPTABLE",
                "FIELD VERIFY TIE-IN ELEVATION",
                "REVISED PER RFI-004 (NO PWHT)",
            ])
            pdf.text(bx + 2.0, by + 4.8, msg)
            pdf.text(bx + 2.0, by + 9.2, f"REF: E09YC0{rng.randint(100,999)}-RFI-00{rng.randint(1,9)}")
            break

    # Restore black ink
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)

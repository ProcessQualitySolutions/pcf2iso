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

SHEET_THEMES: tuple[str, ...] = (
    "classic", "isogen", "refinery_ta", "euro_grid",
    "simplified_redliner", "hand_drawn_grid",
)
WELD_MARK_STYLES: tuple[str, ...] = ("default", "small_dot", "tick", "square", "x_mark")
BOM_SIDES: tuple[str, ...] = ("right", "left")
INK_COLORS: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "red": (205, 20, 20),
    "crimson": (165, 18, 35),
}


def ink_rgb(ink_color: str) -> tuple[int, int, int]:
    return INK_COLORS.get(str(ink_color or "black").lower(), (0, 0, 0))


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
    bom_side: str = "right",
) -> tuple[float, float, float, tuple[float, float, float, float], float]:
    """Return ``(border, bom_w, title_h, draw_region, bom_x)`` for the requested theme."""
    if theme == "hand_drawn_grid":
        border = 4.0
        pad_hdr_w = page_w * 0.11  # right vertical pad header strip
        left_margin_notes = page_w * 0.14  # left margin handwritten takeoff
        title_h = 0.0
        draw_region = (
            border + left_margin_notes,
            border + 6.0,
            page_w - 2 * border - pad_hdr_w - left_margin_notes - 4.0,
            page_h - 2 * border - 12.0,
        )
        return border, pad_hdr_w, title_h, draw_region, page_w - border - pad_hdr_w

    if theme == "simplified_redliner":
        border = 6.0
        bom_w = page_w * 0.27 if show_bom else 0.0
        title_h = page_h * 0.15
        if bom_side == "left" and bom_w > 0:
            bom_x = border + 2.0
            draw_x = border + bom_w + 4.0
        else:
            bom_x = page_w - border - bom_w
            draw_x = border + 3.0
        draw_region = (
            draw_x,
            border + 3.0,
            page_w - 2 * border - bom_w - 6.0,
            page_h - 2 * border - title_h - 6.0,
        )
        return border, bom_w, title_h, draw_region, bom_x

    if theme == "euro_grid":
        border = 11.0  # room for A-H / 1-12 alphanumeric grid margin
        bom_w = page_w * 0.30 if show_bom else page_w * 0.24
        title_h = page_h * 0.14
        if bom_side == "left":
            bom_x = border + 1.0
            draw_x = border + bom_w + 3.5
        else:
            bom_x = page_w - border - bom_w
            draw_x = border + 2.5
        draw_region = (
            draw_x,
            border + 2.5,
            page_w - 2 * border - bom_w - 5.0,
            page_h - 2 * border - title_h - 5.0,
        )
        return border, bom_w, title_h, draw_region, bom_x

    if theme == "isogen":
        border = 7.0
        bom_w = page_w * 0.29 if show_bom else 0.0
        title_h = page_h * 0.145
        if bom_side == "left" and bom_w > 0:
            bom_x = border + 2.0
            draw_x = border + bom_w + 4.0
        else:
            bom_x = page_w - border - bom_w
            draw_x = border + 3.0
        draw_region = (
            draw_x,
            border + 3.0,
            page_w - 2 * border - bom_w - 6.0,
            page_h - 2 * border - title_h - 8.0,
        )
        return border, bom_w, title_h, draw_region, bom_x

    if theme == "refinery_ta":
        border = 7.0
        bom_w = page_w * 0.31 if show_bom else 0.0
        title_h = page_h * 0.15
        if bom_side == "left" and bom_w > 0:
            bom_x = border + 2.0
            draw_x = border + bom_w + 4.0
        else:
            bom_x = page_w - border - bom_w
            draw_x = border + 3.0
        draw_region = (
            draw_x,
            border + 3.0,
            page_w - 2 * border - bom_w - 6.0,
            page_h - 2 * border - title_h - 6.0,
        )
        return border, bom_w, title_h, draw_region, bom_x

    # classic (unchanged pcf2iso defaults)
    border = 6.0
    bom_w = page_w * 0.24 if show_bom else 0.0
    title_h = page_h * 0.16
    if bom_side == "left" and bom_w > 0:
        bom_x = border + 1.0
        draw_x = border + bom_w + 3.0
    else:
        bom_x = page_w - border - bom_w
        draw_x = border + 2.0
    draw_region = (
        draw_x,
        border + 2.0,
        page_w - 2 * border - bom_w - 4.0,
        page_h - 2 * border - title_h - 4.0,
    )
    return border, bom_w, title_h, draw_region, bom_x


def draw_cyan_iso_pad_background(canvas: Any, page_w: float, page_h: float) -> None:
    """Draw a full-page light-cyan 30/60/90 deg isometric sketching pad grid."""
    pdf = canvas.pdf
    step = 8.0
    cos30 = math.cos(math.radians(30.0))
    sin30 = math.sin(math.radians(30.0))
    with pdf.local_context():
        pdf.set_draw_color(178, 224, 238)
        pdf.set_line_width(0.14)
        x = step
        while x < page_w - 24.0:
            pdf.line(x, 4.0, x, page_h - 4.0)
            x += step
        dx = page_w * 1.4
        dy = dx * (sin30 / cos30)
        y = -dy
        while y < page_h + dy:
            pdf.line(0.0, y, min(page_w - 24.0, dx), y + dy * (min(page_w - 24.0, dx) / dx))
            pdf.line(0.0, y, min(page_w - 24.0, dx), y - dy * (min(page_w - 24.0, dx) / dx))
            y += step * 1.1547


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

    if theme == "hand_drawn_grid":
        pdf.set_draw_color(120, 140, 150)
        pdf.set_line_width(0.35)
        pdf.line(page_w - 42.0, 6.0, page_w - 42.0, page_h - 6.0)
        pdf.set_draw_color(0, 0, 0)
        return

    if theme == "simplified_redliner":
        pdf.set_line_width(0.8)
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

    if theme == "hand_drawn_grid":
        sx, sy = at[0], at[1] + 4.0
        ex, ey = sx + dx * 9.0, sy + dy * 9.0
        pdf.set_line_width(0.55)
        pdf.line(sx, sy, ex, ey)
        pdf.set_font("Helvetica", style="BI", size=11.0)
        pdf.text(ex + dx * 2.5 - 2.0, ey + dy * 2.5 + 2.0, "N")
        return

    if theme == "simplified_redliner":
        sx, sy = at[0] + 2.0, at[1] + 5.0
        ex, ey = sx + dx * 11.0, sy + dy * 11.0
        pdf.set_line_width(0.65)
        pdf.line(sx, sy, ex, ey)
        pdf.set_font("Helvetica", style="BI", size=13.0)
        pdf.text(sx - 6.0, sy + 2.0, "N")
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
    blank_bom: bool = False,
) -> bool:
    """Render theme-authentic BOM panel. Returns True if truncated."""
    pdf = canvas.pdf
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    rng = _rng_for(f"{seed_text}:{theme}:bom")

    def _item_key(r: dict[str, Any]):
        s = str(r.get("item") or "")
        return (0, int(s), s) if s.isdigit() else (1, 0, s)

    rows = [] if blank_bom else sorted(bom_rows.values(), key=_item_key)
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
            if not blank_bom and rng.random() < 0.40:
                field_items = [
                    (next_id, "GASKET - CL 300, 316SS SPW GRAPHITE", nps0, str(rng.choice([4, 6, 8]))),
                    (next_id + 1, "STUD BOLT - A193 GR B7 W/ 2H HEX NUTS", rng.choice(["5/8", "3/4", "7/8"]), str(rng.choice([16, 24, 32]))),
                    (next_id + 2, "PLUG VALVE - CL 300 RF FLANGED, 2-WAY", nps0, str(rng.choice([1, 2]))),
                    (next_id + 3, "PIPE SHOE / GUIDE SUPPORT - CS A36", nps0, str(rng.choice([2, 3]))),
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
            ta_field_rows = [
                ("16", '3/4"', "STUD BOLT - CR-MO (A193 GR B7) W/ HEAVY HEX NUTS"),
                ("2", f'{nps0}"', "GASKET - CL 150, 304 SS, SPW GRAPHITE FILLER"),
            ]
            if not blank_bom and rng.random() < 0.45:
                ta_field_rows = [
                    ("32", '3/4"', "STUD BOLT - CR-MO (A193 GR B7) W/ HEAVY HEX NUTS"),
                    ("4", f'{nps0}"', "GASKET - CL 300, ALLOY 20, SPW PTFE/GRAPHITE"),
                    ("2", f'{nps0}"', "PLUG VALVE - CL 300 RF FLANGED, FURNISHED BY OWNER"),
                    ("1", f'{nps0}"', "MAGNETIC GAGE ASSEMBLY, CL 300 RF, FLANGED"),
                ]
            for idx_f, (fqty, fnd, fdesc) in enumerate(ta_field_rows, start=len(rows) + 1):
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

    elif theme == "simplified_redliner":
        # Compact web-redliner BOM box (sometimes sparse/empty just like real redliner exports!)
        cursor = y + 2.0
        pdf.set_line_width(0.45)
        pdf.rect(x, cursor, w, 5.5)
        pdf.set_font("Helvetica", style="B", size=7.2)
        pdf.text(x + 2.5, cursor + 3.9, "BOM")
        cursor += 5.5
        pdf.set_line_width(0.3)
        hdr_h = 4.2
        pdf.rect(x, cursor, w, hdr_h)
        pdf.set_font("Helvetica", style="B", size=5.0)
        c1, c2, c3, c4 = x + 1.5, x + 10.0, x + w - 24.0, x + w - 10.0
        pdf.text(c1, cursor + 3.0, "No.")
        pdf.text(c2, cursor + 3.0, "DESCRIPTION")
        pdf.text(c3, cursor + 3.0, "NPS")
        pdf.text(c4, cursor + 3.0, "QTY")
        cursor += hdr_h

        is_blank = blank_bom or (rng.random() < 0.35)
        if is_blank:
            pdf.rect(x, cursor, w, 12.0)
            pdf.set_font("Helvetica", size=5.0)
            pdf.text(c1, cursor + 4.0, "1")
        else:
            row_h = 4.0
            pdf.set_font("Helvetica", size=4.9)
            for r in rows[:14]:
                if cursor + row_h > y + h - 8.0:
                    break
                qty = format_feet_inches(r["length_in"]) if r["class"] == "PIPE" else str(r["qty"])
                pdf.rect(x, cursor, w, row_h)
                pdf.text(c1, cursor + 2.9, str(r["item"])[:4])
                pdf.text(c2, cursor + 2.9, _fit(pdf, r["description"].upper(), c3 - c2 - 2.0))
                pdf.text(c3, cursor + 2.9, str(r["nps"])[:6])
                pdf.text(c4, cursor + 2.9, qty[:8])
                cursor += row_h

    elif theme == "hand_drawn_grid":
        pdf.set_draw_color(90, 105, 115)
        pdf.set_text_color(70, 80, 90)
        pdf.set_font("Helvetica", size=6.2)
        hx = x + 4.0
        for fi, field_lbl in enumerate(("PROJECT", "PREPARED BY", "JOB", "SHEET         OF", "DATE")):
            fy = y + 10.0 + fi * 14.0
            pdf.text(hx, fy, field_lbl)
            pdf.line(hx, fy + 4.0, x + w - 4.0, fy + 4.0)
        pdf.set_font("Helvetica", style="B", size=9.0)
        pdf.text(hx, y + h * 0.55, "ISOMETRIC")
        pdf.text(hx, y + h * 0.55 + 5.0, "SKETCH PAD")
        pdf.set_text_color(35, 35, 40)
        pdf.set_font("Courier", style="BI", size=7.2)
        ly = y + 22.0
        for r in rows[:6]:
            qtxt = f"({r['qty']})" if r["class"] != "PIPE" else format_feet_inches(r["length_in"])
            pdf.text(8.0, ly, _fit(pdf, f"{qtxt} {r['nps']}\" {r['description']}", 48.0))
            ly += 7.5
        fw_cnt = sum(1 for ww in welds if str(getattr(ww, "label", "")).upper() in ("FW", "FFW"))
        if fw_cnt:
            pdf.text(8.0, ly + 4.0, f"({fw_cnt}) FW")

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

    if theme == "hand_drawn_grid":
        return

    if theme == "simplified_redliner":
        pdf.set_line_width(0.6)
        pdf.rect(x, y, w, h)
        stripe_h = 5.0
        r, g, b = ink_rgb(getattr(options, "ink_color", "red"))
        pdf.set_fill_color(r, g, b)
        pdf.rect(x, y, w, stripe_h, style="F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", style="B", size=6.2)
        pdf.text(x + 2.5, y + 3.6, "DRAWING INFO")
        pdf.text(x + w * 0.42, y + 3.6, f"JOB: {options.project or 'SYNTH-JOB'}")
        pdf.text(x + w * 0.78, y + 3.6, f"DATE: {printed_date}")

        pdf.set_text_color(r, g, b)
        pdf.set_draw_color(r, g, b)
        body_y = y + stripe_h
        c1 = x + w * 0.28
        c2 = x + w * 0.56
        c3 = x + w * 0.80
        pdf.set_line_width(0.3)
        for cx in (c1, c2, c3):
            pdf.line(cx, body_y, cx, y + h)
        pdf.set_font("Helvetica", size=5.0)
        for ni in range(1, 5):
            pdf.text(x + 2.0, body_y + ni * 4.5, f"NOTE {ni}:")
        pdf.text(c1 + 2.0, body_y + 4.5, f"PACKAGE: {options.project or 'PKG-01'}")
        pdf.text(c1 + 2.0, body_y + 9.5, f"SPEC: {rng.choice(['CS150', 'CS300', 'SS150', 'CS1'])}")
        pdf.text(c1 + 2.0, body_y + 14.5, "PWHT: NOT REQUIRED")
        pdf.text(c2 + 2.0, body_y + 4.5, "RT: 5% BW   MT: 0%   PT: 0%")
        pdf.text(c2 + 2.0, body_y + 9.5, "NDE COMMENTS: PER PROJECT SPEC")
        pdf.text(c3 + 2.0, body_y + 5.0, f"LINE: {_fit(pdf, pipe_ref, w * 0.18)}")
        pdf.text(c3 + 2.0, body_y + 11.0, f"SHT: 1   REV: {rev_str}")
        return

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
    *,
    ink: tuple[int, int, int] = (0, 0, 0),
) -> bool:
    """Draw a non-default weld mark style. Returns True if handled, False for default."""
    if style == "default":
        return False
    pdf = canvas.pdf
    pdf.set_draw_color(*ink)
    pdf.set_fill_color(*ink)

    if style == "small_dot":
        if weld.joint == "SW" and across is not None:
            # Tiny ISOGEN-style socket tick + micro dot
            p1 = (dot[0] - across[0] * 0.95, dot[1] - across[1] * 0.95)
            p2 = (dot[0] + across[0] * 0.95, dot[1] + across[1] * 0.95)
            canvas.line(p1, p2, width=0.40, record=False)
            canvas.dot(dot, r=0.44)
        else:
            canvas.dot(dot, r=0.52)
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

    if style == "x_mark":
        s = 1.15
        pdf.set_line_width(0.42)
        pdf.line(dot[0] - s, dot[1] - s, dot[0] + s, dot[1] + s)
        pdf.line(dot[0] - s, dot[1] + s, dot[0] + s, dot[1] - s)
        return True

    return False


# ---------------------------------------------------------------------------
# Non-Weld Pipe Support / Hanger Clamp Symbols ON Straight Runs
# ---------------------------------------------------------------------------

def draw_pipe_support_symbols(
    canvas: Any,
    theme: str,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
) -> None:
    """Draw 2-5 realistic NON-WELD pipe-support symbols directly on straight pipe runs.

    Covers all four real industrial support classes so specialist models learn
    to reject every one of them:
      - ``SS``  Sliding shoe (inverted V-triangle under pipe + tag box)
      - ``GS``  Guided support (shoe + twin perpendicular guide bars straddling pipe + SST/GS box + [4] BOM square)
      - ``AS``  Anchor (bold cross-ticks straddling pipe + AS box)
      - ``HGR`` Clevis / spring hanger (clamp bar + vertical rod + ring + tag)
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:{theme}:supports")
    rx, ry, rw, rh = draw_region
    candidates: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []

    for comp, _ref in comps:
        if str(getattr(comp, "type", "")).upper() != "PIPE":
            continue
        pts = comp.all_points()
        if len(pts) < 2:
            continue
        p0 = proj.page(pts[0].xyz)
        p1 = proj.page(pts[-1].xyz)
        seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if seg_len < 18.0:
            continue
        ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
        for frac in (0.30, 0.50, 0.70):
            mx = p0[0] + (p1[0] - p0[0]) * frac
            my = p0[1] + (p1[1] - p0[1]) * frac
            if _far_from_welds((mx, my), weld_dots, min_d=9.5):
                candidates.append(((mx, my), (ux, uy), (-uy, ux)))

    if not candidates:
        return
    rng.shuffle(candidates)
    chosen: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    for cand in candidates:
        if all(math.hypot(cand[0][0] - c[0][0], cand[0][1] - c[0][1]) >= 14.0 for c in chosen):
            chosen.append(cand)
        if len(chosen) >= rng.randint(2, 5):
            break

    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    kinds = ["GS", "SS", "GS", "HGR", "AS"]
    rng.shuffle(kinds)
    for idx, ((mx, my), (ux, uy), (px, py)) in enumerate(chosen, start=1):
        kind = kinds[(idx - 1) % len(kinds)]
        pdf.set_line_width(0.32)
        if kind == "GS":
            # Guided pipe shoe: V-shoe below + twin perpendicular guide bars straddling pipe + vertical stem
            pdf.line(mx, my, mx - ux * 1.4, my + 2.8)
            pdf.line(mx, my, mx + ux * 1.4, my + 2.8)
            pdf.line(mx - 2.0, my + 2.8, mx + 2.0, my + 2.8)
            for off in (-1.1, 1.1):
                cx, cy = mx + ux * off, my + uy * off
                pdf.line(cx - px * 2.1, cy - py * 2.1, cx + px * 2.1, cy + py * 2.1)
            pdf.line(mx, my - 2.2, mx, my + 3.4)
        elif kind == "SS":
            # Sliding shoe: clean inverted V-triangle + horizontal base bar under pipe
            pdf.line(mx, my, mx - 1.7, my + 3.0)
            pdf.line(mx, my, mx + 1.7, my + 3.0)
            pdf.line(mx - 2.2, my + 3.0, mx + 2.2, my + 3.0)
        elif kind == "AS":
            # Anchor: bold double X/cross ticks straddling pipe
            pdf.set_line_width(0.42)
            for off in (-0.9, 0.9):
                cx, cy = mx + ux * off, my + uy * off
                pdf.line(cx - px * 2.2, cy - py * 2.2, cx + px * 2.2, cy + py * 2.2)
            pdf.line(mx - 1.8, my - 1.8, mx + 1.8, my + 1.8)
            pdf.line(mx - 1.8, my + 1.8, mx + 1.8, my - 1.8)
        else:
            # Clevis / spring hanger: clamp + vertical rod + loop
            tx, ty = mx, my - 4.8
            pdf.line(mx - px * 1.6, my - py * 1.6, mx + px * 1.6, my + py * 1.6)
            pdf.line(mx, my, tx, ty)
            pdf.ellipse(tx - 1.0, ty - 2.0, 2.0, 2.0)

        # Adjacent BOM item square (e.g. [4] or [3]) just off the support
        bx = max(rx + 2.0, min(rx + rw - 8.0, mx - ux * 3.5 + px * 4.5 - 2.0))
        by = max(ry + 2.0, min(ry + rh - 6.0, my - uy * 3.5 + py * 4.5 - 1.8))
        if _far_from_welds((bx, by), weld_dots, min_d=8.5):
            pdf.set_line_width(0.24)
            pdf.line(mx, my, bx + 2.0, by + 1.8)
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(bx, by, 4.0, 3.4, style="DF")
            pdf.set_font("Helvetica", size=4.5)
            lbl = str(rng.choice(["3", "4", "5", "S4"]))
            pdf.text(bx + 0.9, by + 2.5, lbl)

        # Support tag box (e.g., 51-5101-S21-07-GS / SST-079) leadered above or below
        box_w, box_h = 28.0, 6.2
        tag_x = max(rx + 3.0, min(rx + rw - box_w - 3.0, mx + rng.choice([-1, 1]) * 14.0 - box_w / 2.0))
        tag_y = max(ry + 3.0, min(ry + rh - box_h - 3.0, my + (-15.0 if my > ry + rh * 0.3 else 12.0)))
        if _far_from_welds((tag_x + box_w / 2.0, tag_y + box_h / 2.0), weld_dots, min_d=14.0):
            pdf.set_line_width(0.22)
            pdf.line(mx, my, tag_x + box_w / 2.0, tag_y + (box_h if tag_y < my else 0.0))
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(tag_x, tag_y, box_w, box_h, style="DF")
            pdf.set_font("Helvetica", size=4.5)
            ln1 = f"51-{rng.randint(5100, 5199)}-S{rng.randint(10, 29)}-{idx:02d}-{kind}"
            ln2 = f"SST-0{rng.randint(60, 99)}"
            pdf.text(tag_x + 1.5, tag_y + 2.6, ln1)
            pdf.text(tag_x + 7.5, tag_y + 5.2, ln2)


# ---------------------------------------------------------------------------
# Opt-in v4 Non-Weld Realism Layers: Flow Arrows, Insulation, Continuations,
# and Heavy Stacked Dimension Chains
# ---------------------------------------------------------------------------

def draw_insulation_envelope(
    canvas: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    seed_text: str,
) -> None:
    """Draw twin parallel dashed insulation jacket lines straddling straight PIPE runs."""
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:insulation")
    offset_mm = rng.uniform(1.8, 2.6)
    with pdf.local_context():
        pdf.set_draw_color(60, 60, 60)
        pdf.set_line_width(0.18)
        for comp, _ref in comps:
            if str(getattr(comp, "type", "")).upper() != "PIPE":
                continue
            pts = comp.all_points()
            if len(pts) < 2:
                continue
            p0 = proj.page(pts[0].xyz)
            p1 = proj.page(pts[-1].xyz)
            seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if seg_len < 10.0:
                continue
            ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
            px, py = -uy * offset_mm, ux * offset_mm
            # Trim slightly inside endpoints so insulation stops cleanly at fittings/flanges
            trim = min(2.2, seg_len * 0.14)
            a0 = (p0[0] + ux * trim, p0[1] + uy * trim)
            a1 = (p1[0] - ux * trim, p1[1] - uy * trim)
            for sgn in (-1.0, 1.0):
                canvas.dashed(
                    (a0[0] + px * sgn, a0[1] + py * sgn),
                    (a1[0] + px * sgn, a1[1] + py * sgn),
                    width=0.18,
                    dash=2.2,
                    record=False,
                )


def draw_flow_arrows(
    canvas: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    seed_text: str,
) -> None:
    """Draw 1-3 solid-black filled inline flow-direction arrowheads on straight pipe runs.

    Zero ground-truth welds: teaches vision models not to confuse dark inline
    flow arrowheads (or adjacent [1] pipe item tags) with weld dots.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:flow_arrows")
    cands: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    for comp, _ref in comps:
        if str(getattr(comp, "type", "")).upper() != "PIPE":
            continue
        pts = comp.all_points()
        if len(pts) < 2:
            continue
        p0 = proj.page(pts[0].xyz)
        p1 = proj.page(pts[-1].xyz)
        seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if seg_len < 16.0:
            continue
        ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
        for frac in (0.35, 0.50, 0.65):
            mx = p0[0] + (p1[0] - p0[0]) * frac
            my = p0[1] + (p1[1] - p0[1]) * frac
            if _far_from_welds((mx, my), weld_dots, min_d=9.0):
                cands.append(((mx, my), (ux, uy), (-uy, ux)))

    if not cands:
        return
    rng.shuffle(cands)
    picked: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    for c in cands:
        if all(math.hypot(c[0][0] - p[0][0], c[0][1] - p[0][1]) >= 16.0 for p in picked):
            picked.append(c)
        if len(picked) >= rng.randint(1, 3):
            break

    pdf.set_draw_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    for (mx, my), (ux, uy), (px, py) in picked:
        sgn = rng.choice((-1.0, 1.0))
        dx, dy = ux * sgn, uy * sgn
        # Mix standard and slim/compact filled flow arrowheads (matching real European/SmartPlant arrows)
        slim = rng.random() < 0.55
        tip_len = rng.uniform(1.15, 1.55) if slim else rng.uniform(1.6, 2.0)
        base_len = rng.uniform(0.95, 1.35) if slim else rng.uniform(1.4, 1.8)
        w_half = rng.uniform(0.62, 0.85) if slim else rng.uniform(0.95, 1.15)
        tip = (mx + dx * tip_len, my + dy * tip_len)
        base = (mx - dx * base_len, my - dy * base_len)
        tri = [
            tip,
            (base[0] + px * w_half, base[1] + py * w_half),
            (base[0] - px * w_half, base[1] - py * w_half),
        ]
        pdf.set_line_width(0.2)
        pdf.polygon(tri, style="DF")
        # Often accompanied by a small [1] pipe item square leadered directly to the arrow base
        if rng.random() < 0.80:
            side = rng.choice((-1.0, 1.0))
            bx, by = mx + px * side * 4.4 - 1.7, my + py * side * 4.4 - 1.5
            if _far_from_welds((bx, by), weld_dots, min_d=8.0):
                pdf.set_line_width(0.18)
                pdf.line(base[0], base[1], bx + 1.7, by + 1.5)
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(bx, by, 3.4, 3.0, style="DF")
                pdf.set_font("Helvetica", size=4.4)
                pdf.text(bx + 1.0, by + 2.2, str(rng.choice(["1", "2"])))
                pdf.set_fill_color(0, 0, 0)


def draw_offset_triangles(
    canvas: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
) -> None:
    """Draw 1-2 solid-edged, diagonally hatched 45-degree rolling-offset triangles alongside pipe runs.

    Zero ground-truth welds: teaches vision models never to place weld pins on the
    off-pipe right-angle corner or hypotenuse ends of a hatched offset triangle.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:offset_tri")
    rx, ry, rw, rh = draw_region
    cands: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []

    for comp, _ref in comps:
        if str(getattr(comp, "type", "")).upper() != "PIPE":
            continue
        pts = comp.all_points()
        if len(pts) < 2:
            continue
        p0 = proj.page(pts[0].xyz)
        p1 = proj.page(pts[-1].xyz)
        seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if seg_len < 22.0:
            continue
        ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
        # Take an inner sub-segment along the pipe as hypotenuse of a hatched offset triangle
        a = (p0[0] + ux * seg_len * 0.28, p0[1] + uy * seg_len * 0.28)
        b = (p0[0] + ux * seg_len * 0.72, p0[1] + uy * seg_len * 0.72)
        cands.append((a, b, (-uy, ux)))

    if not cands:
        return
    rng.shuffle(cands)

    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    drawn = 0
    for a, b, (px, py) in cands:
        if drawn >= 2:
            break
        hyp = math.hypot(b[0] - a[0], b[1] - a[1])
        leg_h = min(14.0, max(7.5, hyp * rng.uniform(0.38, 0.55)))
        mid = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
        side = rng.choice((-1.0, 1.0))
        corner = (mid[0] + px * side * leg_h, mid[1] + py * side * leg_h)
        if not (rx + 6.0 < corner[0] < rx + rw - 6.0 and ry + 6.0 < corner[1] < ry + rh - 6.0):
            corner = (mid[0] - px * side * leg_h, mid[1] - py * side * leg_h)
            if not (rx + 6.0 < corner[0] < rx + rw - 6.0 and ry + 6.0 < corner[1] < ry + rh - 6.0):
                continue
        if not _far_from_welds(corner, weld_dots, min_d=9.0):
            continue

        # Solid-edged right-angle offset triangle
        pdf.set_line_width(0.24)
        pdf.line(a[0], a[1], corner[0], corner[1])
        pdf.line(corner[0], corner[1], b[0], b[1])
        # Diagonal hatch shading inside the triangle (4-6 lines parallel to leg a->corner)
        pdf.set_line_width(0.14)
        n_hatch = rng.randint(4, 6)
        for k in range(1, n_hatch):
            t = k / float(n_hatch)
            h0 = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            h1 = (corner[0] + (b[0] - corner[0]) * t, corner[1] + (b[1] - corner[1]) * t)
            pdf.line(h0[0], h0[1], h1[0], h1[1])
        # Small 45 deg / 30 deg angle note & offset leg dim beside the triangle corner
        pdf.set_font("Helvetica", size=4.6)
        ang = rng.choice(["45°", "45 DEG", "30°"])
        pdf.text(corner[0] + 1.5, corner[1] + 1.5, f"{ang}  {rng.randint(1, 3)}'-{rng.randint(1, 11)}\"")
        drawn += 1


def draw_dashed_continuations(
    canvas: Any,
    doc: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
) -> None:
    """Draw 1-2 realistic dashed continuation stubs + dashed continuation elbows + break squiggles
    at true open spool endpoints with CONT'D ON DWG callouts (ZERO ground-truth welds on dashed side).
    """
    from .geometry import open_ends as _open_ends

    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:continuations")
    rx, ry, rw, rh = draw_region

    candidates: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for comp, end_pt in _open_ends(doc):
        ctype = str(getattr(comp, "type", "")).upper()
        if "CAP" in ctype or "BLIND" in ctype:
            continue
        eps = list(getattr(comp, "end_points", ()) or ())
        if len(eps) < 2:
            continue
        p_open = proj.page(end_pt.xyz)
        other = eps[1] if math.dist(eps[0].xyz, end_pt.xyz) < math.dist(eps[1].xyz, end_pt.xyz) else eps[0]
        p_in = proj.page(other.xyz)
        dx, dy = p_open[0] - p_in[0], p_open[1] - p_in[1]
        d = math.hypot(dx, dy)
        if d < 1e-4:
            continue
        candidates.append((p_open, (dx / d, dy / d)))

    if not candidates:
        return
    rng.shuffle(candidates)

    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    drawn = 0
    for (ex, ey), (ox, oy) in candidates:
        if drawn >= 2:
            break
        stub_len = rng.uniform(7.5, 11.5)
        bend_len = rng.uniform(6.5, 10.5)
        p_bend = (ex + ox * stub_len, ey + oy * stub_len)
        # Turn vertically (down or up) or iso-axis toward sheet interior for the phantom elbow
        b_dir = (0.0, 1.0) if p_bend[1] < ry + rh * 0.72 else (0.0, -1.0)
        if abs(oy) > 0.85:
            b_dir = (math.cos(math.radians(30)) * (1.0 if p_bend[0] < rx + rw * 0.5 else -1.0),
                     math.sin(math.radians(30)))
        p_end = (p_bend[0] + b_dir[0] * bend_len, p_bend[1] + b_dir[1] * bend_len)
        if not (rx + 2.0 < p_end[0] < rx + rw - 2.0 and ry + 2.0 < p_end[1] < ry + rh - 2.0):
            # Try shorter stub if near sheet margin
            p_bend = (ex + ox * 5.5, ey + oy * 5.5)
            p_end = (p_bend[0] + b_dir[0] * 5.5, p_bend[1] + b_dir[1] * 5.5)
            if not (rx + 1.5 < p_end[0] < rx + rw - 1.5 and ry + 1.5 < p_end[1] < ry + rh - 1.5):
                continue
        if not _far_from_welds(p_bend, weld_dots, min_d=6.0):
            continue

        # Dashed phantom continuation stub + dashed continuation elbow (belongs to adjacent sheet!)
        canvas.dashed((ex, ey), p_bend, width=0.32, dash=2.0, record=False)
        canvas.dashed(p_bend, p_end, width=0.32, dash=2.0, record=False)

        # S-curve pipe-break squiggle at end of dashed continuation
        bpx, bpy = -b_dir[1], b_dir[0]
        pdf.set_line_width(0.28)
        s_pts = [
            (p_end[0] - bpx * 3.0, p_end[1] - bpy * 3.0),
            (p_end[0] - bpx * 1.2 + b_dir[0] * 1.1, p_end[1] - bpy * 1.2 + b_dir[1] * 1.1),
            (p_end[0] + bpx * 1.2 - b_dir[0] * 1.1, p_end[1] + bpy * 1.2 - b_dir[1] * 1.1),
            (p_end[0] + bpx * 3.0, p_end[1] + bpy * 3.0),
        ]
        for a, b in zip(s_pts, s_pts[1:]):
            pdf.line(a[0], a[1], b[0], b[1])

        # CONT'D ON / FROM DWG callout block leadered to the continuation seam
        side = -1.0 if ex < rx + rw * 0.5 else 1.0
        tx = max(rx + 4.0, min(rx + rw - 38.0, ex + side * 22.0 - (14.0 if side < 0 else 0.0)))
        ty = max(ry + 8.0, min(ry + rh - 18.0, ey - 10.0))
        if _far_from_welds((tx + 12.0, ty + 4.0), weld_dots, min_d=14.0):
            pdf.set_line_width(0.22)
            pdf.line(ex, ey, tx + (30.0 if side < 0 else 0.0), ty + 4.5)
            pdf.set_font("Helvetica", size=4.6)
            hdr = "CONT'D ON" if drawn == 0 else "CONT'D FROM"
            lines = [
                hdr,
                "DWG",
                f'{rng.choice(["1.5", "2", "4", "6"])}"-150S1-{rng.randint(1000, 9999)}-C-{rng.randint(1, 5)}',
                f"E {rng.randint(1, 99)}'-{rng.randint(1, 11)} {rng.choice(['1/4', '5/16', '1/2'])}\"",
                f"EL +{rng.randint(10, 120)}'-{rng.randint(1, 11)} {rng.choice(['3/16', '7/8', '1/2'])}\"",
            ]
            for li, ltxt in enumerate(lines):
                pdf.text(tx, ty + li * 2.5, ltxt)
        drawn += 1


def draw_stacked_dim_chains(
    canvas: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
) -> None:
    """Draw 1-2 realistic multi-segment stacked dimension chains with dark filled opposed
    arrowheads (▼▲) and crossing witness/extension lines cleanly offset off the active pipe.

    Always rendered in thin black ink (even on red piping) to teach vision models
    never to place welds on offset dimension chains or opposed dimension arrowheads.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:stacked_dims")
    rx, ry, rw, rh = draw_region
    if not weld_dots:
        return

    # Bounding box of active piping
    xs = [p[0] for p in weld_dots]
    ys = [p[1] for p in weld_dots]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    pdf.set_draw_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)

    def _filled_tri(tip: tuple[float, float], back_dir: tuple[float, float]) -> None:
        bx, by = back_dir
        px, py = -by, bx
        base = (tip[0] + bx * 2.3, tip[1] + by * 2.3)
        pdf.polygon(
            [
                tip,
                (base[0] + px * 0.65, base[1] + py * 0.65),
                (base[0] - px * 0.65, base[1] - py * 0.65),
            ],
            style="F",
        )

    # 1) Vertical stacked dimension chain offset right (or left) of the spool
    cx_candidates = [max_x + rng.uniform(16.0, 26.0), min_x - rng.uniform(16.0, 26.0)]
    for cx in cx_candidates:
        if not (rx + 10.0 < cx < rx + rw - 14.0):
            continue
        top_y = max(ry + 12.0, min_y - 4.0)
        bot_y = min(ry + rh - 14.0, max_y + 4.0)
        if bot_y - top_y < 28.0:
            continue
        n_segs = rng.randint(3, 4)
        step = (bot_y - top_y) / n_segs
        ys_chain = [top_y + i * step for i in range(n_segs + 1)]
        if not all(_far_from_welds((cx, yy), weld_dots, min_d=12.0) for yy in ys_chain):
            continue

        pdf.set_line_width(0.20)
        # Main vertical chain line + crossing extension ticks back toward spool
        pdf.line(cx, top_y, cx, bot_y)
        ext_dir = -1.0 if cx > max_x else 1.0
        for yy in ys_chain:
            pdf.line(cx - ext_dir * 3.0, yy, cx + ext_dir * rng.uniform(10.0, 18.0), yy)
        # Opposed dark filled arrowheads at every segment break
        for y0, y1 in zip(ys_chain, ys_chain[1:]):
            _filled_tri((cx, y0), (0.0, 1.0))
            _filled_tri((cx, y1), (0.0, -1.0))
            # Dimension text right beside midpoint
            ym = 0.5 * (y0 + y1)
            pdf.set_font("Helvetica", size=4.8)
            dim_txt = f"{rng.randint(1, 6)}'-{rng.randint(1, 11)} {rng.choice(['1/4', '1/2', '3/8', '7/8'])}\""
            pdf.text(cx + (2.0 if ext_dir < 0 else -14.0), ym + 1.5, dim_txt)
        break

    # 2) Second stacked horizontal / iso-30 dimension chain below or above the spool
    cy_candidates = [max_y + rng.uniform(14.0, 22.0), min_y - rng.uniform(14.0, 22.0)]
    for cy in cy_candidates:
        if not (ry + 12.0 < cy < ry + rh - 12.0):
            continue
        lx0 = max(rx + 12.0, min_x)
        lx1 = min(rx + rw - 14.0, max_x)
        if lx1 - lx0 < 36.0:
            continue
        n_segs = rng.randint(2, 3)
        step = (lx1 - lx0) / n_segs
        xs_chain = [lx0 + i * step for i in range(n_segs + 1)]
        if not all(_far_from_welds((xx, cy), weld_dots, min_d=12.0) for xx in xs_chain):
            continue
        pdf.set_line_width(0.20)
        pdf.line(lx0, cy, lx1, cy)
        ext_y = -1.0 if cy > max_y else 1.0
        for xx in xs_chain:
            pdf.line(xx, cy - ext_y * 2.5, xx, cy + ext_y * rng.uniform(8.0, 14.0))
        for x0, x1 in zip(xs_chain, xs_chain[1:]):
            _filled_tri((x0, cy), (1.0, 0.0))
            _filled_tri((x1, cy), (-1.0, 0.0))
            xm = 0.5 * (x0 + x1)
            pdf.set_font("Helvetica", size=4.8)
            dim_txt = f"{rng.randint(2, 14)}'-{rng.randint(0, 11)}\""
            pdf.text(xm - 4.0, cy - 1.4, dim_txt)
        break


# ---------------------------------------------------------------------------
# Hard-Negative Distractor Layer (2D Structural Detail, Inline Legend, Stamps)
# ---------------------------------------------------------------------------

def draw_hard_distractors(
    canvas: Any,
    draw_region: tuple[float, float, float, float],
    bom_rect: tuple[float, float, float, float] | None,
    weld_dots: list[tuple[float, float]],
    seed_text: str,
) -> None:
    """Draw realistic non-GT distractors: 2D structural detail inset, inline symbol legend,
    translucent yellow highlighter bar, and inked IFC/PE circular stamp.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:distractors")
    rx, ry, rw, rh = draw_region
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)

    leg_w, leg_h = 92.0, 9.5
    lx, ly = rx + 4.0, ry + rh - leg_h - 1.5
    if _far_from_welds((lx + leg_w / 2.0, ly + leg_h / 2.0), weld_dots, min_d=18.0):
        pdf.set_fill_color(255, 255, 255)
        pdf.set_line_width(0.28)
        pdf.rect(lx, ly, leg_w, leg_h, style="DF")
        pdf.set_font("Helvetica", style="B", size=4.8)
        pdf.text(lx + 2.0, ly + 3.4, "SYMBOL LEGEND:")
        pdf.set_fill_color(0, 0, 0)
        pdf.ellipse(lx + 24.0, ly + 5.0, 1.8, 1.8, style="F")
        pdf.set_font("Helvetica", size=4.6)
        pdf.text(lx + 27.0, ly + 6.8, "SHOP BUTT WELD")
        pdf.rect(lx + 50.0, ly + 4.8, 2.0, 2.0)
        pdf.text(lx + 53.2, ly + 6.8, "FIELD / SW")
        pdf.line(lx + 72.0, ly + 4.2, lx + 72.0, ly + 7.4)
        pdf.text(lx + 74.0, ly + 6.8, "FLANGE")

    dw, dh = 46.0, 28.0
    dx, dy = rx + rw - dw - 4.0, ry + rh - dh - 4.0
    if _far_from_welds((dx + dw / 2.0, dy + dh / 2.0), weld_dots, min_d=24.0):
        pdf.set_fill_color(255, 255, 255)
        pdf.set_line_width(0.35)
        pdf.rect(dx, dy, dw, dh, style="DF")
        pdf.set_font("Helvetica", style="B", size=5.2)
        pdf.text(dx + 2.0, dy + 4.0, "DETAIL 1 - PIPE SUPPORT (NTS)")
        pdf.set_line_width(0.45)
        pdf.line(dx + 8.0, dy + 22.0, dx + 38.0, dy + 22.0)
        pdf.rect(dx + 18.0, dy + 10.0, 10.0, 12.0)
        pdf.ellipse(dx + 19.5, dy + 6.0, 7.0, 4.0)
        pdf.set_line_width(0.25)
        pdf.line(dx + 28.0, dy + 21.0, dx + 34.0, dy + 15.0)
        pdf.line(dx + 34.0, dy + 15.0, dx + 43.0, dy + 15.0)
        pdf.line(dx + 36.0, dy + 15.0, dx + 36.0, dy + 13.0)
        pdf.line(dx + 36.0, dy + 13.0, dx + 38.5, dy + 15.0)
        pdf.set_font("Helvetica", size=4.2)
        pdf.text(dx + 34.5, dy + 12.2, '1/4" TYP')

    # Large unboxed 2D orthogonal structural / pipe-support elevation view (AWWT-style distraction)
    if rng.random() < 0.70:
        ew, eh = 74.0, 42.0
        elev_spots = [
            (rx + rw - ew - 6.0, ry + rh - eh - 6.0),
            (rx + 6.0, ry + rh - eh - 14.0),
            (rx + 6.0, ry + 16.0),
        ]
        rng.shuffle(elev_spots)
        for ex, ey in elev_spots:
            # Check center and 4 corners are well clear of real process welds
            check_pts = [
                (ex + ew * 0.5, ey + eh * 0.5),
                (ex + ew * 0.25, ey + eh * 0.25),
                (ex + ew * 0.75, ey + eh * 0.75),
                (ex + ew * 0.25, ey + eh * 0.75),
                (ex + ew * 0.75, ey + eh * 0.25),
            ]
            if not all(_far_from_welds(p, weld_dots, min_d=18.0) for p in check_pts):
                continue
            pdf.set_draw_color(0, 0, 0)
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.32)
            # Optional top structural dimension bar (e.g. 5'-4")
            pdf.line(ex + 8.0, ey + 4.0, ex + ew - 8.0, ey + 4.0)
            pdf.line(ex + 8.0, ey + 2.5, ex + 8.0, ey + 6.0)
            pdf.line(ex + ew - 8.0, ey + 2.5, ex + ew - 8.0, ey + 6.0)
            pdf.set_font("Helvetica", size=4.6)
            pdf.text(ex + ew * 0.44, ey + 3.2, f"{rng.randint(3, 8)}'-{rng.randint(0, 11)}\"")
            # Double-line vertical pipe column (2D orthogonal, NOT process isometric)
            vx = ex + ew * 0.50
            pdf.set_line_width(0.38)
            pdf.rect(vx - 2.2, ey + 7.0, 4.4, 24.0)
            # Horizontal structural steel I-beam / bracket crossing below
            by_beam = ey + 24.0
            pdf.line(ex + 4.0, by_beam, ex + ew - 4.0, by_beam)
            pdf.line(ex + 4.0, by_beam + 1.8, ex + ew - 4.0, by_beam + 1.8)
            pdf.line(ex + 4.0, by_beam + 5.5, ex + ew - 4.0, by_beam + 5.5)
            # Wall-bracket clamp & gusset plate at bottom of vertical column
            pdf.set_fill_color(30, 30, 30)
            pdf.rect(vx - 3.6, by_beam + 5.5, 7.2, 3.2, style="DF")
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.24)
            # Structural fillet-weld symbol (TYP 2  1/4") pointing at steel bracket
            pdf.line(vx + 3.6, by_beam + 7.0, vx + 12.0, by_beam + 11.5)
            pdf.line(vx + 12.0, by_beam + 11.5, vx + 26.0, by_beam + 11.5)
            pdf.line(vx + 17.0, by_beam + 11.5, vx + 17.0, by_beam + 9.2)
            pdf.line(vx + 17.0, by_beam + 9.2, vx + 19.6, by_beam + 11.5)
            pdf.set_font("Helvetica", size=4.4)
            pdf.text(vx + 11.0, by_beam + 10.6, 'TYP 2  1/4"')
            pdf.text(ex + 5.0, by_beam - 2.0, f'{rng.choice(["4", "6", "8"])}"-24-P-00{rng.randint(40, 99)}-AAAA2')
            break

    sx, sy = rx + rw - 16.0, ry + 16.0
    if _far_from_welds((sx, sy), weld_dots, min_d=18.0):
        scol = rng.choice([(175, 25, 25), (30, 65, 165)])
        pdf.set_draw_color(*scol)
        pdf.set_text_color(*scol)
        pdf.set_line_width(0.45)
        pdf.ellipse(sx - 9.5, sy - 9.5, 19.0, 19.0)
        pdf.set_line_width(0.2)
        pdf.ellipse(sx - 8.2, sy - 8.2, 16.4, 16.4)
        pdf.set_font("Helvetica", style="B", size=4.4)
        pdf.text(sx - 6.8, sy - 1.5, "ISSUED FOR")
        pdf.text(sx - 7.4, sy + 2.5, "CONSTRUCTION")

    if bom_rect is not None and rng.random() < 0.65:
        bx, by, bw, bh = bom_rect
        hy = by + rng.uniform(16.0, min(55.0, max(18.0, bh - 20.0)))
        with pdf.local_context(fill_opacity=0.28):
            pdf.set_fill_color(255, 240, 60)
            pdf.rect(bx + 1.0, hy, bw - 2.0, 3.6, style="F")

    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)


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

    # 1) Small "FW" text right next to field welds + F10 G11 B12 flange/gasket/bolt tags
    pdf.set_font("Helvetica", size=4.8)
    for w, dot in zip(welds, weld_dots):
        if str(getattr(w, "label", "")).upper() in ("FW", "FFW"):
            pdf.text(dot[0] + 2.2, dot[1] - 1.8, "FW")
    if theme in ("isogen", "refinery_ta") and anchors and rng.random() < 0.65:
        fl_cands = [pt for pt in anchors.values() if _far_from_welds(pt, weld_dots, min_d=6.5)]
        rng.shuffle(fl_cands)
        for ax, ay in fl_cands[:rng.randint(1, 2)]:
            bx = max(rx + 4.0, min(rx + rw - 24.0, ax + rng.choice([-1, 1]) * 14.0))
            by = max(ry + 4.0, min(ry + rh - 8.0, ay + rng.uniform(-7.0, 7.0)))
            if _far_from_welds((bx + 9.0, by + 2.0), weld_dots, min_d=12.0):
                pdf.set_line_width(0.20)
                pdf.line(ax, ay, bx, by + 2.0)
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(bx, by, 18.0, 4.0, style="DF")
                pdf.set_font("Helvetica", size=4.4)
                f_n = rng.randint(4, 12)
                pdf.text(bx + 1.2, by + 2.8, f"F{f_n} G{f_n + 1} B{f_n + 2}")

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

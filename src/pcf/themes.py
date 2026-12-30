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
import os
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
SW_STYLES: tuple[str, ...] = ("classic", "isogen_cup", "ticks", "dotless")
TIEIN_FLANGE_STYLES: tuple[str, ...] = ("default", "thin_bar_dotless", "mustang_bolted", "mustang_cone")
FONT_STYLES: tuple[str, ...] = ("helvetica", "shx_cad", "hand_draft", "condensed")
WELDED_SUPPORT_STYLES: tuple[str, ...] = ("none", "pipe_shoe", "welded_shoe", "trunnion")
BOLTED_SUPPORT_STYLES: tuple[str, ...] = ("none", "bolt_shoe", "ubolt", "clamp", "guide")
WELDED_SUPPORT_BOM_DESCS: dict[str, str] = {
    "pipe_shoe": "PIPE SHOE, CS",
    "welded_shoe": "WELDED PIPE SHOE, CS",
    "trunnion": "TRUNNION SUPPORT, SCH 80 PIPE",
}
BOLTED_SUPPORT_BOM_DESCS: dict[str, str] = {
    "bolt_shoe": "BOLT-ON PIPE SHOE, HDG",
    "ubolt": "U-BOLT GUIDE, CS",
    "clamp": "PIPE CLAMP, 2-BOLT",
    "guide": "SLIDING GUIDE SUPPORT",
}
MIXED_REDLINE_RGB: tuple[int, int, int] = (184, 24, 24)  # #b81818
PIPE_SUPPORT_STYLES: tuple[str, ...] = (
    "twin_bar", "t_shoe", "ubolt_guide", "trunnion", "clevis_hanger",
)
FLOW_ARROW_STYLES: tuple[str, ...] = (
    "tiny_inline", "micro_inline", "bold_inline", "open_chevron", "offset_parallel", "slim_leadered",
)
BOM_SIDES: tuple[str, ...] = ("right", "left")
INK_COLORS: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "red": (205, 20, 20),
    "crimson": (165, 18, 35),
}


def _default_font_dirs() -> tuple[Path, ...]:
    dirs: list[Path] = []
    windir = os.environ.get("WINDIR")
    if windir:
        dirs.append(Path(windir) / "Fonts")
    for p in (
        Path(r"C:\Windows\Fonts"),
        Path("/usr/share/fonts/truetype"),
        Path("/usr/share/fonts"),
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts"),
    ):
        if p not in dirs:
            dirs.append(p)
    return tuple(dirs)


def _find_ttf_file(candidates: tuple[str, ...], dirs: tuple[Path, ...]) -> Path | None:
    """Locate the first existing TTF matching any candidate filename (case-insensitive)."""
    for d in dirs:
        if not d.is_dir():
            continue
        for name in candidates:
            direct = d / name
            if direct.is_file():
                return direct
        # Fallback case-insensitive scan of top-level directory entries
        lower_targets = {n.lower(): n for n in candidates}
        try:
            by_lower = {entry.name.lower(): entry for entry in d.iterdir() if entry.is_file()}
        except OSError:
            continue
        for name in candidates:
            hit = by_lower.get(name.lower())
            if hit is not None:
                return hit
    return None


def configure_pdf_font_style(
    pdf: Any,
    font_style: str,
    *,
    font_dirs: tuple[Path, ...] | None = None,
) -> dict[str, Any]:
    """Configure an fpdf2 ``FPDF`` instance for an opt-in V7 ``--sim-font-style``.

    When ``font_style == "helvetica"``, leaves ``pdf`` 100% untouched so
    default production rendering has zero overhead and zero output delta.
    Otherwise registers the chosen Windows/system TTF once per PDF (or falls
    back cleanly to standard core PDF fonts if TTFs are unavailable, e.g. on
    Linux CI) and maps ``Helvetica`` / ``Courier`` ``set_font`` calls onto it.
    """
    if font_style not in FONT_STYLES:
        raise ValueError(f"font style must be one of {FONT_STYLES}")
    if font_style == "helvetica":
        return {"style": "helvetica", "family": "Helvetica", "used_ttf": False, "ttf_path": None}

    dirs = _default_font_dirs() if font_dirs is None else tuple(font_dirs)

    if font_style == "shx_cad":
        reg = _find_ttf_file(
            ("consola.ttf", "Consola.ttf", "DejaVuSansMono.ttf", "LiberationMono-Regular.ttf"),
            dirs,
        )
        bold = _find_ttf_file(
            ("consolab.ttf", "Consolab.ttf", "DejaVuSansMono-Bold.ttf", "LiberationMono-Bold.ttf"),
            dirs,
        ) or reg
        ital = _find_ttf_file(
            ("consolai.ttf", "Consolai.ttf", "DejaVuSansMono-Oblique.ttf"),
            dirs,
        ) or reg
        bold_ital = _find_ttf_file(
            ("consolaz.ttf", "Consolaz.ttf", "DejaVuSansMono-BoldOblique.ttf"),
            dirs,
        ) or bold or reg
        fallback_family = "Courier"
        fallback_force_italic = False
        size_scale = 0.92
        uppercase = True
    elif font_style == "condensed":
        reg = _find_ttf_file(
            ("ARIALN.TTF", "arialn.ttf", "ArialNarrow.ttf", "LiberationSansNarrow-Regular.ttf"),
            dirs,
        )
        bold = _find_ttf_file(
            ("ARIALNB.TTF", "arialnb.ttf", "ArialNarrow-Bold.ttf", "LiberationSansNarrow-Bold.ttf"),
            dirs,
        ) or reg
        ital = _find_ttf_file(
            ("ARIALNI.TTF", "arialni.ttf", "ArialNarrow-Italic.ttf"),
            dirs,
        ) or reg
        bold_ital = _find_ttf_file(
            ("ARIALNBI.TTF", "arialnbi.ttf", "ArialNarrow-BoldItalic.ttf"),
            dirs,
        ) or bold or reg
        fallback_family = "Helvetica"
        fallback_force_italic = False
        size_scale = 1.0
        uppercase = False
    else:  # hand_draft
        reg = _find_ttf_file(
            ("Inkfree.ttf", "inkfree.ttf", "segoepr.ttf", "Segoepr.ttf"),
            dirs,
        )
        if reg is not None and reg.name.lower().startswith("segoepr"):
            bold = _find_ttf_file(("segoeprb.ttf", "Segoeprb.ttf"), dirs) or reg
        else:
            bold = reg
        ital = reg
        bold_ital = bold
        fallback_family = "Courier"
        fallback_force_italic = True
        size_scale = 0.95
        uppercase = False

    target_family = fallback_family
    used_ttf = False
    if reg is not None:
        custom_family = f"v7_{font_style}"
        try:
            pdf.add_font(custom_family, "", str(reg))
            pdf.add_font(custom_family, "B", str(bold or reg))
            pdf.add_font(custom_family, "I", str(ital or reg))
            pdf.add_font(custom_family, "BI", str(bold_ital or bold or reg))
            target_family = custom_family
            used_ttf = True
        except Exception:
            target_family = fallback_family
            used_ttf = False

    orig_set_font = pdf.set_font
    orig_text = pdf.text
    orig_get_string_width = pdf.get_string_width

    _mapped_families = {"", "helvetica", "courier", "arial"}

    def _clean_text(raw: Any) -> str:
        s = "" if raw is None else str(raw)
        if uppercase:
            s = s.upper()
        if not used_ttf:
            s = (
                s.replace("\u2014", "-")
                .replace("\u2013", "-")
                .replace("\u2026", "...")
                .replace("\u2022", "*")
                .replace("\u25b2", "^")
                .replace("\u25bc", "v")
            )
            s = s.encode("latin-1", "replace").decode("latin-1")
        else:
            # Strip control characters that have no printable glyph in TTFs
            s = "".join(ch if (ord(ch) >= 32 or ch == "\t") else " " for ch in s)
        return s

    def _wrapped_set_font(family=None, style="", size=0):
        fam_key = str(family or "").strip().lower()
        out_fam = target_family if fam_key in _mapped_families else family
        st = str(style or "").upper()
        has_b = "B" in st
        has_i = "I" in st or (not used_ttf and fallback_force_italic)
        has_u = "U" in st
        out_style = ("B" if has_b else "") + ("I" if has_i else "") + ("U" if has_u else "")
        out_size = (size * size_scale) if (size and out_fam == target_family) else size
        return orig_set_font(out_fam, style=out_style, size=out_size)

    def _wrapped_text(x, y, text="", **kwargs):
        if "txt" in kwargs:
            kwargs["txt"] = _clean_text(kwargs["txt"])
            return orig_text(x, y, **kwargs)
        return orig_text(x, y, _clean_text(text), **kwargs)

    def _wrapped_get_string_width(s, *args, **kwargs):
        return orig_get_string_width(_clean_text(s), *args, **kwargs)

    pdf.set_font = _wrapped_set_font
    pdf.text = _wrapped_text
    pdf.get_string_width = _wrapped_get_string_width

    info = {
        "style": font_style,
        "family": target_family,
        "used_ttf": used_ttf,
        "ttf_path": str(reg) if (used_ttf and reg is not None) else None,
        "uppercase": uppercase,
        "size_scale": size_scale,
    }
    pdf._v7_font_info = info
    return info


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


def _split_shop_field_bom_rows(
    rows: list[dict[str, Any]],
    rng: random.Random,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """Deterministically partition real BOM rows across SHOP and FIELD sections.

    Mirrors real refinery / EPC isometrics (Marathon, Fluor, Consumers):
      - ~15% field-erected sheets: ALL welded fittings under FIELD MATERIAL / ERECTION ITEMS
      - ~55% split sheets: ~35-55% of real rows in SHOP and ~45-65% in FIELD
      - ~30% shop-only sheets: all real rows in SHOP (bolts/gaskets/supports in FIELD)

    Every input row appears in EXACTLY one of ``shop_rows`` or ``field_rows``
    (ZERO rows dropped).
    """
    if len(rows) < 3:
        return list(rows), [], "shop_only"
    roll = rng.random()
    if roll < 0.15:
        return [], list(rows), "field_only"
    if roll < 0.70:
        frac = rng.uniform(0.35, 0.55)
        n_shop = max(1, min(len(rows) - 1, round(len(rows) * frac)))
        shop_idx = set(rng.sample(range(len(rows)), n_shop))
        shop_rows = [r for i, r in enumerate(rows) if i in shop_idx]
        field_rows = [r for i, r in enumerate(rows) if i not in shop_idx]
        return shop_rows, field_rows, "split"
    return list(rows), [], "shop_only"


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
    max_num_item = max(
        (int(str(r.get("item"))) for r in rows if str(r.get("item", "")).isdigit()),
        default=len(rows),
    )

    if theme == "isogen":
        # Borderless Courier monospace SHOP MATERIAL + FIELD MATERIAL / ERECTION ITEMS tables
        shop_rows, field_real_rows, split_mode = (
            ([], [], "shop_only") if blank_bom else _split_shop_field_bom_rows(rows, rng)
        )
        field_title = rng.choice(["FIELD MATERIAL", "FIELD MATERIAL", "ERECTION ITEMS"])

        cursor = y + 3.5
        c_pt = x + 1.0
        c_cat = x + 7.5
        c_desc = x + 16.5
        c_sz = x + w - 34.0
        c_code = x + w - 23.0
        c_qty = x + w - 9.5
        max_body_y = y + h - 14.5

        def _isogen_table_hdr(title: str) -> None:
            nonlocal cursor
            pdf.set_font("Courier", style="B", size=6.2)
            tw_t = pdf.get_string_width(title)
            pdf.text(x + w * 0.28, cursor, title)
            pdf.set_line_width(0.2)
            pdf.line(x + w * 0.28, cursor + 0.8, x + w * 0.28 + max(18.0, tw_t), cursor + 0.8)
            cursor += 4.2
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

        def _isogen_section_height(sec_list: list[dict[str, Any]]) -> float:
            if not sec_list:
                return 0.0
            secs = {_classify_bom_section(r) for r in sec_list}
            return len(sec_list) * 3.0 + len(secs) * 4.0

        def _draw_isogen_real_rows(
            sec_list: list[dict[str, Any]], cat_code: str, limit_y: float
        ) -> bool:
            nonlocal cursor
            hit_limit = False
            grouped: dict[str, list[dict[str, Any]]] = {}
            for r in sec_list:
                grouped.setdefault(_classify_bom_section(r), []).append(r)
            for sec in ("PIPE", "FITTINGS", "FLANGES", "VALVES", "GASKETS", "BOLTS"):
                sec_rows = grouped.get(sec)
                if not sec_rows:
                    continue
                if cursor + 5.8 > limit_y:
                    hit_limit = True
                    break
                pdf.set_font("Courier", style="B", size=5.2)
                pdf.text(c_desc, cursor, sec)
                cursor += 2.8
                pdf.set_font("Courier", size=5.0)
                for r in sec_rows:
                    if cursor + 3.0 > limit_y:
                        hit_limit = True
                        break
                    qty = format_feet_inches(r["length_in"]) if r["class"] == "PIPE" else str(r["qty"])
                    icode = f"{rng.randint(510000, 599999)}"
                    pdf.text(c_pt, cursor, str(r["item"])[:4])
                    pdf.text(c_cat, cursor, cat_code)
                    pdf.text(c_desc, cursor, _fit(pdf, r["description"].upper(), c_sz - c_desc - 2.0))
                    pdf.text(c_sz, cursor, str(r["nps"])[:6])
                    pdf.text(c_code, cursor, icode)
                    pdf.text(c_qty, cursor, qty[:8])
                    cursor += 3.0
                cursor += 1.2
            return hit_limit

        # 1) SHOP MATERIAL section (omitted on pure field-erected sheets so FIELD MATERIAL fills the top)
        if split_mode != "field_only":
            _isogen_table_hdr("SHOP MATERIAL")
            reserve_field_h = (
                (15.0 + _isogen_section_height(field_real_rows)) if field_real_rows else 22.0
            )
            shop_limit_y = max(cursor + 12.0, max_body_y - reserve_field_h)
            if _draw_isogen_real_rows(shop_rows, "S01", shop_limit_y):
                truncated = True

        # 2) FIELD MATERIAL / ERECTION ITEMS section (real welded fittings FIRST, then bolts/gaskets/supports)
        if split_mode == "field_only" or field_real_rows or cursor < max_body_y - 18.0:
            if split_mode != "field_only":
                cursor += 2.6
            _isogen_table_hdr(field_title)
            if field_real_rows:
                if _draw_isogen_real_rows(field_real_rows, "FLD", max_body_y):
                    truncated = True

            # Append synthetic field fasteners/gaskets/supports only in remaining room
            next_id = max_num_item + 1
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
            if cursor + 5.5 <= max_body_y:
                if field_real_rows:
                    pdf.set_font("Courier", style="B", size=5.2)
                    pdf.text(c_desc, cursor, "BOLTS / GASKETS / SUPPORTS")
                    cursor += 2.8
                pdf.set_font("Courier", size=4.9)
                for pid, fdesc, fsz, fqty in field_items:
                    if cursor + 3.0 > max_body_y:
                        break
                    pdf.text(c_pt, cursor, str(pid))
                    pdf.text(c_cat, cursor, "FAS")
                    pdf.text(c_desc, cursor, _fit(pdf, fdesc, c_sz - c_desc - 2.0))
                    pdf.text(c_sz, cursor, fsz)
                    pdf.text(c_code, cursor, f"{rng.randint(610000, 699999)}")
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
        # Heavy boxed FABRICATION ITEMS + FIELD MATERIAL / ERECTION ITEMS grid tables
        shop_rows, field_real_rows, split_mode = (
            ([], [], "shop_only") if blank_bom else _split_shop_field_bom_rows(rows, rng)
        )
        field_title = rng.choice(["FIELD MATERIAL", "ERECTION ITEMS", "FIELD ITEMS"])

        cursor = y + 2.0
        col_ws = [w * 0.11, w * 0.12, w * 0.13, w * 0.64]
        col_xs = [x, x + col_ws[0], x + col_ws[0] + col_ws[1], x + col_ws[0] + col_ws[1] + col_ws[2]]
        hdr_h = 4.6
        # Slightly tighten row height on dense BOMs so zero real rows drop
        row_h = 3.8 if len(rows) > 16 else 4.4
        max_table_y = y + h - 27.5

        def _draw_ta_table_header(title: str) -> None:
            nonlocal cursor
            pdf.set_line_width(0.45)
            pdf.rect(x, cursor, w, 5.5)
            pdf.set_font("Helvetica", style="B", size=7.2)
            tw_t = pdf.get_string_width(title)
            pdf.text(x + (w - tw_t) / 2.0, cursor + 3.9, title)
            cursor += 5.5
            pdf.set_line_width(0.3)
            pdf.rect(x, cursor, w, hdr_h)
            pdf.set_font("Helvetica", style="B", size=5.5)
            for cx, htxt in zip(col_xs, ("ID", "QTY", "ND", "DESCRIPTION")):
                pdf.line(cx, cursor, cx, cursor + hdr_h)
                pdf.text(cx + 1.5, cursor + 3.2, htxt)
            cursor += hdr_h

        def _draw_ta_real_rows(row_list: list[dict[str, Any]], limit_y: float) -> bool:
            nonlocal cursor
            hit_limit = False
            pdf.set_font("Helvetica", size=5.1)
            for r in row_list:
                if cursor + row_h > limit_y:
                    hit_limit = True
                    break
                qty = format_feet_inches(r["length_in"]) if r["class"] == "PIPE" else str(r["qty"])
                pdf.rect(x, cursor, w, row_h)
                for cx in col_xs[1:]:
                    pdf.line(cx, cursor, cx, cursor + row_h)
                pdf.text(col_xs[0] + 1.5, cursor + row_h * 0.68, str(r["item"])[:5])
                pdf.text(col_xs[1] + 1.5, cursor + row_h * 0.68, qty[:8])
                pdf.text(col_xs[2] + 1.5, cursor + row_h * 0.68, f'{r["nps"]}"'[:6])
                pdf.text(col_xs[3] + 1.5, cursor + row_h * 0.68, _fit(pdf, r["description"].upper(), col_ws[3] - 3.0))
                cursor += row_h
            return hit_limit

        # 1) FABRICATION ITEMS (omitted on pure field-erected sheets)
        if split_mode != "field_only":
            _draw_ta_table_header("FABRICATION ITEMS")
            reserve_field_h = (
                (15.5 + len(field_real_rows) * row_h) if field_real_rows else 22.0
            )
            shop_limit_y = max(cursor + row_h * 2.0, max_table_y - reserve_field_h)
            if _draw_ta_real_rows(shop_rows, shop_limit_y):
                truncated = True
            cursor += 5.0

        # 2) FIELD MATERIAL / ERECTION ITEMS boxed table (real welded fittings FIRST)
        if split_mode == "field_only" or field_real_rows or cursor + 14.0 < max_table_y:
            _draw_ta_table_header(field_title)
            if field_real_rows:
                if _draw_ta_real_rows(field_real_rows, max_table_y):
                    truncated = True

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
            for idx_f, (fqty, fnd, fdesc) in enumerate(ta_field_rows, start=max_num_item + 1):
                if cursor + row_h > max_table_y:
                    break
                pdf.rect(x, cursor, w, row_h)
                for cx in col_xs[1:]:
                    pdf.line(cx, cursor, cx, cursor + row_h)
                pdf.text(col_xs[0] + 1.5, cursor + row_h * 0.68, str(idx_f))
                pdf.text(col_xs[1] + 1.5, cursor + row_h * 0.68, fqty)
                pdf.text(col_xs[2] + 1.5, cursor + row_h * 0.68, fnd)
                pdf.text(col_xs[3] + 1.5, cursor + row_h * 0.68, _fit(pdf, fdesc, col_ws[3] - 3.0))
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

        is_blank = blank_bom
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
        compact_hand_bom = len(rows) > 7
        pdf.set_font("Courier", style="BI", size=5.8 if compact_hand_bom else 7.2)
        ly = y + (16.0 if compact_hand_bom else 22.0)
        step_y = 5.0 if compact_hand_bom else 7.5
        max_w = 56.0 if compact_hand_bom else 48.0
        for r in rows[:16]:
            if ly > y + h - 14.0:
                truncated = True
                break
            qtxt = f"({r['qty']})" if r["class"] != "PIPE" else format_feet_inches(r["length_in"])
            pdf.text(8.0, ly, _fit(pdf, f"{qtxt} {r['nps']}\" {r['description']}", max_w))
            ly += step_y
        fw_cnt = sum(1 for ww in welds if str(getattr(ww, "label", "")).upper() in ("FW", "FFW"))
        if fw_cnt:
            pdf.text(8.0, ly + 3.0, f"({fw_cnt}) FW")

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


def draw_styled_sw_symbol(
    canvas: Any,
    sw_style: str,
    dot: tuple[float, float],
    along: tuple[float, float],
    across: tuple[float, float],
    *,
    ink: tuple[int, int, int] = (0, 0, 0),
) -> bool:
    """Draw an opt-in V6 socket-weld symbol variant (``--sim-sw-style``).

    Returns True when handled (including ``dotless``), False for ``classic``.
    """
    if sw_style == "classic":
        return False
    if sw_style == "dotless":
        # Clean bare pipe-to-fitting socket transition with NO weld mark/dot.
        return True

    pdf = canvas.pdf
    pdf.set_draw_color(*ink)
    pdf.set_fill_color(*ink)
    al_len = math.hypot(along[0], along[1])
    ux, uy = (along[0] / al_len, along[1] / al_len) if al_len > 1e-6 else (1.0, 0.0)
    ac_len = math.hypot(across[0], across[1])
    ax, ay = (across[0] / ac_len, across[1] / ac_len) if ac_len > 1e-6 else (-uy, ux)

    if sw_style == "isogen_cup":
        # ISOGEN square hub brackets / cup ticks (] [) framing the socket-weld
        # joint cleanly WITHOUT any filled circular butt-weld dot.
        gap_half = 0.40
        spine_half = 1.35
        arm_len = 0.85
        for sgn in (-1.0, 1.0):
            cx = dot[0] + ux * gap_half * sgn
            cy = dot[1] + uy * gap_half * sgn
            s_top = (cx + ax * spine_half, cy + ay * spine_half)
            s_bot = (cx - ax * spine_half, cy - ay * spine_half)
            arm_top = (s_top[0] + ux * arm_len * sgn, s_top[1] + uy * arm_len * sgn)
            arm_bot = (s_bot[0] + ux * arm_len * sgn, s_bot[1] + uy * arm_len * sgn)
            canvas.polyline([arm_top, s_top, s_bot, arm_bot], width=0.38, record=False)
        return True

    if sw_style == "ticks":
        # Small refinery / Marathon-style perpendicular cross-tick / x mark
        # at socket-weld joints WITHOUT any filled dot.
        px, py = -uy, ux
        d1x, d1y = ux + px, uy + py
        d1n = math.hypot(d1x, d1y) or 1.0
        d1x, d1y = d1x / d1n, d1y / d1n
        d2x, d2y = ux - px, uy - py
        d2n = math.hypot(d2x, d2y) or 1.0
        d2x, d2y = d2x / d2n, d2y / d2n
        arm = 1.05
        canvas.line(
            (dot[0] - d1x * arm, dot[1] - d1y * arm),
            (dot[0] + d1x * arm, dot[1] + d1y * arm),
            width=0.38,
            record=False,
        )
        canvas.line(
            (dot[0] - d2x * arm, dot[1] - d2y * arm),
            (dot[0] + d2x * arm, dot[1] + d2y * arm),
            width=0.38,
            record=False,
        )
        return True

    return False


def draw_styled_tiein_flange(
    canvas: Any,
    style: str,
    face: tuple[float, float],
    back: tuple[float, float],
    run: tuple[float, float],
    across: tuple[float, float],
    bar_mm: float,
    *,
    is_open_face: bool = False,
    is_blind: bool = False,
    is_slip_on: bool = False,
) -> bool:
    """Draw opt-in tie-in / bolted flange variants (``--sim-tiein-flange-style``).

    Returns True when handled, False for ``default`` (leaving classic flange
    rendering 100% untouched).

    Styles:
      - ``thin_bar_dotless``: Crisp thin perpendicular double-bars (``||``) with
        a clean gasket gap on open/tie-in faces (and matching thin single bar on
        mated pairs/valves so a bolted pair always forms a clean ``||`` without
        4-bar overlap). Paired with weld-dot suppression on flange neck welds.
      - ``mustang_bolted``: Crisp thin double-bars (``||``) plus short
        perpendicular bolt-stud ticks bridging the outer ends across the gasket
        gap (Mustang / refinery tie-point style).
    """
    if style == "default":
        return False

    span = math.hypot(face[0] - back[0], face[1] - back[1])
    gap = 0.50 if span > 1.5 else 0.0
    bar_w = 0.30 if style == "thin_bar_dotless" else 0.34
    half = (bar_mm * 0.72) * 0.5
    if is_slip_on:
        half *= 1.10

    bar_in = (face[0] - run[0] * gap, face[1] - run[1] * gap)
    if style == "mustang_cone" and not is_blind and span > 0.8:
        # Wood Group Mustang hollow-cone WN flange: crisp triangle from weld apex (back)
        # flaring out to the thin flange bar (matches real Mustang / ISOGEN reducer-flange & valve-flange cones).
        a_in = (bar_in[0] + across[0] * half, bar_in[1] + across[1] * half)
        b_in = (bar_in[0] - across[0] * half, bar_in[1] - across[1] * half)
        canvas.line(back, a_in, width=0.26)
        canvas.line(back, b_in, width=0.26)
    else:
        # Subtle pipe-to-flange-bar neck stroke
        canvas.line(back, bar_in, width=0.45)

    # Clear gasket face knockout first (unrecorded)
    with canvas.pdf.local_context():
        canvas.pdf.set_draw_color(255, 255, 255)
        canvas.line(
            (face[0] + across[0] * half, face[1] + across[1] * half),
            (face[0] - across[0] * half, face[1] - across[1] * half),
            width=max(0.55, gap * 1.15),
            record=False,
        )

    def _draw_bar_at(pt: tuple[float, float], w: float = bar_w) -> tuple[tuple[float, float], tuple[float, float]]:
        a = (pt[0] + across[0] * half, pt[1] + across[1] * half)
        b = (pt[0] - across[0] * half, pt[1] - across[1] * half)
        canvas.line(a, b, width=w)
        return a, b

    _draw_bar_at(bar_in)

    bar_out: tuple[float, float] | None = None
    if is_blind:
        bar_out = (bar_in[0] - run[0] * 0.85, bar_in[1] - run[1] * 0.85)
        _draw_bar_at(bar_out)
    elif is_open_face:
        # Open tie-in / nozzle / continuation face: draw mating flange bar
        # across the gasket gap to form a crisp double-bar (||).
        out_gap = gap if gap > 0.0 else 0.50
        bar_out = (face[0] + run[0] * out_gap, face[1] + run[1] * out_gap)
        _draw_bar_at(bar_out)

    if style == "mustang_bolted" and not is_blind:
        # Short perpendicular bolt-stud ticks bridging across the gasket gap at
        # both ends of the flange bars (|==|) without intruding into valve centers.
        bolt_reach = (gap if gap > 0.0 else 0.50) + 0.55
        tick_frac = 0.78
        for sgn in (-1.0, 1.0):
            mid_b = (face[0] + across[0] * (half * tick_frac * sgn),
                     face[1] + across[1] * (half * tick_frac * sgn))
            p0 = (mid_b[0] - run[0] * bolt_reach, mid_b[1] - run[1] * bolt_reach)
            p1 = (mid_b[0] + run[0] * bolt_reach, mid_b[1] + run[1] * bolt_reach)
            canvas.line(p0, p1, width=0.22, record=False)

    return True


def draw_tiein_flange_annotations(
    canvas: Any,
    style: str,
    doc: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    flange_face_pts: dict[int, tuple[float, float, float]],
    open_flange_ids: set[int],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
) -> None:
    """Draw realistic bolt/gasket callout boxes (``F3 G4 B5`` / ``F10 B13 G14``)
    and nearby ``CONT. ON`` / ``CONN. TO`` / ``TP-##`` tie-in text for
    ``--sim-tiein-flange-style`` (``thin_bar_dotless`` | ``mustang_bolted``).

    Zero phantom welds are added; every callout box center is recorded as an
    ``inline_tag`` distractor.
    """
    if style == "default":
        return

    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:{style}:tiein_flanges")
    rx, ry, rw, rh = draw_region
    existing_labels = list(getattr(canvas, "label_boxes", ()))
    placed_boxes: list[tuple[float, float, float, float]] = []

    def _overlaps(bx: float, by: float, bw: float, bh: float, pad: float = 1.2) -> bool:
        for ox, oy, ow, oh in placed_boxes + existing_labels:
            if not (bx + bw + pad < ox or ox + ow + pad < bx or by + bh + pad < oy or oy + oh + pad < by):
                return True
        return False

    def _place_box(anchor: tuple[float, float], bw: float, bh: float,
                   pref_dir: tuple[float, float]) -> tuple[float, float] | None:
        ox, oy = pref_dir
        px, py = -oy, ox
        candidates = [
            (ox * 13.0 + px * 8.0, oy * 13.0 + py * 8.0),
            (ox * 13.0 - px * 8.0, oy * 13.0 - py * 8.0),
            (px * 14.0, py * 14.0),
            (-px * 14.0, -py * 14.0),
            (ox * 18.0, oy * 18.0),
            (14.0, -13.0), (-14.0, -13.0), (14.0, 13.0), (-14.0, 13.0),
            (22.0, -8.0), (-22.0, -8.0), (22.0, 8.0), (-22.0, 8.0),
        ]
        best: tuple[float, float, float] | None = None
        for dx, dy in candidates:
            tx = max(rx + 2.5, min(rx + rw - bw - 2.5, anchor[0] + dx - bw * 0.5))
            ty = max(ry + 2.5, min(ry + rh - bh - 2.5, anchor[1] + dy - bh * 0.5))
            cx, cy = tx + bw * 0.5, ty + bh * 0.5
            d_w = min((math.hypot(cx - wx, cy - wy) for wx, wy in weld_dots), default=99.0)
            ov = _overlaps(tx, ty, bw, bh)
            if not ov and d_w >= 8.5:
                return (tx, ty)
            score = (0.0 if not ov else -60.0) + min(d_w, 16.0)
            if best is None or score > best[0]:
                best = (score, tx, ty)
        if best is not None and best[0] > -55.0:
            return (best[1], best[2])
        return None

    # Deduplicate by projected face position so bolted flange pairs get 1 callout
    seen_faces: list[tuple[float, float]] = []
    flange_entries: list[tuple[tuple[float, float], tuple[float, float], bool]] = []
    for comp, _ref in comps:
        face_pt = flange_face_pts.get(id(comp))
        if face_pt is None:
            continue
        eps = list(getattr(comp, "end_points", ()) or ())
        if len(eps) < 2:
            continue
        f2 = proj.page(face_pt)
        if any(math.hypot(f2[0] - sf[0], f2[1] - sf[1]) < 3.0 for sf in seen_faces):
            continue
        seen_faces.append(f2)
        e0, e1 = proj.page(eps[0].xyz), proj.page(eps[1].xyz)
        back = e1 if math.hypot(f2[0] - e0[0], f2[1] - e0[1]) <= math.hypot(f2[0] - e1[0], f2[1] - e1[1]) else e0
        dx, dy = f2[0] - back[0], f2[1] - back[1]
        dl = math.hypot(dx, dy)
        out_dir = (dx / dl, dy / dl) if dl > 1e-4 else (1.0, 0.0)
        flange_entries.append((f2, out_dir, id(comp) in open_flange_ids))

    if not flange_entries:
        return

    with pdf.local_context():
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
        pdf.set_fill_color(255, 255, 255)

        for idx, (f2, out_dir, is_open) in enumerate(flange_entries):
            # 1) Realistic bolt/gasket callout box: F3 G4 B5 / F10 B13 G14
            base_n = rng.choice([3, 4, 5, 7, 10])
            if rng.random() < 0.5:
                fgb_text = f"F{base_n} G{base_n + 1} B{base_n + 2}"
            else:
                fgb_text = f"F{base_n} B{base_n + 3} G{base_n + 4}"
            pdf.set_font("Helvetica", size=4.5)
            tw = pdf.get_string_width(fgb_text)
            bw, bh = max(16.5, tw + 2.8), 3.8
            pos = _place_box(f2, bw, bh, out_dir)
            if pos is not None:
                tx, ty = pos
                placed_boxes.append((tx, ty, bw, bh))
                existing_labels.append((tx, ty, bw, bh))
                if hasattr(canvas, "label_boxes"):
                    canvas.label_boxes.append((tx, ty, bw, bh))
                lx_end = tx + (bw if tx + bw < f2[0] else (0.0 if tx > f2[0] else bw * 0.5))
                ly_end = ty + (bh if ty + bh < f2[1] else (0.0 if ty > f2[1] else bh * 0.5))
                pdf.set_line_width(0.20)
                pdf.line(f2[0], f2[1], lx_end, ly_end)
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(tx, ty, bw, bh, style="DF")
                pdf.set_font("Helvetica", size=4.5)
                pdf.text(tx + (bw - tw) * 0.5, ty + 2.7, fgb_text)
                if hasattr(canvas, "record_distractor"):
                    canvas.record_distractor("inline_tag", (tx + bw * 0.5, ty + bh * 0.5), "flange_fgb_box")

            # 2) For open / boundary tie-in flanges, place nearby CONT. ON / CONN. TO / TP-## text
            if is_open:
                tp_num = rng.randint(1, 39)
                tie_variant = idx % 3
                if tie_variant == 0:
                    lines = [f"TP-{tp_num:02d}", f"CONN. TO NOZ N-{rng.randint(1, 9)}"]
                elif tie_variant == 1:
                    lines = [f"CONT. ON DWG {rng.randint(10, 49)}-{rng.randint(100, 999)}", f"TIE-IN TP-{tp_num:02d}"]
                else:
                    lines = [f"CONN. TO EXIST FLG", f"TP-{tp_num:02d}  EL +{rng.randint(10, 120)}'-{rng.randint(0, 11)}\""]
                pdf.set_font("Helvetica", style="B", size=4.4)
                max_w = max(pdf.get_string_width(ln) for ln in lines)
                tbw, tbh = max(22.0, max_w + 3.0), 6.8
                t_anchor = (f2[0] + out_dir[0] * 1.4, f2[1] + out_dir[1] * 1.4)
                tpos = _place_box(t_anchor, tbw, tbh, out_dir)
                if tpos is not None:
                    tx, ty = tpos
                    placed_boxes.append((tx, ty, tbw, tbh))
                    existing_labels.append((tx, ty, tbw, tbh))
                    if hasattr(canvas, "label_boxes"):
                        canvas.label_boxes.append((tx, ty, tbw, tbh))
                    lx_end = tx + (tbw if tx + tbw < t_anchor[0] else (0.0 if tx > t_anchor[0] else tbw * 0.5))
                    ly_end = ty + (tbh if ty + tbh < t_anchor[1] else (0.0 if ty > t_anchor[1] else tbh * 0.5))
                    pdf.set_line_width(0.18)
                    pdf.line(t_anchor[0], t_anchor[1], lx_end, ly_end)
                    if style == "mustang_bolted":
                        pdf.set_fill_color(255, 255, 255)
                        pdf.rect(tx, ty, tbw, tbh, style="DF")
                    else:
                        pdf.set_fill_color(255, 255, 255)
                        pdf.rect(tx, ty, tbw, tbh, style="F")
                    pdf.set_font("Helvetica", style="B", size=4.4)
                    pdf.text(tx + 1.4, ty + 2.8, lines[0])
                    pdf.set_font("Helvetica", size=4.1)
                    pdf.text(tx + 1.4, ty + 5.7, lines[1])


def draw_weld_root_gap(
    canvas: Any,
    dot: tuple[float, float],
    along: tuple[float, float],
    ext_dir: tuple[float, float],
    draw_centre: tuple[float, float],
    *,
    units_coords: str = "INCH",
    weld_dots: list[tuple[float, float]] | None = None,
    seed_text: str = "gap",
    ink: tuple[int, int, int] = (0, 0, 0),
    pipe_width: float = 0.55,
) -> None:
    """Draw a realistic explicit ``1/8"`` (or ``3/32"`` / ``3mm``) butt-weld root gap.

    Creates a tiny blank break (~1.4-2.2 mm) centered on ``dot`` in the pipe
    stroke, with two closely-spaced parallel witness/extension lines shooting
    out to an explicit gap dimension callout. Ground-truth weld count stays
    strictly ONE butt weld at ``dot`` (the midpoint of the gap).
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:root_gap")
    al_len = math.hypot(along[0], along[1])
    if al_len < 1e-6:
        return
    ux, uy = along[0] / al_len, along[1] / al_len
    px, py = -uy, ux

    # Choose crisp isometric extension direction if sufficiently transverse to pipe
    ex_len = math.hypot(ext_dir[0], ext_dir[1])
    if ex_len > 1e-6 and abs(ux * (ext_dir[1] / ex_len) - uy * (ext_dir[0] / ex_len)) >= 0.45:
        ex, ey = ext_dir[0] / ex_len, ext_dir[1] / ex_len
    else:
        ex, ey = px, py

    gap_mm = rng.uniform(1.4, 2.2)
    half_gap = gap_mm * 0.5
    ext_len = rng.uniform(6.0, 8.2)

    # Prefer shooting outward away from drawing centre, keeping inside bounds
    out_dot = (dot[0] - draw_centre[0]) * ex + (dot[1] - draw_centre[1]) * ey
    pref_sgn = 1.0 if out_dot >= 0.0 else -1.0
    sgn = pref_sgn
    if canvas.bounds is not None:
        bx, by, bw, bh = canvas.bounds
        cand_x = dot[0] + ex * sgn * (ext_len + 4.0)
        cand_y = dot[1] + ey * sgn * (ext_len + 4.0)
        if not (bx + 4.0 < cand_x < bx + bw - 4.0 and by + 4.0 < cand_y < by + bh - 4.0):
            sgn = -pref_sgn
    ex, ey = ex * sgn, ey * sgn

    # 1) Crisp white blank knockout cutting the continuous pipe stroke at `dot`
    ko_half_w = max(0.75, pipe_width * 0.65 + 0.40)
    p_left = (dot[0] - ux * half_gap, dot[1] - uy * half_gap)
    p_right = (dot[0] + ux * half_gap, dot[1] + uy * half_gap)
    quad = [
        (p_left[0] + px * ko_half_w, p_left[1] + py * ko_half_w),
        (p_right[0] + px * ko_half_w, p_right[1] + py * ko_half_w),
        (p_right[0] - px * ko_half_w, p_right[1] - py * ko_half_w),
        (p_left[0] - px * ko_half_w, p_left[1] - py * ko_half_w),
    ]
    with pdf.local_context():
        pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(255, 255, 255)
        pdf.polygon(quad, style="F")

    # 2) Tiny crisp bevel face ticks framing the two root-gap pipe ends
    pdf.set_draw_color(*ink)
    pdf.set_fill_color(*ink)
    tick_half = 0.52
    tick_w = max(0.24, min(0.45, pipe_width))
    for end_pt in (p_left, p_right):
        canvas.line(
            (end_pt[0] - px * tick_half, end_pt[1] - py * tick_half),
            (end_pt[0] + px * tick_half, end_pt[1] + py * tick_half),
            width=tick_w,
            record=False,
        )

    # 3) Two closely-spaced parallel witness / extension lines shooting out
    dim_col = (0, 0, 0) if ink == (0, 0, 0) else ink
    pdf.set_draw_color(*dim_col)
    pdf.set_fill_color(*dim_col)
    pdf.set_text_color(*dim_col)
    pdf.set_line_width(0.18)

    ext_start = 0.85
    l0 = (p_left[0] + ex * ext_start, p_left[1] + ey * ext_start)
    l1 = (p_left[0] + ex * ext_len, p_left[1] + ey * ext_len)
    r0 = (p_right[0] + ex * ext_start, p_right[1] + ey * ext_start)
    r1 = (p_right[0] + ex * ext_len, p_right[1] + ey * ext_len)
    pdf.line(l0[0], l0[1], l1[0], l1[1])
    pdf.line(r0[0], r0[1], r1[0], r1[1])

    # 4) Outside opposing dimension arrows pointing inward onto the witness lines
    d_arr = ext_len - 1.5
    la = (p_left[0] + ex * d_arr, p_left[1] + ey * d_arr)
    ra = (p_right[0] + ex * d_arr, p_right[1] + ey * d_arr)
    tail_len = 2.6
    la_out = (la[0] - ux * tail_len, la[1] - uy * tail_len)
    ra_out = (ra[0] + ux * tail_len, ra[1] + uy * tail_len)
    pdf.line(la_out[0], la_out[1], la[0], la[1])
    pdf.line(ra_out[0], ra_out[1], ra[0], ra[1])

    def _tiny_arrow(tip: tuple[float, float], back_dx: float, back_dy: float) -> None:
        bpx, bpy = -back_dy, back_dx
        base = (tip[0] + back_dx * 1.45, tip[1] + back_dy * 1.45)
        pdf.polygon(
            [
                tip,
                (base[0] + bpx * 0.42, base[1] + bpy * 0.42),
                (base[0] - bpx * 0.42, base[1] - bpy * 0.42),
            ],
            style="F",
        )

    _tiny_arrow(la, -ux, -uy)
    _tiny_arrow(ra, ux, uy)

    # 5) Crisp gap dimension text ("1/8\"", "3/32\"", or "3mm")
    if str(units_coords).upper() == "MM":
        label = rng.choice(["3mm", "3.0", "2.5mm"])
    else:
        label = rng.choice(['1/8"', '1/8"', '3/32"'])
    pdf.set_font("Helvetica", size=4.9)
    tw = pdf.get_string_width(label)
    th = 2.4
    # Place text cleanly off the outer arrow tail on the roomier side
    right_side = (ra_out[0] - draw_centre[0]) * ux + (ra_out[1] - draw_centre[1]) * uy >= 0.0
    if right_side:
        tx = ra_out[0] + ux * 1.0
        ty = ra_out[1] + uy * 1.0
        # Short horizontal landing bar if sloping
        pdf.line(ra_out[0], ra_out[1], tx + 0.8, ty)
        text_x = tx + 1.0
    else:
        tx = la_out[0] - ux * 1.0
        ty = la_out[1] - uy * 1.0
        pdf.line(la_out[0], la_out[1], tx - 0.8, ty)
        text_x = tx - tw - 1.0
    text_y = ty + 0.8
    # Clamp inside bounds if available
    if canvas.bounds is not None:
        bx, by, bw, bh = canvas.bounds
        text_x = max(bx + 1.5, min(bx + bw - tw - 1.5, text_x))
        text_y = max(by + th + 1.0, min(by + bh - 1.5, text_y))

    with pdf.local_context():
        pdf.set_fill_color(255, 255, 255)
        pdf.rect(text_x - 0.4, text_y - th + 0.2, tw + 0.8, th + 0.4, style="F")
    pdf.text(text_x, text_y, label)
    if hasattr(canvas, "label_boxes"):
        canvas.label_boxes.append((text_x - 0.5, text_y - th, tw + 1.0, th + 0.8))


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
) -> list[str]:
    """Draw 2-5 realistic NON-WELD pipe-support symbols directly on straight pipe runs & elbows.

    Mixes all 5 authentic industrial support styles (EVERY ONE produces 0 welds):
      1. ``twin_bar``      Twin parallel perpendicular bars (``||``) straddling pipe
                           (SW-coupling lookalike!) ALWAYS paired with a support leader + tag box
      2. ``t_shoe``        Underside triangular / T-shoe saddle bracket (``PIPE SHOE``, ``PS-07-14``)
      3. ``ubolt_guide``   Circle/loop U-bolt guide + directional arrow (``U-BOLT GUIDE``, ``S12``)
      4. ``trunnion``      Double-line trunnion / dummy support stub extending perpendicularly off an
                           elbow or vertical riser with bolted baseplate tick (``DUMMY LEG``, 0 process welds)
      5. ``clevis_hanger`` Clevis hanger rod extending upward with top structural attachment bar

    Returns the list of support style names drawn on this sheet.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:{theme}:supports")
    rx, ry, rw, rh = draw_region

    # Candidate straight-pipe positions: (pt, along, perp, is_riser)
    pipe_cands: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], bool]] = []
    # Candidate elbow-heel positions for trunnions: (corner, stub_dir)
    elbow_cands: list[tuple[tuple[float, float], tuple[float, float]]] = []

    for comp, _ref in comps:
        ctype = str(getattr(comp, "type", "")).upper()
        if ctype == "PIPE":
            pts = comp.all_points()
            if len(pts) < 2:
                continue
            p0 = proj.page(pts[0].xyz)
            p1 = proj.page(pts[-1].xyz)
            seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if seg_len < 16.0:
                continue
            ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
            is_riser = abs(uy) > 0.78
            for frac in (0.28, 0.45, 0.58, 0.72):
                mx = p0[0] + (p1[0] - p0[0]) * frac
                my = p0[1] + (p1[1] - p0[1]) * frac
                if _far_from_welds((mx, my), weld_dots, min_d=9.0):
                    pipe_cands.append(((mx, my), (ux, uy), (-uy, ux), is_riser))
        elif "ELBOW" in ctype:
            eps = list(getattr(comp, "end_points", ()) or ())
            cps = list(getattr(comp, "centre_points", ()) or ())
            if len(eps) >= 2 and cps:
                c = proj.page(cps[0].xyz)
                e0 = proj.page(eps[0].xyz)
                e1 = proj.page(eps[1].xyz)
                # Continue straight past the elbow corner along one leg (prefer downward/outward)
                leg_dirs: list[tuple[float, float]] = []
                for ep in (e0, e1):
                    dx, dy = c[0] - ep[0], c[1] - ep[1]
                    dl = math.hypot(dx, dy)
                    if dl > 1.0:
                        leg_dirs.append((dx / dl, dy / dl))
                # Prefer downward (larger +dy) for realistic gravity trunnion
                leg_dirs.sort(key=lambda v: -v[1])
                for sdx, sdy in leg_dirs:
                    end_probe = (c[0] + sdx * 10.5, c[1] + sdy * 10.5)
                    mid_probe = (c[0] + sdx * 6.0, c[1] + sdy * 6.0)
                    if (
                        rx + 6.0 < end_probe[0] < rx + rw - 6.0
                        and ry + 6.0 < end_probe[1] < ry + rh - 6.0
                        and _far_from_welds(mid_probe, weld_dots, min_d=5.2)
                        and _far_from_welds(end_probe, weld_dots, min_d=7.0)
                    ):
                        elbow_cands.append((c, (sdx, sdy)))
                        break

    if not pipe_cands and not elbow_cands:
        return []

    rng.shuffle(pipe_cands)
    rng.shuffle(elbow_cands)

    target_n = rng.randint(3, 5)
    # Pick well-spaced straight pipe spots
    chosen_pipe: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], bool]] = []
    for cand in pipe_cands:
        if all(math.hypot(cand[0][0] - c[0][0], cand[0][1] - c[0][1]) >= 13.5 for c in chosen_pipe):
            chosen_pipe.append(cand)
        if len(chosen_pipe) >= target_n:
            break

    # Build style schedule cycling through all 5 styles without duplicates first
    remaining_styles = list(PIPE_SUPPORT_STYLES)
    rng.shuffle(remaining_styles)
    # Prioritize placing a trunnion on an elbow heel when available
    assignments: list[tuple[str, tuple[float, float], tuple[float, float], tuple[float, float], bool]] = []
    used_pts: list[tuple[float, float]] = []

    if elbow_cands and "trunnion" in remaining_styles:
        ec, edir = elbow_cands[0]
        remaining_styles.remove("trunnion")
        assignments.append(("trunnion", ec, edir, (-edir[1], edir[0]), False))
        used_pts.append(ec)

    for cand in chosen_pipe:
        if len(assignments) >= target_n:
            break
        if any(math.hypot(cand[0][0] - u[0], cand[0][1] - u[1]) < 12.0 for u in used_pts):
            continue
        if not remaining_styles:
            remaining_styles = list(PIPE_SUPPORT_STYLES)
            rng.shuffle(remaining_styles)
        # If this spot is a vertical riser and trunnion is still queued, place it here
        if cand[3] and "trunnion" in remaining_styles:
            style = "trunnion"
            remaining_styles.remove("trunnion")
        else:
            style = remaining_styles.pop(0)
        assignments.append((style, cand[0], cand[1], cand[2], cand[3]))
        used_pts.append(cand[0])

    if not assignments:
        return []

    pdf.set_draw_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    placed_boxes: list[tuple[float, float, float, float]] = []
    drawn_styles: list[str] = []

    def _box_overlaps(bx: float, by: float, bw: float, bh: float, pad: float = 1.5) -> bool:
        for ox, oy, ow, oh in placed_boxes:
            if not (bx + bw + pad < ox or ox + ow + pad < bx or by + bh + pad < oy or oy + oh + pad < by):
                return True
        return False

    existing_labels = list(getattr(canvas, "label_boxes", ()))
    pipe_segments = list(getattr(canvas, "segments", ()))

    def _box_hits_segment(bx: float, by: float, bw: float, bh: float, pad: float = 1.2) -> bool:
        x0, y0, x1, y1 = bx - pad, by - pad, bx + bw + pad, by + bh + pad
        for (ax, ay), (cx, cy) in pipe_segments:
            if max(ax, cx) < x0 or min(ax, cx) > x1 or max(ay, cy) < y0 or min(ay, cy) > y1:
                continue
            # Sample 5 points along segment for fast, reliable overlap rejection
            for k in range(5):
                t = k * 0.25
                sx = ax + (cx - ax) * t
                sy = ay + (cy - ay) * t
                if x0 <= sx <= x1 and y0 <= sy <= y1:
                    return True
        return False

    def _box_hits_existing_label(bx: float, by: float, bw: float, bh: float, pad: float = 1.0) -> bool:
        for ox, oy, ow, oh in existing_labels:
            if not (bx + bw + pad < ox or ox + ow + pad < bx or by + bh + pad < oy or oy + oh + pad < by):
                return True
        return False

    def _place_support_tag(
        anchor: tuple[float, float],
        lines: list[str],
        *,
        bom_square: str | None = None,
        force: bool = False,
    ) -> None:
        pdf.set_font("Helvetica", size=4.5)
        max_tw = max(pdf.get_string_width(ln) for ln in lines)
        bw = max(14.0, max_tw + 3.4)
        bh = 3.4 if len(lines) == 1 else 6.2
        offsets = [
            (14.0, -14.0), (-14.0, -14.0), (14.0, 13.0), (-14.0, 13.0),
            (22.0, -6.0), (-22.0, -6.0), (22.0, 6.0), (-22.0, 6.0),
            (0.0, -18.0), (0.0, 16.0), (26.0, -16.0), (-26.0, -16.0),
            (26.0, 16.0), (-26.0, 16.0),
        ]
        rng.shuffle(offsets)
        best: tuple[float, float, float] | None = None
        chosen_pos: tuple[float, float] | None = None
        for dx, dy in offsets:
            tx = max(rx + 2.5, min(rx + rw - bw - 2.5, anchor[0] + dx - bw * 0.5))
            ty = max(ry + 2.5, min(ry + rh - bh - 2.5, anchor[1] + dy - bh * 0.5))
            cx, cy = tx + bw * 0.5, ty + bh * 0.5
            d_weld = min((math.hypot(cx - wx, cy - wy) for wx, wy in weld_dots), default=99.0)
            ov = _box_overlaps(tx, ty, bw, bh)
            hit_seg = _box_hits_segment(tx, ty, bw, bh)
            hit_lbl = _box_hits_existing_label(tx, ty, bw, bh)
            if not ov and not hit_seg and not hit_lbl and d_weld >= 12.0:
                chosen_pos = (tx, ty)
                break
            score = (
                (0.0 if not ov else -80.0)
                + (0.0 if not hit_seg else -60.0)
                + (0.0 if not hit_lbl else -40.0)
                + min(d_weld, 18.0)
            )
            if best is None or score > best[0]:
                best = (score, tx, ty)
        if chosen_pos is None:
            if not force or best is None:
                return
            chosen_pos = (best[1], best[2])

        tx, ty = chosen_pos
        placed_boxes.append((tx, ty, bw, bh))
        existing_labels.append((tx, ty, bw, bh))
        # Leader edge point closest to anchor
        lx_end = tx + (bw if tx + bw < anchor[0] else (0.0 if tx > anchor[0] else bw * 0.5))
        ly_end = ty + (bh if ty + bh < anchor[1] else (0.0 if ty > anchor[1] else bh * 0.5))
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.22)
        pdf.line(anchor[0], anchor[1], lx_end, ly_end)
        pdf.set_fill_color(255, 255, 255)
        pdf.rect(tx, ty, bw, bh, style="DF")
        pdf.set_font("Helvetica", size=4.5)
        pdf.set_text_color(0, 0, 0)
        if len(lines) == 1:
            pdf.text(tx + 1.6, ty + 2.4, lines[0])
        else:
            pdf.text(tx + 1.6, ty + 2.5, lines[0])
            pdf.text(tx + 1.6, ty + 5.1, lines[1])

        # Optional small BOM square ([7], [4], [S8]) tucked cleanly beside the tag box
        if bom_square is not None:
            pdf.set_font("Helvetica", size=4.4)
            sw = max(3.8, pdf.get_string_width(bom_square) + 1.8)
            sh = 3.4
            sq_x = tx - sw - 1.0 if tx - sw - 1.0 > rx + 2.0 else tx + bw + 1.0
            sq_y = ty + (bh - sh) * 0.5
            if rx + 1.5 < sq_x and sq_x + sw < rx + rw - 1.5 and not _box_overlaps(sq_x, sq_y, sw, sh, pad=0.4):
                placed_boxes.append((sq_x, sq_y, sw, sh))
                pdf.set_fill_color(255, 255, 255)
                pdf.set_line_width(0.24)
                pdf.rect(sq_x, sq_y, sw, sh, style="DF")
                pdf.text(sq_x + 0.9, sq_y + 2.4, bom_square)
                if hasattr(canvas, "record_distractor"):
                    canvas.record_distractor("inline_tag", (sq_x + sw * 0.5, sq_y + sh * 0.5), "support_bom_box")

    for idx, (style, (mx, my), (ux, uy), (px, py), is_riser) in enumerate(assignments, start=1):
        pdf.set_draw_color(0, 0, 0)
        pdf.set_fill_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)

        if style == "twin_bar":
            # 1) Twin parallel perpendicular bars (||) straddling pipe — looks almost
            #    identical to a socket-weld coupling, ALWAYS paired with a support tag!
            pdf.set_line_width(0.44)
            bar_half = rng.uniform(1.9, 2.35)
            bar_off = rng.uniform(1.15, 1.45)
            for off in (-bar_off, bar_off):
                cx, cy = mx + ux * off, my + uy * off
                pdf.line(cx - px * bar_half, cy - py * bar_half,
                         cx + px * bar_half, cy + py * bar_half)
            tag_variant = rng.choice([
                [f"SST-0{rng.randint(11, 99)}", f'S{rng.randint(2, 18)} / 5UBG-{rng.choice(["1.5", "2", "3", "4"])}"'],
                [f"S{rng.randint(2, 15)} / 55BAS{rng.randint(1, 9)}", f"SST-0{rng.randint(11, 99)}"],
                [f'S{rng.randint(2, 12)} / 5UBG-{rng.choice(["2", "3", "4"])}"'],
            ])
            _place_support_tag(
                (mx, my),
                tag_variant,
                bom_square=str(rng.choice(["7", "4", "5", "S8"])),
                force=True,
            )
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("pipe_support", (mx, my), "twin_bar")

        elif style == "t_shoe":
            # 2) Underside triangular / T-shoe saddle bracket
            pdf.set_line_width(0.34)
            if is_riser:
                side = 1.0 if mx < rx + rw * 0.6 else -1.0
                dx, dy = side, 0.0
                pdf.line(mx, my - 1.7, mx + dx * 3.2, my - 2.3)
                pdf.line(mx, my + 1.7, mx + dx * 3.2, my + 2.3)
                pdf.line(mx + dx * 3.2, my - 2.8, mx + dx * 3.2, my + 2.8)
            else:
                if rng.random() < 0.55:
                    # Inverted triangular saddle + horizontal base plate + tiny T-stem
                    pdf.line(mx - ux * 1.4, my - uy * 1.4, mx - 1.9, my + 3.2)
                    pdf.line(mx + ux * 1.4, my + uy * 1.4, mx + 1.9, my + 3.2)
                    pdf.line(mx - 2.6, my + 3.2, mx + 2.6, my + 3.2)
                    pdf.line(mx, my + 3.2, mx, my + 4.3)
                else:
                    # T-shoe bracket (vertical web + horizontal baseplate + slide ticks)
                    pdf.line(mx, my, mx, my + 3.4)
                    pdf.set_line_width(0.42)
                    pdf.line(mx - 2.8, my + 3.4, mx + 2.8, my + 3.4)
                    pdf.set_line_width(0.22)
                    pdf.line(mx - 1.5, my + 3.4, mx, my + 1.2)
                    pdf.line(mx + 1.5, my + 3.4, mx, my + 1.2)
            tag_lines = rng.choice([
                ["PIPE SHOE", f"PS-{rng.randint(1, 19):02d}-{rng.randint(10, 49)}"],
                [f"S{rng.randint(10, 29)} / PIPE SHOE", f"PS-{rng.randint(1, 19):02d}-{rng.randint(10, 49)}"],
            ])
            _place_support_tag((mx, my + (0.0 if is_riser else 3.2)), tag_lines, force=True)
            if hasattr(canvas, "record_distractor"):
                sup_pt = (mx + (side * 1.5 if is_riser else 0.0), my + (0.0 if is_riser else 1.5))
                canvas.record_distractor("pipe_support", sup_pt, "t_shoe")

        elif style == "ubolt_guide":
            # 3) Circle/loop U-bolt guide + perpendicular directional arrow
            r_loop = rng.uniform(1.6, 1.95)
            pdf.set_line_width(0.34)
            pdf.ellipse(mx - r_loop, my - r_loop, 2.0 * r_loop, 2.0 * r_loop)
            arr_sgn = 1.0 if (my < ry + rh * 0.5) else -1.0
            adx, ady = px * arr_sgn, py * arr_sgn
            a_start = (mx + adx * r_loop, my + ady * r_loop)
            a_tip = (mx + adx * (r_loop + 4.8), my + ady * (r_loop + 4.8))
            pdf.set_line_width(0.28)
            pdf.line(a_start[0], a_start[1], a_tip[0], a_tip[1])
            # Filled directional arrowhead
            b_pt = (a_tip[0] - adx * 1.8, a_tip[1] - ady * 1.8)
            pdf.set_fill_color(0, 0, 0)
            pdf.polygon(
                [
                    a_tip,
                    (b_pt[0] + ux * 0.65, b_pt[1] + uy * 0.65),
                    (b_pt[0] - ux * 0.65, b_pt[1] - uy * 0.65),
                ],
                style="F",
            )
            tag_lines = rng.choice([
                ["U-BOLT GUIDE", f"S{rng.randint(10, 24)} / PS-{rng.randint(101, 399)}"],
                [f"S{rng.randint(10, 24)}", "U-BOLT GUIDE"],
            ])
            _place_support_tag(a_tip, tag_lines, force=True)
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("pipe_support", (mx, my), "ubolt_guide")

        elif style == "trunnion":
            # 4) Double-line trunnion / dummy support stub extending off elbow or riser
            #    with bolted baseplate tick at end — 0 process welds!
            if elbow_cands and (mx, my) == elbow_cands[0][0]:
                sdx, sdy = ux, uy
            elif is_riser:
                side = 1.0 if mx < rx + rw * 0.55 else -1.0
                sdx, sdy = side, 0.0
            else:
                # Extend vertically downward off straight run
                sdx, sdy = 0.0, 1.0 if my < ry + rh - 20.0 else -1.0
            spx, spy = -sdy, sdx
            stub_len = rng.uniform(8.8, 12.0)
            end_x = max(rx + 5.0, min(rx + rw - 5.0, mx + sdx * stub_len))
            end_y = max(ry + 5.0, min(ry + rh - 5.0, my + sdy * stub_len))
            actual_len = math.hypot(end_x - mx, end_y - my)
            if actual_len >= 5.5:
                hw = 1.1
                quad = [
                    (mx + spx * hw, my + spy * hw),
                    (end_x + spx * hw, end_y + spy * hw),
                    (end_x - spx * hw, end_y - spy * hw),
                    (mx - spx * hw, my - spy * hw),
                ]
                pdf.set_fill_color(255, 255, 255)
                pdf.set_line_width(0.32)
                pdf.polygon(quad, style="DF")
                # Bolted baseplate bar at far end + two bolt ticks + ground hatch
                plate_hw = 3.2
                pdf.set_line_width(0.44)
                pdf.line(end_x - spx * plate_hw, end_y - spy * plate_hw,
                         end_x + spx * plate_hw, end_y + spy * plate_hw)
                pdf.set_line_width(0.24)
                for b_off in (-2.2, 2.2):
                    bx_p = end_x + spx * b_off
                    by_p = end_y + spy * b_off
                    pdf.line(bx_p - sdx * 0.9, by_p - sdy * 0.9,
                             bx_p + sdx * 0.9, by_p + sdy * 0.9)
                pdf.set_line_width(0.18)
                for h_off in (-2.4, -0.8, 0.8, 2.4):
                    hx_p = end_x + spx * h_off
                    hy_p = end_y + spy * h_off
                    pdf.line(hx_p, hy_p, hx_p + sdx * 1.4 - spx * 0.8, hy_p + sdy * 1.4 - spy * 0.8)
            tag_lines = rng.choice([
                [f'{rng.choice(["2", "3", "4"])}" TRUNNION SUPPORT', f"S{rng.randint(10, 28)} / PS-{rng.randint(1, 19):02d}"],
                ["DUMMY LEG", f"S{rng.randint(10, 28)} / PS-{rng.randint(1, 19):02d}"],
            ])
            _place_support_tag((end_x, end_y), tag_lines, force=True)
            if hasattr(canvas, "record_distractor"):
                trun_pt = (mx, my) if _far_from_welds((mx, my), weld_dots, min_d=5.5) else (
                    0.5 * (mx + end_x), 0.5 * (my + end_y)
                )
                canvas.record_distractor("pipe_support", trun_pt, "trunnion")

        else:  # clevis_hanger
            # 5) Clevis hanger rod extending upward with top structural attachment bar
            rod_len = min(rng.uniform(8.5, 11.5), max(5.5, my - (ry + 7.0)))
            top_x, top_y = mx, my - rod_len
            pdf.set_line_width(0.34)
            # Clamp bar straddling pipe + small clevis loop just above pipe
            pdf.line(mx - px * 1.65, my - py * 1.65, mx + px * 1.65, my + py * 1.65)
            pdf.set_fill_color(255, 255, 255)
            pdf.ellipse(mx - 1.05, my - 2.7, 2.1, 2.1, style="DF")
            # Vertical hanger rod rising to top attachment bar
            pdf.set_line_width(0.28)
            pdf.line(mx, my - 2.7, top_x, top_y)
            # Top structural attachment bar + diagonal steel hatch ticks
            pdf.set_line_width(0.44)
            pdf.line(top_x - 3.2, top_y, top_x + 3.2, top_y)
            pdf.set_line_width(0.18)
            for h_off in (-2.6, -1.0, 0.6, 2.2):
                pdf.line(top_x + h_off, top_y, top_x + h_off + 1.0, top_y - 1.5)
            tag_lines = [
                f"51-{rng.randint(5100, 5199)}-HANGER-{idx:02d}-{rng.choice(['GS', 'SS', 'AS'])}",
                f"HGR-{rng.randint(10, 99)}",
            ]
            _place_support_tag((top_x, top_y + rod_len * 0.45), tag_lines, force=True)
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("pipe_support", (mx, my), "clevis_hanger")

        drawn_styles.append(style)

    return drawn_styles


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
) -> list[str]:
    """Draw 2-4 realistic NON-WELD flow-direction arrows along straight pipe segments.

    Mixes all 5 authentic real-world flow arrow sizes & styles (0 welds):
      1. ``tiny_inline``     Tiny solid inline triangle (~2.2-2.8 mm long right on centerline)
      2. ``bold_inline``     Medium & large solid filled inline triangle (~3.8-6.0 mm long)
      3. ``open_chevron``    Hollow / open-vee inline chevron arrow (``>`` or ``>>`` astride pipe)
      4. ``offset_parallel`` Offset parallel flow arrow floating ~4-6 mm beside pipe
      5. ``slim_leadered``   Slim ``[1]``/``[2]``-leadered inline flow arrow (clean inside insulation)

    Returns the list of flow arrow style names drawn on this sheet.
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
        if seg_len < 15.0:
            continue
        ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
        for frac in (0.30, 0.50, 0.70):
            mx = p0[0] + (p1[0] - p0[0]) * frac
            my = p0[1] + (p1[1] - p0[1]) * frac
            if _far_from_welds((mx, my), weld_dots, min_d=8.5):
                cands.append(((mx, my), (ux, uy), (-uy, ux)))

    if not cands:
        return []
    rng.shuffle(cands)
    target_n = rng.randint(2, 4)
    picked: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    for c in cands:
        if all(math.hypot(c[0][0] - p[0][0], c[0][1] - p[0][1]) >= 14.0 for p in picked):
            picked.append(c)
        if len(picked) >= target_n:
            break

    pdf.set_draw_color(0, 0, 0)
    pdf.set_fill_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)

    style_pool = list(FLOW_ARROW_STYLES)
    rng.shuffle(style_pool)
    drawn_styles: list[str] = []

    for idx, ((mx, my), (ux, uy), (px, py)) in enumerate(picked):
        arrow_style = style_pool[idx % len(style_pool)]
        sgn = rng.choice((-1.0, 1.0))
        dx, dy = ux * sgn, uy * sgn

        if arrow_style == "tiny_inline":
            # 1) Tiny solid inline triangle (~2.2-2.8 mm long right on centerline)
            total_len = rng.uniform(2.2, 2.8)
            tip_len = total_len * 0.55
            base_len = total_len * 0.45
            w_half = rng.uniform(0.58, 0.78)
            tip = (mx + dx * tip_len, my + dy * tip_len)
            base = (mx - dx * base_len, my - dy * base_len)
            tri = [
                tip,
                (base[0] + px * w_half, base[1] + py * w_half),
                (base[0] - px * w_half, base[1] - py * w_half),
            ]
            pdf.set_line_width(0.18)
            pdf.polygon(tri, style="DF")
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("flow_arrow", (mx, my), "tiny_inline")

        elif arrow_style == "micro_inline":
            # 1b) Ultra-compact Mustang-style solid inline flow triangle (~1.5-2.1 mm long on pipe)
            total_len = rng.uniform(1.5, 2.1)
            tip_len = total_len * 0.58
            base_len = total_len * 0.42
            w_half = rng.uniform(0.46, 0.64)
            tip = (mx + dx * tip_len, my + dy * tip_len)
            base = (mx - dx * base_len, my - dy * base_len)
            tri = [
                tip,
                (base[0] + px * w_half, base[1] + py * w_half),
                (base[0] - px * w_half, base[1] - py * w_half),
            ]
            pdf.set_line_width(0.14)
            pdf.polygon(tri, style="DF")
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("flow_arrow", (mx, my), "micro_inline")

        elif arrow_style == "bold_inline":
            # 2) Medium & large solid filled inline triangle (~3.8-6.0 mm long)
            total_len = rng.uniform(3.8, 6.0)
            tip_len = total_len * 0.54
            base_len = total_len * 0.46
            w_half = rng.uniform(1.15, 1.85)
            tip = (mx + dx * tip_len, my + dy * tip_len)
            base = (mx - dx * base_len, my - dy * base_len)
            tri = [
                tip,
                (base[0] + px * w_half, base[1] + py * w_half),
                (base[0] - px * w_half, base[1] - py * w_half),
            ]
            pdf.set_line_width(0.24)
            pdf.polygon(tri, style="DF")
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("flow_arrow", (mx, my), "bold_inline")

        elif arrow_style == "open_chevron":
            # 3) Hollow / open-vee inline chevron arrow (> or >> astride pipe)
            arm_back = rng.uniform(2.5, 3.4)
            w_half = rng.uniform(1.4, 2.0)
            n_chev = 2 if rng.random() < 0.45 else 1
            pdf.set_line_width(0.36)
            for ci in range(n_chev):
                shift = (0.9 - ci * 1.9) if n_chev == 2 else 0.0
                tip = (mx + dx * (arm_back * 0.45 + shift), my + dy * (arm_back * 0.45 + shift))
                tail = (tip[0] - dx * arm_back, tip[1] - dy * arm_back)
                w1 = (tail[0] + px * w_half, tail[1] + py * w_half)
                w2 = (tail[0] - px * w_half, tail[1] - py * w_half)
                pdf.line(w1[0], w1[1], tip[0], tip[1])
                pdf.line(w2[0], w2[1], tip[0], tip[1])
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("flow_arrow", (mx, my), "open_chevron")

        elif arrow_style == "offset_parallel":
            # 4) Offset parallel flow arrow floating ~4-6 mm beside the pipe
            off_mm = rng.uniform(4.2, 5.8)
            side = rng.choice((-1.0, 1.0))
            cx, cy = mx + px * side * off_mm, my + py * side * off_mm
            if not _far_from_welds((cx, cy), weld_dots, min_d=6.5):
                side = -side
                cx, cy = mx + px * side * off_mm, my + py * side * off_mm
            shaft_half = rng.uniform(3.6, 5.2)
            tail = (cx - dx * shaft_half, cy - dy * shaft_half)
            tip = (cx + dx * shaft_half, cy + dy * shaft_half)
            head_len = rng.uniform(2.4, 3.1)
            head_w = rng.uniform(0.85, 1.10)
            base = (tip[0] - dx * head_len, tip[1] - dy * head_len)
            pdf.set_line_width(0.28)
            pdf.line(tail[0], tail[1], base[0], base[1])
            pdf.polygon(
                [
                    tip,
                    (base[0] + px * head_w, base[1] + py * head_w),
                    (base[0] - px * head_w, base[1] - py * head_w),
                ],
                style="DF",
            )
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("flow_arrow", (cx, cy), "offset_parallel")

        else:  # slim_leadered
            # 5) Slim [1]/[2]-leadered inline flow arrow (clean inside twin dashed insulation)
            tip_len = rng.uniform(1.25, 1.65)
            base_len = rng.uniform(1.05, 1.40)
            w_half = rng.uniform(0.64, 0.85)
            tip = (mx + dx * tip_len, my + dy * tip_len)
            base = (mx - dx * base_len, my - dy * base_len)
            tri = [
                tip,
                (base[0] + px * w_half, base[1] + py * w_half),
                (base[0] - px * w_half, base[1] - py * w_half),
            ]
            pdf.set_line_width(0.20)
            pdf.polygon(tri, style="DF")
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("flow_arrow", (mx, my), "slim_leadered")
            lbl = str(rng.choice(["1", "2"]))
            side = rng.choice((-1.0, 1.0))
            pdf.set_font("Helvetica", size=4.4)
            bw = max(3.6, pdf.get_string_width(lbl) + 1.8)
            bh = 3.2
            bx, by = mx + px * side * 4.8 - bw * 0.5, my + py * side * 4.8 - bh * 0.5
            if _far_from_welds((bx + bw * 0.5, by + bh * 0.5), weld_dots, min_d=7.5):
                pdf.set_line_width(0.18)
                pdf.line(base[0], base[1], bx + bw * 0.5, by + bh * 0.5)
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(bx, by, bw, bh, style="DF")
                pdf.text(bx + 0.9, by + 2.3, lbl)
                pdf.set_fill_color(0, 0, 0)
                if hasattr(canvas, "record_distractor"):
                    canvas.record_distractor("inline_tag", (bx + bw * 0.5, by + bh * 0.5), "flow_arrow_tag")

        drawn_styles.append(arrow_style)

    return drawn_styles


def draw_offset_triangles(
    canvas: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
) -> None:
    """Draw 1-2 solid-edged, diagonally hatched 45/30-degree rolling-offset triangles
    alongside pipe runs, complete with the classic right-angle square indicator tucked
    into the 90-degree vertex.

    Zero ground-truth welds: teaches vision models never to place weld pins on the
    off-pipe right-angle corner, square indicator, or hypotenuse ends of a hatched
    offset triangle.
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
        # Build true right-triangle geometry (45-45-90 or 30-60-90) so the
        # tucked right-angle square indicator sits cleanly at the 90-deg vertex.
        is_30 = rng.random() < 0.35
        if is_30:
            t_foot = rng.choice((0.25, 0.75))
            leg_h = min(13.5, max(7.0, hyp * 0.433))
            ang = "30°"
        else:
            t_foot = 0.5
            leg_h = min(14.0, max(7.5, hyp * 0.50))
            ang = rng.choice(["45°", "45 DEG"])
        foot = (a[0] + (b[0] - a[0]) * t_foot, a[1] + (b[1] - a[1]) * t_foot)
        side = rng.choice((-1.0, 1.0))
        corner = (foot[0] + px * side * leg_h, foot[1] + py * side * leg_h)
        if not (rx + 6.0 < corner[0] < rx + rw - 6.0 and ry + 6.0 < corner[1] < ry + rh - 6.0):
            side = -side
            corner = (foot[0] + px * side * leg_h, foot[1] + py * side * leg_h)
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

        # Classic small right-angle square indicator tucked into the 90-deg vertex
        v1x, v1y = a[0] - corner[0], a[1] - corner[1]
        v2x, v2y = b[0] - corner[0], b[1] - corner[1]
        l1 = math.hypot(v1x, v1y)
        l2 = math.hypot(v2x, v2y)
        if l1 > 2.5 and l2 > 2.5:
            u1x, u1y = v1x / l1, v1y / l1
            u2x, u2y = v2x / l2, v2y / l2
            sq = min(2.4, max(1.5, min(l1, l2) * 0.22))
            p1 = (corner[0] + u1x * sq, corner[1] + u1y * sq)
            p2 = (corner[0] + u2x * sq, corner[1] + u2y * sq)
            p12 = (corner[0] + u1x * sq + u2x * sq, corner[1] + u1y * sq + u2y * sq)
            with pdf.local_context():
                pdf.set_fill_color(255, 255, 255)
                pdf.set_draw_color(0, 0, 0)
                pdf.set_line_width(0.22)
                pdf.polygon([corner, p1, p12, p2], style="DF")

        # Small 45 deg / 30 deg angle note & offset leg dim cleanly outside the corner
        pdf.set_font("Helvetica", size=4.6)
        ang_txt = f"{ang}  {rng.randint(1, 3)}'-{rng.randint(1, 11)}\""
        tw_ang = pdf.get_string_width(ang_txt)
        ox_lbl = px * side * 3.0
        oy_lbl = py * side * 3.0
        lx = corner[0] + ox_lbl - (tw_ang + 1.0 if ox_lbl < -0.5 else 0.0)
        ly = corner[1] + oy_lbl + (2.0 if oy_lbl > 0.5 else -0.8)
        lx = max(rx + 2.0, min(rx + rw - tw_ang - 2.0, lx))
        ly = max(ry + 4.0, min(ry + rh - 2.0, ly))
        with pdf.local_context():
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(lx - 0.5, ly - 2.3, tw_ang + 1.0, 2.9, style="F")
        pdf.text(lx, ly, ang_txt)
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
    """Draw realistic dashed adjacent-drawing continuations at open spool ends
    (both plain pipe ends and solid fittings like WN flanges/elbows):

      - ``stub_elbow``    dashed stub + dashed phantom elbow + break squiggle
      - ``ghost_reducer`` dashed trapezoid reducer + trailing stub + break squiggle
      - ``ghost_tee``     dashed run + dashed branch tee + break squiggles
      - ``ghost_flange``  dashed mating ghost flange + neck + break squiggle
      - ``ghost_valve``   dashed bow-tie ghost valve + stem/handwheel + break squiggle

    Plus realistic boxed/unboxed ``CONT. SHEET 2`` / ``CONT. ON DWG ...``
    leader arrows pointing near open ends (ZERO ground-truth welds anywhere
    on the dashed ghost components or leader arrowheads).
    """
    from .geometry import open_ends as _open_ends

    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:continuations")
    rx, ry, rw, rh = draw_region

    _skip = ("CAP", "BLIND", "GASKET", "BOLT", "SUPPORT", "MESSAGE", "CONNECTION")
    candidates: list[tuple[tuple[float, float], tuple[float, float], str]] = []
    for comp, end_pt in _open_ends(doc):
        ctype = str(getattr(comp, "type", "")).upper()
        if any(tok in ctype for tok in _skip):
            continue
        eps = list(getattr(comp, "end_points", ()) or ())
        cps = list(getattr(comp, "centre_points", ()) or ())
        p_open = proj.page(end_pt.xyz)
        # For elbows, use the centre-point corner so outward points along the actual leg.
        if "ELBOW" in ctype and cps:
            p_in = proj.page(cps[0].xyz)
        elif len(eps) >= 2:
            other = eps[1] if math.dist(eps[0].xyz, end_pt.xyz) < math.dist(eps[1].xyz, end_pt.xyz) else eps[0]
            p_in = proj.page(other.xyz)
        else:
            continue
        dx, dy = p_open[0] - p_in[0], p_open[1] - p_in[1]
        d = math.hypot(dx, dy)
        if d < 1e-4:
            continue
        candidates.append((p_open, (dx / d, dy / d), ctype))

    if not candidates:
        return
    rng.shuffle(candidates)

    def _in_region(pt: tuple[float, float], pad: float = 2.0) -> bool:
        return (rx + pad < pt[0] < rx + rw - pad) and (ry + pad < pt[1] < ry + rh - pad)

    def _break_squiggle(pt: tuple[float, float], dvec: tuple[float, float]) -> None:
        bpx, bpy = -dvec[1], dvec[0]
        pdf.set_line_width(0.26)
        s_pts = [
            (pt[0] - bpx * 2.6, pt[1] - bpy * 2.6),
            (pt[0] - bpx * 1.0 + dvec[0] * 0.95, pt[1] - bpy * 1.0 + dvec[1] * 0.95),
            (pt[0] + bpx * 1.0 - dvec[0] * 0.95, pt[1] + bpy * 1.0 - dvec[1] * 0.95),
            (pt[0] + bpx * 2.6, pt[1] + bpy * 2.6),
        ]
        for sa, sb in zip(s_pts, s_pts[1:]):
            pdf.line(sa[0], sa[1], sb[0], sb[1])

    def _filled_leader_arrow(tip: tuple[float, float], src: tuple[float, float]) -> None:
        vx, vy = tip[0] - src[0], tip[1] - src[1]
        vl = math.hypot(vx, vy)
        if vl < 2.0:
            return
        ux, uy = vx / vl, vy / vl
        px, py = -uy, ux
        # Stop slightly short of the seam so the pipe end stays crisp
        atip = (tip[0] - ux * 1.0, tip[1] - uy * 1.0)
        pdf.set_line_width(0.20)
        pdf.line(src[0], src[1], atip[0], atip[1])
        base = (atip[0] - ux * 2.1, atip[1] - uy * 2.1)
        pdf.set_fill_color(0, 0, 0)
        pdf.polygon(
            [
                atip,
                (base[0] + px * 0.60, base[1] + py * 0.60),
                (base[0] - px * 0.60, base[1] - py * 0.60),
            ],
            style="F",
        )

    ghost_kinds = ["ghost_reducer", "ghost_tee", "ghost_flange", "ghost_valve", "stub_elbow"]
    rng.shuffle(ghost_kinds)

    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    drawn = 0
    for (ex, ey), (ox, oy), ctype in candidates:
        if drawn >= 3:
            break
        px, py = -oy, ox
        # Turn vertically (or along 30-deg iso axis for vertical runs) toward sheet interior
        b_dir = (0.0, 1.0) if ey < ry + rh * 0.68 else (0.0, -1.0)
        if abs(oy) > 0.85:
            b_dir = (math.cos(math.radians(30)) * (1.0 if ex < rx + rw * 0.5 else -1.0),
                     math.sin(math.radians(30)))

        # Pick ghost type (prefer ghost_flange if mating a solid flange, otherwise cycle all 5)
        if "FLANGE" in ctype and rng.random() < 0.55:
            kind = "ghost_flange"
        else:
            kind = ghost_kinds[drawn % len(ghost_kinds)]

        # Check clearance inside draw_region for ~12 mm outward projection
        probe = (ex + ox * 10.0, ey + oy * 10.0)
        scale = 1.0 if _in_region(probe, pad=3.0) else 0.65
        probe_scaled = (ex + ox * (10.0 * scale), ey + oy * (10.0 * scale))
        if not _in_region(probe_scaled, pad=2.0):
            continue
        # Ensure the dashed ghost body doesn't stomp on unrelated real welds
        mid_probe = (ex + ox * (6.0 * scale), ey + oy * (6.0 * scale))
        if not _far_from_welds(mid_probe, weld_dots, min_d=4.5):
            continue

        dash_w = 0.30
        if kind == "ghost_reducer":
            lead = 2.8 * scale
            rlen = 6.2 * scale
            tail = 4.5 * scale
            p1 = (ex + ox * lead, ey + oy * lead)
            p2 = (p1[0] + ox * rlen, p1[1] + oy * rlen)
            p3 = (p2[0] + ox * tail, p2[1] + oy * tail)
            if not _in_region(p3, pad=1.5):
                continue
            w1, w2 = 2.4 * scale, 1.15 * scale
            canvas.dashed((ex, ey), p1, width=dash_w, dash=1.6, record=False)
            # Dashed trapezoid body (4 sides)
            c1a = (p1[0] + px * w1, p1[1] + py * w1)
            c1b = (p1[0] - px * w1, p1[1] - py * w1)
            c2a = (p2[0] + px * w2, p2[1] + py * w2)
            c2b = (p2[0] - px * w2, p2[1] - py * w2)
            canvas.dashed(c1a, c1b, width=dash_w, dash=1.4, record=False)
            canvas.dashed(c1a, c2a, width=dash_w, dash=1.5, record=False)
            canvas.dashed(c1b, c2b, width=dash_w, dash=1.5, record=False)
            canvas.dashed(c2a, c2b, width=dash_w, dash=1.4, record=False)
            canvas.dashed(p2, p3, width=dash_w, dash=1.6, record=False)
            _break_squiggle(p3, (ox, oy))

        elif kind == "ghost_tee":
            run_half = 5.2 * scale
            branch_len = 7.0 * scale
            p_mid = (ex + ox * run_half, ey + oy * run_half)
            p_run = (ex + ox * (2.0 * run_half), ey + oy * (2.0 * run_half))
            p_br = (p_mid[0] + b_dir[0] * branch_len, p_mid[1] + b_dir[1] * branch_len)
            if not (_in_region(p_run, pad=1.5) and _in_region(p_br, pad=1.5)):
                continue
            canvas.dashed((ex, ey), p_run, width=dash_w, dash=1.8, record=False)
            canvas.dashed(p_mid, p_br, width=dash_w, dash=1.8, record=False)
            _break_squiggle(p_run, (ox, oy))
            _break_squiggle(p_br, b_dir)

        elif kind == "ghost_flange":
            gap = 0.85 if "FLANGE" in ctype else 0.0
            neck_len = 5.5 * scale
            stub_len = 5.0 * scale
            f_at = (ex + ox * gap, ey + oy * gap)
            p_neck = (f_at[0] + ox * neck_len, f_at[1] + oy * neck_len)
            p_end = (p_neck[0] + ox * stub_len, p_neck[1] + oy * stub_len)
            if not _in_region(p_end, pad=1.5):
                continue
            bar_h = 3.4 * scale
            # Vertical/transverse dashed flange face bar + dashed neck + dashed stub
            canvas.dashed(
                (f_at[0] + px * bar_h, f_at[1] + py * bar_h),
                (f_at[0] - px * bar_h, f_at[1] - py * bar_h),
                width=0.36,
                dash=1.4,
                record=False,
            )
            canvas.dashed(f_at, p_end, width=dash_w, dash=1.8, record=False)
            _break_squiggle(p_end, (ox, oy))

        elif kind == "ghost_valve":
            lead = 2.6 * scale
            vlen = 6.4 * scale
            tail = 4.2 * scale
            p1 = (ex + ox * lead, ey + oy * lead)
            pm = (p1[0] + ox * (vlen * 0.5), p1[1] + oy * (vlen * 0.5))
            p2 = (p1[0] + ox * vlen, p1[1] + oy * vlen)
            p3 = (p2[0] + ox * tail, p2[1] + oy * tail)
            if not _in_region(p3, pad=1.5):
                continue
            vh = 2.2 * scale
            v1a = (p1[0] + px * vh, p1[1] + py * vh)
            v1b = (p1[0] - px * vh, p1[1] - py * vh)
            v2a = (p2[0] + px * vh, p2[1] + py * vh)
            v2b = (p2[0] - px * vh, p2[1] - py * vh)
            canvas.dashed((ex, ey), p1, width=dash_w, dash=1.6, record=False)
            # Dashed bow-tie valve outline
            canvas.dashed(v1a, v1b, width=dash_w, dash=1.3, record=False)
            canvas.dashed(v2a, v2b, width=dash_w, dash=1.3, record=False)
            canvas.dashed(v1a, v2b, width=dash_w, dash=1.5, record=False)
            canvas.dashed(v1b, v2a, width=dash_w, dash=1.5, record=False)
            # Dashed stem + T-handwheel above valve center
            stem_top = (pm[0] + b_dir[0] * (3.2 * scale), pm[1] + b_dir[1] * (3.2 * scale))
            if _in_region(stem_top, pad=1.5):
                canvas.dashed(pm, stem_top, width=0.24, dash=1.2, record=False)
                hw = 2.0 * scale
                canvas.dashed(
                    (stem_top[0] - ox * hw, stem_top[1] - oy * hw),
                    (stem_top[0] + ox * hw, stem_top[1] + oy * hw),
                    width=0.26,
                    dash=1.2,
                    record=False,
                )
            canvas.dashed(p2, p3, width=dash_w, dash=1.6, record=False)
            _break_squiggle(p3, (ox, oy))

        else:
            # Classic dashed continuation stub + dashed elbow + break squiggle
            stub_len = rng.uniform(7.5, 11.0) * scale
            bend_len = rng.uniform(6.5, 9.5) * scale
            p_bend = (ex + ox * stub_len, ey + oy * stub_len)
            p_end = (p_bend[0] + b_dir[0] * bend_len, p_bend[1] + b_dir[1] * bend_len)
            if not (_in_region(p_bend, pad=1.5) and _in_region(p_end, pad=1.5)):
                continue
            canvas.dashed((ex, ey), p_bend, width=0.32, dash=2.0, record=False)
            canvas.dashed(p_bend, p_end, width=0.32, dash=2.0, record=False)
            _break_squiggle(p_end, b_dir)

        # Realistic CONT. SHEET 2 / CONT. ON DWG ... boxed or unboxed leader arrow
        side = -1.0 if ex < rx + rw * 0.5 else 1.0
        tx = max(rx + 4.0, min(rx + rw - 38.0, ex + side * 20.0 - (16.0 if side < 0 else 0.0)))
        ty = max(ry + 8.0, min(ry + rh - 18.0, ey - 9.0))
        if _far_from_welds((tx + 14.0, ty + 4.5), weld_dots, min_d=13.0):
            boxed = (drawn % 2 == 0) if len(candidates) >= 2 else (rng.random() < 0.55)
            if boxed:
                # 4732_02_p17 style boxed CONT. SHEET / CONT. ON DWG callout with filled arrowhead
                bw, bh = 31.0, 8.2
                tx = max(rx + 3.0, min(rx + rw - bw - 3.0, tx))
                ty = max(ry + 4.0, min(ry + rh - bh - 3.0, ty))
                src_pt = (tx + (bw if side < 0 else 0.0), ty + bh * 0.5)
                _filled_leader_arrow((ex, ey), src_pt)
                pdf.set_fill_color(255, 255, 255)
                pdf.set_line_width(0.28)
                pdf.rect(tx, ty, bw, bh, style="DF")
                pdf.set_font("Helvetica", style="B", size=4.6)
                lbl1 = rng.choice([
                    f"CONT. SHEET {rng.randint(2, 6)}",
                    f"CONT. ON DWG {rng.randint(10, 49)}-{rng.randint(100, 999)}",
                ])
                pdf.text(tx + 1.5, ty + 3.4, lbl1)
                pdf.set_font("Helvetica", size=4.2)
                lbl2 = f"E {rng.randint(1, 99)}'-{rng.randint(1, 11)}\"  EL +{rng.randint(10, 120)}'-{rng.randint(0, 11)}\""
                pdf.text(tx + 1.5, ty + 6.6, lbl2)
                if hasattr(canvas, "label_boxes"):
                    canvas.label_boxes.append((tx, ty, bw, bh))
            else:
                src_pt = (tx + (28.0 if side < 0 else 0.0), ty + 4.5)
                _filled_leader_arrow((ex, ey), src_pt)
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
                if hasattr(canvas, "label_boxes"):
                    canvas.label_boxes.append((tx, ty - 2.0, 28.0, len(lines) * 2.6 + 2.0))
        if "FLANGE" not in ctype and hasattr(canvas, "record_distractor"):
            canvas.record_distractor("bare_continuation", (ex, ey), kind)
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
        if hasattr(canvas, "record_distractor"):
            canvas.record_distractor("dim_arrow", tip, "stacked_dim")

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
    proj: Any = None,
    comps: list[tuple[Any, str]] | None = None,
) -> None:
    """Draw realistic non-GT distractors:

      - Inline ``SYMBOL LEGEND:`` strip
      - 2D structural ``DETAIL 1`` elevation mixing BOTH horizontal pipe-on-I-beam
        AND vertical pipe-in-trunnion / structural frame (``AWWT_p09`` style:
        bolted flange/trunnion, ``2'-8"`` / ``1'-8"`` dims, ``[6]`` / ``[10]``
        part boxes, ``TYP 4 1/4"`` weld callout — 0 process welds)
      - ``EXIST / NEW`` ``T/A`` scope-boundary break line with diamond/hexagon
        ``T/A`` tie-in tag (``ALKY_H2_p05`` style — 0 welds on boundary line)
      - Non-process dummy pipe-support leg / shoe (``4" PIPE SUPPORT`` / trunnion
        stub annotated ``SUPPORT - NO PROCESS WELD`` or ``S14`` / ``PS-07`` — 0 welds)
      - Inked IFC circular stamp & translucent yellow BOM highlighter bar
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:distractors")
    rx, ry, rw, rh = draw_region
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)

    placed_rects: list[tuple[float, float, float, float]] = []

    def _rect_clear(x: float, y: float, w: float, h: float, pad: float = 3.0) -> bool:
        if x < rx + 2.0 or y < ry + 2.0 or x + w > rx + rw - 2.0 or y + h > ry + rh - 2.0:
            return False
        for ox, oy, ow, oh in placed_rects:
            if not (x + w + pad < ox or ox + ow + pad < x or y + h + pad < oy or oy + oh + pad < y):
                return False
        check_pts = [
            (x + w * 0.5, y + h * 0.5),
            (x + w * 0.2, y + h * 0.2),
            (x + w * 0.8, y + h * 0.8),
            (x + w * 0.2, y + h * 0.8),
            (x + w * 0.8, y + h * 0.2),
        ]
        return all(_far_from_welds(p, weld_dots, min_d=14.0) for p in check_pts)

    # 1) Inline symbol legend (bottom-left, cleanly right of NOT TO SCALE stamp)
    leg_w, leg_h = 92.0, 9.5
    lx, ly = rx + 36.0, ry + rh - leg_h - 2.5
    if _rect_clear(lx, ly, leg_w, leg_h, pad=2.0):
        placed_rects.append((lx, ly, leg_w, leg_h))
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

    # 2) Circular IFC stamp (top-right, placed early so elevations avoid it)
    sx, sy = rx + rw - 16.0, ry + 16.0
    if _rect_clear(sx - 10.5, sy - 10.5, 21.0, 21.0, pad=2.0):
        placed_rects.append((sx - 10.5, sy - 10.5, 21.0, 21.0))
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
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)

    # 3) 2D Structural DETAIL 1 Elevation: mix Vertical pipe-in-trunnion / frame
    #    (AWWT_p09 style) AND Horizontal pipe-on-I-beam elevation
    detail_mode = "vertical_trunnion" if rng.random() < 0.55 else "horizontal_ibeam"
    if detail_mode == "vertical_trunnion":
        ew, eh = 56.0, 52.0
        elev_spots = [
            (rx + rw - ew - 4.0, ry + rh - eh - 4.0),
            (rx + 4.0, ry + rh - eh - 14.0),
            (rx + 4.0, ry + 22.0),
            (rx + rw - ew - 4.0, ry + 30.0),
        ]
        for ex, ey in elev_spots:
            if not _rect_clear(ex, ey, ew, eh, pad=2.5):
                continue
            placed_rects.append((ex, ey, ew, eh))
            pdf.set_draw_color(0, 0, 0)
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.32)
            pdf.rect(ex, ey, ew, eh, style="DF")

            # Header title: DETAIL 1 - TRUNNION SUPPORT (NTS)
            pdf.set_font("Helvetica", style="B", size=5.2)
            pdf.text(ex + 3.0, ey + 4.5, "DETAIL 1 - TRUNNION SUPPORT (NTS)")
            pdf.set_line_width(0.22)
            pdf.line(ex + 3.0, ey + 5.3, ex + 40.0, ey + 5.3)

            # Structural steel frame (outer left/right columns + lower support beam)
            vx = ex + 26.0
            top_y = ey + 10.0
            beam_y = ey + 36.0
            pdf.set_line_width(0.30)
            pdf.line(ex + 12.0, beam_y, ex + 44.0, beam_y)
            pdf.line(ex + 12.0, beam_y + 1.4, ex + 44.0, beam_y + 1.4)
            pdf.line(ex + 12.0, beam_y + 4.2, ex + 44.0, beam_y + 4.2)
            # Left & right vertical structural frame columns
            pdf.rect(ex + 13.5, top_y + 2.0, 2.2, beam_y - top_y - 2.0)
            pdf.rect(ex + 39.5, top_y + 2.0, 2.2, beam_y - top_y - 2.0)

            # Double-line vertical pipe column + upper bolted flange pair
            pdf.set_line_width(0.38)
            pdf.rect(vx - 2.4, top_y, 4.8, 17.5)
            # Bolted flange pair near upper pipe section
            fy = top_y + 6.5
            pdf.set_line_width(0.45)
            pdf.line(vx - 5.2, fy, vx + 5.2, fy)
            pdf.line(vx - 5.2, fy + 1.3, vx + 5.2, fy + 1.3)
            # Bolt ticks across flange
            pdf.set_line_width(0.22)
            for bx_off in (-4.1, 4.1):
                pdf.line(vx + bx_off, fy - 1.1, vx + bx_off, fy + 2.4)

            # Trunnion sleeve + baseplate resting on steel beam
            pdf.set_line_width(0.36)
            pdf.rect(vx - 3.3, top_y + 17.5, 6.6, beam_y - (top_y + 17.5))
            pdf.set_fill_color(40, 40, 40)
            pdf.rect(vx - 5.0, beam_y - 1.6, 10.0, 1.6, style="DF")
            pdf.set_fill_color(255, 255, 255)

            # Orthogonal dimensions: 2'-8" vertical & 1'-8" horizontal
            pdf.set_line_width(0.18)
            dx_dim = ex + 6.5
            pdf.line(dx_dim, top_y, dx_dim, beam_y)
            pdf.line(dx_dim - 1.2, top_y, ex + 12.0, top_y)
            pdf.line(dx_dim - 1.2, beam_y, ex + 12.0, beam_y)
            pdf.set_font("Helvetica", size=4.2)
            pdf.text(ex + 1.4, (top_y + beam_y) * 0.5 + 1.0, "2'-8\"")

            dy_dim = ey + 45.0
            pdf.line(ex + 14.6, dy_dim, ex + 40.6, dy_dim)
            pdf.line(ex + 14.6, beam_y + 4.4, ex + 14.6, dy_dim + 1.2)
            pdf.line(ex + 40.6, beam_y + 4.4, ex + 40.6, dy_dim + 1.2)
            pdf.text(vx - 3.2, dy_dim - 0.8, "1'-8\"")

            # Part callout boxes [6] and [10] with clean leaders (upper-right)
            for b_lbl, target_pt, box_pt in (
                ("6", (vx + 3.3, top_y + 18.0), (ex + 47.0, top_y + 3.5)),
                ("10", (vx + 5.0, beam_y - 0.8), (ex + 47.0, top_y + 11.0)),
            ):
                pdf.set_line_width(0.20)
                pdf.line(target_pt[0], target_pt[1], box_pt[0], box_pt[1] + 2.0)
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(box_pt[0], box_pt[1], 5.5, 4.0, style="DF")
                pdf.set_font("Helvetica", style="B", size=4.4)
                pdf.text(box_pt[0] + (1.7 if len(b_lbl) == 1 else 0.9), box_pt[1] + 2.9, b_lbl)

            # Structural fillet-weld callout (TYP 4 1/4") cleanly right of the steel frame
            w_ref_y = beam_y - 4.0
            pdf.set_line_width(0.22)
            pdf.line(vx + 3.3, beam_y - 1.6, ex + 42.5, w_ref_y)
            pdf.line(ex + 42.5, w_ref_y, ex + 54.5, w_ref_y)
            pdf.line(ex + 49.5, w_ref_y, ex + 49.5, w_ref_y - 2.0)
            pdf.line(ex + 49.5, w_ref_y - 2.0, ex + 51.8, w_ref_y)
            pdf.set_font("Helvetica", size=3.8)
            with pdf.local_context():
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(ex + 42.4, w_ref_y + 0.4, 12.2, 2.8, style="F")
            pdf.text(ex + 42.6, w_ref_y + 2.7, 'TYP 4 1/4"')
            break
    else:
        # Horizontal pipe-on-I-beam DETAIL 1 elevation
        ew, eh = 68.0, 38.0
        elev_spots = [
            (rx + rw - ew - 4.0, ry + rh - eh - 4.0),
            (rx + 4.0, ry + rh - eh - 14.0),
            (rx + 4.0, ry + 22.0),
        ]
        for ex, ey in elev_spots:
            if not _rect_clear(ex, ey, ew, eh, pad=2.5):
                continue
            placed_rects.append((ex, ey, ew, eh))
            pdf.set_draw_color(0, 0, 0)
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.32)
            pdf.rect(ex, ey, ew, eh, style="DF")
            pdf.set_font("Helvetica", style="B", size=5.0)
            pdf.text(ex + 2.5, ey + 4.2, "DETAIL 1 - PIPE SUPPORT (NTS)")
            # Top structural dimension bar
            pdf.set_line_width(0.20)
            pdf.line(ex + 8.0, ey + 7.5, ex + ew - 8.0, ey + 7.5)
            pdf.line(ex + 8.0, ey + 6.0, ex + 8.0, ey + 9.2)
            pdf.line(ex + ew - 8.0, ey + 6.0, ex + ew - 8.0, ey + 9.2)
            pdf.set_font("Helvetica", size=4.4)
            pdf.text(ex + ew * 0.44, ey + 6.9, f"{rng.randint(3, 8)}'-{rng.randint(0, 11)}\"")
            # Double-line vertical pipe column on horizontal I-beam
            vx = ex + ew * 0.44
            pdf.set_line_width(0.36)
            pdf.rect(vx - 2.2, ey + 10.0, 4.4, 15.0)
            by_beam = ey + 21.0
            pdf.line(ex + 4.0, by_beam, ex + ew - 4.0, by_beam)
            pdf.line(ex + 4.0, by_beam + 1.6, ex + ew - 4.0, by_beam + 1.6)
            pdf.line(ex + 4.0, by_beam + 5.0, ex + ew - 4.0, by_beam + 5.0)
            pdf.set_fill_color(30, 30, 30)
            pdf.rect(vx - 3.6, by_beam + 5.0, 7.2, 2.8, style="DF")
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.22)
            pdf.line(vx + 3.6, by_beam + 6.4, vx + 11.0, by_beam + 10.5)
            pdf.line(vx + 11.0, by_beam + 10.5, vx + 25.0, by_beam + 10.5)
            pdf.line(vx + 16.0, by_beam + 10.5, vx + 16.0, by_beam + 8.5)
            pdf.line(vx + 16.0, by_beam + 8.5, vx + 18.4, by_beam + 10.5)
            pdf.set_font("Helvetica", size=4.2)
            pdf.text(vx + 10.2, by_beam + 13.2, 'TYP 2  1/4"')
            pdf.text(ex + 5.0, by_beam - 1.8, f'{rng.choice(["4", "6", "8"])}"-24-P-00{rng.randint(40, 99)}-AAAA2')
            break

    # Collect straight-pipe candidate midpoints for scope-boundary & dummy support leg
    pipe_spots: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    if proj is not None and comps:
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
            for frac in (0.28, 0.50, 0.72):
                mx = p0[0] + (p1[0] - p0[0]) * frac
                my = p0[1] + (p1[1] - p0[1]) * frac
                if _far_from_welds((mx, my), weld_dots, min_d=9.0):
                    pipe_spots.append(((mx, my), (ux, uy), (-uy, ux)))
    rng.shuffle(pipe_spots)
    used_spots: list[tuple[float, float]] = []

    # 4) EXIST / NEW  T/A scope-boundary break line (ALKY_H2_p05 style — 0 welds)
    scope_anchor = None
    for spot in pipe_spots:
        pt, (ux, uy), (px, py) = spot
        if (rx + 18.0 < pt[0] < rx + rw - 18.0) and (ry + 18.0 < pt[1] < ry + rh - 18.0):
            if all(
                (pt[0] + 18.0 < ox or ox + ow + 18.0 < pt[0] or pt[1] + 18.0 < oy or oy + oh + 18.0 < pt[1])
                for ox, oy, ow, oh in placed_rects
            ):
                scope_anchor = spot
                break
    if scope_anchor is None:
        # Fallback clear spot inside draw_region when no pipe list passed or all spots near details
        for fx, fy in ((rx + rw * 0.25, ry + 34.0), (rx + rw * 0.62, ry + 42.0), (rx + rw * 0.40, ry + 36.0)):
            if _rect_clear(fx - 14.0, fy - 14.0, 28.0, 28.0, pad=2.0):
                scope_anchor = ((fx, fy), (1.0, 0.0), (0.0, 1.0))
                break

    if scope_anchor is not None:
        (mx, my), (ux, uy), (px, py) = scope_anchor
        used_spots.append((mx, my))
        half_len = rng.uniform(12.5, 16.5)
        a_pt = (mx - px * half_len, my - py * half_len)
        b_pt = (mx + px * half_len, my + py * half_len)
        # Chain-dot / long-dash scope boundary line
        with pdf.local_context():
            pdf.set_draw_color(20, 20, 20)
            pdf.set_line_width(0.32)
            pdf.set_dash_pattern(dash=3.5, gap=1.6)
            pdf.line(a_pt[0], a_pt[1], b_pt[0], b_pt[1])
        if hasattr(canvas, "record_distractor"):
            canvas.record_distractor("scope_line", (mx, my), "exist_new_line")
        # EXIST | NEW labels straddling opposite sides right beside the upper break-line tip
        end_lbl = a_pt if a_pt[1] < b_pt[1] else b_pt
        pdf.set_font("Helvetica", style="B", size=4.8)
        for lbl, sgn in (("EXIST", -1.0), ("NEW", 1.0)):
            tw = pdf.get_string_width(lbl)
            lx_t = end_lbl[0] + ux * sgn * (2.6 + tw * 0.5) - tw * 0.5
            ly_t = end_lbl[1] + uy * sgn * 2.0 + 1.2
            lx_t = max(rx + 2.5, min(rx + rw - tw - 2.5, lx_t))
            ly_t = max(ry + 5.0, min(ry + rh - 3.0, ly_t))
            with pdf.local_context():
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(lx_t - 0.5, ly_t - 2.4, tw + 1.0, 3.0, style="F")
            pdf.text(lx_t, ly_t, lbl)

        # Diamond or Hexagon T/A tie-in tag leadered off the other end of the scope line
        other_end = b_pt if end_lbl == a_pt else a_pt
        existing_lbls = list(getattr(canvas, "label_boxes", ()))
        tag_cx, tag_cy = other_end[0] + ux * 8.0, other_end[1] + 5.0
        for off_x, off_y in ((ux * 8.0, 5.0), (-ux * 10.0, 6.0), (ux * 10.0, -6.0), (-ux * 10.0, -6.0)):
            cand_x = max(rx + 10.0, min(rx + rw - 10.0, other_end[0] + off_x))
            cand_y = max(ry + 8.0, min(ry + rh - 8.0, other_end[1] + off_y))
            tbox = (cand_x - 7.0, cand_y - 4.5, 14.0, 9.0)
            if not any(
                not (tbox[0] + tbox[2] < ob[0] or ob[0] + ob[2] < tbox[0]
                     or tbox[1] + tbox[3] < ob[1] or ob[1] + ob[3] < tbox[1])
                for ob in existing_lbls
            ):
                tag_cx, tag_cy = cand_x, cand_y
                break
        if _far_from_welds((tag_cx, tag_cy), weld_dots, min_d=10.0):
            pdf.set_line_width(0.22)
            pdf.line(other_end[0], other_end[1], tag_cx, tag_cy)
            tw_tag, th_tag = 6.2, 3.4
            if rng.random() < 0.5:
                # Hexagon tie-in tag
                poly = [
                    (tag_cx - tw_tag, tag_cy),
                    (tag_cx - tw_tag * 0.55, tag_cy - th_tag),
                    (tag_cx + tw_tag * 0.55, tag_cy - th_tag),
                    (tag_cx + tw_tag, tag_cy),
                    (tag_cx + tw_tag * 0.55, tag_cy + th_tag),
                    (tag_cx - tw_tag * 0.55, tag_cy + th_tag),
                ]
            else:
                # Diamond tie-in tag
                poly = [
                    (tag_cx, tag_cy - th_tag - 0.6),
                    (tag_cx + tw_tag, tag_cy),
                    (tag_cx, tag_cy + th_tag + 0.6),
                    (tag_cx - tw_tag, tag_cy),
                ]
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.32)
            pdf.polygon(poly, style="DF")
            tag_txt = rng.choice(["T/A", f"T/A-{rng.randint(1, 9)}", f"TP-{rng.randint(10, 49)}"])
            pdf.set_font("Helvetica", style="B", size=4.6)
            ttw = pdf.get_string_width(tag_txt)
            pdf.text(tag_cx - ttw * 0.5, tag_cy + 1.2, tag_txt)
            placed_rects.append((tag_cx - tw_tag - 1.0, tag_cy - th_tag - 1.0, 2 * tw_tag + 2.0, 2 * th_tag + 2.0))
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("scope_line", (tag_cx, tag_cy), "ta_scope_tag")

    # 5) Non-process dummy pipe-support leg / trunnion shoe (0 welds)
    leg_spot = None
    for spot in pipe_spots:
        pt = spot[0]
        if all(math.hypot(pt[0] - u[0], pt[1] - u[1]) >= 14.0 for u in used_spots):
            if (rx + 12.0 < pt[0] < rx + rw - 12.0) and (ry + 12.0 < pt[1] < ry + rh - 22.0):
                leg_spot = spot
                break
    if leg_spot is not None:
        (mx, my), (ux, uy), (px, py) = leg_spot
        leg_len = rng.uniform(9.5, 13.0)
        foot_y = min(ry + rh - 12.0, my + leg_len)
        if foot_y - my >= 6.5 and _far_from_welds((mx, foot_y), weld_dots, min_d=9.0):
            # Double-line dummy pipe-support trunnion leg descending to baseplate shoe
            pdf.set_draw_color(0, 0, 0)
            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.30)
            pdf.rect(mx - 1.15, my, 2.3, foot_y - my, style="DF")
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("pipe_support", (mx, 0.5 * (my + foot_y)), "dummy_leg")
            # Horizontal baseplate shoe + ground-hatch ticks
            pdf.set_line_width(0.42)
            pdf.line(mx - 3.6, foot_y, mx + 3.6, foot_y)
            pdf.set_line_width(0.20)
            for hx in (-3.0, -1.5, 0.0, 1.5, 3.0):
                pdf.line(mx + hx, foot_y, mx + hx - 1.2, foot_y + 1.8)
            # Support annotation callout cleanly below shoe (avoiding sloping pipe above)
            # Pick horizontal side away from downward pipe slope
            side = -1.0 if (ux * uy > 0.05) else 1.0
            bw, bh = 30.0, 6.2
            bx = max(rx + 3.0, min(rx + rw - bw - 3.0, mx + side * 8.0 - (bw if side < 0 else 0.0)))
            by = max(ry + 4.0, min(ry + rh - bh - 4.0, foot_y + 3.0))
            if _far_from_welds((bx + bw * 0.5, by + bh * 0.5), weld_dots, min_d=12.0):
                pdf.set_line_width(0.20)
                pdf.line(mx + (1.15 if side > 0 else -1.15), foot_y - 2.0,
                         bx + (0.0 if side > 0 else bw), by + bh * 0.5)
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(bx, by, bw, bh, style="DF")
                pdf.set_font("Helvetica", style="B", size=4.3)
                line1 = rng.choice(['4" PIPE SUPPORT', '3" DUMMY LEG', '2" TRUNNION SUPPORT'])
                line2 = rng.choice([
                    "SUPPORT - NO PROCESS WELD",
                    f"S{rng.randint(10, 28)} / PS-{rng.randint(1, 19):02d}",
                ])
                pdf.text(bx + 1.2, by + 2.6, line1)
                pdf.set_font("Helvetica", size=3.9)
                pdf.text(bx + 1.2, by + 5.2, _fit(pdf, line2, bw - 2.4))

    # 6) Optional translucent yellow BOM highlighter bar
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


# ---------------------------------------------------------------------------
# V9 Opt-In Realism Simulation Layers (WeldPoint-9B v3 training)
# ---------------------------------------------------------------------------


def draw_hand_x_weld_symbol(
    canvas: Any,
    dot: tuple[float, float],
    along: tuple[float, float] | None = None,
    *,
    seed_text: str = "",
    sheet_seed: str = "",
    ink: tuple[int, int, int] = (0, 0, 0),
) -> None:
    """Draw a literal hand-drawn ``X`` crossing the pipe centerline at ``dot``.

    Two slightly jittered crossed strokes in pencil/ink tone, seeded
    deterministically per drawing & weld, matching real field pencil sketches
    on isometric graph paper (e.g. ``ABVVIE_p23``). Drawn with ``record=False``
    so dimension placement is untouched.
    """
    pdf = canvas.pdf
    sheet_rng = _rng_for(f"{sheet_seed or seed_text}:hand_x_pen")
    rng = _rng_for(f"{seed_text}:hand_x_stroke")

    if ink == (0, 0, 0):
        # Graphite pencil / field-sketch ink tone (consistent across the sheet)
        stroke_rgb = sheet_rng.choice([
            (40, 44, 50),
            (52, 55, 62),
            (32, 36, 48),
            (46, 44, 42),
        ])
    else:
        stroke_rgb = ink

    # Base angle: aligned at ~45 deg to the pipe centerline when known
    if along is not None and math.hypot(along[0], along[1]) > 1e-6:
        base_ang = math.atan2(along[1], along[0]) + math.pi * 0.25
    else:
        base_ang = math.pi * 0.25

    cx, cy = dot
    with pdf.local_context():
        pdf.set_draw_color(*stroke_rgb)
        for stroke_idx in range(2):
            ang = base_ang + stroke_idx * (math.pi * 0.5) + math.radians(rng.uniform(-11.0, 11.0))
            dx, dy = math.cos(ang), math.sin(ang)
            px, py = -dy, dx
            arm_a = rng.uniform(1.45, 2.05)
            arm_b = rng.uniform(1.45, 2.05)
            # Slight hand-drawn bow/jitter at the midpoint and ends
            mid_j = rng.uniform(-0.15, 0.15)
            end_ja = rng.uniform(-0.12, 0.12)
            end_jb = rng.uniform(-0.12, 0.12)
            p_start = (cx - dx * arm_a + px * end_ja, cy - dy * arm_a + py * end_ja)
            p_mid = (cx + px * mid_j, cy + py * mid_j)
            p_end = (cx + dx * arm_b + px * end_jb, cy + dy * arm_b + py * end_jb)
            w = rng.uniform(0.34, 0.48) * canvas.line_weight_scale
            pdf.set_line_width(w)
            pdf.line(p_start[0], p_start[1], p_mid[0], p_mid[1])
            pdf.line(p_mid[0], p_mid[1], p_end[0], p_end[1])


def select_mixed_stroke_redline(
    comps: list[tuple[Any, str]],
    seed_text: str,
) -> tuple[tuple[int, int, int], tuple[int, int, int], set[int]]:
    """Choose redline stroke polarity and 1-2 contrasting fitting indices.

    Main pipes & dimensions use ``main_rgb`` while 1-2 fittings (preferring
    unfilled hollow reducers and elbows) use ``contrast_rgb``:
      - ~65%: red main pipe/dims (#b81818) + black contrasting fittings
      - ~35%: black main pipe/dims + red (#b81818) contrasting fittings

    Reducers are NEVER filled (rendered strictly hollow by ``_draw_reducer``).
    """
    rng = _rng_for(f"{seed_text}:mixed_stroke_redline")
    if rng.random() < 0.65:
        main_rgb = MIXED_REDLINE_RGB
        contrast_rgb = (0, 0, 0)
    else:
        main_rgb = (0, 0, 0)
        contrast_rgb = MIXED_REDLINE_RGB

    priority_primary: list[int] = []
    priority_secondary: list[int] = []
    for idx, (comp, _ref) in enumerate(comps):
        ctype = str(getattr(comp, "type", "")).upper()
        if ctype.startswith("REDUCER") or "ELBOW" in ctype or ctype == "BEND":
            priority_primary.append(idx)
        elif any(tok in ctype for tok in ("TEE", "VALVE", "FLANGE", "OLET", "CAP")):
            priority_secondary.append(idx)

    rng.shuffle(priority_primary)
    rng.shuffle(priority_secondary)
    ordered = priority_primary + priority_secondary
    if not ordered:
        return main_rgb, contrast_rgb, set()

    target_k = 1 if len(ordered) == 1 else rng.choice([1, 2])
    chosen = set(ordered[:target_k])
    return main_rgb, contrast_rgb, chosen


def draw_pipe_item_boxes(
    canvas: Any,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
    *,
    ink: tuple[int, int, int] = (0, 0, 0),
) -> list[tuple[float, float]]:
    """Place 2-4 small square pipe item-number callout boxes (``[1]``, ``[2]``, ``[3]``)
    directly ON or right against straight pipe runs (mid-span, away from real welds)
    with short leader ticks.

    Records each box center as ``pipe_item_box`` in distractors. Emits ZERO welds.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:pipe_item_boxes")
    rx, ry, rw, rh = draw_region
    pad = 5.0

    # Gather mid-span straight-pipe candidates: (anchor, along, perp, seg_len)
    cands: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], float]] = []
    for min_seg, min_wdist in ((16.0, 8.0), (10.0, 5.5)):
        cands.clear()
        for comp, _ref in comps:
            if str(getattr(comp, "type", "")).upper() != "PIPE":
                continue
            eps = list(getattr(comp, "end_points", ()) or ())
            if len(eps) < 2:
                continue
            p0 = proj.page(eps[0].xyz)
            p1 = proj.page(eps[-1].xyz)
            seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if seg_len < min_seg:
                continue
            ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
            px, py = -uy, ux
            fracs = (0.50, 0.36, 0.64, 0.27, 0.73)
            for frac in fracs:
                if min(frac, 1.0 - frac) * seg_len < 3.5:
                    continue
                mx = p0[0] + (p1[0] - p0[0]) * frac
                my = p0[1] + (p1[1] - p0[1]) * frac
                if not (rx + pad <= mx <= rx + rw - pad and ry + pad <= my <= ry + rh - pad):
                    continue
                if _far_from_welds((mx, my), weld_dots, min_d=min_wdist):
                    cands.append(((mx, my), (ux, uy), (px, py), seg_len))
        if len(cands) >= 2:
            break

    if not cands:
        return []

    rng.shuffle(cands)
    target_n = rng.randint(2, 4)
    chosen: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], float]] = []
    for min_sep in (12.0, 7.5):
        for cand in cands:
            if len(chosen) >= target_n:
                break
            if all(math.hypot(cand[0][0] - c[0][0], cand[0][1] - c[0][1]) >= min_sep for c in chosen):
                chosen.append(cand)
        if len(chosen) >= 2:
            break

    if not chosen:
        return []

    existing_labels = list(getattr(canvas, "label_boxes", ()))
    placed_centers: list[tuple[float, float]] = []

    def _hits_existing(bx: float, by: float, bw: float, bh: float) -> bool:
        for ox, oy, ow, oh in existing_labels:
            if not (bx + bw + 0.6 < ox or ox + ow + 0.6 < bx or by + bh + 0.6 < oy or oy + oh + 0.6 < by):
                return True
        return False

    with pdf.local_context():
        pdf.set_draw_color(*ink)
        pdf.set_text_color(*ink)
        item_nums = list(range(1, len(chosen) + 1))
        for num, ((mx, my), (ux, uy), (px, py), _slen) in zip(item_nums, chosen):
            lbl = str(num)
            pdf.set_font("Helvetica", size=5.2)
            tw = pdf.get_string_width(lbl)
            side = max(3.8, tw + 2.0)

            # Place either hugging right against the pipe with a short tick, or directly on pipe
            side_sgn = 1.0 if rng.random() < 0.5 else -1.0
            offsets = [
                (px * side_sgn * (side * 0.5 + 2.2), py * side_sgn * (side * 0.5 + 2.2)),
                (-px * side_sgn * (side * 0.5 + 2.2), -py * side_sgn * (side * 0.5 + 2.2)),
                (px * side_sgn * (side * 0.5 + 3.6), py * side_sgn * (side * 0.5 + 3.6)),
                (0.0, 0.0),  # directly centered on the pipe centerline
            ]
            chosen_center: tuple[float, float] | None = None
            for ox, oy in offsets:
                cx = max(rx + side * 0.6, min(rx + rw - side * 0.6, mx + ox))
                cy = max(ry + side * 0.6, min(ry + rh - side * 0.6, my + oy))
                bx, by = cx - side * 0.5, cy - side * 0.5
                if _far_from_welds((cx, cy), weld_dots, min_d=5.2) and not _hits_existing(bx, by, side, side):
                    chosen_center = (cx, cy)
                    break
            if chosen_center is None:
                cx = max(rx + side * 0.6, min(rx + rw - side * 0.6, mx + px * side_sgn * (side * 0.5 + 2.2)))
                cy = max(ry + side * 0.6, min(ry + rh - side * 0.6, my + py * side_sgn * (side * 0.5 + 2.2)))
                chosen_center = (cx, cy)

            cx, cy = chosen_center
            bx, by = cx - side * 0.5, cy - side * 0.5

            # Short leader tick from pipe centerline to box edge
            dist_to_pipe = math.hypot(cx - mx, cy - my)
            if dist_to_pipe > 0.4:
                pdf.set_line_width(0.22)
                pdf.line(mx, my, cx, cy)
            else:
                # Tiny perpendicular tick when centered directly ON the pipe
                pdf.set_line_width(0.22)
                pdf.line(mx - px * (side * 0.5 + 1.1), my - py * (side * 0.5 + 1.1),
                         mx + px * (side * 0.5 + 1.1), my + py * (side * 0.5 + 1.1))

            pdf.set_fill_color(255, 255, 255)
            pdf.set_line_width(0.30)
            pdf.rect(bx, by, side, side, style="DF")
            pdf.set_font("Helvetica", style="B", size=5.2)
            pdf.text(cx - tw * 0.5, cy + 1.1, lbl)

            existing_labels.append((bx, by, side, side))
            if hasattr(canvas, "label_boxes"):
                canvas.label_boxes.append((bx, by, side, side))
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("pipe_item_box", (cx, cy), f"item_{lbl}")
            placed_centers.append((cx, cy))

    return placed_centers


def draw_detail_inset(
    canvas: Any,
    draw_region: tuple[float, float, float, float],
    pipe_points: list[tuple[float, float]],
    weld_dots: list[tuple[float, float]],
    seed_text: str,
) -> tuple[float, float] | None:
    """Draw a miniature orthographic structural support detail box in a clear
    corner/margin of ``draw_region`` (avoiding pipe bbox, BOM, and title block).

    Explicitly emits ZERO welds and records its center in distractors as
    ``detail_inset``.
    """
    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:detail_inset")
    rx, ry, rw, rh = draw_region
    if rw < 50.0 or rh < 36.0:
        return None

    # Compute pipe bounding box + existing reserved boxes (north arrow, NTS stamp, labels)
    if pipe_points:
        px_min = min(p[0] for p in pipe_points)
        py_min = min(p[1] for p in pipe_points)
        px_max = max(p[0] for p in pipe_points)
        py_max = max(p[1] for p in pipe_points)
        pipe_bbox: tuple[float, float, float, float] | None = (
            px_min - 3.0, py_min - 3.0, (px_max - px_min) + 6.0, (py_max - py_min) + 6.0
        )
    else:
        pipe_bbox = None

    reserved_boxes: list[tuple[float, float, float, float]] = [
        (rx, ry, 24.0, 22.0),               # top-left north arrow
        (rx, ry + rh - 12.0, 36.0, 12.0),   # bottom-left NOT TO SCALE stamp
    ]
    reserved_boxes.extend(getattr(canvas, "label_boxes", ()))
    pipe_segments = list(getattr(canvas, "segments", ()))

    def _overlap_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
        ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
        iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
        return ix * iy

    def _seg_hits_rect(r: tuple[float, float, float, float]) -> int:
        x0, y0, w0, h0 = r
        x1, y1 = x0 + w0, y0 + h0
        hits = 0
        for (ax, ay), (bx, by) in pipe_segments:
            if max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0 or min(ay, by) > y1:
                continue
            for k in range(5):
                t = k * 0.25
                sx = ax + (bx - ax) * t
                sy = ay + (by - ay) * t
                if x0 <= sx <= x1 and y0 <= sy <= y1:
                    hits += 1
                    break
        return hits

    best_choice: tuple[float, float, float, float, float] | None = None
    for bw, bh in ((54.0, 35.0), (45.0, 30.0)):
        if bw > rw - 6.0 or bh > rh - 6.0:
            continue
        margin = 3.0
        candidates = [
            (rx + rw - bw - margin, ry + rh - bh - margin),              # bottom-right
            (rx + rw - bw - margin, ry + margin),                        # top-right
            (rx + 38.0, ry + rh - bh - margin),                          # bottom-left (right of NTS)
            (rx + margin, ry + 24.0),                                    # upper-left (below north arrow)
            (rx + rw - bw - margin, ry + (rh - bh) * 0.5),               # mid-right
            (rx + (rw - bw) * 0.5, ry + margin),                         # top-center
            (rx + (rw - bw) * 0.5, ry + rh - bh - margin),               # bottom-center
            (rx + margin, ry + (rh - bh) * 0.5),                         # mid-left
        ]
        for ex, ey in candidates:
            if ex < rx + 2.0 or ey < ry + 2.0 or ex + bw > rx + rw - 2.0 or ey + bh > ry + rh - 2.0:
                continue
            rect = (ex, ey, bw, bh)
            cx, cy = ex + bw * 0.5, ey + bh * 0.5
            min_wdist = min((math.hypot(cx - wx, cy - wy) for wx, wy in weld_dots), default=999.0)
            corner_min_wdist = min(
                (
                    min((math.hypot(px - wx, py - wy) for wx, wy in weld_dots), default=999.0)
                    for px, py in (
                        (ex + 3.0, ey + 3.0), (ex + bw - 3.0, ey + 3.0),
                        (ex + 3.0, ey + bh - 3.0), (ex + bw - 3.0, ey + bh - 3.0),
                    )
                ),
                default=999.0,
            )
            seg_hits = _seg_hits_rect(rect)
            lbl_ov = sum(_overlap_area(rect, rb) for rb in reserved_boxes)
            bbox_ov = _overlap_area(rect, pipe_bbox) if pipe_bbox is not None else 0.0

            # Lower penalty is better; strongly prefer zero weld/segment/bbox collision
            penalty = (
                seg_hits * 250.0
                + lbl_ov * 4.0
                + bbox_ov * 0.6
                + (500.0 if min_wdist < 10.0 else 0.0)
                + (200.0 if corner_min_wdist < 8.0 else 0.0)
                - min(min_wdist, 40.0) * 0.5
            )
            if best_choice is None or penalty < best_choice[0]:
                best_choice = (penalty, ex, ey, bw, bh)
        if best_choice is not None and best_choice[0] < 5.0:
            break

    if best_choice is None:
        return None

    _, ex, ey, bw, bh = best_choice
    cx, cy = ex + bw * 0.5, ey + bh * 0.5
    variant = rng.choice(["angle_supports", "pipe_shoe", "guide_clamp"])

    with pdf.local_context():
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
        pdf.set_fill_color(255, 255, 255)
        pdf.set_line_width(0.34)
        pdf.rect(ex, ey, bw, bh, style="DF")

        if variant == "angle_supports":
            title = "DETAIL 1 - ANGLE SUPPORTS (TYP 4 PL)"
        elif variant == "pipe_shoe":
            title = "DETAIL A - PIPE SHOE"
        else:
            title = "DETAIL B - GUIDE CLAMP (TYP)"

        pdf.set_font("Helvetica", style="B", size=4.6)
        pdf.text(ex + 2.2, ey + 4.0, _fit(pdf, title, bw - 4.4))
        pdf.set_line_width(0.20)
        pdf.line(ex + 2.2, ey + 4.8, ex + bw - 2.2, ey + 4.8)

        # Common structural I-beam cross-section along lower portion of inset
        beam_y = ey + bh - 10.5
        beam_x0 = ex + 7.5
        beam_x1 = ex + bw - 7.5
        beam_mid = (beam_x0 + beam_x1) * 0.5
        pdf.set_line_width(0.32)
        # Top & bottom I-beam flanges + web centerlines
        pdf.rect(beam_x0, beam_y, beam_x1 - beam_x0, 1.4)
        pdf.rect(beam_x0, beam_y + 4.2, beam_x1 - beam_x0, 1.4)
        pdf.line(beam_mid - 0.7, beam_y + 1.4, beam_mid - 0.7, beam_y + 4.2)
        pdf.line(beam_mid + 0.7, beam_y + 1.4, beam_mid + 0.7, beam_y + 4.2)

        pipe_r = min(4.2, bh * 0.13)
        pipe_cy = beam_y - pipe_r - 3.6
        pdf.set_line_width(0.36)
        pdf.ellipse(beam_mid - pipe_r, pipe_cy - pipe_r, 2.0 * pipe_r, 2.0 * pipe_r)
        # Faint centerlines through orthographic pipe section
        pdf.set_line_width(0.14)
        pdf.line(beam_mid - pipe_r - 2.2, pipe_cy, beam_mid + pipe_r + 2.2, pipe_cy)
        pdf.line(beam_mid, pipe_cy - pipe_r - 1.8, beam_mid, beam_y + 6.5)

        if variant == "angle_supports":
            # Dual L-angle brackets flanking the pipe resting on the I-beam
            pdf.set_line_width(0.32)
            for sgn in (-1.0, 1.0):
                ax_in = beam_mid + sgn * (pipe_r + 0.6)
                ax_out = beam_mid + sgn * (pipe_r + 5.8)
                # Vertical leg + horizontal bolted flange
                pdf.line(ax_in, beam_y, ax_in, pipe_cy - 1.2)
                pdf.line(ax_in, beam_y - 1.1, ax_out, beam_y - 1.1)
                pdf.line(ax_out, beam_y - 1.1, ax_out, beam_y)
                # Bolt circle & vertical bolt centerline
                bx_bolt = beam_mid + sgn * (pipe_r + 3.4)
                pdf.set_line_width(0.22)
                pdf.ellipse(bx_bolt - 0.85, beam_y - 2.15, 1.7, 1.7)
                pdf.line(bx_bolt, beam_y - 2.8, bx_bolt, beam_y + 2.2)
                pdf.set_line_width(0.32)
            dim_h_txt = '1\'-2"'
            dim_v_txt = '6"'
        elif variant == "pipe_shoe":
            # Orthographic T-shoe web + baseplate with 2 bolt circles
            pdf.set_line_width(0.34)
            pdf.line(beam_mid - 1.1, pipe_cy + pipe_r, beam_mid - 1.1, beam_y - 1.2)
            pdf.line(beam_mid + 1.1, pipe_cy + pipe_r, beam_mid + 1.1, beam_y - 1.2)
            pdf.rect(beam_mid - 6.8, beam_y - 1.2, 13.6, 1.2)
            # Two bolt circles on shoe baseplate
            pdf.set_line_width(0.22)
            for sgn in (-1.0, 1.0):
                bx_bolt = beam_mid + sgn * 4.6
                pdf.ellipse(bx_bolt - 0.85, beam_y - 2.2, 1.7, 1.7)
                pdf.line(bx_bolt, beam_y - 2.8, bx_bolt, beam_y + 2.2)
            dim_h_txt = '10"'
            dim_v_txt = '4"'
        else:
            # Orthographic guide clamp + bolted hold-down lugs
            pdf.set_line_width(0.32)
            pdf.rect(beam_mid - pipe_r - 1.8, pipe_cy - 1.0, 2.0 * (pipe_r + 1.8), 2.0)
            for sgn in (-1.0, 1.0):
                bx_bolt = beam_mid + sgn * (pipe_r + 3.2)
                pdf.line(beam_mid + sgn * (pipe_r + 1.8), beam_y, bx_bolt + sgn * 2.0, beam_y)
                pdf.set_line_width(0.22)
                pdf.ellipse(bx_bolt - 0.85, beam_y - 2.0, 1.7, 1.7)
                pdf.line(bx_bolt, beam_y - 2.6, bx_bolt, beam_y + 2.1)
                pdf.set_line_width(0.32)
            dim_h_txt = '8"'
            dim_v_txt = '1/8" GAP'

        # Simple orthographic dimension lines with diagonal ticks
        pdf.set_line_width(0.18)
        # Vertical dimension along left side
        vx_dim = ex + 4.8
        pdf.line(vx_dim, pipe_cy, vx_dim, beam_y)
        pdf.line(vx_dim - 0.9, pipe_cy + 0.9, vx_dim + 0.9, pipe_cy - 0.9)
        pdf.line(vx_dim - 0.9, beam_y + 0.9, vx_dim + 0.9, beam_y - 0.9)
        pdf.set_font("Helvetica", size=3.8)
        pdf.text(ex + 1.4, (pipe_cy + beam_y) * 0.5 + 1.0, dim_v_txt)

        # Horizontal dimension along bottom
        hy_dim = ey + bh - 2.4
        pdf.line(beam_x0 + 2.0, hy_dim, beam_x1 - 2.0, hy_dim)
        pdf.line(beam_x0 + 1.2, hy_dim + 0.8, beam_x0 + 2.8, hy_dim - 0.8)
        pdf.line(beam_x1 - 2.8, hy_dim + 0.8, beam_x1 - 1.2, hy_dim - 0.8)
        tw_d = pdf.get_string_width(dim_h_txt)
        pdf.text(beam_mid - tw_d * 0.5, hy_dim - 0.7, dim_h_txt)

    if hasattr(canvas, "label_boxes"):
        canvas.label_boxes.append((ex, ey, bw, bh))
    if hasattr(canvas, "record_distractor"):
        canvas.record_distractor("detail_inset", (cx, cy), variant)
    return (cx, cy)


def _find_straight_pipe_support_spots(
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    *,
    target_n: int,
    rng: random.Random,
    avoid_pts: list[tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """Find ``1..target_n`` well-separated attachment spots on straight PIPE runs,
    strictly away from existing welds and pipe ends.
    """
    rx, ry, rw, rh = draw_region
    pad = 7.0
    extra_avoid = list(avoid_pts or ())

    best_cands: list[dict[str, Any]] = []
    for min_seg, min_end_mm, min_wdist in ((16.0, 4.5, 8.5), (10.0, 3.0, 5.5), (6.0, 2.0, 3.5)):
        best_cands.clear()
        for idx, (comp, ref) in enumerate(comps):
            if str(getattr(comp, "type", "")).upper() != "PIPE":
                continue
            eps = list(getattr(comp, "end_points", ()) or ())
            if len(eps) < 2:
                continue
            e0, e1 = eps[0].xyz, eps[-1].xyz
            p0, p1 = proj.page(e0), proj.page(e1)
            seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if seg_len < min_seg:
                continue
            ux, uy = (p1[0] - p0[0]) / seg_len, (p1[1] - p0[1]) / seg_len
            is_riser = abs(uy) > 0.78
            for frac in (0.50, 0.36, 0.64, 0.28, 0.72):
                if min(frac, 1.0 - frac) * seg_len < min_end_mm:
                    continue
                mx = p0[0] + (p1[0] - p0[0]) * frac
                my = p0[1] + (p1[1] - p0[1]) * frac
                if not (rx + pad <= mx <= rx + rw - pad and ry + pad <= my <= ry + rh - pad):
                    continue
                if not _far_from_welds((mx, my), weld_dots, min_d=min_wdist):
                    continue
                if any(math.hypot(mx - ax, my - ay) < min_wdist for ax, ay in extra_avoid):
                    continue
                wxyz = (
                    e0[0] + (e1[0] - e0[0]) * frac,
                    e0[1] + (e1[1] - e0[1]) * frac,
                    e0[2] + (e1[2] - e0[2]) * frac,
                )
                best_cands.append({
                    "comp_idx": idx,
                    "comp": comp,
                    "pipeline": ref,
                    "x_mm": mx,
                    "y_mm": my,
                    "world_xyz": wxyz,
                    "along": (ux, uy),
                    "perp": (-uy, ux),
                    "is_riser": is_riser,
                })
        if best_cands:
            break

    if not best_cands:
        return []

    rng.shuffle(best_cands)
    chosen: list[dict[str, Any]] = []
    for min_sep in (14.0, 9.0, 5.0):
        for cand in best_cands:
            if len(chosen) >= target_n:
                break
            if all(
                math.hypot(cand["x_mm"] - c["x_mm"], cand["y_mm"] - c["y_mm"]) >= min_sep
                for c in chosen
            ):
                chosen.append(cand)
        if chosen:
            break
    return chosen


def _draw_support_item_bubble(
    canvas: Any,
    anchor: tuple[float, float],
    item_label: str,
    tag_text: str | None,
    draw_region: tuple[float, float, float, float],
    weld_dots: list[tuple[float, float]],
    rng: random.Random,
    *,
    ink: tuple[int, int, int] = (0, 0, 0),
) -> None:
    """Draw a small item-number bubble + optional support tag with short leader."""
    pdf = canvas.pdf
    rx, ry, rw, rh = draw_region
    existing = list(getattr(canvas, "label_boxes", ()))

    pdf.set_font("Helvetica", style="B", size=4.8)
    tw_item = pdf.get_string_width(item_label)
    bub_r = max(2.2, tw_item * 0.5 + 1.1)
    tag_w = (pdf.get_string_width(tag_text) + 2.4) if tag_text else 0.0
    total_w = bub_r * 2.0 + (tag_w + 1.2 if tag_text else 0.0)
    total_h = max(bub_r * 2.0, 4.0)

    offsets = [
        (11.0, 8.0), (-11.0, 8.0), (11.0, -8.0), (-11.0, -8.0),
        (15.0, 0.0), (-15.0, 0.0), (0.0, 12.0), (0.0, -12.0),
    ]
    rng.shuffle(offsets)
    chosen_xy: tuple[float, float] | None = None
    for dx, dy in offsets:
        bx = max(rx + 2.5, min(rx + rw - total_w - 2.5, anchor[0] + dx - total_w * 0.5))
        by = max(ry + 2.5, min(ry + rh - total_h - 2.5, anchor[1] + dy - total_h * 0.5))
        cx, cy = bx + total_w * 0.5, by + total_h * 0.5
        hits = any(
            not (bx + total_w + 0.8 < ox or ox + ow + 0.8 < bx or by + total_h + 0.8 < oy or oy + oh + 0.8 < by)
            for ox, oy, ow, oh in existing
        )
        if not hits and _far_from_welds((cx, cy), weld_dots, min_d=6.5):
            chosen_xy = (bx, by)
            break
    if chosen_xy is None:
        bx = max(rx + 2.5, min(rx + rw - total_w - 2.5, anchor[0] + 10.0 - total_w * 0.5))
        by = max(ry + 2.5, min(ry + rh - total_h - 2.5, anchor[1] + 8.0 - total_h * 0.5))
        chosen_xy = (bx, by)

    bx, by = chosen_xy
    bub_cx = bx + bub_r
    bub_cy = by + total_h * 0.5

    with pdf.local_context():
        pdf.set_draw_color(*ink)
        pdf.set_text_color(*ink)
        pdf.set_line_width(0.20)
        pdf.line(anchor[0], anchor[1], bub_cx, bub_cy)
        pdf.set_fill_color(255, 255, 255)
        pdf.set_line_width(0.28)
        pdf.ellipse(bub_cx - bub_r, bub_cy - bub_r, bub_r * 2.0, bub_r * 2.0, style="DF")
        pdf.set_font("Helvetica", style="B", size=4.8)
        pdf.text(bub_cx - tw_item * 0.5, bub_cy + 1.0, item_label)
        if tag_text:
            tx = bub_cx + bub_r + 1.2
            ty = by + (total_h - 3.6) * 0.5
            pdf.set_line_width(0.22)
            pdf.rect(tx, ty, tag_w, 3.6, style="DF")
            pdf.set_font("Helvetica", size=4.4)
            pdf.text(tx + 1.1, ty + 2.5, tag_text)

    if hasattr(canvas, "label_boxes"):
        canvas.label_boxes.append((bx, by, total_w, total_h))


def draw_welded_supports(
    canvas: Any,
    style: str,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
    item_label: str,
    *,
    hand_x_welds: bool = False,
    hide_weld_marks: bool = False,
    ink: tuple[int, int, int] = (0, 0, 0),
) -> list[dict[str, Any]]:
    """Place 1-2 welded pipe supports (``pipe_shoe`` | ``welded_shoe`` | ``trunnion``)
    on straight pipe runs.

    Renders the welded shoe or trunnion symbol attached directly to the pipe at
    ``(mx, my)`` with a fillet-weld mark and an item bubble. Returns metadata for
    each placed support so ``render_pdf`` emits ground-truth ``FW`` shop welds
    and adds the matching BOM row.
    """
    if style == "none" or style not in WELDED_SUPPORT_STYLES:
        return []

    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:welded_supports:{style}")
    target_n = rng.choice([1, 2])
    spots = _find_straight_pipe_support_spots(
        proj, comps, weld_dots, draw_region, target_n=target_n, rng=rng
    )
    if not spots:
        return []

    rx, ry, rw, rh = draw_region
    placed: list[dict[str, Any]] = []
    all_welds = list(weld_dots)

    with pdf.local_context():
        pdf.set_draw_color(*ink)
        pdf.set_fill_color(*ink)
        pdf.set_text_color(*ink)

        for idx_s, spot in enumerate(spots, start=1):
            mx, my = spot["x_mm"], spot["y_mm"]
            ux, uy = spot["along"]
            is_riser = spot["is_riser"]
            all_welds.append((mx, my))

            if style in ("pipe_shoe", "welded_shoe"):
                if is_riser:
                    side = 1.0 if mx < rx + rw * 0.6 else -1.0
                    pdf.set_line_width(0.36)
                    pdf.line(mx, my - 1.8, mx + side * 3.8, my - 2.4)
                    pdf.line(mx, my + 1.8, mx + side * 3.8, my + 2.4)
                    pdf.set_line_width(0.46)
                    pdf.line(mx + side * 3.8, my - 3.2, mx + side * 3.8, my + 3.2)
                    if style == "welded_shoe":
                        pdf.set_line_width(0.24)
                        pdf.line(mx, my, mx + side * 3.8, my)
                    bubble_anchor = (mx + side * 3.8, my)
                else:
                    # Underside welded pipe shoe: stem/gussets down to baseplate
                    shoe_h = 4.2
                    base_y = min(ry + rh - 5.0, my + shoe_h)
                    pdf.set_line_width(0.36)
                    pdf.line(mx - ux * 1.5, my - uy * 1.5, mx - 2.1, base_y)
                    pdf.line(mx + ux * 1.5, my + uy * 1.5, mx + 2.1, base_y)
                    pdf.line(mx, my, mx, base_y)
                    pdf.set_line_width(0.48)
                    pdf.line(mx - 3.2, base_y, mx + 3.2, base_y)
                    if style == "welded_shoe":
                        # Extra fillet-weld gusset ticks & baseplate hatch
                        pdf.set_line_width(0.22)
                        for hx in (-2.4, -0.8, 0.8, 2.4):
                            pdf.line(mx + hx, base_y, mx + hx - 0.9, base_y + 1.3)
                    bubble_anchor = (mx, base_y)
                tag_lbl = f"PS-W{idx_s}" if style == "welded_shoe" else f"PS-{idx_s}"
            else:  # trunnion
                if is_riser:
                    sdx = 1.0 if mx < rx + rw * 0.58 else -1.0
                    sdy = 0.0
                else:
                    sdx = 0.0
                    sdy = 1.0 if my < ry + rh - 18.0 else -1.0
                spx, spy = -sdy, sdx
                leg_len = rng.uniform(8.2, 11.0)
                end_x = max(rx + 5.0, min(rx + rw - 5.0, mx + sdx * leg_len))
                end_y = max(ry + 5.0, min(ry + rh - 5.0, my + sdy * leg_len))
                hw = 1.15
                quad = [
                    (mx + spx * hw, my + spy * hw),
                    (end_x + spx * hw, end_y + spy * hw),
                    (end_x - spx * hw, end_y - spy * hw),
                    (mx - spx * hw, my - spy * hw),
                ]
                pdf.set_fill_color(255, 255, 255)
                pdf.set_line_width(0.34)
                pdf.polygon(quad, style="DF")
                # Baseplate bar + ground hatch
                pdf.set_line_width(0.46)
                pdf.line(end_x - spx * 3.2, end_y - spy * 3.2,
                         end_x + spx * 3.2, end_y + spy * 3.2)
                pdf.set_line_width(0.20)
                for h_off in (-2.4, -0.8, 0.8, 2.4):
                    hx_p = end_x + spx * h_off
                    hy_p = end_y + spy * h_off
                    pdf.line(hx_p, hy_p, hx_p + sdx * 1.4 - spx * 0.7, hy_p + sdy * 1.4 - spy * 0.7)
                bubble_anchor = (0.5 * (mx + end_x), 0.5 * (my + end_y))
                tag_lbl = f"TR-{idx_s}"

            # Fillet weld mark right at the pipe attachment point (mx, my)
            if not hide_weld_marks:
                if hand_x_welds:
                    draw_hand_x_weld_symbol(
                        canvas, (mx, my), along=(ux, uy),
                        seed_text=f"{seed_text}:wsup_hx:{idx_s}",
                        sheet_seed=seed_text, ink=ink,
                    )
                else:
                    pdf.set_fill_color(*ink)
                    canvas.dot((mx, my), r=0.85)

            _draw_support_item_bubble(
                canvas, bubble_anchor, item_label, tag_lbl,
                draw_region, all_welds, rng, ink=ink,
            )
            placed.append({
                "comp_idx": spot["comp_idx"],
                "comp": spot["comp"],
                "pipeline": spot["pipeline"],
                "x_mm": round(mx, 2),
                "y_mm": round(my, 2),
                "world_xyz": spot["world_xyz"],
                "style": style,
            })

    return placed


def draw_bolted_supports(
    canvas: Any,
    style: str,
    proj: Any,
    comps: list[tuple[Any, str]],
    weld_dots: list[tuple[float, float]],
    draw_region: tuple[float, float, float, float],
    seed_text: str,
    item_label: str,
    *,
    ink: tuple[int, int, int] = (0, 0, 0),
) -> list[dict[str, Any]]:
    """Place 1-3 non-welded supports (``bolt_shoe`` | ``ubolt`` | ``clamp`` | ``guide``)
    on straight pipe segments with realistic symbol + item bubble + support tag.

    Records each support as ``pipe_support`` in distractors and emits ZERO welds.
    """
    if style == "none" or style not in BOLTED_SUPPORT_STYLES:
        return []

    pdf = canvas.pdf
    rng = _rng_for(f"{seed_text}:bolted_supports:{style}")
    target_n = rng.randint(1, 3)
    spots = _find_straight_pipe_support_spots(
        proj, comps, weld_dots, draw_region, target_n=target_n, rng=rng
    )
    if not spots:
        return []

    rx, ry, rw, rh = draw_region
    placed: list[dict[str, Any]] = []

    with pdf.local_context():
        pdf.set_draw_color(*ink)
        pdf.set_fill_color(*ink)
        pdf.set_text_color(*ink)

        for idx_s, spot in enumerate(spots, start=1):
            mx, my = spot["x_mm"], spot["y_mm"]
            ux, uy = spot["along"]
            px, py = spot["perp"]
            is_riser = spot["is_riser"]

            if style == "bolt_shoe":
                # Twin clamp straps straddling pipe + bottom bolt-on shoe plate (no weld dot)
                pdf.set_line_width(0.36)
                for off in (-1.3, 1.3):
                    cx, cy = mx + ux * off, my + uy * off
                    pdf.line(cx - px * 1.9, cy - py * 1.9, cx + px * 1.9, cy + py * 1.9)
                base_y = min(ry + rh - 5.0, my + 3.8)
                if not is_riser:
                    pdf.line(mx - 1.5, my + 1.2, mx - 1.5, base_y)
                    pdf.line(mx + 1.5, my + 1.2, mx + 1.5, base_y)
                    pdf.set_line_width(0.44)
                    pdf.line(mx - 2.9, base_y, mx + 2.9, base_y)
                    bubble_anchor = (mx, base_y)
                else:
                    bubble_anchor = (mx, my)
                tag_lbl = rng.choice([f"S{11 + idx_s}", f"S{14 + idx_s}"])

            elif style == "ubolt":
                # U-bolt loop + perpendicular guide arrow + nut ticks
                r_loop = 1.75
                pdf.set_line_width(0.34)
                pdf.ellipse(mx - r_loop, my - r_loop, 2.0 * r_loop, 2.0 * r_loop)
                arr_sgn = 1.0 if (my < ry + rh * 0.5) else -1.0
                adx, ady = px * arr_sgn, py * arr_sgn
                a_start = (mx + adx * r_loop, my + ady * r_loop)
                a_tip = (mx + adx * (r_loop + 4.4), my + ady * (r_loop + 4.4))
                pdf.set_line_width(0.28)
                pdf.line(a_start[0], a_start[1], a_tip[0], a_tip[1])
                b_pt = (a_tip[0] - adx * 1.6, a_tip[1] - ady * 1.6)
                pdf.set_fill_color(*ink)
                pdf.polygon(
                    [
                        a_tip,
                        (b_pt[0] + ux * 0.6, b_pt[1] + uy * 0.6),
                        (b_pt[0] - ux * 0.6, b_pt[1] - uy * 0.6),
                    ],
                    style="F",
                )
                bubble_anchor = a_tip
                tag_lbl = f"UB-{idx_s}"

            elif style == "clamp":
                # 2-bolt pipe clamp: twin parallel bars + outer bolt-ear ticks
                pdf.set_line_width(0.42)
                bar_half = 2.2
                bar_off = 1.25
                for off in (-bar_off, bar_off):
                    cx, cy = mx + ux * off, my + uy * off
                    pdf.line(cx - px * bar_half, cy - py * bar_half,
                             cx + px * bar_half, cy + py * bar_half)
                pdf.set_line_width(0.24)
                for sgn in (-1.0, 1.0):
                    ex_b = mx + px * (bar_half * 0.85 * sgn)
                    ey_b = my + py * (bar_half * 0.85 * sgn)
                    pdf.line(ex_b - ux * 1.9, ey_b - uy * 1.9,
                             ex_b + ux * 1.9, ey_b + uy * 1.9)
                bubble_anchor = (mx, my)
                tag_lbl = rng.choice([f"S{14 + idx_s}", f"CL-{idx_s}"])

            else:  # guide
                # Sliding guide: opposing guide stops + PTFE slide bar
                pdf.set_line_width(0.36)
                for sgn in (-1.0, 1.0):
                    gx = mx + px * (2.2 * sgn)
                    gy = my + py * (2.2 * sgn)
                    pdf.line(gx - ux * 1.6, gy - uy * 1.6, gx + ux * 1.6, gy + uy * 1.6)
                    pdf.line(gx, gy, gx + px * (1.8 * sgn), gy + py * (1.8 * sgn))
                pdf.set_line_width(0.24)
                pdf.line(mx - ux * 2.4, my - uy * 2.4 + 2.8, mx + ux * 2.4, my + uy * 2.4 + 2.8)
                bubble_anchor = (mx, my + 2.8)
                tag_lbl = rng.choice(["TEFLSLIDE", "DUMMY", f"S{11 + idx_s}"])

            _draw_support_item_bubble(
                canvas, bubble_anchor, item_label, tag_lbl,
                draw_region, weld_dots, rng, ink=ink,
            )
            if hasattr(canvas, "record_distractor"):
                canvas.record_distractor("pipe_support", (mx, my), f"bolted_{style}")
            placed.append({
                "comp_idx": spot["comp_idx"],
                "comp": spot["comp"],
                "pipeline": spot["pipeline"],
                "x_mm": round(mx, 2),
                "y_mm": round(my, 2),
                "style": style,
            })

    return placed

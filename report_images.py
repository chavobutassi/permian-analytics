"""
Images for the weekly report and the site preview, drawn with Pillow from the latest data.

    weekly_card(report)  → 1200×1200 PNG: the report's main indicators and two trend lines
    og_image(report)     → 1200×630 PNG: the site's Open Graph preview (docs/og.png)

Fonts are the site's own (Inter, Archivo, IBM Plex Mono; SIL Open Font License), vendored in
assets/fonts so the images look the same locally and in CI. Same inputs → same bytes
(no timestamps in the PNG; basic text layout, independent of optional system libraries).
Missing values are drawn as "n/a", never interpolated.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parent / "assets" / "fonts"
SS = 2  # supersampling factor for smooth lines and text

BG_TOP = (22, 48, 74)
BG_BOTTOM = (9, 24, 38)
INK = (232, 238, 243)
SOFT = (185, 201, 214)
MUTED = (141, 164, 181)
HAIR = (34, 62, 82)
CARD = (14, 34, 48)
OIL = (242, 163, 58)
GAS = (93, 182, 240)
UP = (76, 195, 138)
DOWN = (232, 106, 106)


def _font(name: str, size: int, weight: Optional[str] = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONTS / name), size * SS, layout_engine=ImageFont.Layout.BASIC)
    if weight:
        f.set_variation_by_name(weight.encode())
    return f


def inter(size, weight="Regular"):
    return _font("Inter-Variable.ttf", size, weight)


def archivo(size, weight="ExtraBold"):
    return _font("Archivo-Variable.ttf", size, weight)


def mono(size, semibold=False):
    return _font("IBMPlexMono-SemiBold.ttf" if semibold else "IBMPlexMono-Medium.ttf", size)


class Canvas:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.im = Image.new("RGB", (w * SS, h * SS), BG_BOTTOM)
        self.d = ImageDraw.Draw(self.im)
        for y in range(h * SS):  # vertical gradient, like the site header
            t = y / (h * SS - 1)
            c = tuple(round(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
            self.d.line([(0, y), (w * SS, y)], fill=c)

    def text(self, xy, s, font, fill=INK, anchor="la"):
        self.d.text((xy[0] * SS, xy[1] * SS), s, font=font, fill=fill, anchor=anchor)

    def width(self, s, font) -> float:
        return self.d.textlength(s, font=font) / SS

    def rect(self, box, fill=None, outline=None, radius=0, width=1):
        x0, y0, x1, y1 = (v * SS for v in box)
        self.d.rounded_rectangle((x0, y0, x1, y1), radius=radius * SS, fill=fill, outline=outline, width=width * SS)

    def line(self, pts, fill, width=1):
        self.d.line([(x * SS, y * SS) for x, y in pts], fill=fill, width=width * SS, joint="curve")

    def polygon(self, pts, fill):
        self.d.polygon([(x * SS, y * SS) for x, y in pts], fill=fill)

    def png(self) -> bytes:
        out = self.im.resize((self.w, self.h), Image.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, format="PNG", optimize=True)
        return buf.getvalue()


def _fit(c: Canvas, s: str, font_fn, size: int, max_w: float, **kw):
    """Largest font size (down to 60%) that fits max_w."""
    for sz in range(size, int(size * 0.6) - 1, -1):
        f = font_fn(sz, **kw)
        if c.width(s, f) <= max_w:
            return f
    return font_fn(int(size * 0.6), **kw)


def trend(c: Canvas, box, points: list, color, fill_alpha=48, est_from: Optional[int] = None):
    """Line + area for a list of (label, value|None). Gaps stay gaps. est_from: index where estimates start."""
    x0, y0, x1, y1 = box
    vals = [v for _, v in points if v is not None]
    if len(vals) < 2:
        c.text(((x0 + x1) / 2, (y0 + y1) / 2), "n/a: not enough data", inter(16), MUTED, anchor="mm")
        return
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    n = len(points)
    xs = [x0 + (x1 - x0) * i / (n - 1) for i in range(n)]
    ys = [None if v is None else y1 - (y1 - y0) * (v - lo) / (hi - lo) for _, v in points]
    if est_from is not None and 0 <= est_from < n:
        c.rect((xs[est_from], y0, x1, y1), fill=(30, 52, 70))
        c.text((x1, y0 - 6), "shaded: EIA estimates", mono(12), MUTED, anchor="rd")
    seg = []
    for x, y in list(zip(xs, ys)) + [(None, None)]:
        if y is None:
            if len(seg) >= 2:
                area = Image.new("RGBA", c.im.size, (0, 0, 0, 0))
                ImageDraw.Draw(area).polygon([(px * SS, py * SS) for px, py in seg + [(seg[-1][0], y1), (seg[0][0], y1)]],
                                             fill=color + (fill_alpha,))
                c.im.paste(Image.alpha_composite(c.im.convert("RGBA"), area).convert("RGB"))
                c.d = ImageDraw.Draw(c.im)
                c.line(seg, color, 4)
            seg = []
        else:
            seg.append((x, y))


def _fmt(v, d):
    return "n/a" if v is None else f"{v:,.{d}f}"


def _signed(v, d, suffix=""):
    if v is None:
        return "n/a"
    s = f"{v:+,.{d}f}".replace("-", "−")
    return s + suffix


def weekly_card(r: dict) -> bytes:
    c = Canvas(1200, 1200)
    m = 64
    c.text((m, 60), "CLAUDIO BUTASSI · ENERGY & DATA ANALYTICS", mono(19, True), OIL)
    c.text((m, 98), "Permian Weekly Energy Report", archivo(54), INK)
    c.text((m, 170), f"{r['week_label']} · EIA STEO data through {r['period_label']}", inter(24, "Medium"), SOFT)
    est = r.get("estimate_range")
    if est:
        c.text((m, 206), f"{est[0]} to {est[1]} are EIA estimates and can be revised", inter(19), MUTED)

    tiles = r["card_tiles"]  # 6 dicts: label, value, unit, d, mom, mom_unit, yoy, status
    cols, gap = 3, 20
    tw = (1200 - 2 * m - gap * (cols - 1)) / cols
    th = 196
    top = 252
    for i, t in enumerate(tiles[:6]):
        x = m + (i % cols) * (tw + gap)
        y = top + (i // cols) * (th + gap)
        c.rect((x, y, x + tw, y + th), fill=CARD, outline=HAIR, radius=14, width=2)
        c.rect((x, y, x + tw, y + 5), fill=OIL if t.get("oil", True) else GAS, radius=2)
        c.text((x + 22, y + 26), t["label"].upper(), mono(15, True), MUTED)
        val = _fmt(t["value"], t["d"])
        c.text((x + 22, y + 58), (t.get("prefix", "") + val) if t["value"] is not None else val,
               _fit(c, val, archivo, 56, tw - 44), INK)
        c.text((x + 22, y + 128), t["unit"], inter(17), SOFT)
        mm = f"m/m {_signed(t.get('mom'), t.get('mom_d', 1), t.get('mom_unit', '%'))}"
        yy = f"y/y {_signed(t.get('yoy'), 1, '%')}" if "yoy" in t else ""
        col = MUTED if t.get("mom") is None else (UP if t["mom"] > 0 else DOWN if t["mom"] < 0 else MUTED)
        c.text((x + 22, y + 158), mm, mono(17, True), col)
        if yy:
            c.text((x + 22 + c.width(mm, mono(17, True)) + 18, y + 158), yy, mono(17), SOFT)

    cy = top + 2 * (th + gap) + 20
    half = (1200 - 2 * m - gap) / 2
    for j, key in enumerate(("crude", "rigs")):
        s = r["trends"][key]
        x = m + j * (half + gap)
        c.rect((x, cy, x + half, cy + 290), fill=CARD, outline=HAIR, radius=14, width=2)
        c.text((x + 22, cy + 22), s["title"], inter(19, "SemiBold"), INK)
        c.text((x + 22, cy + 50), s["subtitle"], inter(15), MUTED)
        trend(c, (x + 22, cy + 86, x + half - 22, cy + 262), s["points"], OIL if key == "crude" else GAS,
              est_from=s.get("est_from"))
        c.text((x + 22, cy + 268), s["points"][0][0], mono(13), MUTED)
        c.text((x + half - 22, cy + 268), s["points"][-1][0], mono(13), MUTED, anchor="ra")

    fy = cy + 318
    alerts = r["alert_counts"]
    c.text((m, fy), f"Alerts: {alerts['triggered']} triggered · {alerts['near']} near threshold · of {alerts['total']} rules",
           inter(20, "SemiBold"), INK)
    gaps = r["gaps"]
    c.text((m, fy + 34), ("Data gaps: none detected" if not gaps else f"Data gaps: {len(gaps)} noted in the report"),
           inter(18), SOFT if not gaps else OIL)
    c.text((m, 1200 - 54), "Source: U.S. EIA, Short-Term Energy Outlook · chavobutassi.github.io/permian-analytics",
           inter(16), MUTED)
    c.text((1200 - m, 1200 - 54), f"data {r['versions']['permian']}", mono(14), MUTED, anchor="ra")
    return c.png()


def og_image(r: dict) -> bytes:
    c = Canvas(1200, 630)
    m = 70
    c.text((m, 62), "CLAUDIO BUTASSI · ENERGY & DATA ANALYTICS", mono(22, True), OIL)
    c.text((m, 104), "Permian Basin", archivo(68), INK)
    c.text((m, 180), "Energy Intelligence", archivo(68), OIL)
    k = r["og_line"]
    c.text((m, 274), k, _fit(c, k, inter, 27, 1200 - 2 * m, weight="Medium"), SOFT)
    s = r["trends"]["crude_long"]
    trend(c, (m, 330, 1200 - m, 540), s["points"], OIL, fill_alpha=40)
    c.text((m, 556), s["caption"], inter(18), MUTED)
    return c.png()

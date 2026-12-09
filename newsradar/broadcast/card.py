"""1920x1080 title card (specs/001 NB-6). Headline wrapped to at most three
lines, shrinking the font until it fits; outlets, country, build time and
the AI-written badge each in a fixed band so nothing can overlap."""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
MARGIN = 120
BG = (14, 18, 26)
FG = (240, 242, 245)
DIM = (150, 160, 175)
ACCENT = (220, 70, 60)
BOLD = os.environ.get("NEWSRADAR_CARD_FONT_BOLD", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
REGULAR = os.environ.get("NEWSRADAR_CARD_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
MAX_LINES = 3
HEADLINE_TOP, HEADLINE_BOTTOM = 300, 760   # the headline's band


def _font(path: str, size: int):
    return ImageFont.truetype(path, size)


def wrap(draw, text: str, font, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        cur = word
        while draw.textlength(cur, font=font) > width:   # one word wider than the line
            cut = len(cur)
            while cut > 1 and draw.textlength(cur[:cut], font=font) > width:
                cut -= 1
            lines.append(cur[:cut])
            cur = cur[cut:]
    if cur:
        lines.append(cur)
    return lines


def fit_headline(draw, text: str, width: int = W - 2 * MARGIN, height: int = HEADLINE_BOTTOM - HEADLINE_TOP):
    """(font, lines) with at most MAX_LINES lines inside width x height."""
    for size in range(96, 27, -4):
        font = _font(BOLD, size)
        lines = wrap(draw, text, font, width)
        line_h = int(size * 1.2)
        if len(lines) <= MAX_LINES and line_h * len(lines) <= height:
            return font, lines, line_h
    font = _font(BOLD, 28)
    lines = wrap(draw, text, font, width)
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES]
        while lines[-1] and draw.textlength(lines[-1] + "...", font=font) > width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip() + "..."
    return font, lines, int(28 * 1.2)


def _fit_line(draw, text: str, path: str, size: int, width: int):
    while size > 18 and draw.textlength(text, font=_font(path, size)) > width:
        size -= 2
    font = _font(path, size)
    while text and draw.textlength(text, font=font) > width:
        text = text[:-4].rstrip() + "..."
    return font, text


def render(path: Path, headline: str, *, country: str = "", outlets: list[str] = (), built: str = "",
           n_sources: int = 0, stall: str | None = None) -> Path:
    """Story card, or with `stall` set the stall card, which shows the stall
    message instead of a headline and no build time."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 14], fill=ACCENT)
    f_top = _font(BOLD, 40)
    d.text((MARGIN, 110), "NEWS", font=f_top, fill=ACCENT)
    if stall:
        font, lines, line_h = fit_headline(d, stall)
        y = HEADLINE_TOP
        for line in lines:
            d.text((MARGIN, y), line, font=font, fill=FG)
            y += line_h
        f, t = _fit_line(d, "The bulletin will resume when a new one is built.", REGULAR, 40, W - 2 * MARGIN)
        d.text((MARGIN, 820), t, font=f, fill=DIM)
        img.save(path)
        return path
    if country:
        f, t = _fit_line(d, country.upper(), BOLD, 40, W - 2 * MARGIN - 400)
        d.text((MARGIN + 170, 110), t, font=f, fill=DIM)
    font, lines, line_h = fit_headline(d, headline)
    y = HEADLINE_TOP
    for line in lines:
        d.text((MARGIN, y), line, font=font, fill=FG)
        y += line_h
    src = "Sources: " + ", ".join(outlets) if outlets else "Sources: none"
    f, t = _fit_line(d, src, REGULAR, 40, W - 2 * MARGIN)
    d.text((MARGIN, 820), t, font=f, fill=DIM)
    if built:
        f, t = _fit_line(d, f"Built {built}", REGULAR, 36, 900)
        d.text((MARGIN, 930), t, font=f, fill=DIM)
    badge = f"AI-written from {n_sources} source{'s' if n_sources != 1 else ''}"
    fb = _font(BOLD, 34)
    bw = d.textlength(badge, font=fb)
    x1, y1 = W - MARGIN, 990
    x0, y0 = x1 - bw - 48, 910
    d.rounded_rectangle([x0, y0, x1, y1], radius=14, fill=ACCENT)
    d.text((x0 + 24, y0 + 20), badge, font=fb, fill=(255, 255, 255))
    img.save(path)
    return path

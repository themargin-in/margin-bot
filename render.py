"""Renders one post card (1080x1350 JPEG) from a story dict.

story = {
  "category": "FUNDING",
  "headline": "Zepto raises $450M to fight Blinkit on 10-min delivery",
  "dek": "One-line summary in plain words.",
  "number": "$450M",            # optional hero figure, or None
  "number_label": "fresh funding",
  "trend": "up" | "down" | "none",
  "source": "Mint",
}
"""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350
PAD = 84
FONTS = Path(__file__).parent / "fonts"
GREEN, RED = "#30D158", "#FF453A"


def _font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _clamp(draw, lines, font, max_w, max_lines):
    if len(lines) <= max_lines:
        return lines
    lines = lines[:max_lines]
    last = lines[-1]
    while last and draw.textlength(last + "…", font=font) > max_w:
        last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
    lines[-1] = last.rstrip(",.;:—-") + "…"
    return lines


def _spaced(draw, xy, text, font, fill, spacing=3, anchor_right=False):
    """Draw letter-spaced text. Returns width."""
    widths = [draw.textlength(c, font=font) for c in text]
    total = sum(widths) + spacing * (len(text) - 1)
    x, y = xy
    if anchor_right:
        x -= total
    for c, cw in zip(text, widths):
        draw.text((x, y), c, font=font, fill=fill)
        x += cw + spacing
    return total


def render(story, brand, out_path, when=None):
    when = when or datetime.now(ZoneInfo("Asia/Kolkata"))
    img = Image.new("RGB", (W, H), brand["background"])
    d = ImageDraw.Draw(img)
    max_w = W - 2 * PAD
    text_c, muted, accent = brand["text"], brand["muted"], brand["accent"]

    # ── header: logo left, category + date right
    logo_f = _font("InterDisplay-Black.otf", 66)
    d.text((PAD, 74), brand["name"], font=logo_f, fill=text_c)
    lw = d.textlength(brand["name"], font=logo_f)
    d.text((PAD + lw + 2, 74), ".", font=logo_f, fill=accent)

    cat_f = _font("Inter-SemiBold.otf", 24)
    date_f = _font("Inter-Medium.otf", 22)
    _spaced(d, (W - PAD, 84), story["category"].upper(), cat_f, text_c, 4, anchor_right=True)
    _spaced(d, (W - PAD, 120), when.strftime("%d %b %y").upper(), date_f, muted, 3, anchor_right=True)

    d.rectangle([PAD, 186, W - PAD, 188], fill="#262626")

    # ── layout: number pinned under the header, headline + dek pinned above the footer
    #    (keeps every post in the grid lined up the same way)
    number = (story.get("number") or "").strip()
    if number.startswith("-"):
        number = "\u2212" + number[1:]  # proper minus sign
    if number:
        size = 250
        while size > 110 and d.textlength(number, font=_font("InterDisplay-Black.otf", size)) > max_w:
            size -= 6
        nf = _font("InterDisplay-Black.otf", size)
        y = 250
        bbox = d.textbbox((0, 0), number, font=nf)
        cap = d.textbbox((0, 0), "0", font=nf)  # align on digit height so $ / ₹ don't shift things
        d.text((PAD - bbox[0], y - cap[1]), number, font=nf, fill=text_c)
        y += (cap[3] - cap[1]) + 40
        label = (story.get("number_label") or "").upper()
        if label:
            trend = story.get("trend", "none")
            colour = GREEN if trend == "up" else RED if trend == "down" else accent
            arrow = "\u25b2 " if trend == "up" else "\u25bc " if trend == "down" else ""
            _spaced(d, (PAD + 4, y), arrow + label, _font("Inter-SemiBold.otf", 30), colour, 3)

    # headline: biggest size that fits (4 lines with a number, 6 without)
    max_lines = 4 if number else 6
    hsize = 84 if number else 112
    while True:
        hf = _font("InterDisplay-ExtraBold.otf", hsize)
        hl = _wrap(d, story["headline"], hf, max_w)
        if len(hl) <= max_lines or hsize <= 56:
            break
        hsize -= 4
    hl = _clamp(d, hl, hf, max_w, max_lines)
    lh = int(hsize * 1.1)

    dek = (story.get("dek") or "").strip()
    df = _font("Inter-Regular.otf", 34)
    dl = _clamp(d, _wrap(d, dek, df, max_w), df, max_w, 3) if dek else []

    bottom = H - 176
    y = bottom - len(dl) * 46 - (34 if dl else 0) - len(hl) * lh
    for i, line in enumerate(hl):
        d.text((PAD, y + i * lh), line, font=hf, fill=text_c)
    y += len(hl) * lh + 34
    for i, line in enumerate(dl):
        d.text((PAD, y + i * 46), line, font=df, fill=muted)

    # ── footer
    d.rectangle([PAD, H - 128, PAD + 56, H - 122], fill=accent)
    foot_f = _font("Inter-Medium.otf", 24)
    src = story.get("source")
    if src:
        d.text((PAD, H - 104), f"Source: {src}", font=foot_f, fill=muted)
    hw = d.textlength(brand["handle"], font=foot_f)
    d.text((W - PAD - hw, H - 104), brand["handle"], font=foot_f, fill=muted)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=92, optimize=True)  # Instagram API accepts JPEG only
    return out_path

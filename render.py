"""Render one post as a 1080x1350 JPEG card (Arabic, right-to-left).

Requires Pillow built with libraqm (the default wheels on Linux/macOS have it).
Usage:  python render.py            -> renders every post into previews/
        python render.py 12 13      -> renders only those post ids
"""
import json
import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont, features

ROOT = Path(__file__).parent
FONTS = ROOT / "fonts"
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))

W, H = 1080, 1350
MARGIN = 72
NAVY = (10, 36, 46)          # deep petrol
NAVY_2 = (19, 64, 79)        # lighter petrol
YELLOW = (255, 122, 26)      # brand orange
WHITE = (255, 255, 255)
MUTED = (168, 205, 212)
CARD = (255, 255, 255, 18)

CATEGORIES = {
    "start":   ("تأسيس الشركات", (0, 150, 136)),
    "tax":     ("الضرائب",        (196, 69, 54)),
    "books":   ("المحاسبة",       (46, 139, 87)),
    "bank":    ("البنوك",         (123, 82, 171)),
    "compare": ("مقارنة",         (41, 128, 185)),
    "staff":   ("الموظفون",       (22, 160, 133)),
    "tip":     ("نصيحة وتنبيه",   (192, 57, 43)),
}

if not features.check("raqm"):
    sys.exit("Pillow is missing libraqm – Arabic text would render broken. "
             "Install Pillow from the official wheels (pip install pillow).")


def font(weight, size):
    return ImageFont.truetype(str(FONTS / f"Tajawal-{weight}.ttf"), size,
                              layout_engine=ImageFont.Layout.RAQM)


_CMAP = TTFont(str(FONTS / "Tajawal-Bold.ttf")).getBestCmap()


def big_font(text, size):
    """Tajawal when it has every glyph, otherwise DejaVu (arrows, ✔ …)."""
    if all(ord(c) in _CMAP or c.isspace() for c in text):
        return font("ExtraBold", size)
    return ImageFont.truetype(str(FONTS / "DejaVuSans-Bold.ttf"), size,
                              layout_engine=ImageFont.Layout.RAQM)


def is_rtl(text):
    return any("؀" <= c <= "ۿ" for c in text)


def text_w(draw, text, f):
    d = "rtl" if is_rtl(text) else "ltr"
    return draw.textlength(text, font=f, direction=d)


def draw_text(draw, xy, text, f, fill, anchor="ra"):
    d = "rtl" if is_rtl(text) else "ltr"
    draw.text(xy, text, font=f, fill=fill, anchor=anchor, direction=d,
              language="ar" if d == "rtl" else None)


def tokens(text):
    """Split on spaces but keep runs of Latin words together, so a Swedish
    term like "(Verklig huvudman)" is never broken across two RTL lines."""
    out = []
    for w in text.split(" "):
        latin = not is_rtl(w) and any(c.isalpha() for c in w)
        if out and latin and out[-1][1]:
            out[-1] = (out[-1][0] + " " + w, True)
        else:
            out.append((w, latin))
    return [t for t, _ in out]


def wrap(draw, text, f, max_w):
    words, lines, cur = tokens(text), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if text_w(draw, test, f) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def gradient():
    img = Image.new("RGB", (W, H), NAVY)
    top, bot = NAVY_2, NAVY
    px = img.load()
    for y in range(H):
        t = y / H
        c = tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3))
        for x in range(W):
            px[x, y] = c
    return img


_BG = None


def render(post, out_path):
    global _BG
    if _BG is None:
        _BG = gradient()
    img = _BG.copy().convert("RGBA")
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    right = W - MARGIN
    content_w = W - 2 * MARGIN

    # Swedish flag stripe
    d.rectangle([0, 0, W, 16], fill=YELLOW)

    # Header: brand + handle
    draw_text(d, (right, 58), CONFIG["brand_ar"], font("ExtraBold", 44), YELLOW)
    d.text((MARGIN, 66), CONFIG["handle"], font=font("Medium", 30), fill=MUTED, anchor="la")

    # Category chip
    cat_name, cat_color = CATEGORIES[post["cat"]]
    chip_f = font("Bold", 30)
    cw = text_w(d, cat_name, chip_f) + 48
    y = 148
    d.rounded_rectangle([right - cw, y, right, y + 56], radius=28, fill=cat_color)
    draw_text(d, (right - 24, y + 11), cat_name, chip_f, WHITE)
    # Swedish term next to chip (LTR)
    sv_f = font("Medium", 30)
    sv = post["sv"]
    max_sv = content_w - cw - 24
    while text_w(d, sv, sv_f) > max_sv and sv_f.size > 20:
        sv_f = font("Medium", sv_f.size - 2)
    d.text((right - cw - 24, y + 13), sv, font=sv_f, fill=MUTED, anchor="ra")

    # Title
    y += 96
    title_f = font("ExtraBold", 62)
    lines = wrap(d, post["title"], title_f, content_w)
    if len(lines) > 3:
        title_f = font("ExtraBold", 52)
        lines = wrap(d, post["title"], title_f, content_w)
    for ln in lines:
        draw_text(d, (right, y), ln, title_f, WHITE)
        y += int(title_f.size * 1.35)

    # Highlight box
    big = post.get("big")
    if big:
        y += 20
        size = 120
        bf = big_font(big, size)
        while text_w(d, big, bf) > content_w - 80 and size > 48:
            size -= 6
            bf = big_font(big, size)
        box_h = int(size * 1.45)
        d.rounded_rectangle([MARGIN, y, right, y + box_h], radius=36, fill=YELLOW)
        cx, cy = W // 2, y + box_h // 2
        dirn = "rtl" if is_rtl(big) else "ltr"
        d.text((cx, cy), big, font=bf, fill=WHITE, anchor="mm", direction=dirn)
        y += box_h + 40

    # Bullets
    bullet_f = font("Bold", 38)
    gap = 18
    for b in post["bullets"]:
        blines = wrap(d, b, bullet_f, content_w - 110)
        line_h = int(bullet_f.size * 1.4)
        card_h = line_h * len(blines) + 36
        d.rounded_rectangle([MARGIN, y, right, y + card_h], radius=22, fill=CARD)
        d.ellipse([right - 52, y + 30, right - 30, y + 52], fill=YELLOW)
        ty = y + 18
        for ln in blines:
            draw_text(d, (right - 72, ty), ln, bullet_f, WHITE)
            ty += line_h
        y += card_h + gap

    # Footer
    foot_y = H - 70
    d.line([MARGIN, foot_y - 28, right, foot_y - 28], fill=(255, 255, 255, 50), width=2)
    src = f"المصدر: {post['source']}"
    draw_text(d, (right, foot_y), src, font("Medium", 28), MUTED)
    d.text((MARGIN, foot_y), CONFIG["footer_note"], font=font("Medium", 26),
           fill=MUTED, anchor="la")

    if y > foot_y - 40:
        print(f"WARNING post {post['id']}: content overflows footer (y={y})", file=sys.stderr)

    out = Image.alpha_composite(img, layer).convert("RGB")
    out.save(out_path, "JPEG", quality=92, optimize=True)
    return y


def load_posts():
    return json.loads((ROOT / "content" / "posts.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    posts = load_posts()
    want = {int(a) for a in sys.argv[1:]}
    outdir = ROOT / "previews"
    outdir.mkdir(exist_ok=True)
    for p in posts:
        if want and p["id"] not in want:
            continue
        y = render(p, outdir / f"post_{p['id']:03d}.jpg")
        print(p["id"], "bottom", y)

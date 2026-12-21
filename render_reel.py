"""Render a reel (1080x1920 MP4, H.264 + AAC) from content/reels.json.

Same look as the image posts: petrol gradient, orange accent, Tajawal font.
Each scene's elements slide up and fade in one after another; a progress bar
at the top shows how far into the reel the viewer is. A soft synthesized pad
is used as background sound (Instagram ranks silent reels lower).

Usage:  python render_reel.py          -> renders every reel into reels/
        python render_reel.py 2        -> renders only reel 2
Needs ffmpeg on PATH.
"""
import json
import math
import re
import random
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw

from render import (CATEGORIES, CONFIG, MUTED, NAVY, NAVY_2, WHITE, YELLOW,
                    big_font, draw_text, font, text_w, wrap)

ROOT = Path(__file__).parent
W, H = 1080, 1920
FPS = 30
MARGIN = 90
RIGHT = W - MARGIN
CONTENT_W = W - 2 * MARGIN
CARD = (255, 255, 255, 22)
ANIM = 0.45      # seconds for one element to slide in
STAGGER = 0.35   # delay between elements of the same scene

DUR = {"hook": 3.0, "point": 5.0, "vs": 4.0, "cta": 3.5}


NUM = re.compile(r"\d+(?:[ \u00a0]\d{3})+(?:,\d+)?")


def fix_nums(text):
    """Keep "25 000" in one piece inside Arabic text. Without a bidi isolate the
    space splits the number and RTL layout shows it as "000 25"."""
    return NUM.sub(lambda m: "\u2066" + m.group(0).replace(" ", "\u00a0") + "\u2069", text)


def load_reels():
    return json.loads((ROOT / "content" / "reels.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- background
def background():
    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        c = tuple(int(NAVY_2[i] * (1 - t) + NAVY[i] * t) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)
    return img


def chrome(reel):
    """Static parts shown on every frame: brand, handle, category chip, footer."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    y = 190
    draw_text(d, (RIGHT, y), CONFIG["brand_ar"], font("ExtraBold", 50), YELLOW)
    d.text((MARGIN, y + 10), CONFIG["handle"], font=font("Medium", 34), fill=MUTED, anchor="la")
    cat_name, cat_color = CATEGORIES[reel["cat"]]
    chip_f = font("Bold", 32)
    cw = text_w(d, cat_name, chip_f) + 52
    y += 96
    d.rounded_rectangle([RIGHT - cw, y, RIGHT, y + 60], radius=30, fill=cat_color)
    draw_text(d, (RIGHT - 26, y + 12), cat_name, chip_f, WHITE)
    sv_f = font("Medium", 32)
    while text_w(d, reel["sv"], sv_f) > CONTENT_W - cw - 24 and sv_f.size > 20:
        sv_f = font("Medium", sv_f.size - 2)
    d.text((RIGHT - cw - 24, y + 14), reel["sv"], font=sv_f, fill=MUTED, anchor="ra")
    # footer (kept above Instagram's caption area)
    fy = 1560
    src = f"المصدر: {reel['source']}"
    sf = font("Medium", 28)
    while text_w(d, src, sf) > CONTENT_W and sf.size > 18:
        sf = font("Medium", sf.size - 2)
    d.line([MARGIN, fy - 26, RIGHT, fy - 26], fill=(255, 255, 255, 50), width=2)
    draw_text(d, (RIGHT, fy), src, sf, MUTED)
    d.text((MARGIN, fy + 44), CONFIG["footer_note"], font=font("Medium", 26), fill=MUTED, anchor="la")
    return layer


# ---------------------------------------------------------------- elements
def element(h):
    """A transparent full-width strip of height h to draw one element into."""
    img = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def el_text(text, f, fill, max_w=CONTENT_W, align="right", line=1.35):
    text = fix_nums(text)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = wrap(probe, text, f, max_w)
    lh = int(f.size * line)
    img, d = element(lh * len(lines) + 12)
    for i, ln in enumerate(lines):
        if align == "center":
            draw_text(d, (W // 2, i * lh), ln, f, fill, anchor="ma")
        else:
            draw_text(d, (RIGHT, i * lh), ln, f, fill)
    return img


def el_bigbox(text, size=200):
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    bf = big_font(text, size)
    while text_w(probe, text, bf) > CONTENT_W - 120 and size > 60:
        size -= 8
        bf = big_font(text, size)
    box_h = int(size * 1.5)
    img, d = element(box_h)
    d.rounded_rectangle([MARGIN, 0, RIGHT, box_h], radius=44, fill=YELLOW)
    d.text((W // 2, box_h // 2), text, font=bf, fill=WHITE, anchor="mm",
           direction="rtl" if any("؀" <= c <= "ۿ" for c in text) else "ltr")
    return img


def el_badge(text):
    img, d = element(150)
    d.ellipse([RIGHT - 140, 0, RIGHT, 140], fill=YELLOW)
    f = big_font(text, 84)
    d.text((RIGHT - 70, 72), text, font=f, fill=WHITE, anchor="mm")
    return img


def el_card(text, f=None):
    text = fix_nums(text)
    f = f or font("Bold", 46)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = wrap(probe, text, f, CONTENT_W - 90)
    lh = int(f.size * 1.45)
    h = lh * len(lines) + 56
    img, d = element(h)
    d.rounded_rectangle([MARGIN, 0, RIGHT, h], radius=30, fill=CARD)
    d.rectangle([RIGHT - 10, 24, RIGHT, h - 24], fill=YELLOW)
    for i, ln in enumerate(lines):
        draw_text(d, (RIGHT - 44, 28 + i * lh), ln, f, WHITE)
    return img


def el_note(text):
    text = fix_nums(text)
    f = font("Bold", 40)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw = min(text_w(probe, text, f), CONTENT_W - 60)
    lines = wrap(probe, text, f, CONTENT_W - 60)
    lh = int(f.size * 1.4)
    h = lh * len(lines) + 40
    img, d = element(h)
    d.rounded_rectangle([RIGHT - tw - 60, 0, RIGHT, h], radius=h // 2 if len(lines) == 1 else 30,
                        outline=YELLOW, width=4)
    for i, ln in enumerate(lines):
        draw_text(d, (RIGHT - 30, 18 + i * lh), ln, f, YELLOW)
    return img


def el_vs_head(labels=None):
    right_lbl, left_lbl = labels or ("الشركة الفردية", "الشركة المساهمة")
    img, d = element(70)
    colw = (CONTENT_W - 30) // 2
    f = font("ExtraBold", 40)
    draw_text(d, (RIGHT - colw // 2, 8), right_lbl, f, MUTED, anchor="ma")
    draw_text(d, (MARGIN + colw // 2, 8), left_lbl, f, MUTED, anchor="ma")
    return img


def el_vs_col(text, side):
    text = fix_nums(text)
    colw = (CONTENT_W - 30) // 2
    f = font("ExtraBold", 54)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    while text_w(probe, text, f) > (colw - 40) * 2 and f.size > 34:
        f = font("ExtraBold", f.size - 4)
    lines = wrap(probe, text, f, colw - 40)
    lh = int(f.size * 1.35)
    h = max(260, lh * len(lines) + 80)
    img, d = element(h)
    x1 = RIGHT - colw if side == "right" else MARGIN
    fill = YELLOW if side == "left" else (255, 255, 255, 34)
    d.rounded_rectangle([x1, 0, x1 + colw, h], radius=34, fill=fill)
    ty = (h - lh * len(lines)) // 2
    for i, ln in enumerate(lines):
        draw_text(d, (x1 + colw // 2, ty + i * lh), ln, f, WHITE, anchor="ma")
    return img


# ---------------------------------------------------------------- scenes
def build_scene(reel, sc):
    """Return (duration, [(element_image, y, delay)])."""
    t = sc["type"]
    items = []
    if t == "hook":
        els = [el_bigbox(reel["hook_big"], 220),
               el_text(reel["hook"], font("ExtraBold", 78), WHITE, align="center", line=1.4)]
        gaps = [70]
    elif t == "point":
        els = [el_badge(sc["badge"]), el_text(sc["title"], font("ExtraBold", 66), WHITE),
               el_card(sc["body"])]
        gaps = [40, 50]
        if sc.get("note"):
            els.append(el_note(sc["note"]))
            gaps.append(46)
    elif t == "vs":
        els = [el_text(sc["title"], font("ExtraBold", 72), WHITE, align="center"), el_vs_head(reel.get("vs_labels"))]
        gaps = [50, 20]
        right, left = el_vs_col(sc["right"], "right"), el_vs_col(sc["left"], "left")
        h = max(right.height, left.height)
        # two columns animate separately, so return them as one row with two parts
        els.append(("row", right, left, h))
    elif t == "cta":
        els = [el_text(reel["cta"], font("ExtraBold", 72), WHITE, align="center", line=1.4),
               el_text("تابعنا", font("ExtraBold", 54), YELLOW, align="center"),
               el_bigbox(CONFIG["handle"], 84),
               el_text("منشور جديد يومياً 12:00 و 20:00", font("Bold", 40), MUTED, align="center")]
        gaps = [70, 16, 50]
    else:
        raise ValueError(t)

    heights = [e[3] if isinstance(e, tuple) else e.height for e in els]
    total = sum(heights) + sum(gaps[:len(els) - 1])
    top_min, bottom_max = 420, 1490            # keep clear of header and footer
    y = max(top_min, top_min + (bottom_max - top_min - total) // 2)
    delay = 0.0
    for i, e in enumerate(els):
        if isinstance(e, tuple):
            _, r, l, h = e
            items.append((r, y, delay))
            delay += STAGGER
            items.append((l, y, delay))
        else:
            items.append((e, y, delay))
            h = e.height
        delay += STAGGER
        y += h + (gaps[i] if i < len(gaps) else 0)
    if y > bottom_max + 10:
        print(f"WARNING reel {reel['id']} scene {t}: content reaches y={y}", file=sys.stderr)
    return sc.get("dur", DUR[t]), items


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def scenes_for(reel):
    return ([{"type": "hook"}] + reel["scenes"] + [{"type": "cta"}])


# ---------------------------------------------------------------- audio
def make_audio(path, seconds):
    """Soft ambient pad: slow chord changes (Am-F-C-G), gentle swell, fades."""
    sr = 48000
    chords = [[220.00, 261.63, 329.63], [174.61, 220.00, 261.63],
              [196.00, 261.63, 329.63], [196.00, 246.94, 293.66]]
    n = int(seconds * sr)
    seg = 4.0
    rnd = random.Random(7)
    phases = [rnd.random() * 6.28 for _ in range(12)]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            t = i / sr
            k = int(t // seg)
            local = (t % seg) / seg
            cur, nxt = chords[k % 4], chords[(k + 1) % 4]
            xf = max(0.0, (local - 0.8) / 0.2)       # crossfade in last 20 %
            s = 0.0
            for j in range(3):
                for det, ph in ((1.0, 0), (1.003, 3), (0.5, 6)):
                    a = 0.5 if det == 0.5 else 1.0
                    s += a * (1 - xf) * math.sin(2 * math.pi * cur[j] * det * t + phases[j + ph])
                    s += a * xf * math.sin(2 * math.pi * nxt[j] * det * t + phases[j + ph])
            s /= 7.5
            s *= 0.75 + 0.25 * math.sin(2 * math.pi * 0.25 * t)   # slow swell
            env = min(1.0, t / 1.5, (seconds - t) / 1.5)
            v = s * env * 0.16
            left = int(max(-1, min(1, v * (1 + 0.1 * math.sin(t)))) * 32767)
            right = int(max(-1, min(1, v * (1 - 0.1 * math.sin(t)))) * 32767)
            buf += struct.pack("<hh", left, right)
        w.writeframes(bytes(buf))


# ---------------------------------------------------------------- video
def render_reel(reel, out_path):
    bg = background().convert("RGBA")
    base = Image.alpha_composite(bg, chrome(reel))
    built = [build_scene(reel, sc) for sc in scenes_for(reel)]
    total = sum(d for d, _ in built)
    frames = int(total * FPS)

    tmpdir = Path(tempfile.mkdtemp())
    audio = tmpdir / "pad.wav"
    make_audio(audio, total)

    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(audio),
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-level", "4.1", "-g", str(FPS * 2),
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
           "-shortest", "-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    starts, acc = [], 0.0
    for d, _ in built:
        starts.append(acc)
        acc += d
    bar_y, bar_h, gap = 120, 8, 10
    seg_w = (CONTENT_W - gap * (len(built) - 1)) / len(built)

    for f in range(frames):
        t = f / FPS
        si = max(i for i, s in enumerate(starts) if s <= t + 1e-9)
        dur, items = built[si]
        lt = t - starts[si]
        frame = base.copy()
        out_fade = ease((dur - lt) / 0.25) if si < len(built) - 1 else 1.0
        for img, y, delay in items:
            p = ease((lt - delay) / ANIM)
            if p <= 0:
                continue
            alpha = p * out_fade
            layer = img
            if alpha < 0.999:
                a = img.getchannel("A").point(lambda v, k=alpha: int(v * k))
                layer = img.copy()
                layer.putalpha(a)
            dy = int((1 - p) * 60)
            frame.alpha_composite(layer, (0, y + dy))
        # progress bar (RTL: fills from the right)
        d = ImageDraw.Draw(frame)
        for i in range(len(built)):
            x2 = RIGHT - i * (seg_w + gap)
            x1 = x2 - seg_w
            d.rounded_rectangle([x1, bar_y, x2, bar_y + bar_h], radius=4, fill=(255, 255, 255, 60))
            fill = 1.0 if i < si else (lt / built[i][0] if i == si else 0.0)
            if fill > 0:
                d.rounded_rectangle([x2 - seg_w * min(1, fill), bar_y, x2, bar_y + bar_h],
                                    radius=4, fill=YELLOW)
        proc.stdin.write(frame.convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    return total


if __name__ == "__main__":
    want = {int(a) for a in sys.argv[1:]}
    outdir = ROOT / "reels"
    outdir.mkdir(exist_ok=True)
    for r in load_reels():
        if want and r["id"] not in want:
            continue
        out = outdir / f"reel_{r['id']:02d}.mp4"
        secs = render_reel(r, out)
        print(r["id"], f"{secs:.1f}s", out, f"{out.stat().st_size / 1e6:.1f} MB")

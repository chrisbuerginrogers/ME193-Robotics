#!/usr/bin/env python3
"""Render Rover's two explainer videos from scratch.

    python make_videos.py                 # both videos + contact sheets + VO script + QA
    python make_videos.py --only system   # just rover_system_1min.mp4
    python make_videos.py --only transformer
    python make_videos.py --check-only    # run every check, skip the ffmpeg encode

Outputs (next to this file):
    rover_system_1min.mp4, transformer_explainer.mp4      1920x1080, 30 fps, H.264, no audio
    contact_sheet_system.png, contact_sheet_transformer.png
    transformer_voiceover_script.md
    qa_report.md

Style rules this file enforces (and checks):
  * Paper-cutout look. Every sprite and text block is drawn ONCE per scene
    into an RGBA image and pasted at integer pixel positions every frame.
  * Motion runs in stop-motion steps: each pose is held for 4 of the 30 fps
    frames (7.5 poses per second), eased in/out along straight lines or arcs.
  * No randomness except one seeded generator per scene (frozen colours),
    and a seeded paper texture drawn once.
  * Text never moves, scales or rotates. Each caption stays still for at
    least max(3 s, 0.4 s x words + 1.5 s) of fully visible time.
  * Scenes are joined by 0.4 s crossfades.

Every number shown on screen comes from the Robot Dog folder of the repo:
README.md, docs/bringup_log.md, docs/DEMO.md, board/python/*.py and
tools/bench/results/v2/Qwen3.5-0.8B-Q4_0.summary.json. Things that are only
illustrations (token split, vector values, attention weights, next-token
bars) are labelled "illustrative" on screen.

Needs: Python 3, Pillow, numpy, ffmpeg/ffprobe on PATH, and the Inter or
DejaVu fonts (falls back to DejaVu Sans if Inter is missing).
"""

import argparse
import math
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))

# ------------------------------------------------------------- constants ----
W, H = 1920, 1080
FPS = 30
HOLD = 4                      # frames per stop-motion pose: each pose is held 4 frames,
POSE = HOLD / FPS             # i.e. a new pose every 0.133 s (7.5 poses/s at 30 fps)
XF = 12                       # crossfade length in frames (0.4 s)
MARGIN = 100

# colours: dark ink on light paper / light tints only (all checked >= 7:1)
PAPER = (244, 238, 226)
INK = (28, 28, 36)
WHITE = (255, 255, 255)
BLUE_T = (205, 223, 246)
GREEN_T = (208, 236, 204)
YELLOW_T = (252, 230, 170)
PINK_T = (248, 210, 210)
PURPLE_T = (226, 214, 243)
GRAY_T = (226, 226, 226)
MARK_GRAY = (77, 77, 77)      # the leading-space marker in token tiles
# accents for shapes only (never text)
BLUE = (52, 104, 178)
GREEN = (46, 136, 78)
ORANGE = (232, 128, 40)
RED = (196, 44, 44)
PURPLE = (122, 84, 176)
DARK = (58, 58, 68)
MID = (130, 130, 140)
BODY = (222, 170, 110)        # Rover's cardboard body
BODY_D = (128, 84, 46)
PCB = (36, 104, 66)
SKIN = (232, 190, 150)
SHIRT = (70, 110, 170)

FONT_FILES = {
    "title": ["/usr/share/fonts/opentype/inter/Inter-Bold.otf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "body": ["/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "mono": ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"],
}
MIN_SIZE = {"title": 80, "body": 48, "label": 40}

_fonts = {}


def font(kind, size):
    key = (kind, size)
    if key not in _fonts:
        for path in FONT_FILES[kind]:
            if os.path.exists(path):
                _fonts[key] = ImageFont.truetype(path, size)
                break
        else:
            raise SystemExit(f"no font found for {kind}: {FONT_FILES[kind]}")
    return _fonts[key]


# ------------------------------------------------------------- contrast -----
def _lin(c):
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    r, g, b = (_lin(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


CONTRAST_LOG = {}             # (fg, bg) -> ratio, for the QA report


def note_contrast(fg, bg):
    r = contrast(fg, bg)
    CONTRAST_LOG[(tuple(fg), tuple(bg))] = r
    return r


# --------------------------------------------------------------- words ------
def word_count(text, code=False):
    """Words a viewer has to read. Normal text: whitespace-separated tokens
    with a letter or digit in them ("+", "·", "→" don't count). Code/JSON:
    every run of letters/digits counts, so JSON isn't undercounted."""
    if code:
        return len(re.findall(r"[A-Za-z0-9]+(?:\.[0-9]+)?", text))
    return sum(1 for t in text.split() if re.search(r"[A-Za-z0-9]", t))


def read_time(words):
    return max(3.0, 0.4 * words + 1.5)


# ------------------------------------------------------------- sprites ------
class Sprite:
    """An RGBA image plus the box of the artwork inside it (the rest is the
    paper edge and shadow). Positions refer to the artwork's centre."""

    def __init__(self, img, body=None):
        self.img = img
        self.body = body or (0, 0, img.width, img.height)

    @property
    def bc(self):
        x0, y0, x1, y1 = self.body
        return (x0 + x1) / 2, (y0 + y1) / 2

    @property
    def bw(self):
        return self.body[2] - self.body[0]

    @property
    def bh(self):
        return self.body[3] - self.body[1]


def cutout(art, edge=5, shadow=(6, 8), blur=5, shadow_alpha=0.28):
    """Paper-cutout look: white paper edge + soft drop shadow, drawn once."""
    pad = edge + max(shadow) + 2 * blur + 2
    w, h = art.width + 2 * pad, art.height + 2 * pad
    a = Image.new("L", (w, h), 0)
    a.paste(art.getchannel("A"), (pad, pad))
    e = a.filter(ImageFilter.MaxFilter(2 * edge + 1)) if edge else a
    sh = ImageChops.offset(e, shadow[0], shadow[1]).filter(ImageFilter.GaussianBlur(blur))
    sh = sh.point(lambda v: int(v * shadow_alpha))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (w, h), (60, 45, 30)).split(), sh)))
    out.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (w, h), WHITE).split(), e)))
    out.alpha_composite(art, (pad, pad))
    return Sprite(out, (pad, pad, pad + art.width, pad + art.height))


def plain(art):
    return Sprite(art)


def text_art(text, size, kind="body", fill=INK, bg=PAPER, max_w=None, max_lines=2,
             align="center", spacing=0.18, runs=None):
    """Text rendered once into a tight RGBA image. Wraps at max_w and
    refuses more than max_lines lines. Logs the contrast pair."""
    f = font(kind, size)
    if max_w:
        lines, cur = [], ""
        for word in text.split(" "):
            cand = (cur + " " + word).strip()
            if not cur or f.getlength(cand) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    else:
        lines = text.split("\n")
    if len(lines) > max_lines:
        raise ValueError(f"{text!r} needs {len(lines)} lines (max {max_lines})")
    asc, desc = f.getmetrics()
    top = f.getbbox("H")[1]
    lh = asc + desc
    gap = int(size * spacing)
    widths = [f.getlength(line) for line in lines]
    w = int(math.ceil(max(widths))) + 4
    h = len(lines) * lh + (len(lines) - 1) * gap - top
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        x = {"center": (w - widths[i]) / 2, "left": 0, "right": w - widths[i]}[align]
        y = i * (lh + gap) - top
        if runs and i == 0:
            # runs: [(text, colour), ...] for a single line in two colours
            for part, col in runs:
                d.text((round(x), y), part, font=f, fill=col)
                note_contrast(col, bg)
                x += f.getlength(part)
        else:
            d.text((round(x), y), line, font=f, fill=fill)
    note_contrast(fill, bg)
    return img


def rounded_art(w, h, fill, radius=20, outline=None, width=4):
    art = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(art).rounded_rectangle([0, 0, w - 1, h - 1], radius, fill=fill,
                                          outline=outline, width=width if outline else 0)
    return art


def card(text, size=48, kind="body", fill=WHITE, pad=(32, 24), max_w=None, max_lines=2,
         align="center", outline=None, min_w=0, radius=20, runs=None):
    t = text_art(text, size, kind, INK, fill, max_w=(max_w - 2 * pad[0]) if max_w else None,
                 max_lines=max_lines, align=align, runs=runs)
    w = max(min_w, t.width + 2 * pad[0])
    h = t.height + 2 * pad[1]
    art = rounded_art(w, h, fill, radius, outline)
    x = (w - t.width) // 2 if align == "center" else pad[0]
    art.alpha_composite(t, (x, pad[1]))
    return cutout(art)


# ------------------------------------------------------------- elements -----
def ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


class El:
    """One thing on screen in one scene.

    at       (cx, cy) centre of the artwork, or
    tl       (x, y) top-left of the sprite image
    moves    [(t, (cx, cy)), (t, (cx, cy), arc_px), ...] eased keyframes
    variants f(t) -> Sprite (pre-rendered poses, e.g. a wagging tail)
    reveal   (t0, t1, "l2r" | "r2l" | "b2t") wipe in a static sprite
    text     the words, if this is something to read (checked)
    """

    def __init__(self, spr, at=None, tl=None, t_in=0.0, t_out=None, moves=None,
                 variants=None, reveal=None, text=None, code=False, z=0, name=""):
        self.spr, self.at, self.tl = spr, at, tl
        self.t_in, self.t_out = t_in, t_out
        self.moves, self.variants, self.reveal = moves, variants, reveal
        self.text, self.code, self.z = text, code, z
        self.words = word_count(text, code) if text else 0
        self.name = name or (text or "")
        if text and (moves or variants or reveal):
            raise ValueError(f"text must not move: {text!r}")

    def visible(self, t):
        return self.t_in - 1e-9 <= t and (self.t_out is None or t < self.t_out - 1e-9)

    def centre(self, t):
        if not self.moves:
            return self.at
        keys = self.moves
        if t <= keys[0][0]:
            return keys[0][1]
        for a, b in zip(keys, keys[1:]):
            if a[0] <= t < b[0]:
                u = ease((t - a[0]) / (b[0] - a[0]))
                x = a[1][0] + (b[1][0] - a[1][0]) * u
                y = a[1][1] + (b[1][1] - a[1][1]) * u
                if len(b) > 2:
                    y -= b[2] * math.sin(math.pi * u)
                return x, y
        return keys[-1][1]

    def topleft(self, spr, t):
        if self.tl is not None:
            return self.tl
        cx, cy = self.centre(t)
        bx, by = spr.bc
        return int(round(cx - bx)), int(round(cy - by))

    def region(self):
        """Frame box of the artwork (only meaningful for static elements)."""
        x, y = self.topleft(self.spr, self.t_in)
        b = self.spr.body
        return (x + b[0], y + b[1], x + b[2], y + b[3])


def paste(frame, img, x, y):
    """alpha-composite img onto frame at integer (x, y), clipped to the frame."""
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + img.width), min(H, y + img.height)
    if x1 <= x0 or y1 <= y0:
        return
    if (x0, y0, x1, y1) != (x, y, x + img.width, y + img.height):
        img = img.crop((x0 - x, y0 - y, x1 - x, y1 - y))
    frame.alpha_composite(img, (x0, y0))


_bg = None


def paper_bg():
    """Static paper texture, seeded, drawn once for every scene."""
    global _bg
    if _bg is None:
        rng = np.random.default_rng(193)
        n = rng.normal(0.0, 1.0, (H // 8, W // 8)).astype(np.float32)
        n = np.array(Image.fromarray(n, mode="F").resize((W, H), Image.BILINEAR))
        base = np.array(PAPER, np.float32)[None, None, :] + 2.5 * n[:, :, None]
        _bg = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    return _bg


class Scene:
    def __init__(self, name, dur, thumb=None):
        self.name, self.dur = name, dur
        self.els = []
        self.thumb = thumb          # local time for the contact-sheet thumbnail

    def add(self, el):
        self.els.append(el)
        return el

    def render(self, t):
        fr = paper_bg().copy()
        for el in sorted(self.els, key=lambda e: e.z):
            if not el.visible(t):
                continue
            spr = el.variants(t) if el.variants else el.spr
            x, y = el.topleft(spr, t)
            img = spr.img
            if el.reveal:
                t0, t1, mode = el.reveal
                u = ease((t - t0) / (t1 - t0))
                if u <= 0:
                    continue
                if u < 1:
                    bx0, by0, bx1, by1 = spr.body
                    if mode == "l2r":
                        img = img.crop((0, 0, int(bx0 + u * (bx1 - bx0)), img.height))
                    elif mode == "r2l":
                        cut = int(bx1 - u * (bx1 - bx0))
                        img = img.crop((cut, 0, img.width, img.height))
                        x += cut
                    elif mode == "b2t":
                        cut = int(by1 - u * (by1 - by0))
                        img = img.crop((0, cut, img.width, img.height))
                        y += cut
            paste(fr, img, x, y)
        return np.asarray(fr.convert("RGB"))

    # helpers ---------------------------------------------------------------
    def text(self, text, at, size=48, kind="body", t_in=0.4, t_out=None, max_w=1600,
             max_lines=2, bg=PAPER, code=None, align="center", z=5):
        if code is None:
            code = kind == "mono"
        img = text_art(text, size, kind, INK, bg, max_w=max_w, max_lines=max_lines, align=align)
        if align == "right":                 # at = (right edge, centre y)
            at = (at[0] - img.width / 2, at[1])
        return self.add(El(plain(img), at=at, t_in=t_in, t_out=t_out, text=text, code=code, z=z))

    def card(self, text, at, size=48, kind="body", fill=WHITE, t_in=0.4, t_out=None,
             max_w=1600, code=None, z=5, **kw):
        if code is None:
            code = kind == "mono"
        spr = card(text, size, kind, fill, max_w=max_w, **kw)
        return self.add(El(spr, at=at, t_in=t_in, t_out=t_out, text=text, code=code, z=z))

    def shape(self, spr, at=None, t_in=0.0, t_out=None, tl=None, z=1, **kw):
        return self.add(El(spr, at=at, tl=tl, t_in=t_in, t_out=t_out, z=z, **kw))


# --------------------------------------------------------- drawing kit ------
def line_sprite(pts, width=8, color=DARK, head=0, dash=0, edge=3):
    """Polyline (frame coordinates) -> (Sprite, top-left). Optional
    arrowhead at the last point, optional dashes."""
    pad = width + head + 4
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    ox, oy = int(min(xs)) - pad, int(min(ys)) - pad
    w, h = int(max(xs)) - ox + pad + 1, int(max(ys)) - oy + pad + 1
    art = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    local = [(x - ox, y - oy) for x, y in pts]
    end = local
    if head:
        (xa, ya), (xb, yb) = local[-2], local[-1]
        L = math.hypot(xb - xa, yb - ya) or 1
        ux, uy = (xb - xa) / L, (yb - ya) / L
        end = local[:-1] + [(xb - ux * head * 0.8, yb - uy * head * 0.8)]
    if dash:
        for (xa, ya), (xb, yb) in zip(end, end[1:]):
            L = math.hypot(xb - xa, yb - ya)
            n = max(1, int(L // (2 * dash)))
            for i in range(n):
                s0, s1 = (2 * i) * dash / L, min(1, (2 * i + 1) * dash / L)
                d.line([(xa + (xb - xa) * s0, ya + (yb - ya) * s0),
                        (xa + (xb - xa) * s1, ya + (yb - ya) * s1)], fill=color, width=width)
    else:
        d.line(end, fill=color, width=width, joint="curve")
        for px, py in (end[0], end[-1]):
            r = width / 2
            d.ellipse([px - r, py - r, px + r, py + r], fill=color)
    if head:
        (xa, ya), (xb, yb) = local[-2], local[-1]
        L = math.hypot(xb - xa, yb - ya) or 1
        ux, uy = (xb - xa) / L, (yb - ya) / L
        px, py = -uy, ux
        hw = head * 0.6 + width / 2
        d.polygon([(xb, yb), (xb - ux * head + px * hw, yb - uy * head + py * hw),
                   (xb - ux * head - px * hw, yb - uy * head - py * hw)], fill=color)
    spr = cutout(art, edge=edge, shadow=(3, 4), blur=3, shadow_alpha=0.2) if edge else Sprite(art)
    return spr, (ox - spr.body[0], oy - spr.body[1])


def arrow(scene, p0, p1, t_in=0.0, t_out=None, width=8, color=DARK, head=26, z=1, dash=0):
    spr, tl = line_sprite([p0, p1], width, color, head, dash)
    return scene.shape(spr, tl=tl, t_in=t_in, t_out=t_out, z=z)


def bezier(p0, c, p1, n=90):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1])
            for t in (i / (n - 1) for i in range(n))]


def dot_sprite(r=14, color=ORANGE):
    art = Image.new("RGBA", (2 * r + 1, 2 * r + 1), (0, 0, 0, 0))
    ImageDraw.Draw(art).ellipse([0, 0, 2 * r, 2 * r], fill=color)
    return cutout(art, edge=3, shadow=(3, 4), blur=2)


def blank_slip(w=70, h=40, color=WHITE):
    return cutout(rounded_art(w, h, color, 10, DARK, 3), edge=3, shadow=(3, 4), blur=2)


def ring_sprite(w, h, color=ORANGE, width=8, radius=26):
    art = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(art).rounded_rectangle([0, 0, w - 1, h - 1], radius, outline=color, width=width)
    return Sprite(art)


FACE_HAPPY = ["............."
              , "...#.....#..."
              , "..###...###.."
              , "...#.....#..."
              , "............."
              , "..#.......#.."
              , "...#######..."
              , "............."]


def rover_side_art(s=1.0, tail=0.0):
    """Rover from the side, facing right. Returns (art, anchors) where
    anchors are feature points in art pixels."""
    w, h = int(690 * s), int(420 * s)
    art = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)

    def S(*v):
        return [x * s for x in v]

    lw = max(2, int(5 * s))
    # tail (behind the body), pivot at the servo
    a = math.radians(38 + tail)
    px, py = 100, 150
    tx, ty = px - 125 * math.sin(a), py - 125 * math.cos(a)
    d.line(S(px, py, tx, ty), fill=BODY_D, width=int(20 * s))
    d.ellipse(S(tx - 14, ty - 14, tx + 14, ty + 14), fill=BODY_D)
    # body + head
    d.rounded_rectangle(S(80, 120, 470, 285), radius=40 * s, fill=BODY, outline=BODY_D, width=lw)
    d.polygon(S(452, 52, 482, 4, 516, 48), fill=BODY_D)                       # ear
    d.rounded_rectangle(S(430, 40, 625, 262), radius=34 * s, fill=BODY, outline=BODY_D, width=lw)
    # LED matrix face, 8 x 13
    d.rounded_rectangle(S(450, 66, 612, 168), radius=10 * s, fill=(40, 40, 48))
    for r, row in enumerate(FACE_HAPPY):
        for c, ch in enumerate(row):
            cx, cy = 462 + c * 11.5, 76 + r * 11.8
            col = (255, 120, 60) if ch == "#" else (78, 78, 88)
            d.ellipse(S(cx - 4, cy - 4, cx + 4, cy + 4), fill=col)
    # camera: low at the front, lens forward
    d.rounded_rectangle(S(600, 196, 660, 244), radius=8 * s, fill=(46, 46, 54))
    d.ellipse(S(640, 205, 668, 235), fill=(110, 160, 220), outline=(20, 20, 24), width=lw)
    # tail servo
    d.rounded_rectangle(S(76, 132, 124, 176), radius=6 * s, fill=(54, 54, 62))
    # IMU chip with pins
    d.rectangle(S(242, 168, 300, 204), fill=(40, 90, 160))
    for i in range(5):
        d.rectangle(S(246 + i * 11, 162, 251 + i * 11, 168), fill=(200, 200, 200))
        d.rectangle(S(246 + i * 11, 204, 251 + i * 11, 210), fill=(200, 200, 200))
    # wheel + caster
    d.ellipse(S(210, 210, 390, 390), fill=(50, 50, 58))
    d.ellipse(S(270, 270, 330, 330), fill=(170, 170, 180))
    d.rectangle(S(552, 255, 568, 345), fill=(90, 90, 100))
    d.ellipse(S(536, 340, 584, 388), fill=(50, 50, 58))
    anchors = {"face": (530, 118), "camera": (650, 220), "tail": (100, 154), "imu": (271, 186),
               "wheel": (300, 300), "caster": (560, 364), "body": (275, 200)}
    return art, {k: (x * s, y * s) for k, (x, y) in anchors.items()}


def rover_top_art(tail=0.0):
    """Rover from above, facing up (camera at the top)."""
    art = Image.new("RGBA", (240, 310), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    a = math.radians(tail)
    d.line([120, 245, 120 + 52 * math.sin(a), 245 + 52 * math.cos(a)], fill=BODY_D, width=16)
    d.rounded_rectangle([18, 120, 56, 225], 8, fill=(50, 50, 58))
    d.rounded_rectangle([184, 120, 222, 225], 8, fill=(50, 50, 58))
    d.rounded_rectangle([52, 75, 188, 255], 30, fill=BODY, outline=BODY_D, width=5)
    d.rounded_rectangle([66, 22, 174, 100], 22, fill=BODY, outline=BODY_D, width=5)
    d.rounded_rectangle([102, 4, 138, 26], 6, fill=(46, 46, 54))
    d.ellipse([108, 2, 132, 14], fill=(110, 160, 220))
    return art


def person_top_art():
    art = Image.new("RGBA", (190, 120), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.ellipse([4, 28, 186, 112], fill=SHIRT, outline=(40, 60, 100), width=4)
    d.ellipse([58, 20, 132, 94], fill=SKIN, outline=(150, 110, 80), width=4)
    d.ellipse([70, 10, 120, 50], fill=(90, 60, 40))
    return art


def laptop_art():
    art = Image.new("RGBA", (250, 180), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.rounded_rectangle([25, 0, 225, 130], 12, fill=(60, 60, 70))
    d.rectangle([40, 14, 210, 116], fill=(190, 215, 245))
    d.polygon([(0, 140), (250, 140), (230, 178), (20, 178)], fill=(120, 120, 132))
    d.rectangle([95, 140, 155, 150], fill=(90, 90, 100))
    return art


def cloud_art():
    art = Image.new("RGBA", (320, 190), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    for x0, y0, x1, y1 in [(10, 80, 130, 185), (70, 30, 200, 160), (150, 10, 290, 150),
                           (200, 70, 315, 185), (60, 100, 260, 186)]:
        d.ellipse([x0, y0, x1, y1], fill=(228, 238, 250))
    return art


def envelope_art():
    art = Image.new("RGBA", (96, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.rectangle([0, 0, 95, 63], fill=(255, 246, 214), outline=BODY_D, width=4)
    d.line([(2, 2), (48, 36), (93, 2)], fill=BODY_D, width=4)
    return art


def chip_art(w, h, fill):
    art = Image.new("RGBA", (w + 60, h + 60), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    for i in range(6):
        y = 30 + (i + 0.5) * h / 6
        d.rectangle([0, y - 8, 32, y + 8], fill=(150, 150, 160))
        d.rectangle([w + 28, y - 8, w + 60, y + 8], fill=(150, 150, 160))
    for i in range(7):
        x = 30 + (i + 0.5) * w / 7
        d.rectangle([x - 8, 0, x + 8, 32], fill=(150, 150, 160))
        d.rectangle([x - 8, h + 28, x + 8, h + 60], fill=(150, 150, 160))
    d.rounded_rectangle([30, 30, 30 + w, 30 + h], 24, fill=fill, outline=DARK, width=6)
    return art


def shield_art():
    art = Image.new("RGBA", (190, 220), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.polygon([(95, 4), (184, 36), (174, 130), (95, 214), (16, 130), (6, 36)],
              fill=GREEN, outline=(20, 80, 40))
    d.line([(50, 110), (85, 148), (145, 72)], fill=WHITE, width=18, joint="curve")
    return art


def x_art(size=84, color=RED):
    art = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.line([(10, 10), (size - 10, size - 10)], fill=color, width=16)
    d.line([(size - 10, 10), (10, size - 10)], fill=color, width=16)
    return art


def check_art(size=84, color=GREEN):
    art = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(art).line([(10, size * 0.55), (size * 0.4, size - 14), (size - 8, 12)],
                             fill=color, width=16, joint="curve")
    return art


def heart_art(size=90, color=RED):
    art = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    r = size * 0.27
    d.ellipse([size * 0.5 - 2 * r, 6, size * 0.5, 6 + 2 * r], fill=color)
    d.ellipse([size * 0.5, 6, size * 0.5 + 2 * r, 6 + 2 * r], fill=color)
    d.polygon([(size * 0.5 - 2 * r + 2, 6 + r * 1.3), (size * 0.5 + 2 * r - 2, 6 + r * 1.3),
               (size * 0.5, size - 4)], fill=color)
    return art


def scissors_art():
    art = Image.new("RGBA", (150, 90), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.line([(40, 30), (146, 56)], fill=(150, 150, 160), width=12)
    d.line([(40, 60), (146, 34)], fill=(170, 170, 180), width=12)
    d.ellipse([2, 4, 52, 44], outline=RED, width=10)
    d.ellipse([2, 46, 52, 86], outline=RED, width=10)
    return art


def magnifier_art():
    art = Image.new("RGBA", (110, 110), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.line([(64, 64), (104, 104)], fill=DARK, width=16)
    d.ellipse([4, 4, 76, 76], fill=(220, 236, 250), outline=DARK, width=9)
    return art


def clock_art():
    art = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    d.ellipse([2, 2, 78, 78], fill=WHITE, outline=DARK, width=7)
    d.line([(40, 40), (40, 16)], fill=DARK, width=6)
    d.line([(40, 40), (58, 48)], fill=DARK, width=6)
    return art


def brace_art(h, left=True, color=DARK, width=9):
    """A curly-brace shape drawn as lines (a graphic, not text)."""
    w = 46
    art = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    m = h / 2
    pts = [(w - 6, 4), (w * 0.5, 14), (w * 0.5, m - 18), (8, m), (w * 0.5, m + 18),
           (w * 0.5, h - 14), (w - 6, h - 4)]
    if not left:
        pts = [(w - x, y) for x, y in pts]
    d.line(pts, fill=color, width=width, joint="curve")
    return art


def cone_art(length=320, half_deg=30, color=(255, 214, 90, 120)):
    """Camera view wedge, apex at the image centre, pointing up."""
    size = 2 * length + 4
    art = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    c = size / 2
    a = math.radians(half_deg)
    ImageDraw.Draw(art).polygon([(c, c), (c - length * math.sin(a), c - length * math.cos(a)),
                                 (c + length * math.sin(a), c - length * math.cos(a))], fill=color)
    return art


def cell_color(v):
    """Diverging blue - white - orange for vector values (no text on it)."""
    v = max(-1.0, min(1.0, v))
    lo, mid, hi = np.array(BLUE), np.array((246, 246, 246)), np.array(ORANGE)
    c = mid + (hi - mid) * v if v >= 0 else mid + (lo - mid) * (-v)
    return tuple(int(x) for x in c)


TOKENS = ["spin", "␣twice", "␣and", "␣then", "␣tell", "␣me", "␣your", "␣heading"]


def token_tile(tok, size=44, fill=WHITE):
    """A token tile: the leading-space marker in grey, the word in ink."""
    runs = [("␣", MARK_GRAY), (tok[1:], INK)] if tok.startswith("␣") else None
    spr = card(tok, size, "mono", fill, pad=(20, 18), runs=runs)
    return spr


def tile_row(scene, y, t_in=0.4, gap=16, size=44, step_in=0.0, t_out=None):
    tiles = [token_tile(t, size) for t in TOKENS]
    total = sum(t.bw for t in tiles) + gap * (len(tiles) - 1)
    x = W / 2 - total / 2
    xs = []
    for i, (tok, spr) in enumerate(zip(TOKENS, tiles)):
        cx = x + spr.bw / 2
        xs.append(cx)
        scene.add(El(spr, at=(cx, y), t_in=t_in + i * step_in, t_out=t_out,
                     text=tok.replace("␣", ""), code=True, z=5))
        x += spr.bw + gap
    return xs, tiles


# ============================================================== VIDEO 1 =====
def wag_variants(make, period=0.25, poses=(-14, 14)):
    cache = [make(p) for p in poses]

    def f(t):
        return cache[int(round(t / period)) % len(cache)]
    return f


def rover_side_sprite(s, tail=0.0):
    art, _ = rover_side_art(s, tail)
    return cutout(art)


def v1_title():
    sc = Scene("Title", 5.6, thumb=4.0)
    sc.text("Rover: a robot dog with an offline LLM brain", (960, 300), 88, "title", t_in=0.0,
            max_w=1500)
    sc.text("ME-193 · Tufts · Fall 2026", (960, 485), 52, t_in=0.0)
    s = 0.55
    hop = [(0.5, (-260, 800))]
    xs = [-260, 140, 540, 960]
    for i in range(1, 4):
        hop.append((0.5 + i * 0.625, (xs[i], 800), 40))
    sc.shape(None, moves=hop, t_in=0.0, variants=wag_variants(lambda p: rover_side_sprite(s, p)),
             z=3)
    return sc


def v1_hardware():
    sc = Scene("Hardware", 7.2, thumb=6.6)
    s = 1.0
    art, anc = rover_side_art(s)
    cx, cy = 560, 600
    ox, oy = cx - art.width / 2, cy - art.height / 2
    sc.shape(None, at=(cx, cy), variants=wag_variants(lambda p: rover_side_sprite(s, p)), z=2)

    def A(k):
        return ox + anc[k][0], oy + anc[k][1]

    labels = [("tail servo", (270, 250), "tail"), ("IMU", (560, 250), "imu"),
              ("LED face", (830, 250), "face"), ("camera", (1000, 760), "camera"),
              ("wheels + caster", (560, 930), None)]
    for i, (txt, at, key) in enumerate(labels):
        t = 0.4 + 0.4 * i
        el = sc.card(txt, at, 44, t_in=t, pad=(24, 16))
        x0, y0, x1, y1 = el.region()
        if key:
            tx, ty = A(key)
            start = (at[0], y1 + 6) if at[1] < ty else (x0 - 6, at[1])
            arrow(sc, start, (tx, ty), t_in=t, width=5, head=16, z=4)
        else:
            for k in ("wheel", "caster"):
                tx, ty = A(k)
                arrow(sc, (at[0] + (-60 if k == "wheel" else 60), y0 - 6), (tx, ty + 70 if k == "wheel" else ty + 22),
                      t_in=t, width=5, head=16, z=4)
    # the UNO Q, split into its two halves
    bx, by, bw, bh = 1200, 300, 600, 540
    board = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(board)
    d.rounded_rectangle([0, 0, bw - 1, bh - 1], 26, fill=PCB)
    d.rounded_rectangle([16, 16, bw - 17, bh // 2 - 6], 16, fill=BLUE_T)
    d.rounded_rectangle([16, bh // 2 + 6, bw - 17, bh - 17], 16, fill=GREEN_T)
    for i in range(14):
        d.rectangle([40 + i * 38, bh // 2 - 3, 52 + i * 38, bh // 2 + 3], fill=(230, 200, 80))
    t_b = 2.6
    sc.shape(cutout(board), at=(bx + bw / 2, by + bh / 2), t_in=t_b, z=2)
    sc.card("Arduino UNO Q", (bx + bw / 2, 205), 48, t_in=t_b, pad=(28, 18))
    sc.text("Linux side", (bx + bw / 2, by + bh / 4 + 4), 56, bg=BLUE_T, t_in=t_b + 0.4)
    sc.text("Microcontroller side", (bx + bw / 2, by + 3 * bh / 4 - 4), 56, bg=GREEN_T,
            t_in=t_b + 0.8, max_w=520)
    arrow(sc, A("body"), (bx - 10, by + bh / 2), t_in=t_b, width=6, head=0, dash=14, z=1)
    return sc


def v1_mqtt():
    sc = Scene("MQTT command", 6.6, thumb=6.0)
    sc.shape(cutout(laptop_art()), at=(330, 580), t_in=0.0)
    sc.card("spin twice and then tell me your heading", (420, 290), 48, max_w=640, t_in=0.4)
    sc.shape(cutout(cloud_art()), at=(960, 570), t_in=0.0)
    sc.text("test.mosquitto.org", (960, 730), 44, t_in=0.4)
    sc.shape(rover_side_sprite(0.5), at=(1600, 590), t_in=0.0)
    sc.card("ME193/q/courtland/cmd", (1290, 370), 40, "mono", t_in=2.6, pad=(22, 14),
            code=False)                       # one topic name = one word to read
    arrow(sc, (480, 580), (790, 580), t_in=0.0, width=7, head=24)
    arrow(sc, (1130, 580), (1410, 590), t_in=0.0, width=7, head=24)
    env = cutout(envelope_art())
    sc.shape(env, moves=[(1.0, (480, 520)), (2.375, (800, 520), 60)], t_in=1.0, t_out=2.5, z=6)
    sc.shape(env, moves=[(2.625, (1120, 520)), (4.0, (1420, 530), 30)], t_in=2.625, t_out=4.25,
             z=6)
    sc.text("Commands arrive over MQTT", (960, 890), 56, t_in=0.4)
    return sc


def v1_llm():
    sc = Scene("On-board LLM", 10.0, thumb=9.4)
    sc.card("spin twice and then tell me your heading", (380, 300), 48, max_w=560, t_in=0.4,
            t_out=5.125)
    chip = chip_art(440, 250, PURPLE_T)
    sc.shape(cutout(chip), at=(800, 520), t_in=0.0)
    sc.text("Qwen3.5-0.8B\noffline LLM", (800, 510), 48, bg=PURPLE_T, max_w=None, t_in=0.4)
    for i in range(3):
        sc.shape(blank_slip(), moves=[(5.125 + i * 0.125, (430, 380)),
                                      (5.75 + i * 0.125, (515, 470), 30)],
                 t_in=5.125 + i * 0.125, t_out=5.875 + i * 0.125, z=6)
    for i in range(3):    # "thinking" dots inside the chip, under the label
        sc.shape(dot_sprite(11, PURPLE), at=(760 + 40 * i, 612), t_in=5.875 + 0.125 * i,
                 t_out=6.0 + 0.5, z=4)
    sc.shape(cutout(brace_art(380)), at=(1100, 500), t_in=6.0)
    sc.shape(cutout(brace_art(380, left=False)), at=(1735, 500), t_in=6.0)
    for i, (txt, y) in enumerate([("spin, times: 2", 380), ("report, what: yaw", 500),
                                  ("send", 620)]):
        sc.card(txt, (1418, y), 44, "mono", fill=GREEN_T, t_in=6.0 + 0.25 * i, pad=(26, 16),
                min_w=520)
    sc.text("A JSON plan of skills", (960, 890), 56, t_in=6.0)
    return sc


def v1_guard():
    sc = Scene("Guard", 7.6, thumb=7.0)
    sc.card("what is the capital of France?", (420, 250), 48, max_w=640, t_in=0.4)
    arrow(sc, (420, 320), (420, 440), t_in=0.75, width=6, head=20)
    sc.card("LLM: show “Paris”", (420, 520), 48, fill=PINK_T, t_in=0.75)
    sc.shape(cutout(shield_art()), at=(980, 500), t_in=1.625)
    sc.text("Guard", (980, 680), 52, t_in=1.625)
    arrow(sc, (650, 520), (860, 520), t_in=1.625, width=7, head=24)
    sc.shape(cutout(x_art(96)), at=(755, 430), t_in=3.625, z=6)
    arrow(sc, (1100, 520), (1200, 520), t_in=3.625, width=7, head=24)
    sc.card("Refused. Confused head tilt.", (1500, 520), 48, fill=GREEN_T, max_w=560, t_in=3.625)
    art, _ = rover_side_art(0.42)
    tilted = cutout(art.rotate(12, resample=Image.BICUBIC, expand=True))
    sc.shape(tilted, at=(1500, 800), t_in=3.625)
    return sc


def v1_executor():
    sc = Scene("Executor + reflexes", 9.6, thumb=9.0)
    sc.card("Executor", (300, 260), 52, fill=BLUE_T, t_in=0.4, pad=(40, 26))
    sc.card("Bridge", (760, 260), 52, fill=GRAY_T, t_in=0.4, pad=(40, 26))
    sc.card("Microcontroller", (1390, 260), 52, fill=GREEN_T, t_in=0.4, pad=(40, 26))
    arrow(sc, (470, 260), (640, 260), t_in=0.4, width=7, head=24)
    arrow(sc, (880, 260), (1110, 260), t_in=0.4, width=7, head=24)
    outs = [("motors", 1110), ("tail", 1390), ("face", 1660)]
    for i, (txt, x) in enumerate(outs):
        t = 0.8 + 0.4 * i
        sc.card(txt, (x, 480), 48, fill=YELLOW_T, t_in=t, pad=(30, 18))
        arrow(sc, (1390 + (x - 1390) * 0.35, 335), (x, 420), t_in=t, width=6, head=20)
    # signal pulses along the pipe (they hop over the boxes, never across text)
    for k in range(3):
        t0 = 1.0 + 1.0 * k
        sc.shape(dot_sprite(), moves=[(t0, (485, 200)), (t0 + 0.375, (605, 200))],
                 t_in=t0, t_out=t0 + 0.5, z=6)
        sc.shape(dot_sprite(), moves=[(t0 + 0.5, (915, 200)), (t0 + 0.875, (1090, 200))],
                 t_in=t0 + 0.5, t_out=t0 + 1.0, z=6)
    panel = rounded_art(1500, 300, GREEN_T, 30, DARK, 5)
    sc.shape(cutout(panel), at=(1070, 790), t_in=4.375)
    sc.text("Reflexes (no Linux needed)", (1070, 700), 52, bg=GREEN_T, t_in=4.375)
    for i, (txt, x) in enumerate([("lift + twist", 540), ("bump", 860), ("tip", 1110),
                                  ("watchdog", 1420)]):
        sc.card(txt, (x, 830), 48, t_in=4.625 + 0.25 * i, pad=(28, 18))
    return sc


def v1_heel():
    sc = Scene("Heel", 8.2, thumb=7.6)
    sc.card("“heel!”", (210, 170), 48, fill=YELLOW_T, t_in=0.4, pad=(26, 16))
    steps = [("Look for a person", 0.4), ("Turn toward them", 1.625),
             ("Hop closer, look again", 2.75), ("Arrive: heart + wag", 4.75)]
    for i, (txt, t) in enumerate(steps):
        sc.card(txt, (1565, 230 + 170 * i), 48, max_w=500, t_in=t, pad=(26, 18), min_w=500)
    person = (930, 300)
    sc.shape(cutout(person_top_art()), at=person, t_in=0.0)
    start = (330, 780)
    dx, dy = person[0] - start[0], person[1] - start[1]
    target = math.degrees(math.atan2(dx, -dy))       # clockwise from "up"
    h0 = 25.0
    scale_top = 0.8
    rot_cache = {}

    def top_sprite(heading, tail):
        key = (round(heading, 1), tail)
        if key not in rot_cache:
            art = rover_top_art(tail)
            art = art.resize((int(art.width * scale_top), int(art.height * scale_top)), Image.LANCZOS)
            rot_cache[key] = cutout(art.rotate(-heading, resample=Image.BICUBIC, expand=True))
        return rot_cache[key]

    turn_t0, turn_t1 = 1.75, 2.5
    hops = [(2.75, 3.125), (3.5, 3.875), (4.25, 4.625)]
    dist = math.hypot(dx, dy)
    travel = dist - 290
    ux, uy = dx / dist, dy / dist
    pts = [start] + [(start[0] + ux * travel * (k + 1) / 3, start[1] + uy * travel * (k + 1) / 3)
                     for k in range(3)]

    def heading(t):
        if t < turn_t0:
            return h0
        u = ease((t - turn_t0) / (turn_t1 - turn_t0))
        return h0 + (target - h0) * u

    def rover_variant(t):
        tail = 0
        if t >= 4.75:
            tail = (-22, 22)[int(round(t / 0.25)) % 2]
        return top_sprite(heading(t), tail)

    moves = [(hops[0][0], pts[0])]
    for k, (a, b) in enumerate(hops):
        moves += [(a, pts[k]), (b, pts[k + 1])]
    sc.shape(None, moves=moves, variants=rover_variant, t_in=0.0, z=4)
    # camera view cones while looking (still moments only)
    looks = [(0.625, 1.625, 0, h0), (3.125, 3.5, 1, target), (3.875, 4.25, 2, target)]
    for t0, t1, k, hd in looks:
        cone = Sprite(cone_art().rotate(-hd, resample=Image.BICUBIC))
        fx = pts[k][0] + 100 * math.sin(math.radians(hd))
        fy = pts[k][1] - 100 * math.cos(math.radians(hd))
        sc.shape(cone, at=(fx, fy), t_in=t0, t_out=t1, z=3)
    sc.shape(cutout(heart_art(100)), at=(pts[3][0] - 150, pts[3][1] - 40), t_in=4.75, z=6)
    return sc


def v1_reply():
    sc = Scene("Reply", 7.0, thumb=6.4)
    sc.shape(rover_side_sprite(0.5), at=(330, 600), t_in=0.0)
    sc.shape(cutout(cloud_art()), at=(960, 580), t_in=0.0)
    sc.shape(cutout(laptop_art()), at=(1600, 600), t_in=0.0)
    arrow(sc, (520, 600), (790, 590), t_in=0.0, width=7, head=24)
    arrow(sc, (1130, 590), (1460, 600), t_in=0.0, width=7, head=24)
    env = cutout(envelope_art())
    sc.shape(env, moves=[(0.625, (520, 540)), (1.5, (800, 530), 60)], t_in=0.625, t_out=1.625, z=6)
    sc.shape(env, moves=[(1.625, (1130, 530)), (2.375, (1450, 540), 60)], t_in=1.625, t_out=2.5,
             z=6)
    sc.card("yaw 358° after 2 spins", (1450, 250), 48, fill=YELLOW_T, t_in=2.5, max_w=640)
    sc.card("I am done", (1600, 385), 48, fill=YELLOW_T, t_in=2.75)
    sc.text("Replies go back over MQTT", (960, 890), 56, t_in=0.4)
    return sc


def v1_end():
    sc = Scene("End card", 4.5, thumb=4.2)
    sc.text("Rover", (960, 300), 120, "title", t_in=0.0)
    sc.text("Offline LLM · guard · reflexes", (960, 450), 56, t_in=0.0)
    sc.card("github.com/courtlanddoyle-gif/ME193-Robotics", (960, 590), 44, "mono", t_in=0.0,
            pad=(30, 18))
    sc.shape(None, at=(960, 830), variants=wag_variants(lambda p: rover_side_sprite(0.5, p)),
             t_in=0.0)
    return sc


def video_system():
    return [v1_title(), v1_hardware(), v1_mqtt(), v1_llm(), v1_guard(), v1_executor(),
            v1_heel(), v1_reply(), v1_end()]


# ============================================================== VIDEO 2 =====
def v2_intro():
    sc = Scene("Title + the problem", 18.0, thumb=17.0)
    sc.text("How a transformer LLM works", (960, 400), 96, "title", t_in=0.0, t_out=6.0)
    sc.text("Running example: Rover's on-board model, Qwen3.5-0.8B", (960, 560), 52,
            t_in=0.0, t_out=6.0, max_w=1500)
    sc.card("spin twice and then tell me your heading", (960, 210), 52, t_in=6.375)
    arrow(sc, (960, 290), (960, 370), t_in=6.375, width=7, head=22)
    box = rounded_art(380, 190, PURPLE_T, 28, DARK, 6)
    sc.shape(cutout(box), at=(960, 475), t_in=6.375)
    sc.text("LLM", (960, 475), 72, "title", bg=PURPLE_T, t_in=6.375)
    arrow(sc, (960, 585), (960, 670), t_in=6.375, width=7, head=22)
    for i in range(3):
        sc.shape(blank_slip(50, 30), moves=[(7.375 + 0.25 * i, (1040, 300)),
                                            (8.0 + 0.25 * i, (1040, 380))],
                 t_in=7.375 + 0.25 * i, t_out=8.125 + 0.25 * i, z=6)
        sc.shape(blank_slip(50, 30, GREEN_T), moves=[(9.375 + 0.25 * i, (1040, 590)),
                                                     (10.0 + 0.25 * i, (1040, 670))],
                 t_in=9.375 + 0.25 * i, t_out=10.125 + 0.25 * i, z=6)
    sc.shape(cutout(brace_art(170)), at=(420, 775), t_in=10.25)
    sc.shape(cutout(brace_art(170, left=False)), at=(1500, 775), t_in=10.25)
    for i, (txt, x) in enumerate([("spin ×2", 640), ("report yaw", 960), ("send", 1280)]):
        sc.card(txt, (x, 775), 48, "mono", fill=GREEN_T, t_in=10.25 + 0.25 * i, pad=(28, 20))
    sc.card("JSON", (275, 775), 44, "mono", fill=YELLOW_T, t_in=10.25, pad=(20, 14))
    return sc


def v2_tokens():
    sc = Scene("Tokenization", 18.0, thumb=17.0)
    sentence = "spin twice and then tell me your heading"
    el = sc.card(sentence, (960, 400), 52, t_in=0.375, t_out=5.625)
    x0, y0, x1, y1 = el.region()
    f = font("body", 52)
    text_w = f.getlength(sentence)
    tx0 = (x0 + x1) / 2 - text_w / 2
    sc.shape(cutout(scissors_art()), moves=[(1.5, (x0 - 60, y0 - 70)), (5.0, (x1 + 40, y0 - 70))],
             t_in=1.5, t_out=5.375, z=6)
    # snip marks at the word gaps, appearing as the scissors pass
    words = sentence.split(" ")
    for i in range(1, len(words)):
        gx = tx0 + f.getlength(" ".join(words[:i]) + " ") - f.getlength(" ") / 2
        u = (gx - (x0 - 60)) / ((x1 + 40) - (x0 - 60))
        t_snip = 1.5 + 3.5 * u
        tick = cutout(rounded_art(8, 30, RED, 3), edge=2, shadow=(2, 2), blur=1)
        sc.shape(tick, at=(gx, y0 - 30), t_in=math.ceil(t_snip * 8) / 8, t_out=5.625, z=4)
    xs, tiles = tile_row(sc, 400, t_in=5.625, step_in=0.125)
    sc.text("illustrative split", (960, 260), 44, t_in=5.625)
    tw = tiles[1].bw
    sc.shape(cutout(brace_art(tw + 20, left=True).rotate(90, expand=True)), at=(xs[1], 490),
             t_in=8.5)
    sc.text("one token", (xs[1], 570), 44, t_in=8.5)
    sc.text("␣ = space", (xs[6], 570), 44, kind="mono", t_in=10.5)
    return sc


def v2_embed():
    sc = Scene("Embeddings", 18.0, thumb=17.0)
    sc.text("each token → a vector (illustrative numbers)", (960, 140), 44, t_in=0.375)
    xs, _ = tile_row(sc, 255, t_in=0.375)
    rng = np.random.default_rng(3)            # frozen per scene
    vals = rng.normal(0, 0.55, (len(TOKENS), 7))
    cell, gap = 46, 8
    for i, cx in enumerate(xs):
        for j in range(7):
            art = rounded_art(cell, cell, cell_color(vals[i, j]), 8, DARK, 2)
            k = i * 7 + j
            sc.shape(cutout(art, edge=2, shadow=(2, 3), blur=2),
                     at=(cx, 360 + j * (cell + gap)), t_in=1.0 + (k // 2) / 8)
        for d in range(3):
            sc.shape(dot_sprite(5, DARK), at=(cx, 742 + d * 16), t_in=5.0)
    for i, cx in enumerate(xs):
        art = Image.new("RGBA", (cell, 34), (0, 0, 0, 0))
        dd = ImageDraw.Draw(art)
        dd.rounded_rectangle([0, 0, cell - 1, 33], 8, fill=PURPLE_T, outline=PURPLE, width=3)
        for s in range(-34, cell, 12):
            dd.line([(s, 33), (s + 30, 0)], fill=PURPLE, width=3)
        sc.shape(cutout(art, edge=2, shadow=(2, 3), blur=2), at=(cx, 830), t_in=8.0 + i / 8)
    sc.text("+ position", (960, 912), 44, t_in=8.0)
    return sc


def v2_attention():
    sc = Scene("Self-attention", 28.0, thumb=27.0)
    sc.text("thicker = more attention (illustrative)", (960, 140), 44, t_in=0.375)
    y = 700
    xs, tiles = tile_row(sc, y, t_in=0.375)
    top = y - tiles[0].bh / 2 - 24

    def arcs(src, weights, color, t0, t1, t_out=None):
        for tgt, wpx in sorted(weights.items(), key=lambda kv: kv[1]):
            x0, x1 = xs[src], xs[tgt]
            hgt = min(80 + 0.28 * abs(x1 - x0), 400)
            pts = bezier((x0, top), ((x0 + x1) / 2, top - 2 * hgt), (x1 + (8 if x1 > x0 else -8), top))
            spr, tl = line_sprite(pts, wpx, color, head=18 + wpx)
            sc.shape(spr, tl=tl, t_in=t0, t_out=t_out, reveal=(t0, t1, "r2l"), z=3 + wpx / 100)

    def ring(i, t0, t1=None):
        spr = tiles[i]
        r = ring_sprite(int(spr.bw + 22), int(spr.bh + 22), ORANGE, 6, 20)   # 11 px < tile gap
        sc.shape(r, at=(xs[i], y), t_in=t0, t_out=t1, z=6)

    ring(1, 1.5, 11.0)
    arcs(1, {0: 26}, ORANGE, 2.0, 2.75, t_out=11.0)
    ring(7, 11.0)
    arcs(7, {4: 24, 6: 12, 5: 6, 3: 4, 2: 4, 1: 4, 0: 6}, BLUE, 11.5, 12.5)
    for i, (txt, col) in enumerate([("query", BLUE_T), ("key", GREEN_T), ("value", YELLOW_T)]):
        sc.card(txt, (720 + 240 * i, 880), 44, fill=col, t_in=4.0 + 0.25 * i, min_w=200,
                pad=(24, 16))
    return sc


def v2_layers():
    sc = Scene("Stacking layers", 20.0, thumb=19.0)
    cx = 600
    sc.text("token vectors", (cx, 925), 44, t_in=0.375)
    arrow(sc, (cx, 880), (cx, 765), t_in=0.375, width=7, head=22)
    box = rounded_art(360, 100, BLUE_T, 20, DARK, 5)
    sc.shape(cutout(box), at=(cx, 700), t_in=0.375)
    sc.text("attention", (cx, 700), 48, bg=BLUE_T, t_in=0.375)
    plus = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
    pd = ImageDraw.Draw(plus)
    pd.ellipse([0, 0, 59, 59], fill=WHITE, outline=DARK, width=5)
    pd.line([(30, 12), (30, 48)], fill=DARK, width=6)
    pd.line([(12, 30), (48, 30)], fill=DARK, width=6)
    arrow(sc, (cx, 650), (cx, 595), t_in=1.0, width=7, head=20)
    sc.shape(cutout(plus), at=(cx, 560), t_in=1.0)
    arrow(sc, (cx, 528), (cx, 478), t_in=1.0, width=7, head=20)
    box2 = rounded_art(360, 100, GREEN_T, 20, DARK, 5)
    sc.shape(cutout(box2), at=(cx, 420), t_in=1.0)
    sc.text("feed-forward", (cx, 420), 48, bg=GREEN_T, t_in=1.0)
    arrow(sc, (cx, 370), (cx, 315), t_in=1.0, width=7, head=20)
    sc.shape(cutout(plus), at=(cx, 280), t_in=1.0)
    arrow(sc, (cx, 248), (cx, 190), t_in=1.0, width=7, head=20)
    # residual bypasses
    for (ya, yb, xb, t) in [(820, 560, 350, 2.0), (515, 280, 395, 2.0)]:
        spr, tl = line_sprite([(cx, ya), (xb, ya), (xb, yb), (cx - 34, yb)], 7, ORANGE, head=20)
        sc.shape(spr, tl=tl, t_in=t, z=2)
    sc.text("residual", (212, 690), 44, t_in=2.0)
    frame = Image.new("RGBA", (570, 700), (0, 0, 0, 0))
    ImageDraw.Draw(frame).rounded_rectangle([0, 0, 569, 699], 30, outline=MID, width=5)
    sc.shape(Sprite(frame), at=(615, 520), t_in=2.5, z=0)
    # the stack: the same block, again and again
    sx = 1350
    ys = [840 - 112 * k for k in range(6)]
    for k, yy in enumerate(ys):
        art = Image.new("RGBA", (300, 90), (0, 0, 0, 0))
        dd = ImageDraw.Draw(art)
        dd.rounded_rectangle([0, 0, 299, 89], 18, fill=GREEN_T, outline=DARK, width=4)
        dd.rounded_rectangle([0, 0, 299, 44], 18, fill=BLUE_T, outline=DARK, width=4)
        sc.shape(cutout(art), at=(sx, yy), t_in=3.0 + 0.5 * k)
    spr, tl = line_sprite([(910, 520), (1180, 520)], 6, MID, dash=14)
    sc.shape(spr, tl=tl, t_in=2.5)
    sc.text("× many layers", (1665, 560), 48, max_w=290, t_in=6.0)
    sc.text("next-token scores", (sx, 165), 44, t_in=6.0)
    col = Image.new("RGBA", (34, 120), (0, 0, 0, 0))
    cd = ImageDraw.Draw(col)
    rng = np.random.default_rng(5)
    for j in range(5):
        cd.rounded_rectangle([0, j * 24, 33, j * 24 + 21], 5, fill=cell_color(rng.normal(0, 0.6)),
                             outline=DARK, width=2)
    moves = [(8.0, (sx, 900))]
    t = 8.0
    for k, yy in enumerate(ys):
        moves += [(t + 0.375, (sx, yy)), (t + 0.75, (sx, yy))]
        t += 0.75
    sc.shape(cutout(col, edge=3), moves=moves, t_in=8.0, z=7)
    return sc


def v2_next_token():
    sc = Scene("Next-token prediction", 26.0, thumb=25.0)
    pieces = [['{"steps":[', '{"skill":"', "spin", '","times":', "2", "},"],
              ['{"skill":"', "report", '","what":["', "yaw", '"]},'],
              ['{"skill":"', "send", '"}]}']]
    times = [[0.375, 0.375, 4.75, 6.0, 11.125, 12.5],
             [13.0, 13.5, 14.0, 14.5, 15.0],
             [15.5, 16.0, 16.5]]
    slots = {}
    for r, (row, ts) in enumerate(zip(pieces, times)):
        x = 170
        for txt, t in zip(row, ts):
            spr = card(txt, 44, "mono", WHITE if txt not in ("spin", "2", "report", "yaw", "send")
                       else GREEN_T, pad=(18, 14))
            cxx = x + spr.bw / 2
            slots[(r, txt, t)] = (cxx, 175 + 88 * r)
            sc.add(El(spr, at=(cxx, 175 + 88 * r), t_in=t, text=txt, code=True, z=5))
            x += spr.bw + 10

    def chart(labels, lengths, t0, t1, win_t, slot):
        sc.text("next token? (illustrative)", (560, 475), 44, t_in=t0, t_out=t1)
        for i, (lab, ln) in enumerate(zip(labels, lengths)):
            yy = 575 + 92 * i
            sc.text(lab, (600, yy), 48, "mono", t_in=t0, t_out=t1, align="right")
            bar = rounded_art(ln, 58, ORANGE if i == 0 else (240, 190, 140), 12, DARK, 3)
            spr = cutout(bar, edge=3, shadow=(3, 4), blur=2)
            sc.shape(spr, at=(640 + ln / 2, yy), t_in=t0, t_out=t1,
                     reveal=(t0 + 0.25, t0 + 1.25, "l2r"))
        sc.shape(ring_sprite(1060, 84, GREEN, 7), at=(980, 575), t_in=win_t, t_out=t1, z=6)
        sc.shape(dot_sprite(16, GREEN), moves=[(win_t + 0.375, (640 + lengths[0] + 30, 575)),
                                               (win_t + 1.125, slot, 80)],
                 t_in=win_t + 0.375, t_out=win_t + 1.125, z=8)

    chart(["spin", "turn", "wag", "sit"], [800, 260, 170, 90], 1.0, 7.25, 3.625,
          slots[(0, "spin", 4.75)])
    chart(["2", "1", "3"], [780, 180, 60], 7.25, 12.5, 10.0, slots[(0, "2", 11.125)])
    sc.text("token by token", (960, 700), 56, t_in=12.5)
    return sc


def v2_grammar():
    sc = Scene("Constrained output", 22.0, thumb=10.8)
    sc.card('{"skill":"', (330, 205), 44, "mono", t_in=0.375, t_out=11.25, pad=(20, 14))
    sc.text("JSON-schema grammar", (800, 205), 44, t_in=0.375, t_out=11.25)
    gate = Image.new("RGBA", (44, 600), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gate)
    gd.rounded_rectangle([0, 0, 43, 599], 10, fill=DARK)
    cands = ["spin", "fetch", "turn", "Paris", "wag", "jump"]
    ok = {"spin", "turn", "wag"}
    rows = [320 + 100 * i for i in range(6)]
    for yy in rows:                      # one slot per candidate row (gate top is y=270)
        gd.rectangle([8, yy - 270 - 22, 35, yy - 270 + 22], fill=(90, 90, 100))
    sc.shape(cutout(gate), at=(800, 570), t_in=0.375, t_out=11.25)
    for c, yy in zip(cands, rows):
        sc.card(c, (330, yy), 44, "mono", t_in=0.375, t_out=11.25, pad=(22, 12), min_w=200)
        end = (1000, yy) if c in ok else (760, yy)
        sc.shape(dot_sprite(12, ORANGE), moves=[(3.0, (450, yy)), (3.75 if c not in ok else 4.25,
                                                                   end)],
                 t_in=3.0, t_out=(3.875 if c not in ok else 4.375), z=6)
        mark = cutout(x_art(64) if c not in ok else check_art(64))
        sc.shape(mark, at=(500, yy), t_in=4.0, t_out=11.25, z=4)
        if c in ok:
            sc.card(c, (1060, yy), 44, "mono", fill=GREEN_T, t_in=4.375, t_out=11.25,
                    pad=(22, 12), min_w=200)
    sc.card("allowed: 16 skills", (1500, 570), 48, fill=YELLOW_T, t_in=4.375, t_out=11.25)
    # phase B: what the grammar can't fix
    sc.text("60 benchmark commands", (960, 260), 56, t_in=11.25)
    for i, (lab, frac, val) in enumerate([("LLM alone", 0.62, "62%"),
                                          ("+ guard + fallback", 0.93, "93%")]):
        yy = 470 + 200 * i
        sc.text(lab, (760, yy), 48, t_in=11.25, align="right", max_w=560)
        ln = int(900 * frac)
        bar = rounded_art(ln, 90, BLUE if i == 0 else GREEN, 16, DARK, 4)
        sc.shape(cutout(bar), at=(800 + ln / 2, yy), t_in=11.25,
                 reveal=(11.75, 12.75, "l2r"))
        sc.text(val, (800 + ln + 80, yy), 52, t_in=13.0)
    return sc


def v2_speed():
    sc = Scene("Why it's slow", 30.0, thumb=29.0)
    A1 = 14.375
    sc.text("First call after boot", (960, 180), 64, "title", t_in=0.375, t_out=A1)
    n = 45
    x0, x1, sy = 160, 1760, 510
    cw = (x1 - x0) / n

    def strip(fill, w=None):
        w = w or (x1 - x0)
        art = Image.new("RGBA", (int(w), 64), (0, 0, 0, 0))
        dd = ImageDraw.Draw(art)
        for i in range(int(round(w / cw))):
            dd.rounded_rectangle([i * cw + 2, 0, (i + 1) * cw - 3, 63], 6, fill=fill, outline=DARK,
                                 width=2)
        return cutout(art, edge=3, shadow=(3, 4), blur=2)

    sc.shape(strip(GRAY_T), at=((x0 + x1) / 2, sy), t_in=0.375, t_out=A1)
    sc.shape(strip((120, 190, 200)), at=((x0 + x1) / 2, sy), t_in=0.375, t_out=A1,
             reveal=(1.0, 8.0, "l2r"), z=2)
    sc.text("prompt + examples ≈ 900 tokens", (960, 410), 48, t_in=0.375, t_out=A1)
    mag = cutout(magnifier_art())
    sc.shape(mag, moves=[(1.0, (x0, 615)), (8.0, (x1, 615))], t_in=1.0, t_out=8.25, z=6)
    sc.text("read at ≈ 10 tokens/s", (960, 740), 52, t_in=1.0, t_out=A1)
    sc.shape(cutout(clock_art()), at=(700, 870), t_in=8.25, t_out=A1)
    sc.text("warm-up: 105.7 s", (960, 870), 52, t_in=8.25, t_out=A1)
    # phase B: every command after that
    sc.text("Each command: median 6.2 s", (960, 180), 64, "title", t_in=A1)
    cx1 = 1160
    cached = strip((175, 175, 185), cx1 - x0)
    sc.shape(cached, at=((x0 + cx1) / 2, sy), t_in=15.0)
    sc.text("cached: 923 tokens", (560, 410), 48, t_in=15.0)
    nw = 2 * cw
    newp = strip(GRAY_T, nw)
    sc.shape(newp, at=(cx1 + 10 + nw / 2, sy), t_in=16.0)
    sc.shape(strip(ORANGE, nw), at=(cx1 + 10 + nw / 2, sy), t_in=16.0,
             reveal=(16.0, 16.75, "l2r"), z=2)
    sc.shape(mag, moves=[(16.0, (cx1 + 10, 615)), (16.75, (cx1 + 10 + nw, 615))],
             t_in=16.0, t_out=16.875, z=6)
    sc.text("new: ≈ 19", (cx1 + 10 + nw / 2, 640), 48, t_in=17.0)
    gx0 = cx1 + 30 + nw
    bw_ = (x1 - gx0) / 26
    blk = cutout(rounded_art(int(bw_ - 4), 64, GREEN, 5, DARK, 2), edge=2, shadow=(2, 3), blur=2)
    for i in range(26):
        sc.shape(blk, at=(gx0 + bw_ * (i + 0.5), sy), t_in=17.25 + i / 8)
    sc.text("written: ≈ 26 at 4.2/s", (1500, 410), 48, t_in=17.25, max_w=620)
    return sc


def v2_recap():
    sc = Scene("Recap", 14.0, thumb=13.5)
    sc.text("Recap", (960, 190), 96, "title", t_in=0.375)
    row1 = ["tokens", "vectors", "attention", "× layers"]
    row2 = ["next token", "grammar", "guard"]
    t = 0.75
    for row, yy in ((row1, 430), (row2, 650)):
        sprs = [card(c, 52, fill=[BLUE_T, GREEN_T, YELLOW_T, PURPLE_T, PINK_T][i % 5], pad=(30, 20))
                for i, c in enumerate(row)]
        gap = 110
        total = sum(s.bw for s in sprs) + gap * (len(sprs) - 1)
        x = W / 2 - total / 2
        prev = None
        for c, s in zip(row, sprs):
            cxx = x + s.bw / 2
            sc.add(El(s, at=(cxx, yy), t_in=t, text=c, z=5))
            if prev is not None:
                arrow(sc, (prev + 14, yy), (x - 14, yy), t_in=t, width=7, head=22)
            prev = x + s.bw
            x += s.bw + gap
            t += 0.375
    sc.text("Rover · ME-193", (960, 880), 48, t_in=t)
    return sc


def video_transformer():
    return [v2_intro(), v2_tokens(), v2_embed(), v2_attention(), v2_layers(), v2_next_token(),
            v2_grammar(), v2_speed(), v2_recap()]


# Voice-over for video 2, one entry per scene, read at a relaxed pace.
VOICEOVER = [
    "Rover's brain is a small language model, Qwen 3.5 with 0.8 billion parameters, running "
    "on the board itself. Its job is translation: take a sentence like \"spin twice and then "
    "tell me your heading\" and write a JSON plan.",
    "First, tokenization. The model doesn't read letters; the text is cut into tokens: whole "
    "words, word pieces and punctuation. The space usually travels with the next word. This "
    "split is illustrative; the real tokenizer may differ.",
    "Each token is looked up in a table and becomes a vector, a long list of numbers, shown "
    "here as colored cells. Tokens with similar meanings get similar vectors. Position "
    "information is added, so word order isn't lost.",
    "Then self-attention, where tokens share information. \"Twice\" looks back at \"spin\", "
    "so it knows what to repeat; thicker arrows mean more attention. Now \"heading\" attends "
    "most to \"tell\": that's what to report. Each token makes a query, a key and a value. Its "
    "query is compared with earlier tokens' keys; good matches get more weight. Then it "
    "blends in their values.",
    "Attention plus a small feed-forward network makes one block. Residual connections add "
    "each block's input back onto its output, so nothing gets lost. The model stacks many of "
    "these blocks, and each one refines the vectors a little more.",
    "The model scores every possible next token. After \"skill\", \"spin\" wins, so it's "
    "appended. Then the new token goes through the stack to choose the next one: \"two\". "
    "It keeps going, one token at a time, until the plan is finished. On Rover, each token "
    "takes about a quarter of a second.",
    "A tiny model can write nonsense, so Rover's JSON schema becomes a grammar that blocks any "
    "token breaking it: only the sixteen skills, or a refusal, can come out. On sixty test "
    "commands: 62 percent alone, 93 with the guard and fallback.",
    "Why so slow? Rover's instructions and examples are about 900 tokens. Reading a prompt "
    "runs in batches, about ten tokens a second here, so the first call took almost two "
    "minutes. After that, the prompt cache keeps them: each command adds only about 19 new "
    "tokens. Writing the answer is one token at a time, 4.2 per second, so the median plan "
    "takes 6.2 seconds.",
    "Recap: tokens become vectors, attention and stacked layers mix them, the model predicts "
    "one token at a time, the grammar keeps it valid, and the guard keeps it honest.",
]
VO_WPM = 140


# ============================================================ rendering =====
def timeline(scenes):
    starts, f = [], 0
    for i, sc in enumerate(scenes):
        starts.append(f)
        df = int(round(sc.dur * FPS))
        f += df - (XF if i < len(scenes) - 1 else 0)
    total = starts[-1] + int(round(scenes[-1].dur * FPS))
    return starts, total


class Renderer:
    def __init__(self, scenes):
        self.scenes = scenes
        self.starts, self.total = timeline(scenes)
        self.cache = {}

    def scene_frame(self, i, lf):
        step = lf // HOLD
        key = (i, step)
        if key not in self.cache:
            if len(self.cache) > 8:
                self.cache.clear()
            self.cache[key] = self.scenes[i].render(step * POSE)
        return self.cache[key]

    def active(self, f):
        return [i for i, s in enumerate(self.starts)
                if s <= f < s + int(round(self.scenes[i].dur * FPS))]

    def frames(self):
        for f in range(self.total):
            act = self.active(f)
            if len(act) == 1:
                i = act[0]
                yield f, self.scene_frame(i, f - self.starts[i]), i
            else:
                i, j = act
                a = (f - self.starts[j] + 1) / (XF + 1)
                A = self.scene_frame(i, f - self.starts[i]).astype(np.float32)
                B = self.scene_frame(j, f - self.starts[j]).astype(np.float32)
                yield f, np.clip(A * (1 - a) + B * a + 0.5, 0, 255).astype(np.uint8), None


class Checker:
    """Reading-time, stillness, word-budget and margin checks on the exact
    frames that go to the encoder."""

    def __init__(self, scenes, starts):
        self.scenes = scenes
        self.starts = starts
        self.state = {}
        self.max_words = [0] * len(scenes)
        self.problems = []
        for si, sc in enumerate(scenes):
            for el in sc.els:
                if el.text:
                    x0, y0, x1, y1 = el.region()
                    if x0 < MARGIN or y0 < MARGIN or x1 > W - MARGIN or y1 > H - MARGIN:
                        self.problems.append(f"[{sc.name}] {el.text!r} outside the 100 px margin "
                                             f"({x0},{y0},{x1},{y1})")

    def feed(self, f, arr, si):
        if si is None:
            return
        sc = self.scenes[si]
        lf = f - self.starts[si]
        t = (lf // HOLD) * POSE
        words = 0
        for el in sc.els:
            if not el.text or not el.visible(t):
                continue
            words += el.words
            x0, y0, x1, y1 = (max(0, v) for v in el.region())
            crop = arr[y0:y1, x0:x1]
            st = self.state.get(id(el))
            if st is None:
                self.state[id(el)] = st = {"el": el, "scene": si, "ref": crop.copy(), "n": 0,
                                           "first": f, "last": f, "changed": 0, "gaps": 0}
            else:
                if f != st["last"] + 1:
                    st["gaps"] += 1
                if not np.array_equal(crop, st["ref"]):
                    st["changed"] += 1
            st["n"] += 1
            st["last"] = f
        self.max_words[si] = max(self.max_words[si], words)

    def table(self):
        rows = []
        for st in self.state.values():
            el = st["el"]
            req = read_time(el.words)
            act = st["n"] / FPS
            ok = act + 1e-9 >= req and st["changed"] == 0 and st["gaps"] == 0
            rows.append((self.scenes[st["scene"]].name, el.text, el.words, req, act,
                         st["changed"], ok))
            if not ok:
                self.problems.append(f"[{rows[-1][0]}] {el.text!r}: needs {req:.1f} s still, got "
                                     f"{act:.2f} s, changed in {st['changed']} frames, "
                                     f"{st['gaps']} gaps")
        for si, sc in enumerate(self.scenes):
            for el in sc.els:
                if el.text and id(el) not in self.state:
                    self.problems.append(f"[{sc.name}] {el.text!r} is never fully visible")
            if self.max_words[si] > 15:
                self.problems.append(f"[{sc.name}] {self.max_words[si]} words on screen at once")
        return rows


def encode(scenes, out, check_only=False):
    r = Renderer(scenes)
    chk = Checker(scenes, r.starts)
    proc = None
    if not check_only:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264",
               "-preset", "medium", "-crf", "18",
               # flat paper-cutout art: no psy-rd / adaptive quantisation / B-frames, so the
               # encoder doesn't keep re-sharpening still text from frame to frame
               "-x264-params", "psy-rd=0,0:aq-mode=0:bframes=0",
               "-pix_fmt", "yuv420p", "-r", str(FPS),
               "-movflags", "+faststart", "-map_metadata", "-1", "-fflags", "+bitexact",
               "-flags:v", "+bitexact", "-threads", "1", out]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f, arr, si in r.frames():
        chk.feed(f, arr, si)
        if proc:
            proc.stdin.write(arr.tobytes())
        if f % 300 == 0:
            print(f"  {os.path.basename(out)}: frame {f}/{r.total}", flush=True)
    if proc:
        proc.stdin.close()
        if proc.wait() != 0:
            raise SystemExit("ffmpeg failed")
    return r, chk


def verify_decoded(path, renderer, chk):
    """Decode the mp4 and measure how much each caption region changes
    between consecutive frames while it is meant to be still."""
    cmd = ["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = W * H * 3
    states = list(chk.state.values())
    prev, f = None, 0
    maxes, moved, big = [], [], 0
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        arr = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        if prev is not None:
            frame_worst = 0
            for s in states:
                if s["first"] < f <= s["last"]:
                    x0, y0, x1, y1 = (max(0, v) for v in s["el"].region())
                    d = np.abs(arr[y0:y1, x0:x1].astype(np.int16) -
                               prev[y0:y1, x0:x1].astype(np.int16))
                    maxes.append(int(d.max()))
                    moved.append(float((d > 4).mean()))
                    frame_worst = max(frame_worst, maxes[-1])
            big += frame_worst > 20
        prev = arr
        f += 1
    p.wait()
    return f, max(maxes), float(np.percentile(maxes, 99)), 100 * float(np.mean(moved)), big


def speed_up(src, dst, factor=2.0):
    """A sped-up copy (no re-render): every pose plays `factor` times faster.
    Same encoder settings as the originals; still silent, still 30 fps."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-an",
           "-vf", f"setpts=PTS/{factor}", "-r", str(FPS), "-c:v", "libx264",
           "-preset", "medium", "-crf", "18", "-x264-params", "psy-rd=0,0:aq-mode=0:bframes=0",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-map_metadata", "-1",
           "-fflags", "+bitexact", "-flags:v", "+bitexact", "-threads", "1", dst]
    subprocess.run(cmd, check=True)


def ffprobe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_name,width,height,r_frame_rate,pix_fmt,codec_type",
                          "-of", "default=noprint_wrappers=1", path], capture_output=True, text=True).stdout
    info = dict(line.split("=", 1) for line in out.strip().splitlines() if "=" in line)
    return float(info["duration"]), info


def contact_sheet(scenes, path, title):
    tw, th, cols = 600, 338, 3
    rows = math.ceil(len(scenes) / cols)
    lab = 64
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * 24, rows * (th + lab) + (rows + 1) * 24 + 90),
                      (250, 250, 250))
    d = ImageDraw.Draw(sheet)
    d.text((24, 24), title, font=font("title", 44), fill=INK)
    starts, _ = timeline(scenes)
    for i, sc in enumerate(scenes):
        t = sc.thumb if sc.thumb is not None else sc.dur - 0.6
        img = Image.fromarray(sc.render(math.floor(t / POSE) * POSE)).resize((tw, th), Image.LANCZOS)
        x = 24 + (i % cols) * (tw + 24)
        y = 110 + (i // cols) * (th + lab + 24)
        sheet.paste(img, (x, y))
        d.rectangle([x - 1, y - 1, x + tw, y + th], outline=(160, 160, 160))
        s0 = starts[i] / FPS
        d.text((x, y + th + 10), f"{i + 1}. {sc.name}  ({s0:.1f}–{s0 + sc.dur:.1f} s)",
               font=font("body", 30), fill=INK)
    sheet.save(path)


def fmt_t(s):
    return f"{int(s // 60)}:{s % 60:04.1f}"


def write_voiceover(scenes, path):
    starts, total = timeline(scenes)
    lines = ["# Voice-over script: transformer_explainer.mp4", "",
             "Read one block per scene. Each block fits its scene at a relaxed "
             f"{VO_WPM} words per minute or slower (the \"pace\" column is what you need to hit; "
             "lower is more relaxed). Scenes crossfade for 0.4 s; the window below runs from "
             "the start of a scene to the start of the next one, so blocks never overlap.", "",
             "Reading numbers: \"Qwen 3.5\" as \"Qwen three-point-five\", \"0.8 billion\" as "
             "\"zero-point-eight billion\", \"4.2\" as \"four-point-two\", \"6.2\" as "
             "\"six-point-two\".", "",
             "| # | Scene | Start | End | Window | Words | Max words at 140 wpm | Pace needed |",
             "|---|---|---|---|---|---|---|---|"]
    rows = []
    for i, sc in enumerate(scenes):
        s = starts[i] / FPS
        e = (starts[i + 1] / FPS) if i + 1 < len(scenes) else total / FPS
        win = e - s
        n = len(VOICEOVER[i].split())
        cap = VO_WPM * win / 60
        rows.append((i + 1, sc.name, s, e, win, n, cap, 60 * n / win))
        lines.append(f"| {i + 1} | {sc.name} | {fmt_t(s)} | {fmt_t(e)} | {win:.1f} s | {n} | "
                     f"{int(cap)} | {60 * n / win:.0f} wpm |")
    lines.append("")
    for i, sc in enumerate(scenes):
        _, name, s, e, win, n, cap, wpm = rows[i]
        lines += [f"## Scene {i + 1}: {name}  ({fmt_t(s)} – {fmt_t(e)}, {win:.1f} s, {n} words)", "",
                  VOICEOVER[i], ""]
    lines += ["---", "Numbers in this script come from the repo: Qwen3.5-0.8B (README, config.py), "
              "16 skills (board/python/skills.py), 62% / 93% on 60 commands (README), ~900-token "
              "prompt read at ~10 tokens/s (main.py), 923 cached tokens, ~19 new tokens, 4.2 "
              "tokens/s, ~26 tokens per plan, 105.7 s warm-up and 6.2 s median "
              "(tools/bench/results/v2/Qwen3.5-0.8B-Q4_0.summary.json). \"A quarter of a second "
              "per token\" is 1 / 4.2 tokens/s.", ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", choices=["system", "transformer"])
    ap.add_argument("--check-only", action="store_true", help="run the checks, don't encode")
    ap.add_argument("--outdir", default=HERE)
    args = ap.parse_args()

    jobs = [("system", "rover_system_1min.mp4", "contact_sheet_system.png", video_system,
             (55, 65), "Video 1: Rover, the whole system"),
            ("transformer", "transformer_explainer.mp4", "contact_sheet_transformer.png",
             video_transformer, (150, 210), "Video 2: how a transformer LLM works")]
    report = ["# QA report", ""]
    failed = False
    for key, mp4, sheet, build, (lo, hi), title in jobs:
        if args.only and args.only != key:
            continue
        print(f"== {mp4}")
        scenes = build()
        out = os.path.join(args.outdir, mp4)
        contact_sheet(scenes, os.path.join(args.outdir, sheet), title)
        if key == "transformer":
            vo = write_voiceover(scenes, os.path.join(args.outdir, "transformer_voiceover_script.md"))
        r, chk = encode(scenes, out, args.check_only)
        rows = chk.table()
        report += [f"## {mp4}", ""]
        if not args.check_only:
            dur, info = ffprobe_duration(out)
            ok = lo <= dur <= hi
            failed |= not ok
            report.append(f"- ffprobe duration: **{dur:.2f} s** (allowed {lo}–{hi} s) "
                          f"{'PASS' if ok else 'FAIL'}; {info.get('codec_name')} "
                          f"{info.get('width')}x{info.get('height')} {info.get('pix_fmt')} "
                          f"{info.get('r_frame_rate')} fps, streams: "
                          f"{'video only' if 'audio' not in str(info) else 'HAS AUDIO'}")
            nf, worst, p99, frac, big = verify_decoded(out, r, chk)
            report.append(f"- rendered frames: caption regions change by exactly 0 while they must "
                          f"be still (table below). After H.264 decoding ({nf} frames), comparing "
                          f"consecutive frames inside those regions: {frac:.4f}% of pixels move by "
                          f"more than 4/255; the single worst pixel per frame is <= {p99:.0f}/255 "
                          f"in 99% of region checks (absolute worst {worst}/255; about {big} frames "
                          f"have a pixel jump above 20/255). Text is "
                          f"never re-drawn; these are H.264 compression differences only.")
        else:
            report.append(f"- rendered duration: {r.total / FPS:.2f} s")
        report.append(f"- max words on screen at once, per scene: "
                      + ", ".join(f"{sc.name} {w}" for sc, w in zip(scenes, chk.max_words)))
        report += ["", "| Scene | Caption | Words | Required s | Actual still s | Changed frames | OK |",
                   "|---|---|---|---|---|---|---|"]
        for scn, txt, wds, req, act, ch, ok in rows:
            report.append(f"| {scn} | {txt.replace('|', '/').replace(chr(10), ' ')} | {wds} | "
                          f"{req:.1f} | {act:.2f} | {ch} | {'PASS' if ok else 'FAIL'} |")
        if key == "transformer" and not args.check_only:
            fast = os.path.join(args.outdir, "transformer_explainer_2x.mp4")
            speed_up(out, fast, 2.0)
            d2, _ = ffprobe_duration(fast)
            report.append(f"- 2x copy transformer_explainer_2x.mp4: {d2:.2f} s. It is outside the "
                          f"reading-time rule and doesn't match the voice-over script.")
        if key == "transformer":
            report += ["", "Voice-over fit (140 wpm max):", ""]
            for i, name, s, e, win, n, cap, wpm in vo:
                ok = n <= cap
                failed |= not ok
                report.append(f"- scene {i} {name}: {n} words in {win:.1f} s = {wpm:.0f} wpm "
                              f"(max {int(cap)} words) {'PASS' if ok else 'FAIL'}")
        report.append("")
        for p in chk.problems:
            report.append(f"- PROBLEM: {p}")
            failed = True
        report.append("")
    bad = [(fg, bg, r) for (fg, bg), r in CONTRAST_LOG.items() if r < 7]
    report.append(f"Text contrast: {len(CONTRAST_LOG)} colour pairs, lowest "
                  f"{min(CONTRAST_LOG.values()):.1f}:1 " + ("PASS" if not bad else f"FAIL {bad}"))
    failed |= bool(bad)
    text = "\n".join(report)
    with open(os.path.join(args.outdir, "qa_report.md"), "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    print(text)
    print("\nALL CHECKS PASSED" if not failed else "\nSOME CHECKS FAILED")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

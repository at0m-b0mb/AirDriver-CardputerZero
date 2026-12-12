#!/usr/bin/env python3
"""Draw the AirDriver icon: a gold aerial sending, over the six-mark
readiness chain, on a black tile with a gold rim.

The aerial is what the app is about (a Wi-Fi adapter's radio); the six marks
under it are the app's own signature, the readiness chain every adapter row
carries: Seen, Known, Driver, Interface, Monitor, Injection. Four are solid
and two are rings, the way a freshly loaded adapter reads before its radio
test. The black tile and gold rim are the family the P4wnP1 and Quish icons
belong to, so the three sit together in the launcher.

    python3 -I tools/gen_icon.py

Writes app/assets/images/store-icon.png (256, the store listing) and
airdriver-cz_100.png (100, the APPLaunch launcher) from one drawing, so they
always match. Drawn at 1024 and reduced, so every edge is anti-aliased at
every size.
"""
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "assets" / "images"

S = 1024
GOLD_TOP = (250, 226, 150)   # light catching the top
GOLD_MID = (220, 178, 76)
GOLD_LOW = (150, 106, 26)    # brass in shadow
GLINT = (255, 240, 182)
TILE_IN = (34, 29, 20)       # a warm black, lit from behind the aerial
TILE_OUT = (3, 3, 3)

CX, TIP_Y = 512, 348         # the aerial's tip: where the waves come from
CHAIN = (6, 70, 28, 800)     # marks, their size, the gap, their top


def vertical(top, mid, low, y0=0, y1=S):
    g = Image.new("RGB", (1, S))
    for y in range(S):
        t = min(1.0, max(0.0, (y - y0) / max(1, (y1 - y0))))
        if t < 0.45:
            a, b, u = top, mid, t / 0.45
        else:
            a, b, u = mid, low, (t - 0.45) / 0.55
        g.putpixel((0, y), tuple(round(a[i] + (b[i] - a[i]) * u) for i in range(3)))
    return g.resize((S, S))


def radial_tile():
    small = 256
    im = Image.new("RGB", (small, small))
    cx, cy = (small - 1) / 2, small * 0.34
    for y in range(small):
        for x in range(small):
            r = min(1.0, math.hypot(x - cx, y - cy) / (small * 0.66))
            im.putpixel((x, y), tuple(round(TILE_IN[i] + (TILE_OUT[i] - TILE_IN[i]) * r) for i in range(3)))
    return im.resize((S, S), Image.BICUBIC)


def aerial_mask():
    """The mast, its tip and a turned foot."""
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    # mast: a slim taper, wider at the foot
    top, bottom = TIP_Y + 36, 664
    d.polygon([(CX - 21, top), (CX + 21, top), (CX + 38, bottom), (CX - 38, bottom)], fill=255)
    # tip
    d.ellipse([CX - 60, TIP_Y - 60, CX + 60, TIP_Y + 60], fill=255)
    # foot: a collar and a base, like a turned stand
    d.rounded_rectangle([CX - 80, 640, CX + 80, 686], radius=18, fill=255)
    d.rounded_rectangle([CX - 156, 678, CX + 156, 728], radius=22, fill=255)
    # the thin cut where collar meets base
    cut = Image.new("L", (S, S), 0)
    ImageDraw.Draw(cut).rounded_rectangle([CX - 162, 678, CX + 162, 686], radius=3, fill=255)
    return ImageChops.subtract(m, cut)


def wave_masks():
    """Three arcs each side of the tip, with round ends. Returned nearest
    first, so each can be dimmer than the one before: a signal thinning out."""
    out = []
    width = 40
    for radius in (134, 212, 290):
        m = Image.new("L", (S, S), 0)
        d = ImageDraw.Draw(m)
        box = [CX - radius, TIP_Y - radius, CX + radius, TIP_Y + radius]
        for a0, a1 in ((198, 250), (290, 342)):
            d.arc(box, a0, a1, fill=255, width=width)
            for a in (a0, a1):          # round caps
                r = radius - width / 2
                x = CX + r * math.cos(math.radians(a))
                y = TIP_Y + r * math.sin(math.radians(a))
                d.ellipse([x - width / 2, y - width / 2, x + width / 2, y + width / 2], fill=255)
        out.append(m)
    return out


def chain_boxes():
    n, mark, gap, y = CHAIN
    x = (S - (n * mark + (n - 1) * gap)) // 2
    return [[x + i * (mark + gap), y, x + i * (mark + gap) + mark, y + mark] for i in range(n)]


def chain_masks():
    """The readiness chain: six marks, four solid and two rings."""
    solid = Image.new("L", (S, S), 0)
    ring = Image.new("L", (S, S), 0)
    for i, box in enumerate(chain_boxes()):
        if i < 4:
            ImageDraw.Draw(solid).ellipse(box, fill=255)
        else:
            ImageDraw.Draw(ring).ellipse(box, outline=255, width=14)
    return solid, ring


def draw(size):
    radius = 210
    tile = Image.new("L", (S, S), 0)
    ImageDraw.Draw(tile).rounded_rectangle([0, 0, S - 1, S - 1], radius=radius, fill=255)
    rim = 22
    inner = Image.new("L", (S, S), 0)
    ImageDraw.Draw(inner).rounded_rectangle([rim, rim, S - 1 - rim, S - 1 - rim], radius=radius - rim, fill=255)

    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    im.paste(vertical(GOLD_TOP, GOLD_MID, GOLD_LOW), (0, 0), tile)   # the rim
    im.paste(radial_tile(), (0, 0), inner)

    aerial = aerial_mask()
    waves = wave_masks()
    solid, ring = chain_masks()

    # a faint warmth in the air round the tip, where the signal starts
    halo = Image.new("L", (S, S), 0)
    ImageDraw.Draw(halo).ellipse([CX - 250, TIP_Y - 250, CX + 250, TIP_Y + 250], fill=70)
    halo = ImageChops.multiply(halo.filter(ImageFilter.GaussianBlur(90)), inner)
    im.paste((214, 160, 52), (0, 0), halo)

    # everything gold casts a soft shadow on the tile
    everything = aerial
    for m in waves + [solid, ring]:
        everything = ImageChops.lighter(everything, m)
    shadow = everything.filter(ImageFilter.GaussianBlur(18)).point(lambda v: v * 0.55)
    shadow = ImageChops.offset(shadow, 8, 14)
    im.paste((0, 0, 0), (0, 0), ImageChops.multiply(shadow, inner))

    # the waves: nearest brightest, thinning with distance
    gold = vertical(GOLD_TOP, GOLD_MID, GOLD_LOW, 60, 620)
    for m, strength in zip(waves, (1.0, 0.82, 0.6)):
        im.paste(gold, (0, 0), m.point(lambda v, s=strength: round(v * s)))

    # the aerial itself, lit from above
    im.paste(vertical(GOLD_TOP, GOLD_MID, GOLD_LOW, 260, 720), (0, 0), aerial)
    # light down the left of the mast and on the tip, kept inside the piece
    hi = Image.new("L", (S, S), 0)
    dh = ImageDraw.Draw(hi)
    dh.ellipse([CX - 42, TIP_Y - 44, CX - 6, TIP_Y - 8], fill=190)
    dh.polygon([(CX - 15, TIP_Y + 70), (CX - 5, TIP_Y + 70), (CX - 16, 640), (CX - 30, 640)], fill=110)
    hi = ImageChops.multiply(hi.filter(ImageFilter.GaussianBlur(7)), aerial)
    im.paste((255, 248, 222), (0, 0), hi)

    # the chain: solid marks gold, the two still to prove as rings
    chain_gold = vertical(GOLD_TOP, GOLD_MID, GOLD_LOW, 780, 900)
    im.paste(chain_gold, (0, 0), solid)
    im.paste(chain_gold, (0, 0), ring.point(lambda v: round(v * 0.8)))
    spec = Image.new("L", (S, S), 0)
    ds = ImageDraw.Draw(spec)
    for x0, y0, _x1, _y1 in chain_boxes()[:4]:
        ds.ellipse([x0 + 14, y0 + 11, x0 + 36, y0 + 28], fill=150)
    im.paste((255, 248, 222), (0, 0), ImageChops.multiply(spec.filter(ImageFilter.GaussianBlur(4)), solid))

    # one glint straight above the tip, in the gap between the waves
    star = Image.new("L", (S, S), 0)
    dst = ImageDraw.Draw(star)
    sx, sy, r1, r2 = CX, TIP_Y - 196, 54, 10
    pts = []
    for k in range(8):
        a = math.pi / 4 * k - math.pi / 2
        r = r1 if k % 2 == 0 else r2
        pts.append((sx + r * math.cos(a), sy + r * math.sin(a)))
    dst.polygon(pts, fill=255)
    dst.ellipse([sx - 11, sy - 11, sx + 11, sy + 11], fill=255)
    glow = star.filter(ImageFilter.GaussianBlur(10)).point(lambda v: v * 0.5)
    im.paste((255, 236, 170), (0, 0), ImageChops.multiply(glow, inner))
    im.paste(GLINT, (0, 0), ImageChops.multiply(star, inner))
    return im.resize((size, size), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    draw(256).save(OUT / "store-icon.png")
    draw(100).save(OUT / "airdriver-cz_100.png")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()

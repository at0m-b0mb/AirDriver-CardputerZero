"""Draw the launcher icon: an antenna over the six-stage readiness chain.

Paper and brass from the house palette; drawn at 8x and reduced, so the arcs
are smooth without any filter effects.  python3 tools/gen_icon.py
"""
import os
from PIL import Image, ImageDraw

PAPER = (0xF3, 0xF1, 0xEC)
BRASS = (0x80, 0x63, 0x1D)
SHINE = (0x9D, 0x7E, 0x1E)
INK = (0x1A, 0x17, 0x13)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "app", "assets", "images")


def draw(size: int) -> Image.Image:
    k = 8
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = int(S * 0.2)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=r, fill=PAPER)

    cx, top = S // 2, int(S * 0.20)
    w = max(2, int(S * 0.045))
    # mast and tip
    d.line([cx, top + int(S * 0.08), cx, int(S * 0.58)], fill=INK, width=w)
    tip = int(S * 0.045)
    d.ellipse([cx - tip, top + int(S * 0.06) - tip, cx + tip, top + int(S * 0.06) + tip], fill=INK)
    # two arcs each side
    for i, rad in enumerate((0.13, 0.22)):
        R = int(S * rad)
        box = [cx - R, top + int(S * 0.06) - R, cx + R, top + int(S * 0.06) + R]
        d.arc(box, 200, 250, fill=BRASS, width=w)
        d.arc(box, 290, 340, fill=BRASS, width=w)
    # the readiness chain: four proven, two still to prove
    n, mark, gap = 6, int(S * 0.085), int(S * 0.035)
    total = n * mark + (n - 1) * gap
    x, y = (S - total) // 2, int(S * 0.70)
    for i in range(n):
        box = [x, y, x + mark, y + mark]
        if i < 4:
            d.ellipse(box, fill=SHINE, outline=BRASS, width=max(1, w // 3))
        else:
            d.ellipse(box, outline=BRASS, width=max(1, w // 2))
        x += mark + gap
    return im.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    draw(100).save(os.path.join(OUT, "airdriver-cz_100.png"))
    draw(256).save(os.path.join(OUT, "store-icon.png"))
    print("wrote", OUT)

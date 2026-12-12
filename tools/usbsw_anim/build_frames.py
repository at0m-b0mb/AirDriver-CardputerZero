#!/usr/bin/env python3
"""build_frames.py -- the "Slide USB-SW to HUB" animation, from two photos.

AirDriver's empty Adapters page shows it when the Cardputer Zero's USB-A port
is off, which is whenever the USB-SW slider on the side is on USB (CM0): the
CM0's one USB controller then goes to the USB-C port, and the hub behind the
USB-A port, where an adapter plugs in, is not connected to anything.

This is the P4wnP1 panel's welcome-tour animation, run the other way (that
one teaches HUB -> USB; an adapter needs USB -> HUB), from the same two
straight-on photos of the device's side edge, taken by the owner:

  HUB.jpg  the slider on HUB (right): green "USB-SW MODE" and red
           "SYS STATUS" both lit
  CM0.jpg  the slider on USB / CM0 (left): red only

What it makes: the whole side of the device, cut out of the photo (no hand,
no bed), straightened so it sits level and square, in its true proportions on
a soft contact shadow, plus a round magnifier beside it on the switch, which
on the device is a 2 mm nub. The magnifier is drawn, flat and square, in the
photo's colours; in it the knob slides right under an orange arrow; on the
device the green light comes on when it gets there.

The last frame IS the HUB photo; the first is the HUB photo with the CM0
photo (warped onto it) wherever the device itself changed -- the slot and the
green light's glow -- so nothing else jumps between them. The slide between
is composed on that first frame (green still out): an empty slot made from
the half of the slot each photo shows, and the real knob, cut from the HUB
photo, moved along it.

    python3 -I build_frames.py HUB.jpg CM0.jpg OUT_DIR SRC_OUT.c

The photos are not in this repo (the owner's hand is in them); they are kept,
untracked, beside the P4wnP1 panel's copy of this tool. Needs OpenCV, NumPy
and Pillow (a developer's machine, not the build). Writes OUT_DIR/frame_NN.png
and preview.gif to look at, and the C source the panel compiles: RGB565 +
alpha (RGB565A8), so the page's own colour shows around the device in light
and dark mode, and nothing is decoded on the device. The C file is committed;
this only runs again if the photos change.
"""
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

HUB, CM0, OUT, SRC = sys.argv[1:5]

W, H = 276, 82                     # on screen: the onboarding body's width
SS = 4                             # supersampling: draw at 4x, scale down
CW, CH = W * SS, H * SS

# Measured in the HUB photo (2000x1500), see the zooms in the notes:
DEVICE_RECT = (660, 465, 1000, 455)  # x, y, w, h around the side, for GrabCut
SLOT = (894, 598, 962, 628)        # the slider's window
KNOB = (931, 600, 960, 629)        # the knob on HUB, with a pixel of edge
TRAVEL = 27                        # from its place on USB/CM0
SEAM = 931                         # left of it the HUB photo's slot is empty,
                                   # right of it the CM0 photo's is
SLIDE = 8                          # frames of travel; then the HUB photo

# Layout, in screen pixels.
DEV_X, DEV_H = 2, 76               # the device: left edge, height (width follows)
LOUPE_C, LOUPE_R = (235, 40), 38   # the magnifier: centre and radius


def ease(t):
    return t * t * (3 - 2 * t)


def align(hub, cm0):
    """Warp the CM0 photo onto the HUB one (SIFT on the device, RANSAC)."""
    def mask(img, box):
        m = np.zeros(img.shape[:2], np.uint8)
        x0, y0, x1, y1 = box
        m[y0:y1, x0:x1] = 255
        return m
    sift = cv2.SIFT_create(6000)
    gray = lambda i: cv2.cvtColor(i, cv2.COLOR_BGR2GRAY)
    # The device's side in each photo, so the hand and the bed don't vote.
    k1, d1 = sift.detectAndCompute(gray(hub), mask(hub, (670, 470, 1650, 910)))
    k2, d2 = sift.detectAndCompute(gray(cm0), mask(cm0, (470, 500, 1430, 925)))
    pairs = cv2.BFMatcher().knnMatch(d2, d1, k=2)
    good = [a for a, b in pairs if a.distance < 0.7 * b.distance]
    src = np.float32([k2[g.queryIdx].pt for g in good])
    dst = np.float32([k1[g.trainIdx].pt for g in good])
    Hm, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    print(f"aligned on {int(inliers.sum())} of {len(good)} matches")
    return cv2.warpPerspective(cm0, Hm, (hub.shape[1], hub.shape[0]),
                               flags=cv2.INTER_LANCZOS4)


def cut_out(hub):
    """The device's silhouette: GrabCut from a box around it, the biggest
    blob, holes filled, then the edge smoothed (a photo's cut edge is ragged
    at the pixel level, and a product shot's is not)."""
    mask = np.zeros(hub.shape[:2], np.uint8)
    bg = np.zeros((1, 65), np.float64)
    fg = np.zeros((1, 65), np.float64)
    cv2.grabCut(hub, mask, DEVICE_RECT, bg, fg, 8, cv2.GC_INIT_WITH_RECT)
    m = np.where((mask == 1) | (mask == 3), 255, 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    big = 1 + np.argmax(st[1:, cv2.CC_STAT_AREA])
    m = np.where(lab == big, 255, 0).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    filled = np.zeros_like(m)
    cv2.drawContours(filled, cnts, -1, 255, -1)
    # Smooth the outline, then pull it in a hair so no background fringe shows.
    filled = cv2.GaussianBlur(filled, (0, 0), 3)
    filled = np.where(filled > 140, 255, 0).astype(np.uint8)
    filled = cv2.erode(filled, np.ones((3, 3), np.uint8))
    x, y, w, h = cv2.boundingRect(filled)
    return filled, (x, y, x + w, y + h)


def straighten(sil):
    """The homography that makes the device sit level: the photo was taken
    turned about 1.8 degrees, with a touch of keystone. Fit a line to each of
    the four sides of the silhouette (robustly, so the buttons on top and the
    rounded corners do not vote), intersect them for the corners, and send
    those to an upright rectangle of the same size and centre."""
    x0, y0, x1, y1 = cv2.boundingRect(sil)
    x1, y1 = x0 + x1, y0 + y1
    cols = range(x0 + 80, x1 - 80, 3)
    rows = range(y0 + 60, y1 - 40, 3)
    sides = {
        "top": [(x, np.nonzero(sil[:, x])[0].min()) for x in cols],
        "bottom": [(x, np.nonzero(sil[:, x])[0].max()) for x in cols],
        "left": [(np.nonzero(sil[y])[0].min(), y) for y in rows],
        "right": [(np.nonzero(sil[y])[0].max(), y) for y in rows],
    }
    lines = {}
    for k, pts in sides.items():
        pts = np.float32(pts)
        for _ in range(6):
            vx, vy, cx, cy = cv2.fitLine(pts, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
            if k in ("top", "bottom"):
                # The case's own edge is the OUTER envelope at the bottom
                # (GrabCut bit a notch where the dark hand meets the dark
                # case) and the body's edge at the top is the LOWER one (the
                # buttons stand above it): keep the points on that side of
                # the line, a few pixels of slack, and fit again.
                line_y = cy + (pts[:, 0] - cx) * vy / vx
                keep = pts[:, 1] >= line_y - 3
                if keep.all():
                    break
                pts = pts[keep]
        lines[k] = (np.array([cx, cy]), np.array([vx, vy]))

    def meet(a, b):
        (p, d), (q, e) = lines[a], lines[b]
        t = np.linalg.solve(np.array([d, -e]).T, q - p)[0]
        return p + t * d
    tl, tr = meet("top", "left"), meet("top", "right")
    bl, br = meet("bottom", "left"), meet("bottom", "right")
    w = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    h = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    c = (tl + tr + bl + br) / 4
    dst = np.float32([c + (-w / 2, -h / 2), c + (w / 2, -h / 2),
                      c + (-w / 2, h / 2), c + (w / 2, h / 2)])
    Hs = cv2.getPerspectiveTransform(np.float32([tl, tr, bl, br]), dst)
    tilt = np.degrees(np.arctan2(*(lines["bottom"][1][::-1])))
    print(f"straightened: bottom edge was {tilt:+.2f} deg, now level")
    return Hs, dst


def warp_point(Hs, x, y):
    v = Hs @ np.array([x, y, 1.0])
    return v[0] / v[2], v[1] / v[2]


def pil(bgr):
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def soft_mask(size, feather):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rectangle((feather, feather, size[0] - 1 - feather,
                                 size[1] - 1 - feather), fill=255)
    return m.filter(ImageFilter.GaussianBlur(feather / 2))


def empty_slot(hub, cm0):
    """The slot with no knob: left of the seam from HUB, right from CM0,
    blended over a few pixels so the join does not show."""
    x0, y0, x1, y1 = SLOT
    left = hub.crop((x0, y0, x1, y1))
    right = cm0.crop((x0, y0, x1, y1))
    ramp = Image.new("L", left.size, 0)
    d = ImageDraw.Draw(ramp)
    s = SEAM - x0
    for x in range(left.size[0]):
        v = 0 if x < s - 3 else 255 if x > s + 3 else int(255 * (x - (s - 3)) / 6)
        d.line((x, 0, x, left.size[1]), fill=v)
    return Image.composite(right, left, ramp)


def changed_mask(hub_bgr, cm0_bgr):
    """Where the two photos differ because the device changed, and nowhere
    else: the slot, and the green light's glow (green in HUB, not in CM0).
    The rest of the first frame stays the HUB photo, so the device does not
    jump in brightness, and the hand behind the clear case in the other photo
    never shows."""
    h = hub_bgr.astype(np.int16)
    c = cm0_bgr.astype(np.int16)
    green_h = h[..., 1] - np.maximum(h[..., 0], h[..., 2])
    green_c = c[..., 1] - np.maximum(c[..., 0], c[..., 2])
    glow = ((green_h - green_c) > 10).astype(np.uint8) * 255
    box = np.zeros_like(glow)
    box[455:700, 900:1160] = 255           # around the light window only
    glow &= box
    glow = cv2.dilate(glow, np.ones((15, 15), np.uint8))
    x0, y0, x1, y1 = SLOT
    glow[y0 - 2:y1 + 2, x0 - 2:x1 + 2] = 255
    glow = cv2.GaussianBlur(glow, (0, 0), 6)
    return Image.fromarray(glow)


def photo_frame(i, hub, cm0, slot, knob, kmask, change):
    """Frame i of the device itself, at photo resolution."""
    if i >= SLIDE:
        return hub.copy()                       # arrived: the HUB photo itself
    # The CM0 photo where the device changed (knob left, green light out).
    img = Image.composite(cm0, hub, change)
    if i == 0:
        return img
    img.paste(slot, SLOT[:2])
    dx = -round(TRAVEL * (1 - ease(i / (SLIDE - 1))))
    img.paste(knob, (KNOB[0] + dx, KNOB[1]), kmask)
    return img


def draw_switch(size, progress, arrow_alpha):
    """The magnifier's picture: the switch drawn flat and square, in the
    colours and proportions measured from the photo. At this zoom the photo
    is ~70x30 pixels of blur with the recess's slanted inner wall showing,
    which read as crooked; a drawn close-up is level and sharp. progress is
    0 on HUB (knob right) to 1 on USB/CM0 (knob left)."""
    n = size
    img = Image.new("RGB", (n, n), (93, 94, 84))
    d = ImageDraw.Draw(img)
    f = lambda v: round(v * n)
    # The case face: a soft top-to-bottom shade, under the dark top band and
    # the lit edge of the case above it.
    for y in range(f(0.13), f(0.62)):
        k = (y - f(0.13)) / max(1, f(0.62) - f(0.13))
        c = tuple(round(a + (b - a) * k) for a, b in zip((104, 104, 93), (84, 85, 76)))
        d.line((0, y, n, y), fill=c)
    d.rectangle((0, 0, n, f(0.12)), fill=(16, 19, 16))
    d.rectangle((0, f(0.12), n, f(0.145)), fill=(122, 119, 102))
    # The slot: a dark frame, a recessed floor with a shadow under its top.
    wx0, wy0, wx1, wy1 = f(0.17), f(0.35), f(0.83), f(0.60)
    d.rounded_rectangle((wx0, wy0, wx1, wy1), radius=f(0.02), fill=(34, 35, 31))
    fx0, fy0, fx1, fy1 = wx0 + f(0.022), wy0 + f(0.022), wx1 - f(0.022), wy1 - f(0.022)
    d.rectangle((fx0, fy0, fx1, fy1), fill=(66, 68, 62))
    for k in range(f(0.05)):
        a = 1 - k / f(0.05)
        c = tuple(round(66 - 30 * a * a + 0 * v) for v in range(3))
        d.line((fx0, fy0 + k, fx1, fy0 + k), fill=(c[0], c[0] + 1, c[0] - 3))
    # The knob, sliding along the floor.
    kw = round((fx1 - fx0) * 0.40)
    pad = f(0.012)
    right = fx1 - pad - kw
    left = fx0 + pad
    kx = round(right + (left - right) * progress)
    ky0, ky1 = fy0 + pad, fy1 - pad
    d.rounded_rectangle((kx + f(0.01), ky0 + f(0.012), kx + kw + f(0.01), ky1 + f(0.012)),
                        radius=f(0.012), fill=(40, 41, 37))            # its shadow
    d.rounded_rectangle((kx, ky0, kx + kw, ky1), radius=f(0.012), fill=(184, 182, 152))
    d.rectangle((kx + f(0.012), ky0 + f(0.008), kx + kw - f(0.012), ky0 + f(0.03)),
                fill=(210, 208, 180))                                  # lit top
    d.rectangle((kx + f(0.012), ky1 - f(0.03), kx + kw - f(0.012), ky1 - f(0.008)),
                fill=(150, 148, 122))                                  # shaded foot
    for gx in (0.35, 0.5, 0.65):                                       # grip ridges
        x = kx + round(kw * gx)
        d.line((x, ky0 + f(0.05), x, ky1 - f(0.05)), fill=(160, 158, 130), width=max(1, f(0.008)))
    # The case's lower edge catching the light, then the USB-A port below.
    for y in range(f(0.62), f(0.68)):
        k = (y - f(0.62)) / max(1, f(0.68) - f(0.62))
        c = tuple(round(a + (b - a) * k) for a, b in zip((170, 164, 136), (96, 92, 76)))
        d.line((0, y, n, y), fill=c)
    d.rectangle((0, f(0.68), n, n), fill=(4, 14, 28))
    d.rectangle((0, f(0.68), n, f(0.70)), fill=(12, 30, 58))
    # The arrow, above the slot, pointing right: towards HUB.
    if arrow_alpha > 0:
        ov = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        o = ImageDraw.Draw(ov)
        col = (255, 122, 26, int(255 * arrow_alpha))
        cy, w = f(0.245), max(2, f(0.035))
        x0, x1, hw = f(0.36), f(0.64), f(0.075)
        o.line((x0, cy, x1 - hw // 2, cy), fill=col, width=w)
        o.polygon(((x1 + f(0.01), cy), (x1 - hw, cy - hw), (x1 - hw, cy + hw)), fill=col)
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    return img


def compose(photo, sil, bbox, arrow_alpha, switch, progress):
    """One frame of the whole picture, at SS times the screen size, RGBA."""
    canvas = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))

    # --- the device, cut out, true proportions ---------------------------
    x0, y0, x1, y1 = bbox
    dev_h = DEV_H * SS
    scale = dev_h / (y1 - y0)
    dev_w = round((x1 - x0) * scale)
    dev = photo.crop(bbox).resize((dev_w, dev_h), Image.LANCZOS)
    alpha = sil.crop(bbox).resize((dev_w, dev_h), Image.LANCZOS)
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.8))   # a 1/4-pixel soft edge
    dx, dy = DEV_X * SS, (CH - dev_h) // 2

    # A soft contact shadow under it, so it sits on the card.
    shadow = Image.new("L", (CW, CH), 0)
    ImageDraw.Draw(shadow).rounded_rectangle(
        (dx + 6, dy + dev_h - 14, dx + dev_w - 6, dy + dev_h + 3), radius=10, fill=150)
    shadow = shadow.filter(ImageFilter.GaussianBlur(5))
    canvas = Image.alpha_composite(canvas, Image.merge(
        "RGBA", (*Image.new("RGB", (CW, CH), (0, 0, 0)).split(), shadow)))

    dev_rgba = dev.convert("RGBA")
    dev_rgba.putalpha(alpha)
    canvas.alpha_composite(dev_rgba, (dx, dy))

    def to_canvas(px, py):
        return dx + (px - x0) * scale, dy + (py - y0) * scale

    # --- the magnifier on the switch -------------------------------------
    sx, sy = switch                          # the slot's centre, straightened
    lcx, lcy = LOUPE_C[0] * SS, LOUPE_C[1] * SS
    r = LOUPE_R * SS
    region = draw_switch(2 * r, progress, arrow_alpha)

    # Where it looks: a small ring on the device and a hairline to the lens.
    ring_x, ring_y = to_canvas(sx, sy)
    guide = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    g = ImageDraw.Draw(guide)
    grey = (150, 150, 150, 230)
    rr = 7 * SS
    g.ellipse((ring_x - rr, ring_y - rr, ring_x + rr, ring_y + rr), outline=grey, width=SS)
    # the hairline runs from the ring's edge to the lens's edge
    vx, vy = lcx - ring_x, lcy - ring_y
    dist = (vx * vx + vy * vy) ** 0.5
    ux, uy = vx / dist, vy / dist
    g.line((ring_x + ux * rr, ring_y + uy * rr, lcx - ux * (r + 2 * SS), lcy - uy * (r + 2 * SS)),
           fill=grey, width=SS)
    canvas = Image.alpha_composite(canvas, guide)

    # The lens: a shadow, the magnified photo in a circle, a light rim.
    lens_shadow = Image.new("L", (CW, CH), 0)
    ImageDraw.Draw(lens_shadow).ellipse((lcx - r, lcy - r + 3 * SS, lcx + r, lcy + r + 3 * SS),
                                        fill=110)
    lens_shadow = lens_shadow.filter(ImageFilter.GaussianBlur(5 * SS // 2))
    canvas = Image.alpha_composite(canvas, Image.merge(
        "RGBA", (*Image.new("RGB", (CW, CH), (0, 0, 0)).split(), lens_shadow)))
    circle = Image.new("L", (2 * r, 2 * r), 0)
    ImageDraw.Draw(circle).ellipse((0, 0, 2 * r - 1, 2 * r - 1), fill=255)
    lens = region.convert("RGBA")
    lens.putalpha(circle)
    canvas.alpha_composite(lens, (lcx - r, lcy - r))
    rim = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    rd.ellipse((lcx - r, lcy - r, lcx + r, lcy + r), outline=(40, 40, 40, 255), width=SS)
    rd.ellipse((lcx - r + SS, lcy - r + SS, lcx + r - SS, lcy + r - SS),
               outline=(235, 235, 232, 255), width=2 * SS)
    canvas = Image.alpha_composite(canvas, rim)
    return canvas


def finish(img):
    small = img.resize((W, H), Image.LANCZOS)
    rgb = small.convert("RGB").filter(ImageFilter.UnsharpMask(radius=0.7, percent=60,
                                                               threshold=1))
    rgb.putalpha(small.getchannel("A"))
    return rgb


def main():
    os.makedirs(OUT, exist_ok=True)
    hub_bgr = cv2.imread(HUB)
    cm0_bgr = align(hub_bgr, cv2.imread(CM0))
    sil_np, _ = cut_out(hub_bgr)
    hub, cm0 = pil(hub_bgr), pil(cm0_bgr)
    Hs, body = straighten(sil_np)
    size = (hub_bgr.shape[1], hub_bgr.shape[0])
    sil_np = cv2.warpPerspective(sil_np, Hs, size, flags=cv2.INTER_LINEAR)
    sil_np = np.where(sil_np > 127, 255, 0).astype(np.uint8)
    # The body is a rounded rectangle on the fitted edges; the silhouette adds
    # only what stands proud of it (the buttons on top). This puts back the
    # strip of case GrabCut lost and makes every edge straight.
    bx0, by0 = body[0]
    bx1, by1 = body[3]
    rect = Image.new("L", size, 0)
    ImageDraw.Draw(rect).rounded_rectangle(
        (round(bx0) + 2, round(by0) + 2, round(bx1) - 2, round(by1) - 2), radius=16, fill=255)
    sil_np = np.maximum(sil_np, np.asarray(rect))
    sil_np[round(by1) - 1:, :] = 0        # nothing below the bottom edge
    x, y, w, h = cv2.boundingRect(sil_np)
    bbox = (x, y, x + w, y + h)
    sil = Image.fromarray(sil_np)
    switch = warp_point(Hs, (SLOT[0] + SLOT[2]) / 2, (SLOT[1] + SLOT[3]) / 2)

    def level(img):
        a = cv2.warpPerspective(np.asarray(img), Hs, size, flags=cv2.INTER_LANCZOS4)
        return Image.fromarray(a)

    slot = empty_slot(hub, cm0)
    change = changed_mask(hub_bgr, cm0_bgr)
    knob = hub.crop(KNOB)
    kmask = soft_mask(knob.size, 2)

    frames = []
    for i in range(SLIDE + 1):
        # Composed in the photo's own geometry (where SLOT and KNOB were
        # measured), then straightened.
        photo = level(photo_frame(i, hub, cm0, slot, knob, kmask, change))
        arrow = 0.0 if i >= SLIDE else 1.0 - i / (SLIDE - 1) * 0.85
        progress = 0.0 if i >= SLIDE else 1.0 - ease(i / (SLIDE - 1))
        f = finish(compose(photo, sil, bbox, arrow, switch, progress))
        f.save(f"{OUT}/frame_{i:02d}.png")
        frames.append(f)

    # Previews at 3x with the panel's timing (hold, slide, hold), on the
    # card's light and dark colours.
    durations = [1000] + [60] * (SLIDE - 1) + [1700]
    for name, bgc in (("preview.gif", (250, 248, 243)), ("preview-dark.gif", (14, 14, 14))):
        big = []
        for f in frames:
            bgi = Image.new("RGBA", f.size, (*bgc, 255))
            big.append(Image.alpha_composite(bgi, f).convert("RGB").resize(
                (W * 3, H * 3), Image.LANCZOS))
        big[0].save(f"{OUT}/{name}", save_all=True, append_images=big[1:],
                    duration=durations, loop=0)

    # RGB565A8: the RGB565 plane (little-endian, as LVGL keeps it), then the
    # alpha plane.
    with open(SRC, "w") as out:
        out.write("// Generated by tools/usbsw_anim/build_frames.py -- do not edit.\n")
        out.write("// The CardputerZero's USB-SW slider moving from USB (CM0) to HUB,\n")
        out.write("// from photos of the device. RGB565A8, %dx%d, %d frames.\n\n"
                  % (W, H, len(frames)))
        out.write('#include "usbsw_frames.h"\n\n')
        for n, f in enumerate(frames):
            arr = np.asarray(f).astype(np.uint16)
            v = ((arr[..., 0] >> 3) << 11) | ((arr[..., 1] >> 2) << 5) | (arr[..., 2] >> 3)
            data = v.astype("<u2").tobytes() + arr[..., 3].astype(np.uint8).tobytes()
            out.write("static const uint8_t usbsw_map_%02d[] = {\n" % n)
            for k in range(0, len(data), 24):
                out.write("    " + ", ".join("0x%02x" % c for c in data[k:k + 24]) + ",\n")
            out.write("};\n\n")
        out.write("const lv_image_dsc_t usbsw_frames[USBSW_FRAME_COUNT] = {\n")
        for n in range(len(frames)):
            out.write("    {\n        .header = {\n")
            out.write("            .magic = LV_IMAGE_HEADER_MAGIC,\n")
            out.write("            .cf = LV_COLOR_FORMAT_RGB565A8,\n")
            out.write("            .flags = 0,\n")
            out.write("            .w = %d,\n            .h = %d,\n            .stride = %d,\n"
                      % (W, H, W * 2))
            out.write("        },\n")
            out.write("        .data_size = sizeof(usbsw_map_%02d),\n" % n)
            out.write("        .data = usbsw_map_%02d,\n    },\n" % n)
        out.write("};\n")
    print("frames:", len(frames), "->", SRC)


main()

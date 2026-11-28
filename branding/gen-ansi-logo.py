#!/usr/bin/env python3
"""Rasterise the G-OS logo geometry (same maths as logo.svg) into a truecolor
half-block ANSI file used by fastfetch / gos-greet.  Usage: gen-ansi-logo.py [cols] > logo.ansi"""
import math, sys

CX = CY = 256; R = 160; HALF = 36           # arc centre, radius, half stroke width
A0, A1 = math.radians(-45), math.radians(-360)  # arc runs from -45° back to -360° (through the top)
BAR = ((416, 256), (272, 256))
DOT = ((452, 80), 24)
STOPS = [(0, (0xe9, 0xd5, 0xff)), (.45, (0xa8, 0x55, 0xf7)), (1, (0x6d, 0x28, 0xd9))]

def seg_dist(p, a, b):
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)

def inside(x, y):
    if math.hypot(x - DOT[0][0], y - DOT[0][1]) <= DOT[1]:
        return True
    if seg_dist((x, y), *BAR) <= HALF:
        return True
    ang = math.atan2(y - CY, x - CX)          # (-pi, pi]
    # arc covers every angle except the gap between -45° and 0°
    in_arc = not (-math.pi / 4 < ang < 0)
    if in_arc and abs(math.hypot(x - CX, y - CY) - R) <= HALF:
        return True
    for a in (A0, A1):
        ex, ey = CX + R * math.cos(a), CY + R * math.sin(a)
        if math.hypot(x - ex, y - ey) <= HALF:
            return True
    return False

def colour(x, y):
    # project onto the gradient axis (80,70)->(440,450)
    ax, ay, bx, by = 80, 70, 440, 450
    t = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)
    t = max(0, min(1, t))
    for (t0, c0), (t1, c1) in zip(STOPS, STOPS[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            return tuple(round(c0[i] + (c1[i] - c0[i]) * f) for i in range(3))
    return STOPS[-1][1]

def main():
    cols = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    rows = cols // 2
    x0, x1, y0, y1 = 70, 480, 50, 445         # crop box around the glyph
    sx, sy = (x1 - x0) / cols, (y1 - y0) / (rows * 2)
    def px(c, r):
        n = 0; ss = 3
        for i in range(ss):
            for j in range(ss):
                n += inside(x0 + (c + (i + .5) / ss) * sx, y0 + (r + (j + .5) / ss) * sy)
        return n >= (ss * ss) / 2
    out = []
    for row in range(rows):
        line = ""
        for c in range(cols):
            top, bot = px(c, row * 2), px(c, row * 2 + 1)
            xc = x0 + (c + .5) * sx
            ct = colour(xc, y0 + (row * 2 + .5) * sy); cb = colour(xc, y0 + (row * 2 + 1.5) * sy)
            if top and bot:
                line += "\x1b[38;2;%d;%d;%dm\x1b[48;2;%d;%d;%dm▀\x1b[0m" % (*ct, *cb)
            elif top:
                line += "\x1b[38;2;%d;%d;%dm▀\x1b[0m" % ct
            elif bot:
                line += "\x1b[38;2;%d;%d;%dm▄\x1b[0m" % cb
            else:
                line += " "
        out.append(line.rstrip() if line.strip() else "")
    sys.stdout.write("\n".join(out) + "\n")

if __name__ == "__main__":
    main()

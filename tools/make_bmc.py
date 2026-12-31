#!/usr/bin/env python3
"""Regenerate TuftLoco/loco/bmc.py, the Buy Me a Coffee cup, from the demo.

The demo (demo/app.js) draws the cup from SVG paths; the badge fills
polygons. This flattens the paths' curves, drops the specks too small to
see and writes the polygons out as whole numbers, so the badge does no
curve maths. Run it on your PC whenever the demo's logo changes:

    python3 tools/make_bmc.py
"""

import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo" / "app.js"
OUT = ROOT / "TuftLoco" / "loco" / "bmc.py"

VIEW = (35, 50)
# Points are stored in tenths of a view-box unit.
UNIT = 10
# How far, in view-box units, a flattened curve may stray from the true one.
TOLERANCE = 0.03
# Contours smaller than this (in square units) are specks, not drawing.
SPECK = 0.5
# Characters of numbers on each line of bmc.py.
CHUNK = 100
TOKEN = re.compile(r"[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)")


def demo_path(name, source=None):
    """The SVG path data the demo keeps in the constant ``name``."""
    source = DEMO.read_text() if source is None else source
    match = re.search(r"const %s =\s*((?:\"[^\"]*\"\s*\+?\s*)+);" % name, source)
    if match is None:
        raise ValueError("demo/app.js has no %s path" % name)
    return "".join(re.findall(r"\"([^\"]*)\"", match.group(1)))


def _cubic(p0, p1, p2, p3, out, depth=0):
    """Appends points along a cubic Bezier (``p0`` excluded), halving it
    until its control points lie within ``TOLERANCE`` of the chord."""
    (x0, y0), (x3, y3) = p0, p3
    dx, dy = x3 - x0, y3 - y0
    chord = math.hypot(dx, dy)
    if chord:
        flat = max(abs((p[0] - x0) * dy - (p[1] - y0) * dx) / chord for p in (p1, p2))
    else:
        flat = max(math.hypot(p[0] - x0, p[1] - y0) for p in (p1, p2))
    if flat <= TOLERANCE or depth >= 10:
        out.append(p3)
        return

    def mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

    p01, p12, p23 = mid(p0, p1), mid(p1, p2), mid(p2, p3)
    p012, p123 = mid(p01, p12), mid(p12, p23)
    centre = mid(p012, p123)
    _cubic(p0, p01, p012, centre, out, depth + 1)
    _cubic(centre, p123, p23, p3, out, depth + 1)


def contours(path):
    """The closed polygons an SVG path of absolute M, L, H, V, C and Z
    commands outlines."""
    tokens = TOKEN.findall(path)
    out = []
    current = []
    at = (0.0, 0.0)
    command = None
    i = 0

    def take(n):
        nonlocal i
        values = tokens[i : i + n]
        if len(values) != n or any(t.isalpha() for t in values):
            raise ValueError("path ends inside a %s command" % command)
        i += n
        return [float(t) for t in values]

    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        if command == "M":
            if len(current) > 1:
                out.append(current)
            at = tuple(take(2))
            current = [at]
            # Further pairs after a moveto are linetos.
            command = "L"
        elif command == "L":
            at = tuple(take(2))
            current.append(at)
        elif command == "H":
            at = (take(1)[0], at[1])
            current.append(at)
        elif command == "V":
            at = (at[0], take(1)[0])
            current.append(at)
        elif command == "C":
            x1, y1, x2, y2, x, y = take(6)
            _cubic(at, (x1, y1), (x2, y2), (x, y), current)
            at = (x, y)
        elif command == "Z":
            if len(current) > 1:
                out.append(current)
            at = current[0] if current else at
            # Drawing on without a moveto starts again from here.
            current = [at]
            command = None
        else:
            raise ValueError("unsupported path command %r" % command)
    if len(current) > 1:
        out.append(current)
    return out


def area(points):
    """The signed area (the shoelace formula): positive when the points
    run clockwise on screen, y pointing down."""
    total = 0.0
    for i, (x0, y0) in enumerate(points):
        x1, y1 = points[(i + 1) % len(points)]
        total += x0 * y1 - x1 * y0
    return total / 2


def _distance(p, a, b):
    """How far ``p`` lies from the segment ``a``-``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if not length else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    x, y = a[0] + t * dx - p[0], a[1] + t * dy - p[1]
    return math.hypot(x, y)


def simplify(points, epsilon):
    """``points`` (an open run) without those within ``epsilon`` of the line
    their neighbours make (Ramer-Douglas-Peucker); the ends stay."""
    if len(points) < 3:
        return list(points)
    worst, at = 0.0, 0
    for i in range(1, len(points) - 1):
        d = _distance(points[i], points[0], points[-1])
        if d > worst:
            worst, at = d, i
    if worst <= epsilon:
        return [points[0], points[-1]]
    return simplify(points[: at + 1], epsilon)[:-1] + simplify(points[at:], epsilon)


def quantise(points):
    """``points`` in whole tenths of a unit, without repeats (the closing
    point included) or points on a straight line between their neighbours."""
    out = []
    for x, y in points:
        p = (round(x * UNIT), round(y * UNIT))
        if not out or p != out[-1]:
            out.append(p)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            (ax, ay), (bx, by), (cx, cy) = out[i - 1], out[i], out[(i + 1) % len(out)]
            if (bx - ax) * (cy - ay) == (by - ay) * (cx - ax):
                del out[i]
                changed = True
                break
    return out


def polygons(path):
    """The path's polygons, ready for the badge: curves flattened, specks
    dropped, points quantised; the first (the outline) runs clockwise and
    every other (a hole in it) the other way, so the shape fills the same
    under the even-odd and the non-zero rule."""
    out = []
    for contour in contours(path):
        if abs(area(contour)) < SPECK:
            continue
        ring = contour + [contour[0]]
        points = quantise(simplify(ring, TOLERANCE))
        clockwise = not out
        if (area(points) > 0) != clockwise:
            points.reverse()
        out.append(points)
    return out


def chunks(points, width=CHUNK):
    """The points as ``"x y x y ..."`` text in pieces of about ``width``
    characters, each but the last ending in a space."""
    out = []
    line = ""
    for x, y in points:
        pair = "%d %d " % (x, y)
        if line and len(line) + len(pair) > width:
            out.append(line)
            line = ""
        line += pair
    out.append(line.rstrip())
    return out


def module(source=None):
    """bmc.py's text, made from the demo's ``source`` (demo/app.js by default)."""
    shapes = (
        ("CUP", polygons(demo_path("BMC_CUP", source)), ("The cup, clockwise.", "The hole inside its rim.")),
        ("COFFEE", polygons(demo_path("BMC_COFFEE", source)), ("The coffee, clockwise.",)),
    )
    lines = [
        '"""The Buy Me a Coffee cup (generated by tools/make_bmc.py from demo/app.js).',
        "",
        "Filled polygons in the logo's %d x %d view box, each a string of whole" % VIEW,
        "``x y`` pairs in tenths of a unit. A drawing's first polygon is its outline",
        "and runs clockwise; any other is a hole and runs the other way, so it fills",
        'the same under either winding rule. Do not edit; regenerate."""',
        "",
        "VIEW = %r" % (VIEW,),
        "UNIT = %d" % UNIT,
    ]
    for name, polys, notes in shapes:
        if len(polys) != len(notes):
            raise ValueError("%s has %d polygons, expected %d" % (name, len(polys), len(notes)))
        lines.append("")
        lines.append("%s = (" % name)
        for points, note in zip(polys, notes, strict=True):
            lines.append("    # %s" % note)
            pieces = chunks(points)
            for piece in pieces[:-1]:
                lines.append('    "%s"' % piece)
            lines.append('    "%s",' % pieces[-1])
        lines.append(")")
    return "\n".join(lines) + "\n"


def main():
    OUT.write_text(module())
    print("wrote %s" % OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()

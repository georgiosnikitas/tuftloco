"""The demo's SVG icons and glyphs as plain geometry, so ``render`` only
turns them into shapes and the maths stays testable.

Each drawing is a tuple of parts in its own view box:

- ``("rrect", x, y, w, h, r)``: a rounded rectangle;
- ``("circle", cx, cy, r)``;
- ``("path", points, closed)``: a polyline.

Stroked drawings (icons, the logo, the Wi-Fi arcs) take the stroke width of
their CSS; filled ones (key glyphs, the charging bolt) are lists of polygons.
"""

import math

ARC_STEP_DEG = 15

ICON_VIEW = 16
ICON_STROKE = 1.5
ROW_ICON_STROKE = 1.4
LOGO_STROKE = 1.4
GLYPH_VIEW = 10
WIFI_VIEW = (16, 12)
WIFI_STROKE = 1.7
WIFI_CENTRE = (8, 10.4)
WIFI_RADII = (3, 6, 9)
WIFI_DOT = 1.2
WIFI_SLASH = ((2.5, 1.5), (13.5, 11))
BOLT_VIEW = (8, 12)


def svg_arc(start, rx, ry, rotation, large, sweep, end, step_deg=ARC_STEP_DEG):
    """Points along SVG's elliptical arc command (excluding ``start``), from
    the endpoint form as the SVG spec's appendix F.6.5 converts it."""
    x1, y1 = start
    x2, y2 = end
    if (x1, y1) == (x2, y2):
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [end]
    phi = math.radians(rotation)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp = cos_phi * dx + sin_phi * dy
    yp = -sin_phi * dx + cos_phi * dy
    # Radii too small to reach are scaled up just enough.
    scale = (xp * xp) / (rx * rx) + (yp * yp) / (ry * ry)
    if scale > 1:
        root = math.sqrt(scale)
        rx, ry = rx * root, ry * root
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    factor = math.sqrt(max(0.0, num / den))
    if large == sweep:
        factor = -factor
    cxp = factor * rx * yp / ry
    cyp = -factor * ry * xp / rx
    cx = cos_phi * cxp - sin_phi * cyp + (x1 + x2) / 2
    cy = sin_phi * cxp + cos_phi * cyp + (y1 + y2) / 2
    theta = math.atan2((yp - cyp) / ry, (xp - cxp) / rx)
    end_theta = math.atan2((-yp - cyp) / ry, (-xp - cxp) / rx)
    delta = end_theta - theta
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    steps = max(2, math.ceil(abs(math.degrees(delta)) / step_deg))
    points = []
    for i in range(1, steps):
        a = theta + delta * i / steps
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        points.append((cos_phi * ex - sin_phi * ey + cx, sin_phi * ex + cos_phi * ey + cy))
    points.append(end)
    return points


def circle_arc(centre, r, from_deg, to_deg, step_deg=ARC_STEP_DEG):
    """Points on a circle from ``from_deg`` to ``to_deg`` (both included),
    clockwise from 3 o'clock as SVG measures angles."""
    span = to_deg - from_deg
    steps = max(1, math.ceil(abs(span) / step_deg))
    out = []
    for i in range(steps + 1):
        a = math.radians(from_deg + span * i / steps)
        out.append((centre[0] + r * math.cos(a), centre[1] + r * math.sin(a)))
    return out


def _path(points, closed=False):
    return ("path", points, closed)


def _line(x1, y1, x2, y2):
    return _path([(x1, y1), (x2, y2)])


def _lock():
    shackle = [(5.5, 7), (5.5, 5)] + svg_arc((5.5, 5), 2.5, 2.5, 0, 0, 1, (10.5, 5)) + [(10.5, 7)]
    return (("rrect", 3.5, 7, 9, 7, 1.5), _path(shackle))


def _moon():
    outer = [(13, 9.5)] + svg_arc((13, 9.5), 5.5, 5.5, 0, 1, 1, (6.5, 3))
    inner = svg_arc((6.5, 3), 4.5, 4.5, 0, 0, 0, (13, 9.5))
    return (_path(outer + inner[:-1], True),)


def _coffee():
    cup = [(2.5, 6.5), (11.5, 6.5), (11.5, 9.5)]
    cup += svg_arc((11.5, 9.5), 4, 4, 0, 0, 1, (7.5, 13.5))
    cup.append((6.5, 13.5))
    cup += svg_arc((6.5, 13.5), 4, 4, 0, 0, 1, (2.5, 9.5))
    handle = [(11.5, 7.5), (12.5, 7.5)] + svg_arc((12.5, 7.5), 2, 2, 0, 0, 1, (12.5, 11.5)) + [(11.3, 11.5)]
    return (_path(cup, True), _path(handle), _line(5, 1.5, 5, 4), _line(8, 1.5, 8, 4))


def _bulb():
    glass = [(6, 11.5), (6, 10)] + svg_arc((6, 10), 4.5, 4.5, 0, 1, 1, (10, 10)) + [(10, 11.5)]
    return (_path(glass, True), _line(6.5, 14, 9.5, 14))


ICONS = {
    "Speaker": (("rrect", 3.5, 1.5, 9, 13, 2), ("circle", 8, 9.5, 2.5), ("circle", 8, 4.6, 0.8)),
    "Computer": (("rrect", 2.5, 3, 11, 7.5, 1), _line(1, 13, 15, 13)),
    "Smartphone": (("rrect", 4.5, 1.5, 7, 13, 1.5), _line(7, 12.5, 9, 12.5)),
    "TV": (("rrect", 1.5, 3, 13, 8.5, 1), _line(5, 14, 11, 14)),
    "None": (("circle", 8, 8, 6), _line(4, 12, 12, 4)),
    "Lock": _lock(),
    "Leds": _bulb(),
    "Theme": _moon(),
    "Diag": (_path([(1, 8), (4, 8), (6, 3), (10, 13), (12, 8), (15, 8)]),),
    "Coffee": _coffee(),
}

LOGO = (("rrect", 1, 2, 14, 12, 3), ("circle", 8, 8, 3.2), ("circle", 8, 8, 0.9))

# Filled key glyphs: each is a list of polygons in a 10-unit box.
GLYPHS = {
    "prev": (((1, 1), (2.6, 1), (2.6, 9), (1, 9)), ((9, 1), (9, 9), (3, 5))),
    "next": (((7.4, 1), (9, 1), (9, 9), (7.4, 9)), ((1, 1), (1, 9), (7, 5))),
    "play": (((2, 1), (2, 9), (9, 5)),),
    "pause": (((2, 1), (4.2, 1), (4.2, 9), (2, 9)), ((5.8, 1), (8, 1), (8, 9), (5.8, 9))),
}

# The demo's "‹ Back" and "→ Live" characters, which the font lacks, as
# stroked polylines in the same 10-unit box.
GLYPH_STROKE = 1.4
LINE_GLYPHS = {
    "back": (((6.5, 2), (3.5, 5), (6.5, 8)),),
    "arrow": (((1, 5), (8.5, 5)), ((5.5, 2), (8.5, 5), (5.5, 8))),
}

BOLT = (((4.8, 0.5), (1, 6.6), (3.6, 6.6), (3, 11.5), (7, 5.1), (4.3, 5.1)),)


def wifi_arc(radius):
    """One Wi-Fi arc: 45 to 135 degrees above the dot, as the demo draws it."""
    return circle_arc(WIFI_CENTRE, radius, 225, 315)


def dash_polyline(points, closed, dash, gap):
    """``points`` cut into dashes of ``dash`` with gaps of ``gap``, each dash
    a list of points, as CSS draws a dashed border."""
    if len(points) < 2:
        return []
    ring = list(points) + ([points[0]] if closed else [])
    out = []
    current = [ring[0]]
    drawing = True
    left = dash
    for i in range(1, len(ring)):
        x0, y0 = ring[i - 1]
        x1, y1 = ring[i]
        length = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2)  # MicroPython has no math.hypot
        done = 0.0
        while length - done > left:
            done += left
            t = done / length
            point = (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
            if drawing:
                current.append(point)
                out.append(current)
                current = None
                left = gap
            else:
                current = [point]
                left = dash
            drawing = not drawing
        left -= length - done
        if drawing:
            current.append((x1, y1))
    if drawing and current is not None and len(current) > 1:
        out.append(current)
    return out


def rounded_rect_outline(x, y, w, h, r, step_deg=ARC_STEP_DEG):
    """A rounded rectangle's outline as one closed polygon, clockwise from
    the top-left corner's end."""
    r = max(0.0, min(r, w / 2, h / 2))
    out = []
    corners = ((x + w - r, y + r, 270), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180))
    for cx, cy, start in corners:
        out.extend(circle_arc((cx, cy), r, start, start + 90, step_deg))
    return out

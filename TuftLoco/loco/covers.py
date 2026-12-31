"""The generated covers: PicoLoco's four designs (web/cover.mjs, MIT), for
tracks without artwork and for the simulator.

``design_for`` picks one by an FNV-1a hash of title and artist, so a track
always gets the same cover. ``ops`` describes it as drawing operations in
pixels for a square of ``size``, so it stays testable without a screen:

- ``("gradient", cx, cy, radius, stops)``: a radial background, stops being
  ``(position, rgb)``;
- ``("disc", cx, cy, r, rgba)``: a filled circle;
- ``("ring", cx, cy, r, width, rgba)``: a stroked circle;
- ``("arc", cx, cy, r, width, from_deg, to_deg, rgba)``: one dash of a
  dashed circle, angles clockwise from 3 o'clock as in SVG;
- ``("fill", points, rgba)``: a filled polygon;
- ``("stroke", points, width, rgba, closed, round_caps)``: a polyline.

Colours come from ``theme.COVER``; ``rgba`` is ``(r, g, b, a)``.
"""

import math

from loco.fnv import fnv1a32

VIEW = 250
CURVE_STEPS = 12

ACCENTS = ("mauve", "peach", "teal", "blue")


def design_for(track):
    """0 to 3: which design a track (or no track, None) gets."""
    key = "" if track is None else track.title + "\0" + track.artist
    return fnv1a32(key.encode()) % len(ACCENTS)


def accent_of(design, palette):
    return palette[ACCENTS[design]]


def quadratic(p0, p1, p2, steps=CURVE_STEPS):
    """Points along a quadratic Bezier, excluding ``p0``."""
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        out.append(
            (
                u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
            )
        )
    return out


def cubic(p0, p1, p2, p3, steps=CURVE_STEPS):
    """Points along a cubic Bezier, excluding ``p0``."""
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append(
            (
                a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
            )
        )
    return out


def smooth_quadratics(start, control, ends, steps=CURVE_STEPS):
    """SVG's ``M start Q control end0 T end1 T end2...``: each later control
    point mirrors the previous one about the current point."""
    points = [start]
    current = start
    for end in ends:
        points.extend(quadratic(current, control, end, steps))
        control = (2 * end[0] - control[0], 2 * end[1] - control[1])
        current = end
    return points


def dashes(r, dash, gap):
    """The ``(from_deg, to_deg)`` spans of a dashed circle of radius ``r``
    with SVG's ``stroke-dasharray: dash gap``, starting at 3 o'clock."""
    circumference = 2 * math.pi * r
    period = dash + gap
    spans = []
    start = 0.0
    while start < circumference - 1e-6:
        end = min(start + dash, circumference)
        spans.append((start * 360 / circumference, end * 360 / circumference))
        start += period
    return spans


def _rgba(rgb, opacity=1.0):
    return (rgb[0], rgb[1], rgb[2], round(255 * opacity))


def _pairs(flat):
    return [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]


def _layers(design, p):
    """The design's layers in the 250-unit view box."""
    if design == 0:
        return [
            ("ring", 125, 125, 88, 1.8, _rgba(p["mauve"], 0.85)),
            ("dashed", 125, 125, 68, 1.2, 3, 4, _rgba(p["pink"])),
            ("stroke", _pairs((125, 36, 198, 182, 44, 88, 206, 88, 52, 182)), 2.1, _rgba(p["mauve"]), True, False),
            (
                "stroke",
                _pairs((125, 214, 198, 68, 44, 162, 206, 162, 52, 68)),
                1.3,
                _rgba(p["lavender"], 0.8),
                True,
                False,
            ),
            ("disc", 125, 125, 14, _rgba(p["base"])),
            ("ring", 125, 125, 14, 1.8, _rgba(p["mauve"])),
            ("disc", 125, 125, 4.5, _rgba(p["mauve"])),
        ]
    if design == 1:
        cup = [(102, 52), (102, 116)] + cubic((102, 116), (102, 135), (148, 135), (148, 116)) + [(148, 52)]
        left = [(86, 66)] + quadratic((86, 66), (74, 90), (86, 114))
        right = [(164, 66)] + quadratic((164, 66), (176, 90), (164, 114))
        return [
            ("ring", 125, 125, 84, 2.1, _rgba(p["peach"])),
            ("dashed", 125, 125, 60, 1.4, 8, 4, _rgba(p["red"])),
            ("stroke", cup, 8.5, _rgba(p["gold"]), False, True),
            ("stroke", [(125, 131), (125, 200)], 8.5, _rgba(p["gold"]), False, True),
            ("stroke", left, 2, _rgba(p["peach"]), False, False),
            ("stroke", right, 2, _rgba(p["peach"]), False, False),
        ]
    if design == 2:
        back = _pairs((12, 186, 68, 76, 118, 150, 162, 58, 236, 186))
        front = _pairs((38, 196, 96, 106, 144, 164, 192, 96, 242, 196))
        return [
            ("disc", 182, 56, 14, _rgba(p["red"], 0.92)),
            ("fill", back, _rgba(p["sky"], 0.24)),
            ("stroke", back, 2, _rgba(p["teal"]), True, False),
            ("fill", front, _rgba(p["crust"], 0.72)),
            ("stroke", front, 1.5, _rgba(p["sky"]), True, False),
            ("stroke", [(12, 186), (238, 186)], 1.8, _rgba(p["teal"]), False, False),
        ]
    ends = ((90, 125), (160, 125), (232, 125))
    return [
        ("ring", 125, 125, 88, 1.3, _rgba(p["blue"], 0.55)),
        ("ring", 125, 125, 64, 1.8, _rgba(p["teal"])),
        ("stroke", smooth_quadratics((18, 125), (55, 38), ends), 2.5, _rgba(p["teal"]), False, False),
        ("stroke", smooth_quadratics((18, 125), (55, 212), ends), 2.1, _rgba(p["mauve"]), False, False),
    ]


def ops(design, palette, size):
    """The drawing operations for ``design`` in ``palette`` at ``size`` px."""
    k = size / VIEW
    accent = accent_of(design, palette)
    base = palette["base"]
    centre = tuple(round(base[i] + (accent[i] - base[i]) * 0.28) for i in range(3))
    out = [
        (
            "gradient",
            125 * k,
            120 * k,
            0.7 * VIEW * k,
            ((0.0, centre), (0.55, base), (1.0, palette["crust"])),
        )
    ]
    for layer in _layers(design, palette):
        kind = layer[0]
        if kind == "ring":
            out.append(("ring", layer[1] * k, layer[2] * k, layer[3] * k, layer[4] * k, layer[5]))
        elif kind == "disc":
            out.append(("disc", layer[1] * k, layer[2] * k, layer[3] * k, layer[4]))
        elif kind == "dashed":
            _, cx, cy, r, width, dash, gap, rgba = layer
            for start, end in dashes(r, dash, gap):
                out.append(("arc", cx * k, cy * k, r * k, width * k, start, end, rgba))
        elif kind == "fill":
            out.append(("fill", [(x * k, y * k) for x, y in layer[1]], layer[2]))
        else:
            _, points, width, rgba, closed, round_caps = layer
            out.append(("stroke", [(x * k, y * k) for x, y in points], width * k, rgba, closed, round_caps))
    return out

"""The generated covers: which design a track gets and how it is drawn."""

import math

import pytest

from loco import covers
from loco.model import Track
from loco.store import LATTE, MACCHIATO
from loco.theme import COVER

KINDS = {"gradient", "disc", "ring", "arc", "fill", "stroke"}


def demo_hash(text):
    """The demo's fnv1a32 over TextEncoder's UTF-8 (demo/app.js)."""
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) % 2**32
    return h


def colours(op):
    """The (r, g, b[, a]) colours an op paints with."""
    kind = op[0]
    if kind == "gradient":
        return [rgb for _, rgb in op[4]]
    if kind == "stroke":
        return [op[3]]
    return [op[-1]]


def coordinates(op):
    """The op's lengths and positions, which scale with the cover."""
    kind = op[0]
    if kind == "gradient":
        return list(op[1:4])
    if kind in ("disc", "ring"):
        return list(op[1:-1])
    if kind == "arc":
        return list(op[1:5])
    if kind == "fill":
        return [c for p in op[1] for c in p]
    return [c for p in op[1] for c in p] + [op[2]]


class TestDesignFor:
    @pytest.mark.parametrize(
        ("title", "artist"),
        [("Pneuma", "Tool"), ("ab", "c"), ("a", "bc"), ("Sigur Rós", "Hoppípolla"), ("", ""), ("東京", "宇多田")],
    )
    def test_picks_the_same_design_as_the_demo(self, title, artist):
        assert covers.design_for(Track(title, artist)) == demo_hash(title + "\0" + artist) % 4

    def test_no_track_hashes_the_empty_key_as_the_demo_does(self):
        assert covers.design_for(None) == demo_hash("") % 4 == 1

    def test_only_title_and_artist_matter(self):
        a = Track("Lateralus", "Tool", "http://a/1.jpg", 1000)
        b = Track("Lateralus", "Tool", "", 99)
        assert covers.design_for(a) == covers.design_for(b)

    def test_every_design_gets_used(self):
        picked = {covers.design_for(Track("Song %d" % i, "Artist")) for i in range(40)}
        assert picked == {0, 1, 2, 3}


class TestCurves:
    P0, P1, P2, P3 = (0, 0), (10, 20), (30, 20), (40, 0)

    def test_quadratic_excludes_its_start_and_ends_at_its_end(self):
        points = covers.quadratic(self.P0, self.P1, self.P2)
        assert len(points) == covers.CURVE_STEPS
        assert points[0] != self.P0
        assert points[-1] == pytest.approx(self.P2)

    def test_quadratic_passes_its_midpoint(self):
        points = covers.quadratic(self.P0, self.P1, self.P2, steps=2)
        assert points[0] == pytest.approx((12.5, 15))

    def test_quadratic_with_a_collinear_control_is_straight(self):
        for x, y in covers.quadratic((0, 0), (5, 5), (10, 10), steps=7):
            assert x == pytest.approx(y)

    def test_cubic_excludes_its_start_and_ends_at_its_end(self):
        points = covers.cubic(self.P0, self.P1, self.P2, self.P3, steps=5)
        assert len(points) == 5
        assert points[0] != self.P0
        assert points[-1] == pytest.approx(self.P3)

    def test_cubic_passes_its_midpoint(self):
        points = covers.cubic(self.P0, self.P1, self.P2, self.P3, steps=2)
        assert points[0] == pytest.approx((20, 15))

    def test_smooth_quadratics_without_ends_is_just_the_start(self):
        assert covers.smooth_quadratics((1, 2), (3, 4), []) == [(1, 2)]

    def test_smooth_quadratics_pass_through_every_end(self):
        ends = [(10, 0), (20, 0), (35, 5)]
        points = covers.smooth_quadratics((0, 0), (5, 10), ends, steps=4)
        assert points[0] == (0, 0)
        assert len(points) == 1 + 4 * len(ends)
        for i, end in enumerate(ends):
            assert points[4 * (i + 1)] == pytest.approx(end)

    def test_smooth_quadratics_mirror_the_control_point(self):
        points = covers.smooth_quadratics((0, 0), (5, 10), [(10, 0), (20, 0)], steps=6)
        first, second = points[1:7], points[7:13]
        for (x1, y1), (x2, y2) in zip(first, second, strict=True):
            assert x2 == pytest.approx(x1 + 10)
            assert y2 == pytest.approx(-y1)


class TestDashes:
    @pytest.mark.parametrize(("r", "dash", "gap"), [(68, 3, 4), (60, 8, 4), (10, 1, 1), (5, 100, 1)])
    def test_dashes_go_round_once_from_three_o_clock(self, r, dash, gap):
        spans = covers.dashes(r, dash, gap)
        circumference = 2 * math.pi * r
        assert spans[0][0] == 0
        assert spans[-1][1] <= 360 + 1e-9
        assert len(spans) == math.ceil(circumference / (dash + gap))

    @pytest.mark.parametrize(("r", "dash", "gap"), [(68, 3, 4), (60, 8, 4)])
    def test_dashes_and_gaps_keep_their_length(self, r, dash, gap):
        per_degree = 2 * math.pi * r / 360
        spans = covers.dashes(r, dash, gap)
        for start, end in spans[:-1]:
            assert (end - start) * per_degree == pytest.approx(dash)
        for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
            assert (start - end) * per_degree == pytest.approx(gap)

    def test_a_dash_longer_than_the_circle_is_the_whole_circle(self):
        assert covers.dashes(1, 100, 1) == [(0.0, 360.0)]


class TestOps:
    @pytest.mark.parametrize("theme", [MACCHIATO, LATTE])
    @pytest.mark.parametrize("design", range(4))
    def test_every_design_draws_valid_ops_in_its_palette(self, design, theme):
        palette = COVER[theme]
        known = set(palette.values())
        result = covers.ops(design, palette, 100)
        assert result[0][0] == "gradient"
        assert len(result) > 1
        for op in result:
            assert op[0] in KINDS
            for colour in colours(op):
                assert all(0 <= c <= 255 for c in colour)
                if op[0] != "gradient":
                    assert tuple(colour[:3]) in known

    @pytest.mark.parametrize("design", range(4))
    def test_ops_scale_with_the_cover(self, design):
        small = covers.ops(design, COVER[MACCHIATO], covers.VIEW)
        big = covers.ops(design, COVER[MACCHIATO], 2 * covers.VIEW)
        assert [op[0] for op in small] == [op[0] for op in big]
        for a, b in zip(small, big, strict=True):
            assert coordinates(b) == pytest.approx([2 * c for c in coordinates(a)])
            assert colours(a) == colours(b)

    @pytest.mark.parametrize("design", range(4))
    def test_ops_stay_on_the_cover(self, design):
        size = 100
        for op in covers.ops(design, COVER[MACCHIATO], size):
            if op[0] in ("fill", "stroke"):
                for x, y in op[1]:
                    assert 0 <= x <= size
                    assert 0 <= y <= size
            elif op[0] in ("disc", "ring", "arc"):
                cx, cy, r = op[1:4]
                assert cx - r >= 0
                assert cx + r <= size
                assert cy - r >= 0
                assert cy + r <= size

    @pytest.mark.parametrize("theme", [MACCHIATO, LATTE])
    @pytest.mark.parametrize("design", range(4))
    def test_background_glows_with_the_designs_accent(self, design, theme):
        palette = COVER[theme]
        accent = palette[covers.ACCENTS[design]]
        _, cx, cy, radius, stops = covers.ops(design, palette, covers.VIEW)[0]
        assert (cx, cy, radius) == pytest.approx((125, 120, 175))
        (p0, centre), (p1, base), (p2, crust) = stops
        assert (p0, p1, p2) == (0.0, 0.55, 1.0)
        assert base == palette["base"]
        assert crust == palette["crust"]
        for i in range(3):
            assert centre[i] == round(base[i] + (accent[i] - base[i]) * 0.28)

    def test_dashed_circles_become_arcs_on_their_circle(self):
        arcs = [op for op in covers.ops(0, COVER[MACCHIATO], covers.VIEW) if op[0] == "arc"]
        assert len(arcs) == len(covers.dashes(68, 3, 4))
        assert {op[3] for op in arcs} == {68}
        assert all(op[-1] == COVER[MACCHIATO]["pink"] + (255,) for op in arcs)

    def test_opacity_becomes_alpha(self):
        first_ring = covers.ops(0, COVER[MACCHIATO], covers.VIEW)[1]
        assert first_ring[0] == "ring"
        assert first_ring[-1] == COVER[MACCHIATO]["mauve"] + (round(255 * 0.85),)

    def test_the_microphone_has_round_caps(self):
        strokes = [op for op in covers.ops(1, COVER[MACCHIATO], covers.VIEW) if op[0] == "stroke"]
        assert [op[5] for op in strokes] == [True, True, False, False]
        assert [op[4] for op in strokes] == [False] * 4

    def test_themes_share_geometry_but_not_colours(self):
        dark = covers.ops(2, COVER[MACCHIATO], 100)
        light = covers.ops(2, COVER[LATTE], 100)
        assert [coordinates(op) for op in dark] == [coordinates(op) for op in light]
        assert [colours(op) for op in dark] != [colours(op) for op in light]

    def test_designs_differ(self):
        drawn = [[op[0] for op in covers.ops(d, COVER[MACCHIATO], 100)] for d in range(4)]
        assert len({tuple(kinds) for kinds in drawn}) == 4

"""The demo's SVG icons as geometry: arcs, dashes and outlines."""

import math

import pytest

from loco import icons


def dist(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def path_length(points):
    return sum(dist(a, b) for a, b in zip(points, points[1:], strict=False))


def signed_area(points):
    """Positive for a clockwise polygon on a y-down screen."""
    n = len(points)
    return sum(points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1] for i in range(n)) / 2


def parts_points(parts):
    """Every point a drawing's parts reach, circles and rectangles by their
    extremes."""
    out = []
    for part in parts:
        if part[0] == "rrect":
            _, x, y, w, h, _ = part
            out += [(x, y), (x + w, y + h)]
        elif part[0] == "circle":
            _, cx, cy, r = part
            out += [(cx - r, cy - r), (cx + r, cy + r)]
        else:
            out += part[1]
    return out


class TestSvgArc:
    def test_an_arc_to_its_own_start_is_empty(self):
        assert icons.svg_arc((3, 4), 5, 5, 0, 0, 1, (3, 4)) == []

    @pytest.mark.parametrize(("rx", "ry"), [(0, 5), (5, 0), (0, 0)])
    def test_a_zero_radius_is_a_straight_line(self, rx, ry):
        assert icons.svg_arc((0, 0), rx, ry, 0, 0, 1, (10, 0)) == [(10, 0)]

    @pytest.mark.parametrize("sweep", [0, 1])
    def test_a_half_circle_stays_on_its_circle_and_ends_at_the_end(self, sweep):
        points = icons.svg_arc((0, 0), 5, 5, 0, 0, sweep, (10, 0))
        assert points[-1] == (10, 0)
        assert (0, 0) not in points
        for p in points:
            assert dist(p, (5, 0)) == pytest.approx(5)

    def test_sweep_one_turns_clockwise_on_screen(self):
        # From the left to the right point clockwise goes over the top (y up).
        above = icons.svg_arc((0, 0), 5, 5, 0, 0, 1, (10, 0))
        below = icons.svg_arc((0, 0), 5, 5, 0, 0, 0, (10, 0))
        assert all(y < 1e-9 for _, y in above[:-1])
        assert all(y > -1e-9 for _, y in below[:-1])
        assert min(y for _, y in above) == pytest.approx(-5, abs=0.1)

    def test_negative_radii_count_as_positive(self):
        assert icons.svg_arc((0, 0), -5, -5, 0, 0, 1, (10, 0)) == icons.svg_arc((0, 0), 5, 5, 0, 0, 1, (10, 0))

    def test_radii_too_small_are_scaled_up_to_reach(self):
        points = icons.svg_arc((0, 0), 1, 1, 0, 0, 1, (10, 0))
        for p in points:
            assert dist(p, (5, 0)) == pytest.approx(5)

    @pytest.mark.parametrize(("large", "centre", "degrees"), [(0, (0, 0), 90), (1, (10, 10), 270)])
    def test_large_arc_flag_picks_the_longer_way_round(self, large, centre, degrees):
        points = icons.svg_arc((10, 0), 10, 10, 0, large, 1, (0, 10))
        for p in points:
            assert dist(p, centre) == pytest.approx(10)
        assert len(points) == math.ceil(degrees / icons.ARC_STEP_DEG)

    def test_finer_steps_give_more_points(self):
        coarse = icons.svg_arc((0, 0), 5, 5, 0, 0, 1, (10, 0), step_deg=30)
        fine = icons.svg_arc((0, 0), 5, 5, 0, 0, 1, (10, 0), step_deg=5)
        assert len(coarse) == 6
        assert len(fine) == 36

    def test_a_tiny_arc_still_has_a_midpoint(self):
        points = icons.svg_arc((10, 0), 10, 10, 0, 0, 1, (math.cos(0.01) * 10, math.sin(0.01) * 10))
        assert len(points) == 2

    def test_an_ellipse_keeps_its_radii(self):
        points = icons.svg_arc((-10, 0), 10, 5, 0, 0, 1, (10, 0))
        for x, y in points:
            assert (x / 10) ** 2 + (y / 5) ** 2 == pytest.approx(1)

    def test_a_rotated_ellipse_turns_its_axes(self):
        points = icons.svg_arc((0, -10), 10, 5, 90, 0, 1, (0, 10))
        for x, y in points:
            assert (y / 10) ** 2 + (x / 5) ** 2 == pytest.approx(1)


class TestCircleArc:
    def test_includes_both_ends(self):
        points = icons.circle_arc((0, 0), 10, 0, 90)
        assert points[0] == pytest.approx((10, 0))
        assert points[-1] == pytest.approx((0, 10), abs=1e-9)

    @pytest.mark.parametrize(("start", "end", "count"), [(0, 90, 7), (0, 10, 2), (0, 0, 2), (90, -90, 13)])
    def test_steps_at_most_the_step_angle_apart(self, start, end, count):
        points = icons.circle_arc((3, 4), 2, start, end)
        assert len(points) == count
        for p in points:
            assert dist(p, (3, 4)) == pytest.approx(2)

    def test_angles_run_clockwise_from_three_o_clock(self):
        # 90 degrees is straight down on a y-down screen.
        assert icons.circle_arc((0, 0), 1, 90, 90)[0] == pytest.approx((0, 1), abs=1e-9)


class TestWifi:
    @pytest.mark.parametrize("radius", icons.WIFI_RADII)
    def test_arcs_fan_out_above_the_dot(self, radius):
        cx, cy = icons.WIFI_CENTRE
        points = icons.wifi_arc(radius)
        assert points[0][0] < cx < points[-1][0]
        assert points[0][1] == pytest.approx(points[-1][1])
        assert all(y < cy for _, y in points)
        assert min(y for _, y in points) == pytest.approx(cy - radius)
        for p in points:
            assert dist(p, icons.WIFI_CENTRE) == pytest.approx(radius)

    def test_arcs_fit_the_view_box(self):
        w, h = icons.WIFI_VIEW
        for radius in icons.WIFI_RADII:
            for x, y in icons.wifi_arc(radius):
                assert 0 <= x <= w
                assert 0 <= y <= h


class TestDashPolyline:
    @pytest.mark.parametrize("points", [[], [(1, 1)]])
    def test_nothing_to_dash_without_a_segment(self, points):
        assert icons.dash_polyline(points, False, 3, 2) == []
        assert icons.dash_polyline(points, True, 3, 2) == []

    def test_a_line_is_cut_into_dashes_and_gaps(self):
        dashes = icons.dash_polyline([(0, 0), (10, 0)], False, 3, 2)
        assert dashes == [[(0, 0), (3, 0)], [(5, 0), (8, 0)]]

    def test_a_trailing_partial_dash_is_kept(self):
        dashes = icons.dash_polyline([(0, 0), (11, 0)], False, 3, 2)
        assert len(dashes) == 3
        assert dashes[-1] == [(10, 0), (11, 0)]

    def test_a_line_shorter_than_a_dash_is_one_dash(self):
        assert icons.dash_polyline([(0, 0), (2, 0)], False, 3, 2) == [[(0, 0), (2, 0)]]

    def test_dashes_turn_corners(self):
        dashes = icons.dash_polyline([(0, 0), (2, 0), (2, 5)], False, 4, 1)
        assert dashes[0] == [(0, 0), (2, 0), (2, 2)]
        assert path_length(dashes[0]) == pytest.approx(4)

    def test_a_closed_ring_dashes_its_closing_edge(self):
        square = [(0, 0), (10, 0), (10, 10), (0, 10)]
        open_dashes = icons.dash_polyline(square, False, 4, 1)
        ring = icons.dash_polyline(square, True, 4, 1)
        assert sum(path_length(d) for d in open_dashes) == pytest.approx(24)
        assert len(ring) == 8
        assert sum(path_length(d) for d in ring) == pytest.approx(32)
        assert ring[-1][-1] == pytest.approx((0, 1))

    @pytest.mark.parametrize(("dash", "gap"), [(3, 3), (2, 5), (6, 1.5)])
    def test_every_dash_is_at_most_a_dash_long_and_gaps_are_kept(self, dash, gap):
        outline = icons.rounded_rect_outline(0, 0, 60, 30, 6)
        dashes = icons.dash_polyline(outline, True, dash, gap)
        assert dashes
        for d in dashes:
            assert path_length(d) <= dash + 1e-9
        for a, b in zip(dashes, dashes[1:], strict=False):
            assert dist(a[-1], b[0]) <= gap + 1e-9
            assert dist(a[-1], b[0]) > 0

    def test_repeated_points_do_not_break_the_dashing(self):
        dashes = icons.dash_polyline([(0, 0), (0, 0), (10, 0), (10, 0)], False, 3, 2)
        assert [d[0] for d in dashes] == [(0, 0), (5, 0)]


class TestRoundedRectOutline:
    @pytest.mark.parametrize(("w", "h", "r"), [(20, 10, 3), (20, 10, 50), (8, 8, 4), (30, 12, 0)])
    def test_outline_stays_inside_its_rectangle(self, w, h, r):
        for x, y in icons.rounded_rect_outline(5, 7, w, h, r):
            assert 5 - 1e-9 <= x <= 5 + w + 1e-9
            assert 7 - 1e-9 <= y <= 7 + h + 1e-9

    def test_outline_runs_clockwise_from_the_top_edge(self):
        points = icons.rounded_rect_outline(0, 0, 40, 20, 5)
        assert points[0] == pytest.approx((35, 0), abs=1e-9)
        assert points[-1] == pytest.approx((5, 0), abs=1e-9)
        assert signed_area(points) > 0

    def test_area_approaches_a_rounded_rectangle(self):
        points = icons.rounded_rect_outline(0, 0, 40, 20, 5, step_deg=1)
        assert signed_area(points) == pytest.approx(40 * 20 - (4 - math.pi) * 25, rel=1e-3)

    def test_radius_is_clamped_to_half_the_shorter_side(self):
        points = icons.rounded_rect_outline(0, 0, 40, 10, 50)
        assert points[0] == pytest.approx((35, 0), abs=1e-9)
        assert max(y for _, y in points) == pytest.approx(10)

    def test_zero_radius_gives_sharp_corners(self):
        corners = set(icons.rounded_rect_outline(0, 0, 4, 3, 0))
        rounded = {(round(x, 9) + 0.0, round(y, 9) + 0.0) for x, y in corners}
        assert rounded == {(0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)}

    def test_negative_radius_counts_as_sharp(self):
        assert icons.rounded_rect_outline(0, 0, 4, 3, -2) == icons.rounded_rect_outline(0, 0, 4, 3, 0)


class TestDrawings:
    @pytest.mark.parametrize("name", sorted(icons.ICONS))
    def test_icons_stay_in_their_view_box(self, name):
        for x, y in parts_points(icons.ICONS[name]):
            assert -1e-9 <= x <= icons.ICON_VIEW + 1e-9
            assert -1e-9 <= y <= icons.ICON_VIEW + 1e-9

    def test_logo_stays_in_its_view_box(self):
        for x, y in parts_points(icons.LOGO):
            assert 0 <= x <= icons.ICON_VIEW
            assert 0 <= y <= icons.ICON_VIEW

    @pytest.mark.parametrize("glyphs", [icons.GLYPHS, icons.LINE_GLYPHS])
    def test_glyphs_stay_in_their_view_box(self, glyphs):
        for polygons in glyphs.values():
            for polygon in polygons:
                for x, y in polygon:
                    assert 0 <= x <= icons.GLYPH_VIEW
                    assert 0 <= y <= icons.GLYPH_VIEW

    def test_bolt_stays_in_its_view_box(self):
        w, h = icons.BOLT_VIEW
        for polygon in icons.BOLT:
            for x, y in polygon:
                assert 0 <= x <= w
                assert 0 <= y <= h

    def test_lock_shackle_arches_over_the_body(self):
        body, shackle = icons.ICONS["Lock"]
        points = shackle[1]
        assert points[0] == (5.5, 7)
        assert points[-1] == (10.5, 7)
        assert min(y for _, y in points) == pytest.approx(2.5, abs=0.05)
        assert all(y <= body[2] for _, y in points)

    def test_moon_is_a_closed_crescent(self):
        (moon,) = icons.ICONS["Theme"]
        _, points, closed = moon
        assert closed
        assert points[0] == (13, 9.5)
        assert (6.5, 3) in points
        # The bite out of the disc leaves much less than a 5.5 circle.
        assert 0 < abs(signed_area(points)) < math.pi * 5.5**2 / 2

    def test_coffee_cup_bottom_is_rounded(self):
        cup, handle, *steam = icons.ICONS["Coffee"]
        assert cup[2]
        assert not handle[2]
        assert max(y for _, y in cup[1]) == pytest.approx(13.5)
        assert len(steam) == 2
        assert handle[1][-1] == (11.3, 11.5)

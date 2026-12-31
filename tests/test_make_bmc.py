"""tools/make_bmc.py, which turns the demo's Buy Me a Coffee paths into
TuftLoco/loco/bmc.py's polygons."""

import math
import sys
from pathlib import Path

import pytest

from loco import bmc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import make_bmc as mb  # noqa: E402


def parsed(polygons):
    out = []
    for text in polygons:
        values = [int(v) for v in text.split()]
        out.append(list(zip(values[::2], values[1::2], strict=True)))
    return out


def inside(point, path):
    x, y = point
    hit = False
    for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1], strict=True):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def demo(cup, coffee):
    return 'const BMC_COFFEE =\n  "%s";\nconst BMC_CUP =\n  "%s";\n' % (coffee, cup)


SQUARE = "M0 0 L10 0 L10 10 L0 10 Z"
HOLE = "M2 2 L2 8 L8 8 L8 2 Z"


class TestModule:
    def test_bmc_py_is_what_the_demo_makes(self):
        assert mb.module() == mb.OUT.read_text()

    def test_outlines_run_clockwise_and_the_hole_the_other_way(self):
        cup, hole = parsed(bmc.CUP)
        (coffee,) = parsed(bmc.COFFEE)
        assert mb.area(cup) > 0
        assert mb.area(hole) < 0
        assert mb.area(coffee) > 0
        assert all(inside(p, cup) for p in hole)

    def test_points_lie_in_the_view_box(self):
        for polygon in parsed(bmc.CUP) + parsed(bmc.COFFEE):
            for x, y in polygon:
                assert 0 <= x <= bmc.VIEW[0] * bmc.UNIT
                assert 0 <= y <= bmc.VIEW[1] * bmc.UNIT

    def test_coffee_and_cup_never_overlap(self):
        # The badge paints both in one translucent pen for the glow.
        cup = parsed(bmc.CUP)
        (coffee,) = parsed(bmc.COFFEE)
        xs = [x for x, _ in coffee]
        ys = [y for _, y in coffee]
        in_coffee = 0
        for x in range(min(xs), max(xs) + 1, 3):
            for y in range(min(ys), max(ys) + 1, 3):
                point = (x + 0.5, y + 0.5)
                if inside(point, coffee):
                    in_coffee += 1
                    assert sum(inside(point, path) for path in cup) % 2 == 0, point
        assert in_coffee > 1000

    def test_hole_and_coffee_are_written_with_notes(self):
        text = mb.module(demo(SQUARE + " " + HOLE, SQUARE))
        namespace = {}
        exec(text, namespace)
        assert len(namespace["CUP"]) == 2
        assert len(namespace["COFFEE"]) == 1
        assert "# The hole inside its rim." in text
        assert "# The coffee, clockwise." in text

    @pytest.mark.parametrize(("cup", "coffee"), [(SQUARE, SQUARE), (SQUARE + " " + HOLE, SQUARE + " " + HOLE)])
    def test_an_unexpected_number_of_polygons_fails(self, cup, coffee):
        with pytest.raises(ValueError, match="polygons, expected"):
            mb.module(demo(cup, coffee))

    def test_main_writes_the_module(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(mb, "ROOT", tmp_path)
        monkeypatch.setattr(mb, "OUT", tmp_path / "bmc.py")
        mb.main()
        assert (tmp_path / "bmc.py").read_text() == mb.module()
        assert capsys.readouterr().out == "wrote bmc.py\n"


class TestDemoPath:
    def test_joins_the_constants_pieces(self):
        assert mb.demo_path("BMC_CUP", 'const BMC_CUP =\n  "M0 0 " +\n  "L1 1";') == "M0 0 L1 1"

    def test_a_missing_constant_fails(self):
        with pytest.raises(ValueError, match="no BMC_CUP path"):
            mb.demo_path("BMC_CUP", 'const OTHER = "M0 0";')


class TestContours:
    def test_lines_moves_and_closes(self):
        assert mb.contours("M0 0 L4 0 L4 3 Z M5 5 L6 6 L5 6 Z") == [
            [(0, 0), (4, 0), (4, 3)],
            [(5, 5), (6, 6), (5, 6)],
        ]

    def test_horizontal_vertical_and_implicit_lines(self):
        assert mb.contours("M1 2 H5 V7 H3 1") == [[(1, 2), (5, 2), (5, 7), (3, 7), (1, 7)]]
        assert mb.contours("M0 0 4 0 4 3") == [[(0, 0), (4, 0), (4, 3)]]

    def test_a_new_move_ends_an_open_contour(self):
        assert mb.contours("M0 0 L1 0 L1 1 M4 4 L5 4") == [[(0, 0), (1, 0), (1, 1)], [(4, 4), (5, 4)]]

    def test_drawing_after_a_close_starts_at_the_closed_contours_start(self):
        assert mb.contours("M0 0 L1 0 L1 1 Z L2 2 L0 2 Z") == [
            [(0, 0), (1, 0), (1, 1)],
            [(0, 0), (2, 2), (0, 2)],
        ]

    def test_a_lone_move_is_no_contour(self):
        assert mb.contours("M0 0 M1 1 Z Z") == []

    def test_curves_are_flattened_within_tolerance(self):
        k = 4 * (math.sqrt(2) - 1) / 3
        (contour,) = mb.contours("M10 0 C10 %f %f 10 0 10 L0 0 Z" % (10 * k, 10 * k))
        arc = contour[: contour.index((0.0, 10.0)) + 1]
        assert arc[0] == (10, 0)
        assert len(arc) > 4
        for t in (i / 200 for i in range(201)):
            u = 1 - t
            x = 3 * u * u * t * 10 + 3 * u * t * t * 10 * k
            x += u**3 * 10
            y = 3 * u * u * t * 10 * k + 3 * u * t * t * 10 + t**3 * 10
            nearest = min(mb._distance((x, y), a, b) for a, b in zip(arc, arc[1:], strict=False))
            assert nearest <= mb.TOLERANCE + 1e-9

    def test_a_curve_back_to_its_start_still_flattens(self):
        (contour,) = mb.contours("M0 0 C4 4 -4 4 0 0 L1 -1 Z")
        assert contour[0] == (0, 0)
        assert (1, -1) in contour
        assert len(contour) > 4

    @pytest.mark.parametrize("path", ["M0 0 Q1 1 2 2", "1 2"])
    def test_unsupported_commands_fail(self, path):
        with pytest.raises(ValueError, match="unsupported"):
            mb.contours(path)

    @pytest.mark.parametrize("path", ["M0 0 L1", "M0 0 L1 Z", "M0 0 C1 1 2 2 3"])
    def test_a_truncated_command_fails(self, path):
        with pytest.raises(ValueError, match="path ends inside"):
            mb.contours(path)


class TestGeometry:
    def test_area_is_positive_clockwise_on_screen(self):
        assert mb.area([(0, 0), (2, 0), (2, 3)]) == 3
        assert mb.area([(0, 0), (2, 3), (2, 0)]) == -3

    def test_distance_to_a_segment_and_to_a_point(self):
        assert mb._distance((1, 1), (0, 0), (2, 0)) == 1
        assert mb._distance((5, 0), (0, 0), (2, 0)) == 3
        assert mb._distance((3, 4), (0, 0), (0, 0)) == 5

    def test_simplify_drops_near_straight_points_and_keeps_the_ends(self):
        run = [(0, 0), (1, 0.01), (2, 0), (2, 5)]
        assert mb.simplify(run, 0.05) == [(0, 0), (2, 0), (2, 5)]
        assert mb.simplify(run[:2], 0.05) == run[:2]
        assert mb.simplify([(0, 0), (1, 0.01), (2, 0)], 0.05) == [(0, 0), (2, 0)]

    def test_quantise_rounds_and_drops_repeats_closures_and_straight_points(self):
        points = [(0, 0), (0.01, 0), (0.5, 0), (1, 0), (1, 1), (0, 1), (0, 0)]
        assert mb.quantise(points) == [(0, 0), (10, 0), (10, 10), (0, 10)]

    def test_quantise_keeps_a_triangle(self):
        assert mb.quantise([(0, 0), (1, 0), (2, 0)]) == [(0, 0), (10, 0), (20, 0)]

    def test_polygons_drop_specks_and_wind_outline_and_holes(self):
        counter_clockwise = "M0 0 L0 10 L10 10 L10 0 Z"
        clockwise_hole = "M2 2 L8 2 L8 8 L2 8 Z"
        speck = "M20 20 L20.5 20 L20.5 20.5 Z"
        outline, hole = mb.polygons(" ".join((counter_clockwise, speck, clockwise_hole)))
        assert mb.area(outline) > 0
        assert mb.area(hole) < 0
        assert set(outline) == {(0, 0), (100, 0), (100, 100), (0, 100)}


class TestChunks:
    def test_pieces_wrap_and_join_back(self):
        points = [(i, 100 + i) for i in range(30)]
        pieces = mb.chunks(points, width=40)
        assert len(pieces) > 1
        assert all(len(piece) <= 40 for piece in pieces)
        assert all(piece.endswith(" ") for piece in pieces[:-1])
        assert not pieces[-1].endswith(" ")
        assert "".join(pieces).split() == [str(v) for p in points for v in p]

    def test_a_short_run_is_one_piece(self):
        assert mb.chunks([(1, 2), (3, 4)]) == ["1 2 3 4"]

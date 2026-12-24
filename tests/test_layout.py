"""Screen geometry: the arithmetic ``render`` places everything with."""

import pytest

from loco import layout
from loco.motion import EQ_HEIGHTS, VINYL_IN, VINYL_OUT


def chars(text):
    """A monospace measure: one unit per character."""
    return len(text)


class TestTextMetrics:
    @pytest.mark.parametrize("size", [0, 7, 9.5, 12, 16])
    def test_text_top_puts_the_cap_middle_on_the_requested_line(self, size):
        top = layout.text_top(100, size)
        assert top + layout.CAP_MIDDLE * size == pytest.approx(100)

    def test_text_top_rises_with_the_font_size(self):
        assert layout.text_top(50, 16) < layout.text_top(50, 8) < layout.text_top(50, 0) == 50

    def test_line_middle_is_half_a_normal_line_below_the_box_top(self):
        assert layout.line_middle(20, 10) == pytest.approx(20 + 10 * layout.NORMAL_LINE / 2)

    def test_line_middle_honours_an_explicit_line_height(self):
        assert layout.line_middle(0, 10, line_height=2) == pytest.approx(10)

    @pytest.mark.parametrize(
        ("widths", "spacing", "expected"),
        [
            ([], 1, 0),
            ([5], 0, 5),
            ([5, 5, 5], 1, 18),
            ([3, 4], 0.5, 8),
        ],
    )
    def test_spaced_width_adds_spacing_after_every_character(self, widths, spacing, expected):
        assert layout.spaced_width(widths, spacing) == pytest.approx(expected)


class TestShadows:
    @pytest.mark.parametrize("css_blur", [0, 0.5, 1])
    def test_tiny_blurs_need_no_blur_pass(self, css_blur):
        assert layout.shadow_blur(css_blur) == 0

    def test_blur_radius_grows_with_the_css_blur_and_is_never_negative(self):
        radii = [layout.shadow_blur(b) for b in range(40)]
        assert all(r >= 0 for r in radii)
        assert radii == sorted(radii)
        assert radii[-1] > radii[2]

    @pytest.mark.parametrize("css_blur", [0, 1, 4, 10, 18, 25])
    def test_shadow_pad_covers_three_sigmas(self, css_blur):
        pad = layout.shadow_pad(css_blur)
        assert isinstance(pad, int)
        assert pad > 3 * css_blur / 2


class TestHeader:
    @pytest.mark.parametrize("usb", [False, True])
    @pytest.mark.parametrize(("clock_w", "pct_w"), [(25, 15), (30, 20), (10, 5)])
    def test_status_group_reads_wifi_battery_clock_left_to_right(self, usb, clock_w, pct_w):
        h = layout.header_layout(clock_w, pct_w, usb, left_edge=80)
        assert h.clock_x + clock_w == layout.CLOCK_RIGHT <= layout.W
        assert h.pct_x + pct_w < h.clock_x
        assert h.wifi_x + layout.WIFI_W < h.battery_x
        battery_right = h.battery_x + layout.BATTERY_W
        if usb:
            assert battery_right < h.bolt_x
            assert h.bolt_x + layout.BOLT_W < h.pct_x
        else:
            assert h.bolt_x is None
            assert battery_right < h.pct_x
        assert h.name_right < h.border_x < h.wifi_x

    def test_usb_bolt_pushes_the_battery_left(self):
        plain = layout.header_layout(25, 15, False, 80)
        charging = layout.header_layout(25, 15, True, 80)
        shift = layout.BATTERY_GAP + layout.BOLT_W
        assert charging.battery_x == plain.battery_x - shift
        assert charging.wifi_x == plain.wifi_x - shift
        assert charging.name_room == plain.name_room - shift

    def test_name_room_ends_before_the_border_and_after_the_brand(self):
        left_edge = 80
        h = layout.header_layout(25, 15, False, left_edge)
        name_left = h.name_right - h.name_room
        # The LED and icon sit before the name, past the brand and a gap.
        assert name_left - layout.OUT_LEAD - layout.OUT_GAP >= left_edge
        assert h.name_right + layout.OUT_GAP == h.border_x

    def test_name_room_is_capped_on_a_roomy_header(self):
        assert layout.header_layout(5, 5, False, 0).name_room == layout.OUT_NAME_MAX

    def test_name_room_is_never_negative(self):
        assert layout.header_layout(25, 15, True, 300).name_room == 0

    @pytest.mark.parametrize("name_w", [0, 20, 80.5])
    def test_out_layout_places_icon_and_led_before_the_name(self, name_w):
        name_x, icon_x, led_x = layout.out_layout(200, name_w)
        assert name_x + name_w == pytest.approx(200)
        assert icon_x + layout.OUT_ICON + 4 == pytest.approx(name_x)
        assert led_x + layout.LED_R + 4 == pytest.approx(icon_x)

    def test_out_group_fits_the_lead_allowance(self):
        name_x, _, led_x = layout.out_layout(200, 50)
        assert name_x - (led_x - layout.LED_R) == layout.OUT_LEAD


class TestKeys:
    @pytest.mark.parametrize(("letter_w", "text_w"), [(6, 20), (7, 0), (5, 60)])
    def test_content_without_a_glyph_is_centred(self, letter_w, text_w):
        letter_x, glyph_x, text_x = layout.key_content(letter_w, False, text_w)
        assert glyph_x is None
        assert text_x == pytest.approx(letter_x + letter_w + layout.KEY_GAP)
        assert letter_x == pytest.approx(layout.KEY_W - (text_x + text_w))

    @pytest.mark.parametrize(("letter_w", "text_w"), [(6, 20), (7, 0), (5, 50)])
    def test_content_with_a_glyph_is_centred_with_the_glyph_between(self, letter_w, text_w):
        letter_x, glyph_x, text_x = layout.key_content(letter_w, True, text_w)
        assert glyph_x == pytest.approx(letter_x + letter_w + layout.KEY_GAP)
        assert text_x == pytest.approx(glyph_x + layout.KEY_GLYPH + layout.KEY_GAP)
        assert letter_x == pytest.approx(layout.KEY_W - (text_x + text_w))

    def test_too_wide_content_overflows_both_sides_evenly(self):
        letter_x, _, text_x = layout.key_content(6, True, 120)
        assert letter_x < 0
        assert text_x + 120 - layout.KEY_W == pytest.approx(-letter_x)


class TestNowPlaying:
    def test_a_third_of_the_disc_shows_past_the_art_when_stopped(self):
        cx = layout.disc_x(VINYL_IN)
        art_right = layout.ART_X + layout.ART
        showing = cx + layout.DISC_R - art_right
        assert showing == pytest.approx(2 * layout.DISC_R / 3)

    def test_disc_slides_out_when_playing(self):
        assert layout.disc_x(VINYL_OUT) - layout.disc_x(VINYL_IN) == VINYL_OUT - VINYL_IN

    @pytest.mark.parametrize(("slide", "expected"), [(30.4, 95), (30.6, 96), (46, 111)])
    def test_disc_sits_on_whole_pixels(self, slide, expected):
        assert layout.disc_x(slide) == expected

    @pytest.mark.parametrize("bar", range(len(EQ_HEIGHTS)))
    @pytest.mark.parametrize("scale", [0.35, 0.7, 1.0])
    def test_eq_bars_grow_about_the_middle_and_fit_their_box(self, bar, scale):
        x, y, h = layout.eq_bar(bar, scale)
        assert y + h / 2 == pytest.approx(layout.EQ_MIDDLE)
        assert 0 < h <= layout.EQ_H
        assert x == layout.EQ_X + bar * layout.EQ_PITCH

    def test_eq_bars_do_not_touch(self):
        xs = [layout.eq_bar(bar, 1)[0] for bar in range(len(EQ_HEIGHTS))]
        assert all(b - a > layout.EQ_W for a, b in zip(xs, xs[1:], strict=False))

    def test_eq_bar_height_scales_linearly(self):
        assert layout.eq_bar(2, 0.5)[2] == pytest.approx(layout.eq_bar(2, 1)[2] / 2)

    def test_text_stacks_without_overlap_down_to_the_keys(self):
        boxes = [
            (layout.VOL_MIDDLE - layout.VOL_SIZE / 2, layout.VOL_MIDDLE + layout.VOL_SIZE / 2),
            (layout.META_Y, layout.META_Y + layout.TITLE_ROW_H),
            (layout.ARTIST_TOP, layout.ARTIST_TOP + layout.ARTIST_SIZE * layout.NORMAL_LINE),
            (layout.PROGRESS_Y, layout.PROGRESS_Y + layout.PROGRESS_H),
            (layout.TIME_MIDDLE - layout.TIME_SIZE / 2, layout.TIME_MIDDLE + layout.TIME_SIZE / 2),
            (layout.KEY_Y, layout.KEY_Y + layout.KEY_H),
        ]
        assert layout.ART_Y + layout.ART < layout.META_Y
        assert all(top < bottom <= below for (top, bottom), (below, _) in zip(boxes, boxes[1:], strict=False))
        assert isinstance(layout.PROGRESS_Y, int)

    def test_pills_fit_their_rows(self):
        assert layout.SIM_H < layout.HEADER_H - 1
        assert layout.META_Y <= layout.CHIP_Y
        assert layout.CHIP_Y + layout.CHIP_H <= layout.META_Y + layout.TITLE_ROW_H
        assert layout.CHIP_MIDDLE - layout.CHIP_SIZE / 2 > layout.CHIP_Y
        assert layout.BADGE_H <= 16
        assert layout.LIST_HEAD_MIDDLE + layout.BADGE_H / 2 < layout.LIST_Y

    @pytest.mark.parametrize(
        ("percent", "expected"),
        [(None, 0), (0, 0), (-10, 0), (50, layout.VOL_H / 2), (100, layout.VOL_H), (150, layout.VOL_H)],
    )
    def test_volume_fill_is_clamped_to_the_track(self, percent, expected):
        assert layout.volume_fill(percent) == pytest.approx(expected)

    @pytest.mark.parametrize(
        ("fill_h", "top", "bottom"),
        [
            (0, 0, 0),
            (2, 0, 1),
            (10, 0, 2),
            (layout.VOL_H - 2, 0, 2),
            (layout.VOL_H - 1, 1, 2),
            (layout.VOL_H, 2, 2),
        ],
    )
    def test_volume_fill_top_rounds_only_near_the_full_track(self, fill_h, top, bottom):
        assert layout.volume_radii(fill_h) == (pytest.approx(top), pytest.approx(bottom))

    @pytest.mark.parametrize(
        ("progress", "duration", "expected"),
        [
            (1000, 0, 0),
            (1000, -5, 0),
            (0, 1000, 0),
            (-50, 1000, 0),
            (500, 1000, layout.TEXT_W / 2),
            (1000, 1000, layout.TEXT_W),
            (5000, 1000, layout.TEXT_W),
        ],
    )
    def test_progress_width_is_clamped_and_safe_without_a_duration(self, progress, duration, expected):
        assert layout.progress_width(progress, duration) == pytest.approx(expected)


class TestListScroll:
    def test_an_empty_list_does_not_scroll(self):
        assert layout.list_scroll(120, 0, 0) == 0

    @pytest.mark.parametrize("count", [1, 3, 10, 25])
    def test_every_selected_row_is_kept_fully_in_view(self, count):
        scroll = 0
        for selected in list(range(count)) + list(reversed(range(count))):
            scroll = layout.list_scroll(scroll, selected, count)
            top = selected * layout.ROW_PITCH - scroll
            assert top >= 0
            assert top + layout.ROW_H <= layout.LIST_H

    def test_moving_within_the_window_does_not_scroll(self):
        assert layout.list_scroll(0, 3, 10) == 0
        assert layout.list_scroll(60, 3, 10) == 60

    def test_scroll_never_passes_the_last_row(self):
        count = 10
        content = count * layout.ROW_PITCH - (layout.ROW_PITCH - layout.ROW_H)
        assert layout.list_scroll(10_000, count - 1, count) == content - layout.LIST_H

    def test_a_list_that_shrank_scrolls_back(self):
        assert layout.list_scroll(500, 5, 6) == 6 * layout.ROW_PITCH - 3 - layout.LIST_H

    def test_a_short_list_never_scrolls(self):
        assert layout.list_scroll(40, 2, 3) == 0


class TestWrap:
    @pytest.mark.parametrize(
        ("text", "width", "expected"),
        [
            ("", 10, [""]),
            ("hello", 10, ["hello"]),
            ("hi there you", 8, ["hi there", "you"]),
            ("a   b", 10, ["a b"]),
            ("a\n\nb", 10, ["a", "", "b"]),
            ("one\ntwo three", 9, ["one", "two three"]),
            ("a abcdefghij b", 4, ["a", "abcd", "efgh", "ij b"]),
            ("abcdefgh", 4, ["abcd", "efgh"]),
        ],
    )
    def test_wraps_at_spaces_and_breaks_overlong_words(self, text, width, expected):
        assert layout.wrap(text, width, chars) == expected

    @pytest.mark.parametrize(
        ("text", "width", "expected"),
        [
            ("abcdefg", 3, ["abc", "def", "g"]),
            ("ab cd", 3, ["ab ", "cd"]),
            ("", 3, [""]),
            ("ab\n\ncd", 5, ["ab", "", "cd"]),
        ],
    )
    def test_break_all_cuts_anywhere(self, text, width, expected):
        assert layout.wrap(text, width, chars, break_all=True) == expected

    @pytest.mark.parametrize("break_all", [False, True])
    def test_a_line_narrower_than_one_character_still_progresses(self, break_all):
        assert layout.wrap("abc", 0, chars, break_all) == ["a", "b", "c"]

    @pytest.mark.parametrize("break_all", [False, True])
    def test_lines_fit_and_keep_every_character(self, break_all):
        text = "Bang & Olufsen Speakers in the living room, supercalifragilistic"
        lines = layout.wrap(text, 12, chars, break_all)
        assert all(chars(line) <= 12 for line in lines)
        joined = "".join(lines) if break_all else "".join(lines).replace(" ", "")
        assert joined == (text if break_all else text.replace(" ", ""))

    def test_uses_the_given_measure(self):
        def wide(text):
            return sum(2 if c == "W" else 1 for c in text)

        assert layout.wrap("WWW iii", 4, wide) == ["WW", "W", "iii"]


class TestBalance:
    @pytest.mark.parametrize(("text", "width"), [("hello world", 20), ("", 5), ("hello", 3)])
    def test_wraps_as_wrap_does_when_nothing_can_even_out(self, text, width):
        assert layout.balance(text, width, chars) == layout.wrap(text, width, chars)

    def test_evens_out_a_lone_last_word(self):
        assert layout.wrap("aa bb cc dd ee", 11, chars) == ["aa bb cc dd", "ee"]
        assert layout.balance("aa bb cc dd ee", 11, chars) == ["aa bb cc", "dd ee"]

    def test_never_breaks_a_word_to_even_out(self):
        assert layout.balance("abcdefgh i jk", 10, chars) == ["abcdefgh", "i jk"]

    def test_a_word_wider_than_the_line_breaks_as_wrap_does(self):
        assert layout.balance("abcdefghij k", 4, chars) == ["abcd", "efgh", "ij k"]

    def test_lines_without_words_stay_as_they_are(self):
        assert layout.balance("\n", 5, chars) == ["", ""]

    @pytest.mark.parametrize("width", [12, 20, 31, 45])
    def test_keeps_the_line_count_and_every_word(self, width):
        text = "No devices found - open Spotify on your phone, computer, or speaker."
        lines = layout.balance(text, width, chars)
        assert len(lines) == len(layout.wrap(text, width, chars))
        assert all(chars(line) <= width for line in lines)
        assert " ".join(lines) == text


class TestDiagnostics:
    def test_readings_add_a_gap_between_lines(self):
        assert layout.readings_height(1) == pytest.approx(layout.DIAG_LINE)
        step = layout.readings_height(3) - layout.readings_height(2)
        assert step == pytest.approx(layout.DIAG_LINE + layout.DIAG_GAP)

    def test_no_banner_takes_no_room(self):
        assert layout.banner_height(0) == 0

    def test_banner_grows_by_a_line_per_line(self):
        one = layout.banner_height(1)
        assert one == pytest.approx(2 * layout.BLOCK_PAD_Y + layout.DIAG_LINE)
        assert layout.banner_height(3) - one == pytest.approx(2 * layout.DIAG_LINE)

    def test_a_banner_adds_its_height_and_a_margin(self):
        with_banner = layout.diag_height(2, 5)
        without = layout.diag_height(0, 5)
        assert with_banner - without == pytest.approx(layout.banner_height(2) + layout.BLOCK_MARGIN)

    def test_each_log_line_adds_a_log_line(self):
        assert layout.diag_height(0, 4) - layout.diag_height(0, 3) == pytest.approx(layout.LOG_LINE)


class TestCoffee:
    @pytest.mark.parametrize("body", [1, 2, 3, 5])
    def test_logo_lead_and_body_are_centred_together_on_the_card(self, body):
        logo, lead, body_top = layout.coffee_tops(body)
        bottom = body_top + body * layout.COFFEE_BODY * layout.COFFEE_LINE
        assert (logo + bottom) / 2 == pytest.approx(layout.QR_CARD_Y + layout.QR_CARD / 2)

    def test_logo_lead_and_body_stack_with_their_margins(self):
        logo, lead, body = layout.coffee_tops(3)
        assert lead == pytest.approx(logo + layout.BMC_LOGO[1] + layout.BMC_LOGO_GAP)
        assert body == pytest.approx(lead + layout.COFFEE_LEAD * layout.COFFEE_LINE + layout.COFFEE_LEAD_GAP)

    def test_three_body_lines_sit_where_the_demo_draws_them(self):
        # Measured in the demo at 1:1: the logo's box, the lead's and the body's line boxes.
        logo, lead, body = layout.coffee_tops(3)
        assert logo == pytest.approx(55.46, abs=0.02)
        assert lead == pytest.approx(96.46, abs=0.02)
        assert body == pytest.approx(117.01, abs=0.02)

    def test_card_column_and_button_fit_the_list_area_apart(self):
        ring_top = layout.QR_CARD_Y - layout.QR_RING
        ring_bottom = layout.QR_CARD_Y + layout.QR_CARD + layout.QR_RING
        assert (ring_top + ring_bottom) / 2 == layout.COFFEE_MIDDLE
        assert ring_top >= layout.LIST_Y
        assert ring_bottom < layout.COFFEE_BUTTON_Y
        assert layout.COFFEE_BUTTON_Y + layout.COFFEE_BUTTON_H <= layout.LIST_Y + layout.LIST_H
        # The wider card reaches a pixel into the padding, so the note's
        # column stays where the demo has it.
        assert layout.LIST_X < layout.QR_CARD_X - layout.QR_RING == layout.COFFEE_LEFT - 1
        assert layout.QR_CARD_X + layout.QR_CARD + layout.QR_RING < layout.COFFEE_X
        assert layout.COFFEE_X + layout.COFFEE_W == layout.COFFEE_LEFT + layout.COFFEE_BUTTON_W

    def test_code_has_whole_pixels_and_equal_margins_in_the_card(self):
        offset = layout.qr_offset(29)
        assert offset == 10
        assert layout.QR_CARD - 29 * layout.QR_MODULE - offset == offset
        assert int(layout.QR_CARD_Y) == layout.QR_CARD_Y

    @pytest.mark.parametrize("text_w", [0, 100, 176.4, 240])
    def test_button_logo_and_text_are_centred_together(self, text_w):
        logo, text = layout.coffee_button(text_w)
        assert text - logo == layout.BUTTON_LOGO[0] + layout.BUTTON_GAP
        left = logo - layout.COFFEE_LEFT
        right = layout.COFFEE_LEFT + layout.COFFEE_BUTTON_W - (text + text_w)
        assert left == pytest.approx(right)

    def test_button_room_leaves_the_corners_and_logo_clear(self):
        logo, text = layout.coffee_button(layout.COFFEE_BUTTON_ROOM)
        assert logo == pytest.approx(layout.COFFEE_LEFT + layout.COFFEE_BUTTON_R)
        assert text + layout.COFFEE_BUTTON_ROOM == pytest.approx(
            layout.COFFEE_LEFT + layout.COFFEE_BUTTON_W - layout.COFFEE_BUTTON_R
        )

    @pytest.mark.parametrize(
        ("view", "box", "expected"),
        [
            ((35, 50), (24, 34), (0.68, 0.1, 0)),
            ((35, 50), (11, 15.5), (0.31, 0.075, 0)),
            ((50, 10), (20, 20), (0.4, 0, 8)),
            ((10, 10), (30, 30), (3, 0, 0)),
        ],
    )
    def test_fit_box_meets_and_centres_like_svg(self, view, box, expected):
        assert layout.fit_box(view, box) == pytest.approx(expected)

    @pytest.mark.parametrize("size", [21, 25, 29, 33, 37])
    def test_qr_code_is_centred_on_whole_pixels(self, size):
        offset = layout.qr_offset(size)
        assert isinstance(offset, int)
        slack = layout.QR_CARD - size * layout.QR_MODULE - 2 * offset
        assert slack in (0, 1)

    def test_qr_offset_honours_module_and_card(self):
        assert layout.qr_offset(10, module=2, card=40) == 10
        assert layout.qr_offset(10, module=4, card=40) == 0

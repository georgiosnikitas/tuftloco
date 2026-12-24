import pytest

from loco import motion as mo


def linear(t):
    return t


def reference_bezier(x1, y1, x2, y2, t):
    """A slow, precise CSS cubic-bezier: 200 bisection steps."""

    def axis(a, b, s):
        return 3 * (1 - s) ** 2 * s * a + 3 * (1 - s) * s * s * b + s**3

    low, high = 0.0, 1.0
    for _ in range(200):
        middle = (low + high) / 2
        if axis(x1, x2, middle) < t:
            low = middle
        else:
            high = middle
    return axis(y1, y2, (low + high) / 2)


# -- cubic_bezier


@pytest.mark.parametrize(
    ("curve", "points"),
    [
        (mo.EASE, (0.25, 0.1, 0.25, 1)),
        (mo.EASE_IN_OUT, (0.42, 0, 0.58, 1)),
        (mo.SLIDE_EASE, (0.2, 0.8, 0.2, 1)),
        (mo.cubic_bezier(0.9, 0.0, 0.1, 1.0), (0.9, 0.0, 0.1, 1.0)),
    ],
)
def test_bezier_matches_a_precise_solution(curve, points):
    for i in range(101):
        t = i / 100
        assert curve(t) == pytest.approx(reference_bezier(*points, t), abs=1e-4)


@pytest.mark.parametrize("curve", [mo.EASE, mo.EASE_IN_OUT, mo.SLIDE_EASE])
def test_bezier_clamps_outside_zero_to_one(curve):
    assert curve(0) == 0.0
    assert curve(-0.5) == 0.0
    assert curve(1) == 1.0
    assert curve(1.5) == 1.0


def test_ease_matches_the_css_curve_at_its_midpoint():
    assert mo.EASE(0.5) == pytest.approx(0.8024, abs=1e-3)


def test_ease_in_out_is_symmetric():
    for i in range(1, 100):
        t = i / 100
        assert mo.EASE_IN_OUT(t) + mo.EASE_IN_OUT(1 - t) == pytest.approx(1, abs=1e-4)


def test_a_linear_bezier_is_the_identity():
    curve = mo.cubic_bezier(0, 0, 1, 1)
    for i in range(101):
        assert curve(i / 100) == pytest.approx(i / 100, abs=1e-4)


# -- Tween


def test_a_tween_rests_at_its_initial_value():
    tween = mo.Tween(30, 700, linear)
    assert tween.value(0) == 30
    assert tween.value(10_000) == 30
    assert not tween.moving()


def test_a_tween_moves_to_a_new_target_over_its_duration():
    tween = mo.Tween(0, 1000, linear)
    tween.set(100, 5000)
    assert tween.moving()
    assert tween.value(5000) == 0
    assert tween.value(5250) == 25
    assert tween.value(5999) == pytest.approx(99.9)
    assert tween.value(6000) == 100
    assert not tween.moving()
    assert tween.value(9000) == 100


def test_a_tween_applies_its_easing():
    tween = mo.Tween(0, 1000, mo.EASE)
    tween.set(100, 0)
    assert tween.value(500) == pytest.approx(100 * mo.EASE(0.5))


def test_a_tween_holds_its_start_value_before_the_move_begins():
    tween = mo.Tween(10, 1000, linear)
    tween.set(20, 5000)
    assert tween.value(4000) == 10


def test_setting_the_same_target_does_not_restart_the_move():
    tween = mo.Tween(0, 1000, linear)
    tween.set(100, 0)
    tween.set(100, 500)
    assert tween.value(500) == 50
    assert tween.value(1000) == 100


def test_setting_the_resting_value_again_does_not_move():
    tween = mo.Tween(42, 1000, linear)
    tween.set(42, 0)
    assert not tween.moving()


def test_a_new_target_starts_from_wherever_the_tween_is_now():
    tween = mo.Tween(0, 1000, linear)
    tween.set(100, 0)
    tween.set(0, 400)  # turned back at 40
    assert tween.value(400) == 40
    assert tween.value(900) == 20
    assert tween.value(1400) == 0
    assert not tween.moving()


# -- PlayClock


def test_play_clock_only_runs_while_playing():
    play = mo.PlayClock()
    assert play.ms(5000) == 0
    play.update(True, 1000)
    assert play.ms(1500) == 500
    play.update(True, 1500)  # still playing: no restart
    assert play.ms(2000) == 1000
    play.update(False, 2000)
    assert play.ms(9000) == 1000
    play.update(False, 9000)
    assert play.ms(9500) == 1000
    play.update(True, 10_000)
    assert play.ms(10_250) == 1250


# -- Disc and equaliser


@pytest.mark.parametrize(
    ("played", "degrees"),
    [(0, 0), (mo.SPIN_MS // 4, 90), (mo.SPIN_MS // 2, 180), (mo.SPIN_MS, 0), (mo.SPIN_MS * 5 + 800, 90)],
)
def test_the_disc_turns_once_per_spin_period(played, degrees):
    assert mo.spin_degrees(played) == pytest.approx(degrees)


@pytest.mark.parametrize("bar", range(len(mo.EQ_DELAYS_MS)))
def test_eq_bars_swing_between_low_and_full_height(bar):
    values = [mo.eq_scale(bar, ms) for ms in range(0, 4 * mo.EQ_MS, 7)]
    assert min(values) >= mo.EQ_LOW - 1e-9
    assert max(values) <= 1 + 1e-9
    assert min(values) == pytest.approx(mo.EQ_LOW, abs=0.01)
    assert max(values) == pytest.approx(1, abs=0.01)


def test_an_eq_bar_starts_low_and_peaks_half_a_cycle_later():
    delay = mo.EQ_DELAYS_MS[0]
    assert mo.eq_scale(0, delay) == pytest.approx(mo.EQ_LOW)
    assert mo.eq_scale(0, delay + mo.EQ_MS // 2) == pytest.approx((mo.EQ_LOW + 1) / 2, abs=1e-4)
    assert mo.eq_scale(0, delay + mo.EQ_MS) == pytest.approx(1)
    assert mo.eq_scale(0, delay + 2 * mo.EQ_MS) == pytest.approx(mo.EQ_LOW)


def test_an_eq_bar_moves_smoothly_across_its_turning_points():
    for played in range(6 * mo.EQ_MS):
        assert abs(mo.eq_scale(3, played + 1) - mo.eq_scale(3, played)) < 0.01


def test_eq_bars_are_out_of_step_by_their_delays():
    for played in range(0, 2 * mo.EQ_MS, 50):
        for bar, delay in enumerate(mo.EQ_DELAYS_MS):
            assert mo.eq_scale(bar, played) == pytest.approx(mo.eq_scale(0, played - delay + mo.EQ_DELAYS_MS[0]))


# -- Pulse


def test_pulse_breathes_from_full_to_low_and_back():
    period = mo.LED_PULSE_MS
    assert mo.pulse(0, period, mo.LED_LOW) == pytest.approx(1)
    assert mo.pulse(period // 2, period, mo.LED_LOW) == pytest.approx(mo.LED_LOW)
    assert mo.pulse(period, period, mo.LED_LOW) == pytest.approx(1)
    assert mo.pulse(period // 4, period, mo.LED_LOW) == pytest.approx(mo.pulse(3 * period // 4, period, mo.LED_LOW))
    for now in range(0, 2 * period, 37):
        assert mo.LED_LOW - 1e-9 <= mo.pulse(now, period, mo.LED_LOW) <= 1 + 1e-9


# -- ToastFade


class Toast:
    def __init__(self, until_ms):
        self.until_ms = until_ms


def test_no_toast_is_invisible():
    assert mo.ToastFade().update(None, 0) == (0.0, 0)


def test_a_toast_fades_and_rises_in_then_out_before_it_ends():
    fade = mo.ToastFade()
    toast = Toast(until_ms=5000)
    assert fade.update(toast, 1000) == (0.0, -mo.TOAST_RISE)
    opacity, dy = fade.update(toast, 1000 + mo.FADE_MS // 2)
    assert opacity == pytest.approx(mo.EASE(0.5))
    assert -mo.TOAST_RISE < dy < 0
    assert fade.update(toast, 1000 + mo.FADE_MS) == (1.0, 0)
    assert fade.update(toast, 3000) == (1.0, 0)
    opacity, _ = fade.update(toast, 5000 - mo.FADE_MS // 2)
    assert opacity == pytest.approx(mo.EASE(0.5))
    assert fade.update(toast, 5000) == (0.0, -mo.TOAST_RISE)
    assert fade.update(toast, 6000) == (0.0, -mo.TOAST_RISE)


def test_a_toast_replacing_a_visible_one_shows_at_once():
    fade = mo.ToastFade()
    fade.update(Toast(until_ms=5000), 1000)
    assert fade.update(Toast(until_ms=8000), 1010) == (1.0, 0)


def test_a_toast_after_a_gap_fades_in_again():
    fade = mo.ToastFade()
    toast = Toast(until_ms=5000)
    fade.update(toast, 1000)
    fade.update(None, 2000)
    assert fade.update(toast, 2500) == (0.0, -mo.TOAST_RISE)


# -- follow


@pytest.mark.parametrize(
    ("scroll", "top", "height", "visible", "expected"),
    [
        (0, 40, 20, 100, 0),  # already visible
        (50, 60, 20, 100, 50),
        (0, 120, 20, 100, 40),  # below: bottom edge aligns
        (80, 40, 20, 100, 40),  # above: top edge aligns
        (0, 0, 20, 100, 0),
        (30, 0, 20, 100, 0),
        (0, 200, 150, 100, 200),  # taller than the window: top wins
        (10, -20, 20, 100, 0),  # never negative
    ],
)
def test_follow_scrolls_as_little_as_possible(scroll, top, height, visible, expected):
    assert mo.follow(scroll, top, height, visible) == expected


def test_follow_keeps_the_row_on_screen():
    for scroll in range(0, 300, 13):
        for top in range(0, 400, 17):
            new = mo.follow(scroll, top, 24, 100)
            assert new <= top
            assert top + 24 <= new + 100

import pytest

from loco import buttons as b
from loco.buttons import DOWN, HOLD_MS, REPEAT_DELAY_MS, REPEAT_MS, UP, A, B, C, Keypad


class Target:
    """Records what the keypad asks of the console."""

    def __init__(self, holds=(A, B, C)):
        self.screen = "now"
        self.holds = set(holds)
        self.calls = []
        self.stepping = {}

    def screen_id(self):
        return self.screen

    def has_hold(self, key):
        return key in self.holds

    def hold(self, key):
        self.calls.append(("hold", key))

    def click(self, key):
        self.calls.append(("click", key))

    def step(self, button):
        self.calls.append(("step", button))
        return self.stepping.get(button)

    def step_release(self):
        self.calls.append(("step_release",))


@pytest.fixture
def target():
    return Target()


@pytest.fixture
def pad(target):
    return Keypad(target)


def frames(pad, held, start_ms, end_ms, every_ms=10):
    for now in range(start_ms, end_ms + 1, every_ms):
        pad.update(held, now)


@pytest.mark.parametrize("key", b.KEYS)
def test_a_tap_clicks_on_release_not_on_press(pad, target, key):
    pad.update({key}, 0)
    assert pad.down(key)
    pad.update({key}, 100)
    assert target.calls == []
    pad.update(set(), 120)
    assert target.calls == [("click", key)]
    assert not pad.down(key)


def test_a_key_held_just_short_of_the_hold_time_still_clicks(pad, target):
    pad.update({A}, 0)
    pad.update({A}, HOLD_MS - 1)
    pad.update(set(), HOLD_MS)
    assert target.calls == [("click", A)]


def test_holding_fires_the_long_press_once_and_the_release_does_nothing(pad, target):
    pad.update({B}, 0)
    pad.update({B}, HOLD_MS - 1)
    assert target.calls == []
    pad.update({B}, HOLD_MS)
    assert target.calls == [("hold", B)]
    frames(pad, {B}, HOLD_MS + 10, 3000)
    pad.update(set(), 3010)
    assert target.calls == [("hold", B)]


def test_a_key_without_a_long_press_clicks_however_long_it_is_held():
    target = Target(holds=())
    pad = Keypad(target)
    frames(pad, {C}, 0, 5000, every_ms=100)
    pad.update(set(), 5100)
    assert target.calls == [("click", C)]


def test_a_screen_change_under_a_press_cancels_its_click(pad, target):
    pad.update({A}, 0)
    target.screen = "settings"
    pad.update(set(), 100)
    assert target.calls == []


def test_a_screen_change_under_a_held_key_cancels_the_hold_and_the_click(pad, target):
    pad.update({A}, 0)
    target.screen = "settings"
    pad.update({A}, HOLD_MS)
    target.screen = "now"
    pad.update({A}, HOLD_MS + 100)
    pad.update(set(), HOLD_MS + 200)
    assert target.calls == []


def test_whether_a_key_has_a_long_press_is_decided_when_it_is_pressed(target):
    target.holds = set()
    pad = Keypad(target)
    pad.update({A}, 0)
    target.holds = {A}
    pad.update({A}, HOLD_MS)
    pad.update(set(), HOLD_MS + 10)
    assert target.calls == [("click", A)]


def test_keys_pressed_together_act_independently(pad, target):
    pad.update({A, B}, 0)
    pad.update({B}, 100)
    assert target.calls == [("click", A)]
    pad.update({B}, HOLD_MS)
    assert target.calls == [("click", A), ("hold", B)]
    pad.update(set(), HOLD_MS + 10)
    assert target.calls == [("click", A), ("hold", B)]


@pytest.mark.parametrize("button", b.STEPS)
def test_up_and_down_step_on_press_then_repeat_after_a_delay(pad, target, button):
    pad.update({button}, 0)
    assert target.calls == [("step", button)]
    pad.update({button}, REPEAT_DELAY_MS - 1)
    assert len(target.calls) == 1
    pad.update({button}, REPEAT_DELAY_MS)
    assert len(target.calls) == 2
    pad.update({button}, REPEAT_DELAY_MS + REPEAT_MS - 1)
    assert len(target.calls) == 2
    pad.update({button}, REPEAT_DELAY_MS + REPEAT_MS)
    assert len(target.calls) == 3
    pad.update(set(), REPEAT_DELAY_MS + REPEAT_MS + 10)
    assert target.calls == [("step", button)] * 3 + [("step_release",)]


def test_repeats_follow_a_steady_cadence_at_frame_rate(pad, target):
    frames(pad, {UP}, 0, 1000, every_ms=10)
    # The press, then 380, 490, 600, 710, 820, 930.
    assert target.calls.count(("step", UP)) == 7


def test_a_slow_frame_steps_once_and_carries_on_from_now(pad, target):
    pad.update({UP}, 0)
    pad.update({UP}, 1000)
    assert target.calls.count(("step", UP)) == 2
    pad.update({UP}, 1000 + REPEAT_MS - 1)
    assert target.calls.count(("step", UP)) == 2
    pad.update({UP}, 1000 + REPEAT_MS)
    assert target.calls.count(("step", UP)) == 3


def test_a_step_refused_on_press_never_repeats(pad, target):
    target.stepping[DOWN] = False
    frames(pad, {DOWN}, 0, 2000)
    assert target.calls == [("step", DOWN)]
    pad.update(set(), 2010)
    assert target.calls == [("step", DOWN), ("step_release",)]


def test_a_step_refused_while_repeating_stops_the_repeats(pad, target):
    pad.update({UP}, 0)
    target.stepping[UP] = False
    frames(pad, {UP}, REPEAT_DELAY_MS, 2000)
    assert target.calls == [("step", UP)] * 2


def test_step_release_waits_for_the_last_of_up_and_down(pad, target):
    pad.update({UP, DOWN}, 0)
    pad.update({DOWN}, 50)
    assert ("step_release",) not in target.calls
    pad.update(set(), 100)
    assert target.calls[-1] == ("step_release",)
    assert target.calls.count(("step_release",)) == 1


def test_releasing_up_and_down_together_ends_the_run_once(pad, target):
    pad.update({UP, DOWN}, 0)
    pad.update(set(), 50)
    assert target.calls.count(("step_release",)) == 1


def test_releasing_a_key_does_not_end_a_step_run(pad, target):
    pad.update({UP, A}, 0)
    pad.update({UP}, 50)
    assert ("step_release",) not in target.calls


def test_steps_ignore_screen_changes_and_long_presses(pad, target):
    pad.update({UP}, 0)
    target.screen = "settings"
    pad.update({UP}, HOLD_MS)
    pad.update(set(), HOLD_MS + 10)
    assert ("hold", UP) not in target.calls
    assert target.calls[-1] == ("step_release",)


def test_reset_forgets_presses_without_acting_on_them(pad, target):
    pad.update({A, UP}, 0)
    pad.reset()
    assert not pad.down(A)
    assert not pad.down(UP)
    pad.update(set(), 100)
    assert target.calls == [("step", UP)]


def test_a_key_still_held_after_reset_counts_as_a_new_press(pad, target):
    pad.update({A}, 0)
    pad.reset()
    pad.update({A}, 1000)
    pad.update({A}, 1000 + HOLD_MS - 1)
    assert target.calls == []
    pad.update({A}, 1000 + HOLD_MS)
    assert target.calls == [("hold", A)]


def test_a_press_after_a_release_in_one_frame_starts_fresh(pad, target):
    pad.update({A}, 0)
    pad.update({B}, 100)
    pad.update({A}, 200)
    pad.update(set(), 300)
    assert target.calls == [("click", A), ("click", B), ("click", A)]

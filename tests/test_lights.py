"""The case lights: steady while Spotify plays, a slow breath from full
while it is paused, dark otherwise or when switched off in the menu."""

import types

import pytest

from loco import lights
from loco import model as m

TRACK = m.Track("Pneuma", "Tool", "https://i.scdn.co/image/a", 713000)
SPEAKER = m.Device("bo", "Bang & Olufsen", "Speaker", True, False, True)


class Console:
    """What ``lights`` reads from the console."""

    def __init__(self, playing=True, leds=True, known=True, device=SPEAKER, track=TRACK):
        self.leds = leds
        self.known = known
        self.device = device
        self.model = types.SimpleNamespace(track=track)
        self.playing = playing

    def playing_known(self):
        return self.known

    def active_device(self):
        return self.device

    def is_playing(self):
        return self.known and self.playing


class Badge:
    """The firmware's ``caselights``: the level, gamma-corrected, as each
    LED's PWM duty."""

    def __init__(self):
        self.levels = []
        self.duty = None

    def caselights(self, level):
        self.levels.append(level)
        self.duty = int(level**2.2 * 65535)


@pytest.fixture
def rig():
    badge = Badge()
    return types.SimpleNamespace(badge=badge, lights=lights.CaseLights(badge), console=Console())


def frames(rig, start, stop, step=20):
    for now in range(start, stop, step):
        rig.lights.update(rig.console, now)


@pytest.mark.parametrize(
    ("console", "expected"),
    [
        pytest.param(Console(playing=True), lights.STEADY, id="playing"),
        pytest.param(Console(playing=False), lights.PULSE, id="paused"),
        pytest.param(Console(leds=False), lights.OFF, id="switched-off-while-playing"),
        pytest.param(Console(leds=False, playing=False), lights.OFF, id="switched-off-while-paused"),
        pytest.param(Console(known=False), lights.OFF, id="connecting-or-offline"),
        pytest.param(Console(device=None), lights.OFF, id="no-speaker"),
        pytest.param(Console(track=None), lights.OFF, id="nothing-loaded"),
    ],
)
def test_mode_follows_confirmed_playback_and_the_menu_setting(console, expected):
    assert lights.mode(console) == expected


def test_playing_holds_full_brightness_with_a_single_write(rig):
    frames(rig, 0, 2000)
    assert rig.badge.levels == [lights.FULL]
    assert rig.badge.duty == 65535


def test_pause_breathes_from_full_to_dark_and_back_every_period(rig):
    frames(rig, 0, 100)
    rig.console.playing = False
    start = 100
    at = {}
    for offset in range(0, lights.PULSE_MS + 1, 20):
        rig.lights.update(rig.console, start + offset)
        at[offset] = rig.lights.level
    half = lights.PULSE_MS // 2
    assert at[0] == lights.FULL
    assert at[half] == pytest.approx(lights.DARK, abs=1e-9)
    assert at[lights.PULSE_MS] == pytest.approx(lights.FULL)
    dimming = [at[t] for t in sorted(at) if t <= half]
    assert dimming == sorted(dimming, reverse=True)


def test_every_level_stays_within_what_the_firmware_accepts(rig):
    rig.console.playing = False
    frames(rig, 0, 3 * lights.PULSE_MS, 7)
    assert len(rig.badge.levels) > 100
    assert all(lights.DARK <= level <= lights.FULL for level in rig.badge.levels)
    assert all(isinstance(level, float) for level in rig.badge.levels)


def test_each_new_pause_starts_its_breath_from_full(rig):
    rig.console.playing = False
    frames(rig, 0, 700)
    assert rig.lights.level < lights.FULL
    rig.console.playing = True
    rig.lights.update(rig.console, 700)
    assert rig.lights.level == lights.FULL
    rig.console.playing = False
    rig.lights.update(rig.console, 5000)
    assert rig.lights.level == lights.FULL
    rig.lights.update(rig.console, 5000 + lights.PULSE_MS // 4)
    assert rig.lights.level == pytest.approx(0.5)


def test_switching_off_in_the_menu_darkens_them_until_switched_back_on(rig):
    frames(rig, 0, 100)
    rig.console.leds = False
    frames(rig, 100, 1000)
    rig.console.leds = True
    rig.lights.update(rig.console, 1000)
    assert rig.badge.levels == [lights.FULL, lights.DARK, lights.FULL]


def test_off_puts_them_out_once(rig):
    frames(rig, 0, 100)
    rig.lights.off()
    rig.lights.off()
    assert rig.badge.levels == [lights.FULL, lights.DARK]
    assert rig.badge.duty == 0

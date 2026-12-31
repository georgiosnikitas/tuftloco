"""The badge's four case lights, on its back: on steady while Spotify
plays, breathing slowly while it is paused, and dark otherwise or when the
menu switches them off.

``badge.caselights(level)`` sets all four from 0 to 1, 1 being full
brightness (the firmware gamma-corrects the level).
"""

from loco import motion

PULSE_MS = 3000
FULL = 1.0
DARK = 0.0

STEADY = "steady"
PULSE = "pulse"
OFF = "off"


def mode(console):
    """STEADY while playing, PULSE while paused, else OFF: the header LED's
    green and paused-peach, from the same confirmed playback."""
    if not console.leds or not console.playing_known():
        return OFF
    if console.active_device() is None or console.model.track is None:
        return OFF
    return STEADY if console.is_playing() else PULSE


class CaseLights:
    """Sets the lights each frame, writing to the badge only on a change."""

    def __init__(self, badge):
        self.badge = badge
        self.mode = None
        self.since_ms = 0
        self.level = None

    def update(self, console, now):
        current = mode(console)
        if current != self.mode:
            self.mode = current
            # A pause breathes out from full, where playing left the lights.
            self.since_ms = now
        if current == STEADY:
            level = FULL
        elif current == PULSE:
            level = motion.pulse(now - self.since_ms, PULSE_MS, DARK)
        else:
            level = DARK
        # The firmware raises the level to a power: never let it go negative.
        self._set(min(FULL, max(DARK, level)))

    def off(self):
        self.mode = OFF
        self._set(DARK)

    def _set(self, level):
        if level != self.level:
            self.level = level
            self.badge.caselights(level)

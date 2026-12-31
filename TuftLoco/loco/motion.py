"""Animation timing for the renderer: the demo's CSS transitions and
keyframes as pure functions of milliseconds."""

import math

SLIDE_MS = 700
SPIN_MS = 3200
EQ_MS = 900
EQ_LOW = 0.35
EQ_HEIGHTS = (38, 70, 92, 60, 84, 52, 30)
EQ_DELAYS_MS = (-120, -480, -260, -700, -340, -580, -60)
FADE_MS = 160
TOAST_RISE = 8
LED_PULSE_MS = 1600
LED_LOW = 0.45
BUSY_MS = 1000
BUSY_LOW = 0.6

# The disc's offset behind the cover: a third shows when stopped.
VINYL_IN = 30
VINYL_OUT = 62


def cubic_bezier(x1, y1, x2, y2):
    """CSS's ``cubic-bezier(x1, y1, x2, y2)`` as a function of progress 0..1."""

    def axis(a, b, s):
        u = 1 - s
        return 3 * u * u * s * a + 3 * u * s * s * b + s * s * s

    def ease(t):
        if t <= 0:
            return 0.0
        if t >= 1:
            return 1.0
        low, high = 0.0, 1.0
        s = t
        for _ in range(24):
            x = axis(x1, x2, s)
            if abs(x - t) < 1e-5:
                break
            if x < t:
                low = s
            else:
                high = s
            s = (low + high) / 2
        return axis(y1, y2, s)

    return ease


EASE = cubic_bezier(0.25, 0.1, 0.25, 1)
EASE_IN_OUT = cubic_bezier(0.42, 0, 0.58, 1)
SLIDE_EASE = cubic_bezier(0.2, 0.8, 0.2, 1)


class Tween:
    """A number moving to its target over ``duration_ms``, as a CSS
    transition does: a new target starts from wherever it is now."""

    def __init__(self, value, duration_ms, ease):
        self.duration_ms = duration_ms
        self.ease = ease
        self.start_value = value
        self.target = value
        self.start_ms = None

    def set(self, target, now_ms):
        if target == self.target:
            return
        self.start_value = self.value(now_ms)
        self.target = target
        self.start_ms = now_ms

    def value(self, now_ms):
        if self.start_ms is None:
            return self.target
        t = (now_ms - self.start_ms) / self.duration_ms
        if t >= 1:
            self.start_ms = None
            return self.target
        return self.start_value + (self.target - self.start_value) * self.ease(max(0.0, t))

    def moving(self):
        return self.start_ms is not None


class PlayClock:
    """Milliseconds spent playing: it only runs while playback does, so the
    disc and the equaliser freeze where they are, as a paused CSS animation
    does."""

    def __init__(self):
        self.elapsed_ms = 0
        self.since_ms = None

    def update(self, running, now_ms):
        if running and self.since_ms is None:
            self.since_ms = now_ms
        elif not running and self.since_ms is not None:
            self.elapsed_ms += now_ms - self.since_ms
            self.since_ms = None

    def ms(self, now_ms):
        if self.since_ms is None:
            return self.elapsed_ms
        return self.elapsed_ms + now_ms - self.since_ms


def spin_degrees(played_ms):
    return (played_ms % SPIN_MS) * 360 / SPIN_MS


def eq_scale(bar, played_ms):
    """An equaliser bar's height scale: 0.35 to 1 and back, eased, each bar
    out of step with the others by its (negative) delay."""
    phase = played_ms - EQ_DELAYS_MS[bar]
    cycle = phase // EQ_MS
    t = (phase % EQ_MS) / EQ_MS
    if cycle % 2:
        t = 1 - t
    return EQ_LOW + (1 - EQ_LOW) * EASE_IN_OUT(t)


def pulse(now_ms, period_ms, low):
    """An opacity breathing from 1 down to ``low`` and back every period."""
    return low + (1 - low) * (1 + math.cos(2 * math.pi * (now_ms % period_ms) / period_ms)) / 2


class ToastFade:
    """The toast's opacity and lift: it fades in, and out over its last
    moments; a toast replacing a visible one shows at once, as in the demo
    where only the text changes."""

    def __init__(self):
        self.toast = None
        self.shown_ms = 0

    def update(self, toast, now_ms):
        """``(opacity, dy)`` for ``toast`` (None for nothing shown)."""
        if toast is None:
            self.toast = None
            return 0.0, 0
        if toast is not self.toast:
            self.shown_ms = now_ms - FADE_MS if self.toast is not None else now_ms
            self.toast = toast
        t = min(1.0, (now_ms - self.shown_ms) / FADE_MS, (toast.until_ms - now_ms) / FADE_MS)
        t = EASE(max(0.0, t))
        return t, round(-TOAST_RISE * (1 - t))


def follow(scroll, top, height, visible):
    """The list scroll keeping the row at ``top`` (``height`` tall) in a
    window of ``visible`` pixels, moving as little as possible."""
    scroll = max(scroll, top + height - visible)
    scroll = min(scroll, top)
    return max(0, scroll)

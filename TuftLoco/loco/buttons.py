"""Turns the buttons held on each frame into clicks, holds and steps.

A, B and C act on release, or on their long-press action once held for
550 ms (the release then does nothing). Up and Down act on press and repeat
while held: after 380 ms, then every 110 ms. Releasing the last of them
ends the run, which is when a held volume change is sent.

The badge only reports which buttons are down when it polls, once a
frame, so everything here is derived from successive held sets.
"""

A = "a"
B = "b"
C = "c"
UP = "up"
DOWN = "down"

KEYS = (A, B, C)
STEPS = (UP, DOWN)
BUTTONS = KEYS + STEPS

HOLD_MS = 550
REPEAT_DELAY_MS = 380
REPEAT_MS = 110


class _Press:
    def __init__(self, screen, now_ms):
        self.screen = screen
        self.at_ms = now_ms
        # A, B and C: whether a hold is armed; once it fires (or the screen
        # changes under it) the release does nothing.
        self.armed = False
        self.spent = False
        # Up and Down: when the next repeat is due, or None.
        self.repeat_ms = None


class Keypad:
    """Feeds ``target``, which provides:

    - ``screen_id()``: the screen now showing;
    - ``has_hold(key)``: whether the key has a long-press action here;
    - ``hold(key)`` and ``click(key)`` for A, B and C;
    - ``step(button)`` for Up and Down, returning False to stop repeating;
    - ``step_release()`` when neither Up nor Down is held any more.
    """

    def __init__(self, target):
        self.target = target
        self.presses = {}

    def down(self, button):
        return button in self.presses

    def update(self, held, now_ms):
        """``held`` is the collection of buttons down on this frame."""
        target = self.target
        for button in BUTTONS:
            press = self.presses.get(button)
            if press is not None and button in held:
                self._advance(button, press, now_ms)
        for button in BUTTONS:
            if button in self.presses and button not in held:
                self._release(button)
        for button in BUTTONS:
            if button in held and button not in self.presses:
                press = _Press(target.screen_id(), now_ms)
                self.presses[button] = press
                if button in STEPS:
                    if target.step(button) is not False:
                        press.repeat_ms = now_ms + REPEAT_DELAY_MS
                else:
                    press.armed = target.has_hold(button)

    def reset(self):
        """Forgets every press without acting on it."""
        self.presses = {}

    def _advance(self, button, press, now_ms):
        target = self.target
        if button in STEPS:
            if press.repeat_ms is None or now_ms < press.repeat_ms:
                return
            if target.step(button) is False:
                press.repeat_ms = None
                return
            press.repeat_ms += REPEAT_MS
            if press.repeat_ms <= now_ms:
                # A slow frame: carry on from now rather than catching up.
                press.repeat_ms = now_ms + REPEAT_MS
            return
        if not press.armed or press.spent or now_ms - press.at_ms < HOLD_MS:
            return
        press.spent = True
        if target.screen_id() == press.screen:
            target.hold(button)

    def _release(self, button):
        press = self.presses.pop(button)
        target = self.target
        if button in STEPS:
            if UP not in self.presses and DOWN not in self.presses:
                target.step_release()
            return
        if not press.spent and target.screen_id() == press.screen:
            target.click(button)

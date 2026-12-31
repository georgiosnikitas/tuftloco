"""What the screen shows and what the buttons do: the demo's behaviour on
top of the engine.

The console owns the screen stack, the selections, the toasts and the
user-facing life of each command: a press shows "Sending...", the command
goes through the engine's queue, and only a later poll that shows the
change confirms it. Nothing here draws; ``view`` and ``render`` read this
state every frame.

Every entry point reads the time from ``clock`` itself, so the keypad can
call ``click``, ``hold``, ``step`` and ``step_release`` directly.
"""

from loco import buttons as b
from loco import model as m
from loco import store as st

TOAST_MS = 2100
TIP_DELAY_MS = TOAST_MS + 200
STILL_WAITING_MS = 3000
CONFIRM_MS = 10000
VOLUME_THROTTLE_MS = 120
VOLUME_STEP = 5
# Some speakers round the volume they are given; a poll this close counts.
VOLUME_SLACK = 2
UNMUTE_DEFAULT = 50
PREV_RESTART_MS = 1500
DIAG_STEP = 18
RSSI_EVERY_MS = 2000

# Screens.
NOW = "now"
DEVICES = "devices"
MENU = "menu"
DIAG = "diag"
COFFEE = "coffee"

# How the connection looks to the user.
CONNECTING = "connecting"
OK = "ok"
WIFI = "wifi"
SPOTIFY = "spotify"
AUTH = "auth"
SETUP = "setup"
RATE = "rate"

# Toast tones.
NEUTRAL = "neutral"
SUCCESS = "success"
PENDING = "pending"
ERROR = "error"

# Menu rows: the items are the screens they open, except the two toggles.
LEDS = "leds"
THEME = "theme"
MENU_ITEMS = (DEVICES, LEDS, THEME, DIAG, COFFEE)

# What a press asks for, for block_reason.
TRANSPORT = "transport"
VOLUME = "volume"
TOGGLE = "toggle"

CONN_TEXT = {
    WIFI: "Can't reach the Wi-Fi. Retrying...",
    SPOTIFY: "Spotify isn't responding. Retrying...",
    AUTH: "Spotify needs re-authorizing.",
    SETUP: "TuftLoco isn't set up yet.",
}
CONNECTING_TEXT = "Still connecting to Spotify..."
NO_DEVICE_TEXT = "No speaker is active - hold A to pick one."
NO_TRACK_TEXT = "Nothing is playing - press B to start."
NO_VOLUME_TEXT = "Volume not available on this device."
TIP_TEXT = "Tip: hold B for the menu, hold A for speakers"

LABELS = {m.PREV: "Previous", m.NEXT: "Next", m.PLAY: "Play", m.PAUSE: "Pause"}

REASONS = {
    m.ERR_RATE_LIMITED: "Spotify asked us to slow down",
    m.ERR_NO_ACTIVE_DEVICE: "no speaker is active",
    m.ERR_RESTRICTED_DEVICE: "that speaker can't be controlled from here",
    m.ERR_VOLUME_UNSUPPORTED: "this device has no volume control",
    m.ERR_AUTH_EXPIRED: "Spotify needs re-authorizing",
    m.ERR_OFFLINE: "the Wi-Fi isn't reachable",
    m.ERR_UPSTREAM_TIMEOUT: "Spotify didn't answer",
    m.ERR_UPSTREAM_REJECTED: "Spotify rejected it",
    m.BAD_REQUEST: "Spotify rejected it",
    m.ERR_STARTING: "still connecting",
    m.ERR_UNPROVISIONED: "Spotify isn't set up",
}


def reason_for(error):
    return REASONS.get(error, "Spotify rejected it")


def restricted_text(device):
    return "%s can't be controlled from here." % device.name


def clamp(value, low, high):
    return low if value < low else high if value > high else value


class Toast:
    def __init__(self, text, tone, until_ms):
        self.text = text
        self.tone = tone
        self.until_ms = until_ms


class Transport:
    """A play, pause, next or previous on its way to Spotify."""

    def __init__(self, kind, command_id, from_track, from_progress, sent_ms):
        self.kind = kind
        self.id = command_id
        self.want = True if kind == m.PLAY else False if kind == m.PAUSE else None
        self.from_track = from_track
        self.from_progress = from_progress
        self.sent_ms = sent_ms
        # Spotify answered 2xx, or refused a play/pause it may already be in.
        self.accepted = False
        self.rejected = False
        self.still = False


class VolumeSend:
    def __init__(self, value, command_id, sent_ms, start=None):
        self.value = value
        self.id = command_id
        self.sent_ms = sent_ms
        # The level Spotify reported when this went out.
        self.start = start
        self.done = False


class Transfer:
    def __init__(self, device_id, name, command_id, sent_ms):
        self.device_id = device_id
        self.name = name
        self.id = command_id
        self.sent_ms = sent_ms
        self.done = False


class Console:
    def __init__(self, link, make_engine, store, clock, local_time=None):
        """``make_engine(simulated)`` builds an Engine; ``local_time()``
        returns the RTC's local time fields for the header clock."""
        self.link = link
        self.make_engine = make_engine
        self.store = store
        self.clock = clock
        self.local_time = local_time if local_time is not None else _no_time
        self.theme = store.theme
        # Whether the case lights may show playback; ``lights`` drives them.
        self.leds = store.leds
        self.stack = [NOW]
        self.selection = {DEVICES: 0, MENU: 0}
        self.diag_scroll = 0
        # The renderer sets how far the diagnostics can scroll.
        self.diag_max = None
        self.toast = None
        self.tip_due_ms = None
        self.tip_shown = False
        self.battery = None
        self.usb = False
        self.rssi = None
        self.rssi_due_ms = 0
        self.engine = None
        self._start(make_engine(False))

    # -- the session

    def _start(self, engine):
        self.engine = engine
        self.conn = CONNECTING
        self.ever_ok = False
        self.seen_success_ms = engine.model.last_success_ms
        self.last_track = None
        self.transport = None
        self.transfer = None
        self.fail_note = ""
        self.vol_target = None
        self.vol_holding = False
        self.vol_pending = None
        self.vol_due_ms = None
        self.vol_last_sent = None
        # The level unmuting restores: each session's speakers have their own.
        self.last_non_zero = None

    @property
    def model(self):
        return self.engine.model

    @property
    def simulated(self):
        return self.engine.simulated

    def tick(self):
        now = self.clock()
        event = self.link.tick(now)
        self.engine.tick(event)
        if now >= self.rssi_due_ms:
            self.rssi_due_ms = now + RSSI_EVERY_MS
            self.rssi = self.link.wifi.rssi()
        conn = self.derive_conn()
        if conn != self.conn:
            self._conn_changed(self.conn, conn, now)
        self._watch_commands(now)
        success = self.model.last_success_ms
        if success is not None and success != self.seen_success_ms:
            self.seen_success_ms = success
            self._landed(now)
        self._timers(now)

    def stop(self):
        self.engine.stop()
        self.link.stop()

    def set_battery(self, percent, usb):
        self.battery = percent
        self.usb = usb

    def derive_conn(self):
        status = self.model.status
        live = not self.simulated
        wifi = self.link.wifi
        if live and (status == m.UNPROVISIONED or not wifi.configured()):
            return SETUP
        if status == m.AUTH_EXPIRED:
            return AUTH
        if live:
            if not wifi.linked():
                return WIFI if wifi.ever_failed else CONNECTING
            if not self.link.timesync.trusted:
                return CONNECTING
        if status == m.STARTING:
            return CONNECTING
        if status == m.OFFLINE:
            return WIFI
        if status == m.SPOTIFY_UNAVAILABLE:
            return SPOTIFY
        if status == m.RATE_LIMITED:
            return RATE
        return OK

    def _conn_changed(self, previous, conn, now):
        self.conn = conn
        if conn == OK:
            if not self.ever_ok:
                self.show("Simulator ready" if self.simulated else "Connected to Spotify", SUCCESS, now)
                if not self.tip_shown:
                    self.tip_shown = True
                    self.tip_due_ms = now + TIP_DELAY_MS
            elif previous != RATE:
                self.show("Back online", SUCCESS, now)
            self.ever_ok = True
        elif conn == RATE:
            self.show(self.rate_text(now), PENDING, now)
        elif conn in CONN_TEXT:
            self.show(CONN_TEXT[conn], ERROR, now)

    def _landed(self, now):
        """A playback poll succeeded: settle what it confirms."""
        confirmed = self._confirm_transport(now)
        self._confirm_volume(now)
        switched = self._confirm_transfer(now)
        track = self.model.track
        key = track.key() if track is not None else None
        if (
            self.last_track is not None
            and key is not None
            and key != self.last_track
            and not confirmed
            and not switched
            and self.transport is None
        ):
            self.show("Now playing %s by %s" % (track.title, track.artist), NEUTRAL, now)
        self.last_track = key
        volume = self.confirmed_volume()
        if volume and self.vol_pending is None and not self.vol_holding:
            self.last_non_zero = volume

    def _watch_commands(self, now):
        engine = self.engine
        t = self.transport
        if t is not None and not t.accepted:
            state, error = engine.command_state(t.id, t.kind)
            if state == m.DONE:
                t.accepted = True
                self.show("Sent - waiting for Spotify...", PENDING, now)
            elif state == m.FAILED:
                if t.want is not None and error == m.ERR_UPSTREAM_REJECTED:
                    # Spotify refuses to pause a paused player: let a poll settle it.
                    t.accepted = True
                    t.rejected = True
                    engine.sync()
                else:
                    self._fail_transport(t, reason_for(error), now)
            elif state == m.SUPERSEDED:
                self.transport = None
        p = self.vol_pending
        if p is not None and not p.done:
            state, error = engine.command_state(p.id, m.VOLUME)
            if state == m.DONE:
                p.done = True
            elif state == m.FAILED:
                self._revert_volume(reason_for(error), now)
            elif state == m.SUPERSEDED:
                self._clear_volume()
        x = self.transfer
        if x is not None and not x.done:
            state, _ = engine.command_state(x.id, m.DEVICE)
            if state == m.DONE:
                x.done = True
            elif state in (m.FAILED, m.SUPERSEDED):
                self.transfer = None
                self.show("Couldn't switch to %s." % x.name, ERROR, now)

    def _timers(self, now):
        t = self.transport
        if t is not None:
            if t.accepted and not t.still and now - t.sent_ms > STILL_WAITING_MS:
                t.still = True
                if not t.rejected:
                    self.show("Still waiting for Spotify...", PENDING, now)
            if now - t.sent_ms > CONFIRM_MS:
                self._fail_transport(t, "Spotify refused it" if t.rejected else "Spotify didn't confirm it", now)
        if self.vol_due_ms is not None and now >= self.vol_due_ms:
            self.vol_due_ms = None
            if self._volume_unsent():
                self._send_volume(self.vol_target, now)
        p = self.vol_pending
        if p is not None and not self.vol_holding and now - p.sent_ms > CONFIRM_MS:
            self._revert_volume("Spotify didn't confirm it", now)
        x = self.transfer
        if x is not None and now - x.sent_ms > CONFIRM_MS:
            self.transfer = None
            self.show("Couldn't switch to %s." % x.name, ERROR, now)
        if self.tip_due_ms is not None and now >= self.tip_due_ms:
            toast = self.toast
            if toast is not None and now <= toast.until_ms:
                # Never talk over news: wait for the screen to be quiet.
                self.tip_due_ms = toast.until_ms + TIP_DELAY_MS - TOAST_MS
            else:
                self.tip_due_ms = None
                self.show(TIP_TEXT, NEUTRAL, now)
        if self.toast is not None and now > self.toast.until_ms:
            self.toast = None

    # -- what the screen shows

    def show(self, text, tone=NEUTRAL, now=None):
        if now is None:
            now = self.clock()
        self.toast = Toast(text, tone, now + TOAST_MS)

    def screen_id(self):
        return self.stack[-1]

    def playing_known(self):
        """True when the connection shows Spotify's playback, not a problem."""
        return self.conn in (OK, RATE)

    def is_playing(self):
        return self.playing_known() and self.engine.playback() == m.PLAYING

    def toggle_kind(self):
        """PLAY or PAUSE: what the play/pause key sends now, undoing a
        pending press before it lands."""
        t = self.transport
        playing = t.want if t is not None and t.want is not None else self.is_playing()
        return m.PAUSE if playing else m.PLAY

    def shown_track(self):
        return self.model.track if self.playing_known() else None

    def progress(self, now):
        """Where the shown track is, advancing between polls while playing."""
        model = self.model
        track = model.track
        if track is None:
            return 0
        progress = model.progress_ms
        if self.is_playing() and model.last_success_ms is not None:
            progress += now - model.last_success_ms
        return clamp(progress, 0, track.duration_ms)

    def active_device(self):
        return m.active_device(self.model)

    def confirmed_volume(self):
        volume = self.model.volume
        return volume.percent if volume.supported else None

    def shown_volume(self):
        return self.vol_target if self.vol_target is not None else self.confirmed_volume()

    def rate_seconds(self, now):
        return max(1, (self.model.retry_until_ms - now + 999) // 1000)

    def rate_text(self, now):
        return "Spotify asked us to slow down - retrying in %ds." % self.rate_seconds(now)

    def conn_block(self, now):
        """Why nothing can be sent now, or None once connected."""
        if self.conn == CONNECTING:
            return CONNECTING_TEXT
        if self.conn == RATE:
            return self.rate_text(now)
        return CONN_TEXT.get(self.conn)

    def block_reason(self, kind, command=None, now=None):
        """Why a transport or volume press would be refused, or None."""
        if now is None:
            now = self.clock()
        why = self.conn_block(now)
        if why:
            return why
        device = self.active_device()
        if device is None:
            return NO_DEVICE_TEXT
        if device.restricted:
            return restricted_text(device)
        volume = self.model.volume
        if kind == VOLUME and (not volume.supported or volume.percent is None):
            return NO_VOLUME_TEXT
        if kind == TRANSPORT and self.model.track is None and command != TOGGLE:
            return NO_TRACK_TEXT
        return None

    def devices(self):
        return self.model.devices

    def selected_index(self, name):
        count = len(MENU_ITEMS) if name == MENU else len(self.devices())
        return clamp(self.selection[name], 0, max(0, count - 1))

    # -- transport

    def send_transport(self, command):
        """PREV, NEXT, or TOGGLE (play or pause, whichever undoes the state)."""
        now = self.clock()
        why = self.block_reason(TRANSPORT, command, now)
        if why:
            self.show(why, ERROR, now)
            return
        kind = command
        if command == TOGGLE:
            kind = self.toggle_kind()
        command_id, error = self.engine.transport(kind)
        track = self.model.track
        t = Transport(kind, command_id, track.key() if track is not None else None, self.progress(now), now)
        # The latest press wins; the engine's queue replaces an unsent one.
        self.transport = t
        if error:
            self._fail_transport(t, reason_for(error), now)
            return
        self.show("Sending...", PENDING, now)

    def _fail_transport(self, t, reason, now):
        if self.transport is t:
            self.transport = None
        self.fail_note = "%s didn't go through - %s." % (LABELS[t.kind], reason)
        self.show(self.fail_note, ERROR, now)

    def _confirm_transport(self, now):
        t = self.transport
        if t is None or not t.accepted:
            return False
        model = self.model
        track = model.track
        if track is None:
            return False
        if t.want is not None:
            confirmed = (self.engine.playback() == m.PLAYING) == t.want
        elif t.kind == m.NEXT:
            confirmed = track.key() != t.from_track
        else:
            # A restart shows as the poll's position well behind where the
            # track would be by then, had it kept playing from the press.
            expected = t.from_progress
            if self.is_playing() and model.last_success_ms is not None:
                expected += max(0, model.last_success_ms - t.sent_ms)
            confirmed = track.key() != t.from_track or model.progress_ms + PREV_RESTART_MS < expected
        if not confirmed:
            return False
        self.transport = None
        self.fail_note = ""
        if t.kind == m.NEXT:
            text = "Next: " + track.title
        elif t.kind == m.PREV:
            text = "Previous: " + track.title
        else:
            text = "Playing" if t.want else "Paused"
        self.show(text, SUCCESS, now)
        return True

    # -- volume: steps of 5, sent at most every 120 ms while held and once
    # more on release; a poll confirms it, a failure snaps back.

    def step_volume(self, delta):
        now = self.clock()
        why = self.block_reason(VOLUME, None, now)
        if why:
            self.show(why, ERROR, now)
            return False
        shown = self.shown_volume()
        self.vol_holding = True
        self._set_target(clamp((shown or 0) + delta, 0, 100), False, now)
        return True

    def release_volume(self):
        if not self.vol_holding:
            return
        self.vol_holding = False
        self.vol_due_ms = None
        if self._volume_unsent():
            self._send_volume(self.vol_target, self.clock())
        elif self.vol_pending is None:
            self.vol_target = None

    def toggle_mute(self):
        now = self.clock()
        why = self.block_reason(VOLUME, None, now)
        if why:
            self.show(why, ERROR, now)
            return
        current = self.shown_volume() or 0
        # 0% is mute however it got there; unmuting restores the last level heard.
        if current == 0:
            self._set_target(self.last_non_zero or UNMUTE_DEFAULT, True, now)
        else:
            self.last_non_zero = current
            self._set_target(0, True, now)

    def _volume_unsent(self):
        """Whether the target still has to go out: it differs from what was
        last sent, and is not simply the volume Spotify already reports."""
        target = self.vol_target
        if target is None or target == self.vol_last_sent:
            return False
        return self.vol_pending is not None or target != self.confirmed_volume()

    def _set_target(self, value, immediate, now):
        self.vol_target = value
        if value > 0:
            self.last_non_zero = value
        if immediate:
            self.vol_due_ms = None
            self._send_volume(value, now)
        elif self.vol_due_ms is None:
            self.vol_due_ms = now + VOLUME_THROTTLE_MS

    def _send_volume(self, value, now):
        command_id, error = self.engine.set_volume(value)
        if error:
            self._revert_volume(reason_for(error), now)
            return
        self.vol_pending = VolumeSend(value, command_id, now, self.confirmed_volume())
        self.vol_last_sent = value

    def _clear_volume(self):
        self.vol_target = None
        self.vol_pending = None
        self.vol_last_sent = None
        self.vol_due_ms = None

    def _revert_volume(self, reason, now):
        self._clear_volume()
        self.show("Volume didn't change - %s." % reason, ERROR, now)

    def _confirm_volume(self, now):
        p = self.vol_pending
        if p is None or self.vol_holding or self.vol_target != p.value:
            return
        polled = self.confirmed_volume()
        if polled is None or abs(polled - p.value) > VOLUME_SLACK:
            return
        # The slack is for speakers that round; the old level itself is no
        # confirmation of a change that small.
        if polled == p.start and polled != p.value:
            return
        self._clear_volume()
        self.show("Muted" if p.value == 0 else "Volume %d%%" % p.value, SUCCESS, now)

    # -- speakers

    def transfer_to(self, device):
        now = self.clock()
        why = self.conn_block(now) if self.conn in (CONNECTING, WIFI, AUTH, SETUP, RATE) else None
        if why:
            self.show(why, ERROR, now)
            return
        if device.restricted:
            self.show(restricted_text(device), ERROR, now)
            return
        if device.active:
            return
        x = self.transfer
        if x is not None and x.device_id == device.id:
            # Already on its way: another request would only restart the wait.
            self.show("Switching to %s..." % device.name, PENDING, now)
            return
        command_id, error = self.engine.transfer(device.id)
        if error:
            self.show("Couldn't switch to %s." % device.name, ERROR, now)
            return
        self.transfer = Transfer(device.id, device.name, command_id, now)
        self.show("Switching to %s..." % device.name, PENDING, now)

    def _confirm_transfer(self, now):
        x = self.transfer
        if x is None or self.model.active_device_id != x.device_id:
            return False
        self.transfer = None
        self.show("Playing on %s" % x.name, SUCCESS, now)
        return True

    # -- menu actions

    def sync(self):
        now = self.clock()
        if self.conn == RATE:
            self.show(self.rate_text(now), PENDING, now)
            return
        if self.conn in (AUTH, SETUP):
            self.show(CONN_TEXT[self.conn], ERROR, now)
            return
        self.show("Syncing...", NEUTRAL, now)
        self.engine.sync()

    def set_mode(self, simulated):
        if simulated == self.simulated:
            return
        self.engine.stop()
        self._start(self.make_engine(simulated))
        self.show("Simulator mode - no commands reach Spotify" if simulated else "Live mode")

    def toggle_leds(self):
        on = not self.leds
        self.leds = on
        # As with the theme, a failed write only loses it at the next start.
        self.store.save_leds(on)
        self.show("LEDs: On" if on else "LEDs: Off")

    def toggle_theme(self):
        theme = st.MACCHIATO if self.theme == st.LATTE else st.LATTE
        self.theme = theme
        # A failed write only means the theme won't survive a restart.
        self.store.save_theme(theme)
        self.show("Theme: Latte" if theme == st.LATTE else "Theme: Macchiato")

    # -- screens

    def open(self, name):
        if self.screen_id() != name:
            self.stack.append(name)
        if name == DIAG:
            self.diag_scroll = 0
        elif name == MENU:
            self.selection[MENU] = 0
        elif name == DEVICES:
            self.selection[DEVICES] = 0
            for i, device in enumerate(self.devices()):
                if device.active:
                    self.selection[DEVICES] = i
                    break

    def back(self):
        if len(self.stack) > 1:
            self.stack.pop()

    def _move(self, name, delta):
        count = len(MENU_ITEMS) if name == MENU else len(self.devices())
        if count:
            self.selection[name] = clamp(self.selected_index(name) + delta, 0, count - 1)
        return True

    def _scroll(self, delta):
        scroll = max(0, self.diag_scroll + delta * DIAG_STEP)
        if self.diag_max is not None:
            scroll = min(scroll, self.diag_max)
        self.diag_scroll = scroll
        return True

    # -- the keypad's target

    def has_hold(self, key):
        return self.screen_id() == NOW

    def hold(self, key):
        if self.screen_id() != NOW:
            return
        if key == b.A:
            self.open(DEVICES)
        elif key == b.B:
            self.open(MENU)
        elif key == b.C:
            self.toggle_mute()

    def click(self, key):
        screen = self.screen_id()
        if screen == NOW:
            if key == b.A:
                self.send_transport(m.PREV)
            elif key == b.B:
                self.send_transport(TOGGLE)
            elif key == b.C:
                self.send_transport(m.NEXT)
            return
        if key == b.A:
            self.back()
        elif screen == DEVICES and key == b.B:
            devices = self.devices()
            if devices:
                self.transfer_to(devices[self.selected_index(DEVICES)])
        elif screen == MENU and key == b.B:
            item = MENU_ITEMS[self.selected_index(MENU)]
            if item == LEDS:
                self.toggle_leds()
            elif item == THEME:
                self.toggle_theme()
            else:
                self.open(item)
        elif screen == DIAG:
            if key == b.B:
                self.sync()
            elif key == b.C:
                self.set_mode(not self.simulated)

    def step(self, button):
        delta = -1 if button == b.UP else 1
        screen = self.screen_id()
        if screen == NOW:
            return self.step_volume(-delta * VOLUME_STEP)
        if screen in (DEVICES, MENU):
            return self._move(screen, delta)
        if screen == DIAG:
            return self._scroll(delta)
        return False

    def step_release(self):
        # Whatever the screen now, a held volume change still has to go out.
        self.release_volume()


def _no_time():
    return None

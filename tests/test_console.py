"""The console: screens, keys, toasts and the life of each command.

Most tests drive the real Console with a scripted engine, so each poll and
each command answer happens exactly when the test says. A few at the end
run the real keypad and the real simulator engine end to end.
"""

import json

import pytest
from conftest import Clock, MemFS

from loco import buttons as b
from loco import console as c
from loco import engine as e
from loco import model as m
from loco import sim, tokens
from loco import store as st
from loco import upstream as up

TRACK_A = m.Track("Pneuma", "Tool", "https://i.scdn.co/image/a", 713000)
TRACK_B = m.Track("Teardrop", "Massive Attack", "https://i.scdn.co/image/b", 329000)

# (id, name, type, restricted, supports volume)
DEVICE_SPECS = (
    ("bo", "Bang & Olufsen", "Speaker", False, True),
    ("mbp", "MacBook", "Computer", False, True),
    ("tv", "Bedroom TV", "TV", False, False),
    ("kitchen", "Kitchen", "Speaker", True, True),
)

KEEP = object()


def devices(active):
    return [m.Device(i, name, kind, i == active, restricted, vol) for i, name, kind, restricted, vol in DEVICE_SPECS]


class FakeWifi:
    def __init__(self):
        self.is_configured = True
        self.up = True
        self.ever_failed = False
        self.last_error = ""
        self.rssi_value = -58
        self.rssi_reads = 0

    def configured(self):
        return self.is_configured

    def linked(self):
        return self.up

    def rssi(self):
        self.rssi_reads += 1
        return self.rssi_value if self.up else None

    def tick(self, now, random):
        return None


class FakeSync:
    def __init__(self):
        self.trusted = True
        self.synced_ms = None
        self.last_error = ""

    def tick(self, now, linked, random):
        return False

    def stop(self):
        pass


class FakeLink:
    def __init__(self):
        self.wifi = FakeWifi()
        self.timesync = FakeSync()
        self.event = None
        self.stopped = False

    def tick(self, now):
        return self.event

    def stop(self):
        self.stopped = True


class FakeEngine:
    """Records what the console asks for; the test decides every answer."""

    def __init__(self, simulated):
        self.simulated = simulated
        self.model = m.Model()
        self.base = m.IDLE
        self.refuse = {}
        self.sent = []
        self.ids = []
        self.states = {}
        self.events = []
        self.syncs = 0
        self.stopped = False

    def tick(self, event):
        self.events.append(event)

    def stop(self):
        self.stopped = True

    def _queue(self, what, argument):
        error = self.refuse.get(what)
        if error:
            return 0, error
        command_id = len(self.ids) + 1
        self.sent.append((what, argument))
        self.ids.append(command_id)
        self.states[command_id] = (m.SENT, None)
        return command_id, None

    def transport(self, kind):
        return self._queue("transport", kind)

    def set_volume(self, percent):
        return self._queue("volume", percent)

    def transfer(self, device_id):
        return self._queue("transfer", device_id)

    def command_state(self, command_id, kind):
        return self.states[command_id]

    def answer(self, state, error=None, index=-1):
        self.states[self.ids[index]] = (state, error)

    def sync(self):
        self.syncs += 1

    def playback(self):
        return self.base

    def volumes(self):
        return [value for what, value in self.sent if what == "volume"]


class Rig:
    def __init__(self, fs=None):
        self.clock = Clock()
        self.link = FakeLink()
        self.fs = fs if fs is not None else MemFS()
        self.store = st.Store(self.fs, opener=self.fs.open)
        self.store.load()
        self.engines = []
        self.console = c.Console(self.link, self.make_engine, self.store, self.clock)

    def make_engine(self, simulated):
        engine = FakeEngine(simulated)
        self.engines.append(engine)
        return engine

    @property
    def engine(self):
        return self.console.engine

    @property
    def model(self):
        return self.console.engine.model

    def tick(self, ms=0):
        self.clock.advance(ms)
        self.console.tick()

    def poll(self, ms=100, *, track=KEEP, playing=KEEP, active=KEEP, volume=KEEP, progress=KEEP, status=KEEP):
        """A successful playback poll landing ``ms`` from now."""
        self.clock.advance(ms)
        model = self.model
        if track is not KEEP:
            model.track = track
        if playing is not KEEP:
            self.engine.base = m.PLAYING if playing else m.PAUSED
            model.status = self.engine.base
        if active is not KEEP:
            model.devices = devices(active)
            model.active_device_id = active or ""
        if volume is not KEEP:
            model.volume = volume if isinstance(volume, m.Volume) else m.Volume(True, volume)
        if progress is not KEEP:
            model.progress_ms = progress
        if status is not KEEP:
            model.status = status
        model.last_success_ms = self.clock()
        self.console.tick()

    def connect(self, *, playing=True, track=TRACK_A, active="bo", volume=74, progress=60000, settle=True):
        self.poll(track=track, playing=playing, active=active, volume=volume, progress=progress)
        if settle:
            # Let the greeting and the tip come and go.
            self.tick(c.TIP_DELAY_MS)
            self.tick(c.TOAST_MS + 1)

    def toast(self):
        toast = self.console.toast
        return (toast.text, toast.tone) if toast is not None else None


@pytest.fixture
def rig():
    return Rig()


@pytest.fixture
def live():
    rig = Rig()
    rig.connect()
    return rig


def rate_limit(rig, seconds=5):
    rig.model.retry_until_ms = rig.clock() + seconds * 1000
    rig.poll(0, status=m.RATE_LIMITED)


# -- the connection


@pytest.mark.parametrize(
    ("status", "configured", "linked", "ever_failed", "trusted", "expected"),
    [
        (m.UNPROVISIONED, True, True, False, True, c.SETUP),
        (m.PLAYING, False, True, False, True, c.SETUP),
        (m.AUTH_EXPIRED, False, True, False, True, c.SETUP),
        (m.AUTH_EXPIRED, True, False, True, False, c.AUTH),
        (m.PLAYING, True, False, True, True, c.WIFI),
        (m.PLAYING, True, False, False, True, c.CONNECTING),
        (m.PLAYING, True, True, False, False, c.CONNECTING),
        (m.STARTING, True, True, False, True, c.CONNECTING),
        (m.OFFLINE, True, True, False, True, c.WIFI),
        (m.SPOTIFY_UNAVAILABLE, True, True, False, True, c.SPOTIFY),
        (m.RATE_LIMITED, True, True, False, True, c.RATE),
        (m.IDLE, True, True, False, True, c.OK),
        (m.NO_ACTIVE_DEVICE, True, True, False, True, c.OK),
        (m.PAUSED, True, True, False, True, c.OK),
        (m.PLAYING, True, True, False, True, c.OK),
    ],
)
def test_live_connection_state_follows_setup_wifi_clock_and_spotify(
    rig, status, configured, linked, ever_failed, trusted, expected
):
    wifi = rig.link.wifi
    wifi.is_configured, wifi.up, wifi.ever_failed = configured, linked, ever_failed
    rig.link.timesync.trusted = trusted
    rig.model.status = status
    rig.tick()
    assert rig.console.conn == expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (m.PLAYING, c.OK),
        (m.UNPROVISIONED, c.OK),
        (m.STARTING, c.CONNECTING),
        (m.AUTH_EXPIRED, c.AUTH),
        (m.OFFLINE, c.WIFI),
        (m.SPOTIFY_UNAVAILABLE, c.SPOTIFY),
        (m.RATE_LIMITED, c.RATE),
    ],
)
def test_simulator_connection_state_ignores_wifi_and_clock(rig, status, expected):
    wifi = rig.link.wifi
    wifi.is_configured, wifi.up, wifi.ever_failed = False, False, True
    rig.link.timesync.trusted = False
    rig.console.set_mode(True)
    rig.model.status = status
    rig.tick()
    assert rig.console.conn == expected


def test_first_connection_greets_then_shows_the_tip(rig):
    rig.connect(settle=False)
    assert rig.toast() == ("Connected to Spotify", c.SUCCESS)
    rig.tick(c.TIP_DELAY_MS - 1)
    assert rig.toast() is None
    rig.tick(1)
    assert rig.toast() == (c.TIP_TEXT, c.NEUTRAL)


def test_the_tip_waits_for_a_toast_that_is_still_showing(rig):
    rig.connect(settle=False)
    rig.tick(c.TIP_DELAY_MS - 10)
    rig.console.show("Next didn't go through - Spotify didn't answer.", c.ERROR)
    rig.tick(10)
    assert rig.toast() == ("Next didn't go through - Spotify didn't answer.", c.ERROR)
    rig.tick(c.TOAST_MS - 10)
    assert rig.toast()[1] == c.ERROR
    rig.tick(c.TIP_DELAY_MS - c.TOAST_MS - 1)
    assert rig.toast() is None
    rig.tick(1)
    assert rig.toast() == (c.TIP_TEXT, c.NEUTRAL)


def test_the_tip_is_shown_once_per_power_up(rig):
    rig.connect()
    rig.console.set_mode(True)
    rig.poll(playing=True, track=TRACK_A, active="bo", volume=74)
    assert rig.toast() == ("Simulator ready", c.SUCCESS)
    rig.tick(c.TIP_DELAY_MS)
    assert rig.toast() is None


def test_first_connection_waits_for_a_trusted_clock(rig):
    rig.link.timesync.trusted = False
    rig.connect(settle=False)
    assert rig.console.conn == c.CONNECTING
    assert rig.toast() is None
    rig.link.timesync.trusted = True
    rig.tick()
    assert rig.toast() == ("Connected to Spotify", c.SUCCESS)


@pytest.mark.parametrize(
    ("status", "conn"),
    [
        (m.OFFLINE, c.WIFI),
        (m.SPOTIFY_UNAVAILABLE, c.SPOTIFY),
        (m.AUTH_EXPIRED, c.AUTH),
        (m.UNPROVISIONED, c.SETUP),
    ],
)
def test_losing_the_connection_says_why_and_recovering_says_back_online(live, status, conn):
    live.poll(status=status)
    assert live.toast() == (c.CONN_TEXT[conn], c.ERROR)
    live.poll(status=m.PLAYING)
    assert live.console.conn == c.OK
    assert live.toast() == ("Back online", c.SUCCESS)


def test_falling_back_to_connecting_is_silent(live):
    live.link.timesync.trusted = False
    live.tick()
    assert live.console.conn == c.CONNECTING
    assert live.toast() is None


def test_wifi_that_failed_before_reads_as_unreachable_not_connecting(live):
    live.link.wifi.up = False
    live.link.wifi.ever_failed = True
    live.tick()
    assert live.console.conn == c.WIFI
    assert live.toast() == (c.CONN_TEXT[c.WIFI], c.ERROR)


@pytest.mark.parametrize(
    ("retry_in_ms", "seconds"),
    [(30000, 30), (29001, 30), (29000, 29), (1, 1), (0, 1), (-5000, 1)],
)
def test_rate_limit_counts_down_whole_seconds_never_below_one(live, retry_in_ms, seconds):
    live.model.retry_until_ms = live.clock() + retry_in_ms
    live.poll(0, status=m.RATE_LIMITED)
    expected = "Spotify asked us to slow down - retrying in %ds." % seconds
    assert live.toast() == (expected, c.PENDING)
    assert live.console.rate_seconds(live.clock()) == seconds


def test_recovering_from_a_rate_limit_is_silent(live):
    rate_limit(live)
    live.tick(c.TOAST_MS + 1)
    live.poll(status=m.PLAYING)
    assert live.console.conn == c.OK
    assert live.toast() is None


def test_toast_lasts_its_time_then_clears(live):
    live.console.show("Hello")
    live.tick(c.TOAST_MS)
    assert live.toast() == ("Hello", c.NEUTRAL)
    live.tick(1)
    assert live.toast() is None


def test_signal_strength_is_read_on_the_first_frame_then_every_two_seconds(rig):
    wifi = rig.link.wifi
    rig.tick()
    assert (wifi.rssi_reads, rig.console.rssi) == (1, -58)
    wifi.rssi_value = -71
    rig.tick(c.RSSI_EVERY_MS - 1)
    assert (wifi.rssi_reads, rig.console.rssi) == (1, -58)
    rig.tick(1)
    assert (wifi.rssi_reads, rig.console.rssi) == (2, -71)


def test_link_events_reach_the_engine(rig):
    rig.link.event = "down"
    rig.tick()
    assert rig.engine.events == ["down"]


def test_stop_closes_the_engine_and_the_link(live):
    live.console.stop()
    assert live.engine.stopped
    assert live.link.stopped


# -- what Now Playing shows


@pytest.mark.parametrize(
    ("playing", "after_ms", "progress", "expected"),
    [
        (True, 1500, 60000, 61500),
        (False, 1500, 60000, 60000),
        (True, 5000, 712000, 713000),
    ],
)
def test_progress_advances_between_polls_only_while_playing(rig, playing, after_ms, progress, expected):
    rig.connect(playing=playing, progress=progress, settle=False)
    assert rig.console.progress(rig.clock() + after_ms) == expected


def test_progress_is_frozen_while_the_connection_is_down(live):
    live.poll(status=m.OFFLINE, progress=60000)
    assert live.console.progress(live.clock() + 5000) == 60000


def test_progress_without_a_track_is_zero(live):
    live.poll(track=None)
    assert live.console.progress(live.clock() + 5000) == 0


def test_progress_does_not_advance_before_any_poll_succeeded(rig):
    model = rig.model
    rig.engine.base = model.status = m.PLAYING
    model.track, model.progress_ms, model.devices = TRACK_A, 60000, devices("bo")
    rig.tick()
    assert rig.console.conn == c.OK
    assert rig.console.progress(rig.clock() + 5000) == 60000


@pytest.mark.parametrize(("status", "shown"), [(m.PLAYING, True), (m.RATE_LIMITED, True), (m.OFFLINE, False)])
def test_track_is_shown_only_while_the_connection_shows_playback(live, status, shown):
    live.poll(status=status)
    assert (live.console.shown_track() is TRACK_A) == shown


# -- screens


@pytest.mark.parametrize(("active", "index"), [("bo", 0), ("mbp", 1), (None, 0)])
def test_holding_a_opens_devices_on_the_active_speaker(rig, active, index):
    rig.connect(active=active)
    rig.console.hold(b.A)
    assert rig.console.screen_id() == c.DEVICES
    assert rig.console.selected_index(c.DEVICES) == index


def test_reopening_a_screen_starts_from_its_default_position(live):
    console = live.console
    console.hold(b.A)
    console.step(b.DOWN)
    console.step(b.DOWN)
    console.click(b.A)
    console.hold(b.A)
    assert console.selected_index(c.DEVICES) == 0
    console.click(b.A)
    console.hold(b.B)
    console.step(b.DOWN)
    console.click(b.A)
    console.hold(b.B)
    assert console.selected_index(c.MENU) == 0
    console.open(c.DIAG)
    console.step(b.DOWN)
    console.click(b.A)
    console.open(c.DIAG)
    assert console.diag_scroll == 0


def test_back_unwinds_the_stack_but_never_leaves_now_playing(live):
    console = live.console
    console.hold(b.B)
    for _ in range(c.MENU_ITEMS.index(c.DIAG)):
        console.step(b.DOWN)
    console.click(b.B)
    assert console.stack == [c.NOW, c.MENU, c.DIAG]
    console.click(b.A)
    assert console.screen_id() == c.MENU
    console.click(b.A)
    assert console.screen_id() == c.NOW
    console.back()
    assert console.stack == [c.NOW]


def test_opening_the_screen_already_showing_does_not_stack_it(live):
    live.console.open(c.MENU)
    live.console.open(c.MENU)
    assert live.console.stack == [c.NOW, c.MENU]


@pytest.mark.parametrize("screen", [c.DEVICES, c.MENU, c.DIAG, c.COFFEE])
def test_long_presses_only_act_on_now_playing(live, screen):
    console = live.console
    console.open(screen)
    for key in b.KEYS:
        assert not console.has_hold(key)
        console.hold(key)
    assert console.screen_id() == screen
    assert live.engine.sent == []


def test_every_key_has_a_long_press_on_now_playing(live):
    assert all(live.console.has_hold(key) for key in b.KEYS)


@pytest.mark.parametrize(("moves", "screen"), [(0, c.DEVICES), (3, c.DIAG), (4, c.COFFEE)])
def test_selecting_a_menu_item_opens_its_screen(live, moves, screen):
    console = live.console
    console.hold(b.B)
    for _ in range(moves):
        console.step(b.DOWN)
    console.click(b.B)
    assert console.stack == [c.NOW, c.MENU, screen]


def test_device_selection_moves_and_stops_at_both_ends(live):
    console = live.console
    console.hold(b.A)
    assert console.step(b.UP) is True
    assert console.selected_index(c.DEVICES) == 0
    for _ in range(len(DEVICE_SPECS) + 2):
        console.step(b.DOWN)
    assert console.selected_index(c.DEVICES) == len(DEVICE_SPECS) - 1


def test_menu_selection_stops_at_the_last_item(live):
    console = live.console
    console.hold(b.B)
    for _ in range(len(c.MENU_ITEMS) + 2):
        console.step(b.DOWN)
    assert console.selected_index(c.MENU) == len(c.MENU_ITEMS) - 1


def test_device_selection_follows_a_shrinking_list(live):
    console = live.console
    console.hold(b.A)
    for _ in range(3):
        console.step(b.DOWN)
    live.poll(active="bo")
    live.model.devices = live.model.devices[:2]
    assert console.selected_index(c.DEVICES) == 1
    console.step(b.UP)
    assert console.selected_index(c.DEVICES) == 0


def test_an_empty_device_list_ignores_moves_and_select(live):
    console = live.console
    console.hold(b.A)
    live.model.devices = []
    assert console.step(b.DOWN) is True
    assert console.selected_index(c.DEVICES) == 0
    console.click(b.B)
    assert live.engine.sent == []
    assert live.toast() is None


def test_diagnostics_scroll_by_steps_within_the_rendered_range(live):
    console = live.console
    console.open(c.DIAG)
    assert console.step(b.DOWN) is True
    console.step(b.DOWN)
    assert console.diag_scroll == 2 * c.DIAG_STEP
    for _ in range(3):
        console.step(b.UP)
    assert console.diag_scroll == 0
    console.diag_max = 20
    console.step(b.DOWN)
    console.step(b.DOWN)
    assert console.diag_scroll == 20


def test_coffee_screen_only_goes_back(live):
    console = live.console
    console.open(c.COFFEE)
    console.click(b.B)
    console.click(b.C)
    assert console.step(b.DOWN) is False
    assert console.screen_id() == c.COFFEE
    assert live.toast() is None
    console.click(b.A)
    assert console.screen_id() == c.NOW


# -- transport


def lose_clock(rig):
    rig.link.timesync.trusted = False
    rig.tick()


def lose_wifi(rig):
    rig.poll(status=m.OFFLINE)


def lose_spotify(rig):
    rig.poll(status=m.SPOTIFY_UNAVAILABLE)


def expire_auth(rig):
    rig.poll(status=m.AUTH_EXPIRED)


def unprovision(rig):
    rig.poll(status=m.UNPROVISIONED)


def drop_device(rig):
    rig.poll(active=None)


def restrict_device(rig):
    rig.poll(active="kitchen")


BLOCKED = [
    pytest.param(lose_clock, c.CONNECTING_TEXT, id="connecting"),
    pytest.param(lose_wifi, c.CONN_TEXT[c.WIFI], id="wifi"),
    pytest.param(lose_spotify, c.CONN_TEXT[c.SPOTIFY], id="spotify"),
    pytest.param(expire_auth, c.CONN_TEXT[c.AUTH], id="auth"),
    pytest.param(unprovision, c.CONN_TEXT[c.SETUP], id="setup"),
    pytest.param(rate_limit, "Spotify asked us to slow down - retrying in 5s.", id="rate"),
    pytest.param(drop_device, c.NO_DEVICE_TEXT, id="no-device"),
    pytest.param(restrict_device, "Kitchen can't be controlled from here.", id="restricted"),
]


@pytest.mark.parametrize("key", b.KEYS)
@pytest.mark.parametrize(("block", "reason"), BLOCKED)
def test_a_blocked_transport_key_says_why_and_sends_nothing(live, block, reason, key):
    block(live)
    live.console.click(key)
    assert live.toast() == (reason, c.ERROR)
    assert live.engine.sent == []
    assert live.console.transport is None


@pytest.mark.parametrize(("block", "reason"), BLOCKED)
def test_block_reason_reads_the_clock_itself(live, block, reason):
    block(live)
    assert live.console.block_reason(c.TRANSPORT, m.NEXT) == reason


@pytest.mark.parametrize(("key", "kind"), [(b.A, m.PREV), (b.C, m.NEXT)])
def test_skipping_needs_a_track(rig, key, kind):
    rig.connect(track=None)
    rig.console.click(key)
    assert rig.toast() == (c.NO_TRACK_TEXT, c.ERROR)
    assert rig.engine.sent == []


def test_play_works_without_a_track(rig):
    rig.connect(track=None, playing=False)
    rig.console.click(b.B)
    assert rig.engine.sent == [("transport", m.PLAY)]
    assert rig.toast() == ("Sending...", c.PENDING)


@pytest.mark.parametrize(("key", "kind"), [(b.A, m.PREV), (b.B, m.PAUSE), (b.C, m.NEXT)])
def test_transport_keys_send_their_command(live, key, kind):
    live.console.click(key)
    assert live.engine.sent == [("transport", kind)]
    assert live.toast() == ("Sending...", c.PENDING)
    assert live.console.transport.kind == kind


@pytest.mark.parametrize(("playing", "kind"), [(True, m.PAUSE), (False, m.PLAY)])
def test_play_pause_undoes_the_current_state(rig, playing, kind):
    rig.connect(playing=playing)
    rig.console.click(b.B)
    assert rig.engine.sent == [("transport", kind)]


def test_pressing_play_pause_again_reverses_the_pending_press(live):
    console = live.console
    console.click(b.B)
    console.click(b.B)
    console.click(b.B)
    assert [kind for _, kind in live.engine.sent] == [m.PAUSE, m.PLAY, m.PAUSE]


def test_play_pause_after_a_pending_skip_follows_the_player(live):
    live.console.click(b.C)
    live.console.click(b.B)
    assert [kind for _, kind in live.engine.sent] == [m.NEXT, m.PAUSE]


def test_accepted_press_waits_for_spotify(live):
    live.console.click(b.C)
    live.engine.answer(m.DONE)
    live.tick()
    assert live.toast() == ("Sent - waiting for Spotify...", c.PENDING)
    assert live.console.transport.accepted


def test_skip_is_confirmed_by_a_poll_showing_another_track(live):
    live.console.click(b.C)
    live.engine.answer(m.DONE)
    live.poll()
    assert live.console.transport is not None
    live.poll(track=TRACK_B)
    assert live.toast() == ("Next: Teardrop", c.SUCCESS)
    assert live.console.transport is None


def test_a_poll_before_spotify_accepted_the_press_does_not_confirm_it(live):
    live.console.click(b.C)
    live.poll(track=TRACK_B)
    assert live.console.transport is not None
    assert live.toast() == ("Sending...", c.PENDING)
    live.engine.answer(m.DONE)
    live.poll()
    assert live.toast() == ("Next: Teardrop", c.SUCCESS)


def test_previous_is_confirmed_by_another_track(live):
    live.console.click(b.A)
    live.engine.answer(m.DONE)
    live.poll(track=TRACK_B)
    assert live.toast() == ("Previous: Teardrop", c.SUCCESS)


@pytest.mark.parametrize(("progress", "confirmed"), [(58499, True), (58500, False)])
def test_previous_on_the_same_track_is_confirmed_by_a_restart(rig, progress, confirmed):
    rig.connect(playing=False, progress=60000)
    rig.console.click(b.A)
    rig.engine.answer(m.DONE)
    rig.poll(progress=progress)
    assert (rig.toast() == ("Previous: Pneuma", c.SUCCESS)) == confirmed
    assert (rig.console.transport is None) == confirmed


def test_previous_measures_the_restart_from_where_playback_had_reached(rig):
    rig.connect(playing=True, progress=60000, settle=False)
    rig.tick(5000)
    rig.console.click(b.A)
    rig.engine.answer(m.DONE)
    # 62 s is a restart from the 65 s reached, not from the 60 s polled.
    rig.poll(0, progress=62000)
    assert rig.toast() == ("Previous: Pneuma", c.SUCCESS)


def test_previous_just_past_the_restart_threshold_is_confirmed_by_the_next_poll(rig):
    # Spotify restarts the track at 3.2 s; the poll 2.5 s later finds it at 2.5 s.
    rig.connect(playing=True, progress=3200, settle=False)
    rig.console.click(b.A)
    rig.engine.answer(m.DONE)
    rig.poll(2500, progress=2500)
    assert rig.toast() == ("Previous: Pneuma", c.SUCCESS)
    assert rig.console.transport is None


@pytest.mark.parametrize(("progress", "confirmed"), [(60999, True), (61000, False)])
def test_previous_while_playing_counts_the_time_played_since_the_press(rig, progress, confirmed):
    rig.connect(playing=True, progress=60000, settle=False)
    rig.console.click(b.A)
    rig.engine.answer(m.DONE)
    # Ignored, the track would be at 62.5 s when this poll lands.
    rig.poll(2500, progress=progress)
    assert (rig.console.transport is None) == confirmed


@pytest.mark.parametrize(("playing", "text"), [(True, "Paused"), (False, "Playing")])
def test_play_pause_is_confirmed_when_the_player_flips(rig, playing, text):
    rig.connect(playing=playing)
    rig.console.click(b.B)
    rig.engine.answer(m.DONE)
    rig.poll(playing=playing)
    assert rig.console.transport is not None
    rig.poll(playing=not playing)
    assert rig.toast() == (text, c.SUCCESS)
    assert rig.console.transport is None


def test_confirmation_needs_a_track(rig):
    rig.connect(playing=False)
    rig.console.click(b.B)
    rig.engine.answer(m.DONE)
    rig.poll(playing=True, track=None)
    assert rig.console.transport is not None
    rig.poll(track=TRACK_A)
    assert rig.toast() == ("Playing", c.SUCCESS)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (m.ERR_UPSTREAM_TIMEOUT, "Spotify didn't answer"),
        (m.ERR_NO_ACTIVE_DEVICE, "no speaker is active"),
        (m.ERR_RATE_LIMITED, "Spotify asked us to slow down"),
        (m.ERR_UPSTREAM_REJECTED, "Spotify rejected it"),
        ("SOMETHING_NEW", "Spotify rejected it"),
    ],
)
def test_a_failed_skip_says_why_and_leaves_a_note(live, error, reason):
    live.console.click(b.C)
    live.engine.answer(m.FAILED, error)
    live.tick()
    note = "Next didn't go through - %s." % reason
    assert live.toast() == (note, c.ERROR)
    assert live.console.fail_note == note
    assert live.console.transport is None


def test_a_press_the_engine_refuses_fails_at_once(live):
    live.engine.refuse["transport"] = m.ERR_RESTRICTED_DEVICE
    live.console.click(b.A)
    note = "Previous didn't go through - that speaker can't be controlled from here."
    assert live.toast() == (note, c.ERROR)
    assert live.console.fail_note == note
    assert live.console.transport is None


def test_spotify_refusing_a_pause_lets_the_next_poll_settle_it(live):
    live.console.click(b.B)
    live.engine.answer(m.FAILED, m.ERR_UPSTREAM_REJECTED)
    live.tick()
    assert live.toast() == ("Sending...", c.PENDING)
    assert live.engine.syncs == 1
    live.poll(playing=False)
    assert live.toast() == ("Paused", c.SUCCESS)


def test_a_refused_pause_no_poll_settles_fails_quietly_until_the_timeout(live):
    sent = live.clock()
    live.console.click(b.B)
    live.engine.answer(m.FAILED, m.ERR_UPSTREAM_REJECTED)
    live.tick(c.STILL_WAITING_MS + 1)
    assert live.toast() is None
    live.tick(sent + c.CONFIRM_MS + 1 - live.clock())
    assert live.toast() == ("Pause didn't go through - Spotify refused it.", c.ERROR)


def test_an_accepted_press_says_still_waiting_once(live):
    sent = live.clock()
    live.console.click(b.C)
    live.engine.answer(m.DONE)
    live.tick()
    live.tick(c.STILL_WAITING_MS)
    assert live.toast() is None
    live.tick(1)
    assert live.toast() == ("Still waiting for Spotify...", c.PENDING)
    live.tick(c.TOAST_MS + 1)
    assert live.toast() is None
    assert live.clock() - sent < c.CONFIRM_MS


def test_a_press_spotify_has_not_accepted_does_not_say_still_waiting(live):
    live.console.click(b.C)
    live.tick(c.STILL_WAITING_MS + 1)
    assert live.toast() is None


@pytest.mark.parametrize("accepted", [True, False])
def test_an_unconfirmed_press_fails_after_ten_seconds(live, accepted):
    live.console.click(b.C)
    if accepted:
        live.engine.answer(m.DONE)
    live.tick(c.CONFIRM_MS)
    assert live.console.transport is not None
    live.tick(1)
    assert live.toast() == ("Next didn't go through - Spotify didn't confirm it.", c.ERROR)
    assert live.console.transport is None


def test_a_superseded_press_is_dropped_silently(live):
    live.console.click(b.C)
    live.engine.answer(m.SUPERSEDED)
    live.tick()
    assert live.console.transport is None
    assert live.console.fail_note == ""
    assert live.toast() == ("Sending...", c.PENDING)


def test_the_latest_press_wins(live):
    live.console.click(b.C)
    live.console.click(b.A)
    live.engine.answer(m.FAILED, m.ERR_UPSTREAM_TIMEOUT, index=0)
    live.tick()
    assert live.console.transport.kind == m.PREV
    assert live.console.fail_note == ""
    live.engine.answer(m.DONE)
    live.poll(track=TRACK_B)
    assert live.toast() == ("Previous: Teardrop", c.SUCCESS)


def test_the_failure_note_stays_until_a_press_is_confirmed(live):
    live.engine.refuse["transport"] = m.ERR_UPSTREAM_TIMEOUT
    live.console.click(b.C)
    note = live.console.fail_note
    live.engine.refuse.clear()
    live.console.click(b.C)
    live.tick(c.TOAST_MS + 1)
    assert live.console.fail_note == note
    live.engine.answer(m.DONE)
    live.poll(track=TRACK_B)
    assert live.console.fail_note == ""


def test_a_track_change_nobody_asked_for_is_announced(live):
    live.poll(track=TRACK_B)
    assert live.toast() == ("Now playing Teardrop by Massive Attack", c.NEUTRAL)


def test_starting_from_idle_is_not_announced_as_a_change(rig):
    rig.connect(track=None)
    rig.poll(track=TRACK_A)
    assert rig.toast() is None


def test_a_track_ending_is_not_announced(live):
    live.poll(track=None)
    live.poll(track=TRACK_B)
    assert live.toast() is None


def test_a_track_change_during_a_pending_press_is_not_announced(live):
    live.console.click(b.B)
    live.poll(track=TRACK_B)
    assert live.toast() == ("Sending...", c.PENDING)


# -- volume


def test_a_volume_tap_goes_out_on_release_and_a_poll_confirms_it(live):
    console = live.console
    assert console.step(b.UP) is True
    assert console.shown_volume() == 79
    assert live.engine.volumes() == []
    console.step_release()
    assert live.engine.volumes() == [79]
    live.engine.answer(m.DONE)
    live.tick()
    assert console.vol_target == 79
    live.poll(volume=79)
    assert live.toast() == ("Volume 79%", c.SUCCESS)
    assert console.vol_target is None
    assert console.shown_volume() == 79


def test_a_held_volume_key_sends_at_most_every_120_ms_with_the_latest_value(live):
    console = live.console
    console.step(b.UP)
    live.tick(c.VOLUME_THROTTLE_MS - 1)
    assert live.engine.volumes() == []
    live.tick(1)
    assert live.engine.volumes() == [79]
    console.step(b.UP)
    live.clock.advance(30)
    console.step(b.UP)
    live.tick(c.VOLUME_THROTTLE_MS - 30)
    assert live.engine.volumes() == [79, 89]
    console.step_release()
    assert live.engine.volumes() == [79, 89]
    live.poll(volume=89)
    assert live.toast() == ("Volume 89%", c.SUCCESS)


def test_a_poll_while_the_key_is_held_does_not_confirm_it(live):
    console = live.console
    console.step(b.DOWN)
    live.tick(c.VOLUME_THROTTLE_MS)
    live.poll(volume=69)
    assert live.toast() is None
    assert console.vol_target == 69
    console.step_release()
    assert live.engine.volumes() == [69]
    live.poll()
    assert live.toast() == ("Volume 69%", c.SUCCESS)


@pytest.mark.parametrize(("start", "button", "target"), [(98, b.UP, 100), (3, b.DOWN, 0)])
def test_volume_steps_stop_at_the_limits(rig, start, button, target):
    rig.connect(volume=start)
    rig.console.step(button)
    rig.console.step_release()
    assert rig.engine.volumes() == [target]


@pytest.mark.parametrize(("start", "button"), [(100, b.UP), (0, b.DOWN)])
def test_stepping_past_a_limit_sends_nothing(rig, start, button):
    rig.connect(volume=start)
    rig.console.step(button)
    rig.tick(c.VOLUME_THROTTLE_MS)
    rig.console.step_release()
    assert rig.engine.volumes() == []
    assert rig.console.vol_target is None


def test_stepping_back_to_the_reported_volume_before_sending_sends_nothing(live):
    console = live.console
    console.step(b.UP)
    console.step(b.DOWN)
    live.tick(c.VOLUME_THROTTLE_MS)
    console.step_release()
    assert live.engine.volumes() == []
    assert console.vol_target is None


def test_stepping_back_to_the_reported_volume_while_a_change_is_pending_sends_it(live):
    console = live.console
    console.step(b.UP)
    console.step_release()
    console.step(b.DOWN)
    live.tick(c.VOLUME_THROTTLE_MS)
    assert live.engine.volumes() == [79, 74]


def test_a_held_volume_change_goes_out_when_released_on_another_screen(live):
    console = live.console
    console.step(b.UP)
    console.open(c.MENU)
    console.step_release()
    assert live.engine.volumes() == [79]


def test_releasing_a_list_move_sends_no_volume(live):
    console = live.console
    console.hold(b.A)
    console.step(b.DOWN)
    console.step_release()
    assert live.engine.sent == []


@pytest.mark.parametrize(
    ("polled", "confirmed"),
    [(79, True), (81, True), (77, True), (82, False), (76, False), (m.Volume(), False)],
)
def test_a_poll_within_two_points_confirms_the_volume(live, polled, confirmed):
    live.console.step(b.UP)
    live.console.step_release()
    live.poll(volume=polled)
    assert (live.toast() == ("Volume 79%", c.SUCCESS)) == confirmed
    assert (live.console.vol_target is None) == confirmed


@pytest.mark.parametrize(("start", "press", "target"), [(2, "mute", 0), (98, "up", 100)])
def test_a_poll_still_at_the_old_level_does_not_confirm_a_small_change(rig, start, press, target):
    rig.connect(volume=start)
    if press == "mute":
        rig.console.hold(b.C)
    else:
        rig.console.step(b.UP)
        rig.console.step_release()
    assert rig.engine.volumes() == [target]
    rig.poll()
    assert rig.console.vol_target == target
    assert rig.toast() is None
    rig.poll(volume=target)
    assert rig.console.vol_target is None
    assert rig.toast() == ("Muted" if target == 0 else "Volume %d%%" % target, c.SUCCESS)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (m.ERR_UPSTREAM_TIMEOUT, "Spotify didn't answer"),
        (m.ERR_VOLUME_UNSUPPORTED, "this device has no volume control"),
    ],
)
def test_a_failed_volume_change_snaps_back(live, error, reason):
    live.console.step(b.UP)
    live.console.step_release()
    live.engine.answer(m.FAILED, error)
    live.tick()
    assert live.toast() == ("Volume didn't change - %s." % reason, c.ERROR)
    assert live.console.shown_volume() == 74


def test_a_volume_change_the_engine_refuses_snaps_back_at_once(live):
    live.engine.refuse["volume"] = m.ERR_NO_ACTIVE_DEVICE
    live.console.step(b.UP)
    live.console.step_release()
    assert live.toast() == ("Volume didn't change - no speaker is active.", c.ERROR)
    assert live.console.shown_volume() == 74


def test_a_superseded_volume_change_is_dropped_silently(live):
    live.console.step(b.UP)
    live.console.step_release()
    live.engine.answer(m.SUPERSEDED)
    live.tick()
    assert live.toast() is None
    assert live.console.shown_volume() == 74


def test_an_unconfirmed_volume_change_snaps_back_after_ten_seconds(live):
    live.console.step(b.UP)
    live.console.step_release()
    live.tick(c.CONFIRM_MS)
    assert live.console.vol_target == 79
    live.tick(1)
    assert live.toast() == ("Volume didn't change - Spotify didn't confirm it.", c.ERROR)
    assert live.console.shown_volume() == 74


def test_a_held_volume_key_does_not_time_out_its_send(live):
    console = live.console
    console.step(b.UP)
    live.tick(c.VOLUME_THROTTLE_MS)
    live.tick(c.CONFIRM_MS + 1)
    assert console.vol_target == 79
    assert live.toast() is None
    console.step_release()
    live.tick()
    assert live.toast() == ("Volume didn't change - Spotify didn't confirm it.", c.ERROR)


def test_holding_c_mutes_at_once_and_again_restores_the_level(live):
    console = live.console
    console.hold(b.C)
    assert live.engine.volumes() == [0]
    assert console.shown_volume() == 0
    live.poll(volume=0)
    assert live.toast() == ("Muted", c.SUCCESS)
    console.hold(b.C)
    assert live.engine.volumes() == [0, 74]
    live.poll(volume=74)
    assert live.toast() == ("Volume 74%", c.SUCCESS)


def test_unmuting_restores_the_last_level_spotify_reported(live):
    live.poll(volume=60)
    live.poll(volume=0)
    live.console.hold(b.C)
    assert live.engine.volumes() == [60]


def test_unmuting_with_no_level_known_uses_the_default(rig):
    rig.connect(volume=0)
    rig.console.hold(b.C)
    assert rig.engine.volumes() == [c.UNMUTE_DEFAULT]


def test_unmuting_after_a_mode_switch_does_not_restore_the_other_modes_level(live):
    live.console.set_mode(True)
    live.connect(volume=0)
    live.console.hold(b.C)
    assert live.engine.volumes() == [c.UNMUTE_DEFAULT]


def test_a_poll_during_a_pending_change_is_not_learned_as_the_unmute_level(live):
    live.console.hold(b.C)
    live.poll(volume=30)
    live.console.hold(b.C)
    assert live.engine.volumes() == [0, 74]


def test_a_poll_while_the_key_is_held_is_not_learned_as_the_unmute_level(live):
    console = live.console
    console.step(b.DOWN)
    live.poll(c.VOLUME_THROTTLE_MS // 2, volume=30)
    console.step_release()
    live.engine.answer(m.FAILED, m.ERR_UPSTREAM_TIMEOUT)
    live.tick()
    live.poll(volume=0)
    console.hold(b.C)
    assert live.engine.volumes() == [69, 69]


@pytest.mark.parametrize(
    ("block", "reason"),
    [
        pytest.param(lose_wifi, c.CONN_TEXT[c.WIFI], id="wifi"),
        pytest.param(drop_device, c.NO_DEVICE_TEXT, id="no-device"),
        pytest.param(restrict_device, "Kitchen can't be controlled from here.", id="restricted"),
        pytest.param(lambda rig: rig.poll(volume=m.Volume()), c.NO_VOLUME_TEXT, id="unsupported"),
        pytest.param(lambda rig: rig.poll(volume=m.Volume(True, None)), c.NO_VOLUME_TEXT, id="unknown"),
    ],
)
def test_blocked_volume_keys_say_why_and_stop_repeating(live, block, reason):
    block(live)
    assert live.console.step(b.UP) is False
    assert live.toast() == (reason, c.ERROR)
    live.console.toast = None
    live.console.hold(b.C)
    assert live.toast() == (reason, c.ERROR)
    assert live.engine.sent == []


# -- speakers


def pick(rig, index):
    console = rig.console
    console.hold(b.A)
    console.selection[c.DEVICES] = index
    console.click(b.B)


def test_switching_speakers_waits_for_a_poll_to_show_it_active(live):
    pick(live, 1)
    assert live.engine.sent == [("transfer", "mbp")]
    assert live.toast() == ("Switching to MacBook...", c.PENDING)
    live.tick()
    assert live.console.transfer is not None
    live.engine.answer(m.DONE)
    live.poll()
    assert live.console.transfer is not None
    live.poll(active="mbp", volume=55, track=TRACK_B)
    assert live.toast() == ("Playing on MacBook", c.SUCCESS)
    assert live.console.transfer is None


def test_picking_a_restricted_speaker_says_so(live):
    pick(live, 3)
    assert live.toast() == ("Kitchen can't be controlled from here.", c.ERROR)
    assert live.engine.sent == []


def test_picking_the_active_speaker_does_nothing(live):
    pick(live, 0)
    assert live.toast() is None
    assert live.engine.sent == []


def test_picking_the_speaker_already_being_switched_to_does_not_ask_again(live):
    pick(live, 1)
    first = live.console.transfer
    live.tick(c.CONFIRM_MS // 2)
    live.console.toast = None
    pick(live, 1)
    assert live.engine.sent == [("transfer", "mbp")]
    assert live.toast() == ("Switching to MacBook...", c.PENDING)
    assert live.console.transfer is first
    live.tick(c.CONFIRM_MS // 2 + 1)
    assert live.toast() == ("Couldn't switch to MacBook.", c.ERROR)


def test_picking_another_speaker_while_switching_asks_for_that_one(live):
    pick(live, 1)
    pick(live, 2)
    assert [device for _, device in live.engine.sent] == ["mbp", live.console.transfer.device_id]
    assert live.console.transfer.device_id != "mbp"


def test_a_switch_the_engine_refuses_fails_at_once(live):
    live.engine.refuse["transfer"] = m.ERR_RATE_LIMITED
    pick(live, 1)
    assert live.toast() == ("Couldn't switch to MacBook.", c.ERROR)
    assert live.console.transfer is None


@pytest.mark.parametrize("state", [m.FAILED, m.SUPERSEDED])
def test_a_switch_that_fails_says_so(live, state):
    pick(live, 1)
    live.engine.answer(state, m.ERR_UPSTREAM_TIMEOUT)
    live.tick()
    assert live.toast() == ("Couldn't switch to MacBook.", c.ERROR)
    assert live.console.transfer is None


def test_an_unconfirmed_switch_fails_after_ten_seconds(live):
    pick(live, 1)
    live.engine.answer(m.DONE)
    live.tick(c.CONFIRM_MS)
    assert live.console.transfer is not None
    live.tick(1)
    assert live.toast() == ("Couldn't switch to MacBook.", c.ERROR)
    assert live.console.transfer is None


@pytest.mark.parametrize(
    ("block", "reason"),
    [
        pytest.param(lose_clock, c.CONNECTING_TEXT, id="connecting"),
        pytest.param(lose_wifi, c.CONN_TEXT[c.WIFI], id="wifi"),
        pytest.param(expire_auth, c.CONN_TEXT[c.AUTH], id="auth"),
        pytest.param(unprovision, c.CONN_TEXT[c.SETUP], id="setup"),
        pytest.param(rate_limit, "Spotify asked us to slow down - retrying in 5s.", id="rate"),
    ],
)
def test_switching_speakers_is_blocked_until_connected(live, block, reason):
    block(live)
    pick(live, 1)
    assert live.toast() == (reason, c.ERROR)
    assert live.engine.sent == []


def test_switching_speakers_is_still_tried_while_spotify_is_unavailable(live):
    lose_spotify(live)
    pick(live, 1)
    assert live.engine.sent == [("transfer", "mbp")]


# -- menu actions


def test_theme_toggle_is_saved_and_survives_a_restart(rig):
    console = rig.console
    assert console.theme == st.MACCHIATO
    console.hold(b.B)
    console.step(b.DOWN)
    console.step(b.DOWN)
    console.click(b.B)
    assert console.screen_id() == c.MENU
    assert console.theme == st.LATTE
    assert rig.toast() == ("Theme: Latte", c.NEUTRAL)
    assert json.loads(rig.fs.files[st.PATH])["theme"] == st.LATTE
    assert Rig(rig.fs).console.theme == st.LATTE
    console.click(b.B)
    assert console.theme == st.MACCHIATO
    assert rig.toast() == ("Theme: Macchiato", c.NEUTRAL)
    assert Rig(rig.fs).console.theme == st.MACCHIATO


def test_leds_toggle_is_saved_and_survives_a_restart(rig):
    console = rig.console
    assert console.leds is True
    console.hold(b.B)
    console.step(b.DOWN)
    console.click(b.B)
    assert console.screen_id() == c.MENU
    assert console.leds is False
    assert console.theme == st.MACCHIATO
    assert rig.toast() == ("LEDs: Off", c.NEUTRAL)
    assert json.loads(rig.fs.files[st.PATH])["leds"] is False
    assert Rig(rig.fs).console.leds is False
    console.click(b.B)
    assert console.leds is True
    assert rig.toast() == ("LEDs: On", c.NEUTRAL)
    assert Rig(rig.fs).console.leds is True


def test_leds_still_toggle_when_they_cannot_be_saved(rig):
    rig.fs.fail.add("open_w")
    rig.console.toggle_leds()
    assert rig.console.leds is False
    assert rig.toast() == ("LEDs: Off", c.NEUTRAL)
    assert st.PATH not in rig.fs.files


def test_theme_still_changes_when_it_cannot_be_saved(rig):
    rig.fs.fail.add("open_w")
    rig.console.toggle_theme()
    assert rig.console.theme == st.LATTE
    assert rig.toast() == ("Theme: Latte", c.NEUTRAL)
    assert st.PATH not in rig.fs.files


def setup_ok(rig):
    pass


@pytest.mark.parametrize(
    ("block", "expected", "syncs"),
    [
        pytest.param(setup_ok, ("Syncing...", c.NEUTRAL), 1, id="ok"),
        pytest.param(lose_clock, ("Syncing...", c.NEUTRAL), 1, id="connecting"),
        pytest.param(lose_wifi, ("Syncing...", c.NEUTRAL), 1, id="wifi"),
        pytest.param(lose_spotify, ("Syncing...", c.NEUTRAL), 1, id="spotify"),
        pytest.param(rate_limit, ("Spotify asked us to slow down - retrying in 5s.", c.PENDING), 0, id="rate"),
        pytest.param(expire_auth, (c.CONN_TEXT[c.AUTH], c.ERROR), 0, id="auth"),
        pytest.param(unprovision, (c.CONN_TEXT[c.SETUP], c.ERROR), 0, id="setup"),
    ],
)
def test_sync_from_diagnostics_polls_now_unless_it_cannot_help(live, block, expected, syncs):
    block(live)
    live.console.open(c.DIAG)
    live.console.click(b.B)
    assert live.toast() == expected
    assert live.engine.syncs == syncs


def test_switching_to_the_simulator_stops_the_live_session_and_starts_afresh(live):
    console = live.console
    console.click(b.C)
    console.step(b.UP)
    pick(live, 1)
    live.engine.refuse["transport"] = m.ERR_UPSTREAM_TIMEOUT
    console.click(b.A)
    console.click(b.A)
    console.open(c.DIAG)
    console.click(b.C)
    old, new = live.engines
    assert old.stopped
    assert not new.stopped
    assert console.simulated
    assert console.conn == c.CONNECTING
    assert (console.transport, console.transfer, console.vol_target, console.fail_note) == (None, None, None, "")
    assert live.toast() == ("Simulator mode - no commands reach Spotify", c.NEUTRAL)
    console.click(b.C)
    assert new.stopped
    assert not console.simulated
    assert live.toast() == ("Live mode", c.NEUTRAL)


def test_switching_to_the_mode_already_running_does_nothing(live):
    live.console.set_mode(False)
    assert len(live.engines) == 1
    assert not live.engine.stopped
    assert live.toast() is None


def test_a_new_session_does_not_announce_its_first_track(live):
    live.console.set_mode(True)
    live.poll(playing=True, track=TRACK_A, active="bo", volume=74)
    live.poll(track=TRACK_B)
    assert live.toast() == ("Now playing Teardrop by Massive Attack", c.NEUTRAL)
    live.console.set_mode(False)
    live.poll(playing=True, track=TRACK_A, active="bo", volume=74)
    assert live.toast() == ("Connected to Spotify", c.SUCCESS)


# -- with the real keypad


def run(rig, keypad, ms, held=()):
    end = rig.clock() + ms
    while rig.clock() < end:
        rig.clock.advance(20)
        keypad.update(set(held), rig.clock())
        rig.console.tick()


def test_a_long_press_opens_its_screen_and_its_release_does_nothing(live):
    keypad = b.Keypad(live.console)
    run(live, keypad, b.HOLD_MS, {b.A})
    assert live.console.screen_id() == c.NOW
    run(live, keypad, 20, {b.A})
    assert live.console.screen_id() == c.DEVICES
    run(live, keypad, 40)
    assert live.console.screen_id() == c.DEVICES
    assert live.engine.sent == []


def test_a_tap_acts_on_release(live):
    keypad = b.Keypad(live.console)
    run(live, keypad, 100, {b.C})
    assert live.engine.sent == []
    run(live, keypad, 20)
    assert live.engine.sent == [("transport", m.NEXT)]


def test_a_held_volume_key_ramps_and_sends_the_final_value_on_release(live):
    keypad = b.Keypad(live.console)
    # Steps at 0, 380, 490 and 600 ms; sends at 120 and 500 ms, then on release.
    run(live, keypad, 700, {b.UP})
    assert live.console.vol_target == 94
    assert live.engine.volumes() == [79, 89]
    run(live, keypad, 20)
    assert live.engine.volumes() == [79, 89, 94]
    live.poll(volume=94)
    assert live.toast() == ("Volume 94%", c.SUCCESS)


# -- with the real simulator engine


def test_simulator_session_end_to_end():
    clock = Clock()
    log = up.Log(clock)
    link = e.Link(FakeWifi(), FakeSync(), log, lambda: 0)
    fs = MemFS()
    store = st.Store(fs, opener=fs.open)

    def make_engine(simulated):
        if simulated:
            world = sim.SimWorld(clock())
            manager = tokens.TokenManager(sim.SIM_REFRESH_TOKEN)
            return e.Engine(
                sim.SimSender(world), manager, sim.SIM_CLIENT_ID, e.NullStore(), clock, lambda: 0, log, True
            )
        return e.Engine(
            sim.SimSender(sim.SimWorld(clock())), tokens.TokenManager(""), "", store, clock, lambda: 0, log, False
        )

    console = c.Console(link, make_engine, store, clock)
    keypad = b.Keypad(console)
    seen = []

    def frames(ms, held=()):
        end = clock() + ms
        while clock() < end:
            clock.advance(20)
            keypad.update(set(held), clock())
            console.tick()
            if console.toast is not None and (not seen or seen[-1] != console.toast.text):
                seen.append(console.toast.text)

    frames(200)
    assert console.conn == c.SETUP
    console.set_mode(True)
    frames(500)
    assert console.conn == c.OK
    assert seen[-1] == "Simulator ready"
    frames(40, {b.C})
    frames(3000)
    assert "Next: Teardrop" in seen
    frames(40, {b.UP})
    frames(3000)
    assert "Volume 79%" in seen
    frames(b.HOLD_MS + 20, {b.C})
    frames(3000)
    assert seen[-1] == "Muted"
    frames(b.HOLD_MS + 20, {b.C})
    frames(3000)
    assert seen[-1] == "Volume 79%"
    console.stop()

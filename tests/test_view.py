"""The view model: the words, tones and icons each part of the screen shows.

The console underneath is real; only the engine and the link are scripted,
so every state can be set up exactly.
"""

import pytest
from conftest import Clock, MemFS

from loco import buttons as b
from loco import console as c
from loco import engine as e
from loco import model as m
from loco import sim, tokens
from loco import store as st
from loco import upstream as up
from loco import view as v

TRACK = m.Track("Pneuma", "Tool", "https://i.scdn.co/image/a", 713000)
NOW_FIELDS = (2026, 5, 1, 14, 7, 0, 4, 121)

# (id, name, type, restricted, supports volume)
DEVICE_SPECS = (
    ("bo", "Bang & Olufsen", "Speaker", False, True),
    ("mbp", "MacBook", "Computer", False, True),
    ("tv", "Bedroom TV", "TV", False, False),
    ("kitchen", "Kitchen", "Speaker", True, True),
    ("cast", "Hall", "CastAudio", False, True),
)


def devices(active):
    return [m.Device(i, name, kind, i == active, restricted, vol) for i, name, kind, restricted, vol in DEVICE_SPECS]


class FakeWifi:
    def __init__(self):
        self.is_configured = True
        self.up = True
        self.ever_failed = False
        self.last_error = ""
        self.rssi_value = -58

    def configured(self):
        return self.is_configured

    def linked(self):
        return self.up

    def rssi(self):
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

    def tick(self, now):
        return None

    def stop(self):
        pass


class FakeDispatcher:
    last_status = None


class FakeEngine:
    def __init__(self, simulated, clock):
        self.simulated = simulated
        self.model = m.Model()
        self.base = m.IDLE
        self.known = False
        self.poll_state = (e.WAITING, 0)
        self.error = None
        self.dispatcher = FakeDispatcher()
        self.log = up.Log(clock)
        self.ids = 0

    def tick(self, event):
        pass

    def stop(self):
        pass

    def _queue(self, *args):
        self.ids += 1
        return self.ids, None

    transport = set_volume = transfer = _queue

    def command_state(self, command_id, kind):
        return m.SENT, None

    def sync(self):
        pass

    def playback(self):
        return self.base

    def devices_known(self):
        return self.known

    def next_poll(self, now):
        return self.poll_state

    def last_error(self):
        return self.error


class Rig:
    def __init__(self, local_time=None):
        self.clock = Clock()
        self.link = FakeLink()
        fs = MemFS()
        self.console = c.Console(self.link, self.make_engine, st.Store(fs, opener=fs.open), self.clock, local_time)

    def make_engine(self, simulated):
        return FakeEngine(simulated, self.clock)

    @property
    def engine(self):
        return self.console.engine

    @property
    def model(self):
        return self.console.engine.model

    def tick(self, ms=0):
        self.clock.advance(ms)
        self.console.tick()

    def poll(self, ms=100, *, status=None, track=TRACK, active="bo", volume=74, progress=60000):
        self.clock.advance(ms)
        model = self.model
        if status is not None:
            model.status = status
        model.track = track
        model.devices = devices(active)
        model.active_device_id = active or ""
        model.volume = volume if isinstance(volume, m.Volume) else m.Volume(True, volume)
        model.progress_ms = progress
        model.last_success_ms = self.clock()
        self.console.tick()

    def connect(self, playing=True, **state):
        self.engine.base = m.PLAYING if playing else m.PAUSED
        self.poll(status=self.engine.base, **state)

    def now(self):
        return self.clock()


@pytest.fixture
def rig():
    return Rig()


@pytest.fixture
def live():
    rig = Rig()
    rig.connect()
    return rig


def lose_clock(rig):
    rig.link.timesync.trusted = False
    rig.tick()


def set_status(status):
    def apply(rig):
        rig.model.status = status
        rig.tick()

    return apply


def unconfigure(rig):
    rig.link.wifi.is_configured = False
    rig.tick()


def rate_limit(rig):
    rig.model.retry_until_ms = rig.clock() + 5000
    set_status(m.RATE_LIMITED)(rig)


DISCONNECTED = [
    pytest.param(lose_clock, id="connecting"),
    pytest.param(set_status(m.OFFLINE), id="wifi"),
    pytest.param(set_status(m.AUTH_EXPIRED), id="auth"),
    pytest.param(rate_limit, id="rate"),
]


# -- formatting


@pytest.mark.parametrize(
    ("ms", "text"),
    [
        (0, "00:00"),
        (999, "00:00"),
        (59999, "00:59"),
        (60000, "01:00"),
        (713000, "11:53"),
        (6000000, "100:00"),
        (-5, "00:00"),
    ],
)
def test_mmss(ms, text):
    assert v.mmss(ms) == text


@pytest.mark.parametrize(("ms", "text"), [(2400, "2.4s"), (12345, "12.3s"), (0, "0.0s"), (-300, "0.0s")])
def test_seconds(ms, text):
    assert v.seconds(ms) == text


@pytest.mark.parametrize(
    ("ms", "text"),
    [(0, "0s"), (59999, "59s"), (60000, "1m"), (3599999, "59m"), (3600000, "1h"), (90000000, "25h"), (-1000, "0s")],
)
def test_ago(ms, text):
    assert v.ago(ms) == text


@pytest.mark.parametrize(("percent", "text"), [(None, "-"), (0, "Mute"), (5, "5%"), (100, "100%")])
def test_volume_readout(percent, text):
    assert v.volume_readout(percent) == text


@pytest.mark.parametrize(("percent", "text"), [(None, "-"), (0, "0%"), (87, "87%")])
def test_battery_readout(percent, text):
    assert v.battery_readout(percent) == text


@pytest.mark.parametrize(
    ("kind", "icon"),
    [
        ("Speaker", "Speaker"),
        ("Computer", "Computer"),
        ("Smartphone", "Smartphone"),
        ("TV", "TV"),
        ("CastAudio", "Speaker"),
        ("", "Speaker"),
    ],
)
def test_device_icon_falls_back_to_a_speaker(kind, icon):
    assert v.device_icon(kind) == icon


@pytest.mark.parametrize(
    ("percent", "usb", "tone"),
    [
        (50, True, v.GREEN),
        (5, True, v.GREEN),
        (10, False, v.RED),
        (11, False, v.PEACH),
        (20, False, v.PEACH),
        (21, False, None),
        (None, False, None),
    ],
)
def test_battery_tone(percent, usb, tone):
    assert v.battery_tone(percent, usb) == tone


# -- the header


@pytest.mark.parametrize(
    ("block", "tone"),
    [
        pytest.param(lose_clock, v.PEACH, id="connecting"),
        pytest.param(set_status(m.OFFLINE), v.RED, id="wifi"),
        pytest.param(set_status(m.SPOTIFY_UNAVAILABLE), v.RED, id="spotify"),
        pytest.param(set_status(m.AUTH_EXPIRED), v.RED, id="auth"),
        pytest.param(set_status(m.UNPROVISIONED), v.RED, id="setup"),
        pytest.param(rate_limit, v.PEACH, id="rate"),
    ],
)
def test_led_shows_connection_trouble(live, block, tone):
    block(live)
    assert v.led_tone(live.console) == tone


@pytest.mark.parametrize(
    ("playing", "track", "active", "tone"),
    [
        (True, TRACK, "bo", v.GREEN),
        (False, TRACK, "bo", v.PEACH),
        (True, None, "bo", v.MAUVE),
        (True, TRACK, None, v.MAUVE),
    ],
)
def test_led_shows_playback_once_connected(rig, playing, track, active, tone):
    rig.connect(playing=playing, track=track, active=active)
    assert v.led_tone(rig.console) == tone


@pytest.mark.parametrize(
    ("up", "rssi", "expected"),
    [
        (False, -40, (False, 0)),
        (True, None, (True, 3)),
        (True, -60, (True, 3)),
        (True, -61, (True, 2)),
        (True, -70, (True, 2)),
        (True, -71, (True, 1)),
        (True, -80, (True, 1)),
        (True, -81, (True, 0)),
    ],
)
def test_wifi_bars(rig, up, rssi, expected):
    rig.link.wifi.up = up
    rig.link.wifi.rssi_value = rssi
    rig.tick()
    assert v.wifi_level(rig.console) == expected


def test_header_names_the_active_speaker(live):
    live.console.set_battery(15, False)
    h = v.header(live.console)
    assert (h.out_name, h.out_icon, h.led) == ("Bang & Olufsen", "Speaker", v.GREEN)
    assert (h.wifi_up, h.wifi_level) == (True, 3)
    assert (h.battery, h.usb, h.simulated) == (15, False, False)


def test_header_without_a_speaker(rig):
    rig.connect(active=None)
    h = v.header(rig.console)
    assert (h.out_name, h.out_icon) == ("No Active Device", v.NO_DEVICE)


def test_header_says_connecting_over_the_last_known_speaker(live):
    lose_clock(live)
    h = v.header(live.console)
    assert (h.out_name, h.out_icon, h.led) == ("Connecting...", "Speaker", v.PEACH)


def test_header_on_a_fresh_start(rig):
    h = v.header(rig.console)
    assert (h.out_name, h.out_icon) == ("Connecting...", v.NO_DEVICE)


def test_header_marks_the_simulator(live):
    live.console.set_mode(True)
    assert v.header(live.console).simulated


@pytest.mark.parametrize(
    ("local_time", "text"),
    [
        (lambda: NOW_FIELDS, "14:07"),
        (lambda: (2026, 1, 1, 0, 5, 0, 3, 1), "00:05"),
        (lambda: (2024, 12, 31, 23, 59, 0, 1, 366), "--:--"),
        (lambda: None, "--:--"),
        (None, "--:--"),
    ],
)
def test_header_clock(local_time, text):
    assert v.header(Rig(local_time).console).clock_text == text


# -- Now Playing


@pytest.mark.parametrize(
    ("block", "title", "artist", "chip", "tone"),
    [
        (lose_clock, "Connecting...", "Talking to Spotify over Wi-Fi", "Wait", v.PEACH),
        (set_status(m.OFFLINE), "Can't reach the Wi-Fi", "Check the router. Retrying...", "Offline", v.RED),
        (set_status(m.SPOTIFY_UNAVAILABLE), "Spotify isn't responding", "Retrying...", "Error", v.RED),
        (set_status(m.AUTH_EXPIRED), "Spotify needs re-authorizing", v.NO_SPOTIFY_SETUP, "Auth", v.RED),
        (set_status(m.UNPROVISIONED), "Set up TuftLoco", v.NO_SPOTIFY_SETUP, "Setup", v.RED),
        (unconfigure, "Set up TuftLoco", v.NO_WIFI_SETUP, "Setup", v.RED),
    ],
)
def test_now_playing_explains_connection_trouble_instead_of_the_track(live, block, title, artist, chip, tone):
    block(live)
    nv = v.now_view(live.console, live.now())
    assert (nv.title, nv.artist, nv.chip, nv.chip_tone) == (title, artist, chip, tone)
    assert (nv.track, nv.playing, nv.progress_ms, nv.duration_ms) == (None, False, 0, 0)


def test_now_playing_without_a_speaker(rig):
    rig.connect(active=None)
    nv = v.now_view(rig.console, rig.now())
    assert (nv.title, nv.artist, nv.chip, nv.chip_tone) == ("Nothing playing", c.NO_DEVICE_TEXT, "No device", v.MAUVE)


def test_now_playing_when_spotify_is_idle(rig):
    rig.connect(track=None)
    nv = v.now_view(rig.console, rig.now())
    assert (nv.title, nv.artist, nv.chip, nv.chip_tone) == (
        "Spotify Idle",
        "Press B to play, or hold A for speakers.",
        "Idle",
        v.MAUVE,
    )
    assert nv.track is None


@pytest.mark.parametrize(
    ("playing", "chip", "tone", "progress"),
    [(True, "Now Playing", v.GREEN, 61500), (False, "Paused", v.PEACH, 60000)],
)
def test_now_playing_shows_the_track(rig, playing, chip, tone, progress):
    rig.connect(playing=playing)
    nv = v.now_view(rig.console, rig.now() + 1500)
    assert (nv.title, nv.artist, nv.chip, nv.chip_tone) == ("Pneuma", "Tool", chip, tone)
    assert (nv.track, nv.playing) == (TRACK, playing)
    assert (nv.progress_ms, nv.duration_ms) == (progress, 713000)


def test_now_playing_on_a_restricted_speaker_says_it_cannot_be_controlled(rig):
    rig.connect(active="kitchen")
    nv = v.now_view(rig.console, rig.now())
    assert (nv.title, nv.artist) == ("Pneuma", "Kitchen can't be controlled from here.")


@pytest.mark.parametrize(("track", "active", "title"), [(TRACK, "bo", "Pneuma"), (None, None, "Nothing playing")])
def test_now_playing_while_rate_limited_counts_down_in_the_chip(live, track, active, title):
    live.poll(track=track, active=active)
    rate_limit(live)
    nv = v.now_view(live.console, live.now())
    assert (nv.title, nv.chip, nv.chip_tone) == (title, "Wait 5s", v.PEACH)


def test_now_playing_shows_sending_while_a_press_is_pending(live):
    live.console.click(b.C)
    nv = v.now_view(live.console, live.now())
    assert (nv.chip, nv.chip_tone) == ("Sending...", v.PEACH)
    rate_limit(live)
    assert v.now_view(live.console, live.now()).chip == "Wait 5s"


def test_now_playing_carries_the_failure_note(live):
    live.console.fail_note = "Next didn't go through - Spotify didn't answer."
    assert v.now_view(live.console, live.now()).fail_note == live.console.fail_note


def test_volume_shows_what_spotify_reports(live):
    nv = v.now_view(live.console, live.now())
    assert (nv.volume, nv.volume_off, nv.volume_pending) == (74, False, False)


def test_volume_shows_a_change_on_its_way(live):
    live.console.step(b.UP)
    nv = v.now_view(live.console, live.now())
    assert (nv.volume, nv.volume_off, nv.volume_pending) == (79, False, True)


@pytest.mark.parametrize(
    ("volume", "block", "shown"),
    [
        (m.Volume(), None, None),
        (m.Volume(True, None), None, None),
        (74, set_status(m.OFFLINE), 74),
        (74, lose_clock, 74),
    ],
)
def test_volume_is_off_when_it_cannot_be_changed(rig, volume, block, shown):
    rig.connect(volume=volume)
    if block is not None:
        block(rig)
    nv = v.now_view(rig.console, rig.now())
    assert (nv.volume, nv.volume_off) == (shown, True)


# -- the keys


def texts(keys):
    return [key.text for key in keys]


@pytest.mark.parametrize(("playing", "middle", "glyph"), [(True, "Pause", v.PAUSE), (False, "Play", v.PLAY)])
def test_now_playing_keys(rig, playing, middle, glyph):
    rig.connect(playing=playing)
    keys = v.keys(rig.console, rig.now())
    assert texts(keys) == ["Prev", middle, "Next"]
    assert [key.glyph for key in keys] == [v.PREV, glyph, v.NEXT]
    assert [key.primary for key in keys] == [False, True, False]
    assert not any(key.pending or key.off for key in keys)


@pytest.mark.parametrize(("key", "index"), [(b.A, 0), (b.B, 1), (b.C, 2)])
def test_the_key_whose_press_is_pending_is_marked(live, key, index):
    live.console.click(key)
    keys = v.keys(live.console, live.now())
    assert [k.pending for k in keys] == [i == index for i in range(3)]


@pytest.mark.parametrize("playing", [True, False])
def test_play_key_names_what_the_next_press_sends_while_one_is_pending(rig, playing):
    rig.connect(playing=playing)
    for _ in range(2):
        rig.console.click(b.B)
        middle = v.keys(rig.console, rig.now())[1]
        sent = rig.console.transport.kind
        assert (middle.text, middle.glyph) == (("Pause", v.PAUSE) if sent == m.PLAY else ("Play", v.PLAY))
    assert sent == (m.PLAY if playing else m.PAUSE)


@pytest.mark.parametrize("block", DISCONNECTED)
def test_transport_keys_are_off_while_disconnected(live, block):
    block(live)
    assert all(key.off for key in v.keys(live.console, live.now()))


def test_only_play_stays_on_without_a_track(rig):
    rig.connect(track=None, playing=False)
    keys = v.keys(rig.console, rig.now())
    assert [key.off for key in keys] == [True, False, True]


@pytest.mark.parametrize(
    ("screen", "simulated", "labels", "third_glyph"),
    [
        (c.DEVICES, False, ["Back", "Select", ""], None),
        (c.MENU, False, ["Back", "Select", ""], None),
        (c.DIAG, False, ["Back", "Sync", "Sim"], v.ARROW),
        (c.DIAG, True, ["Back", "Sync", "Live"], v.ARROW),
        (c.COFFEE, False, ["Back", "", ""], None),
    ],
)
def test_list_screen_keys(live, screen, simulated, labels, third_glyph):
    live.console.set_mode(simulated)
    live.console.open(screen)
    keys = v.keys(live.console, live.now())
    assert texts(keys) == labels
    assert keys[0].glyph == v.BACK
    assert keys[2].glyph == third_glyph
    assert keys[1].primary == (screen != c.COFFEE)


# -- the lists


def test_menu_rows(live):
    live.console.hold(b.B)
    live.console.step(b.DOWN)
    rows = v.menu_rows(live.console)
    assert [(r.icon, r.label, r.sub, r.selected) for r in rows] == [
        (v.SPEAKER, "Devices", "5 available", False),
        ("Leds", "LEDs", "On", True),
        ("Theme", "Theme", "Macchiato", False),
        ("Diag", "Diagnostics", "Live", False),
        ("Coffee", "Buy me a coffee", "", False),
    ]


def test_menu_rows_follow_leds_theme_and_mode(live):
    live.console.toggle_leds()
    live.console.toggle_theme()
    live.console.set_mode(True)
    subs = [r.sub for r in v.menu_rows(live.console)]
    assert subs[1:4] == ["Off", "Latte", "Simulator"]


@pytest.mark.parametrize(("known", "sub"), [(False, ""), (True, "0 available")])
def test_menu_counts_devices_only_once_a_list_arrived(rig, known, sub):
    rig.engine.known = known
    assert v.menu_rows(rig.console)[0].sub == sub


@pytest.mark.parametrize(
    ("device", "connecting", "sub"),
    [
        (m.Device("a", "A", "Speaker", True, True, True), True, "Connecting..."),
        (m.Device("a", "A", "Speaker", True, True, True), False, "Active"),
        (m.Device("a", "A", "Speaker", False, True, True), False, "Restricted"),
        (m.Device("a", "A", "Computer", False, False, True), False, "Computer"),
        (m.Device("a", "A", "TV", False, False, False), False, "TV \u00b7 no volume"),
    ],
)
def test_device_sub(device, connecting, sub):
    assert v.device_sub(device, connecting) == sub


def test_device_rows(live):
    live.console.hold(b.A)
    live.console.step(b.DOWN)
    rows = v.device_rows(live.console)
    assert [(r.icon, r.label, r.sub, r.selected, r.active, r.connecting, r.restricted) for r in rows] == [
        ("Speaker", "Bang & Olufsen", "Active", False, True, False, False),
        ("Computer", "MacBook", "Computer", True, False, False, False),
        ("TV", "Bedroom TV", "TV \u00b7 no volume", False, False, False, False),
        (v.LOCK, "Kitchen", "Restricted", False, False, False, True),
        ("Speaker", "Hall", "CastAudio", False, False, False, False),
    ]


def test_device_rows_mark_the_speaker_being_switched_to(live):
    live.console.hold(b.A)
    live.console.step(b.DOWN)
    live.console.click(b.B)
    rows = v.device_rows(live.console)
    assert [(r.sub, r.connecting) for r in rows[:2]] == [("Active", False), ("Connecting...", True)]


@pytest.mark.parametrize(
    ("block", "known", "text"),
    [
        pytest.param(None, False, v.LOOKING_TEXT, id="looking"),
        pytest.param(None, True, v.NO_DEVICES_TEXT, id="none-found"),
        pytest.param(set_status(m.AUTH_EXPIRED), True, c.CONN_TEXT[c.AUTH], id="auth"),
        pytest.param(set_status(m.UNPROVISIONED), False, c.CONN_TEXT[c.SETUP], id="setup"),
        pytest.param(set_status(m.OFFLINE), False, v.LOOKING_TEXT, id="wifi"),
    ],
)
def test_empty_device_list_card(rig, block, known, text):
    rig.engine.known = known
    if block is not None:
        block(rig)
    assert v.devices_empty(rig.console) == text


def test_no_empty_card_while_devices_are_listed(live):
    assert v.devices_empty(live.console) is None


@pytest.mark.parametrize(
    ("screen", "simulated", "badge"),
    [
        (c.DEVICES, False, "5 available"),
        (c.DIAG, False, "Live"),
        (c.DIAG, True, "Simulator"),
        (c.MENU, False, ""),
        (c.COFFEE, False, ""),
        (c.NOW, False, ""),
    ],
)
def test_list_badge(live, screen, simulated, badge):
    live.console.set_mode(simulated)
    live.poll()
    live.console.open(screen)
    assert v.list_badge(live.console) == badge


def test_device_badge_is_blank_until_a_list_arrived(rig):
    rig.console.open(c.DEVICES)
    assert v.list_badge(rig.console) == ""


# -- diagnostics


@pytest.mark.parametrize(
    ("configured", "up", "ever_failed", "rssi", "text"),
    [
        (True, True, False, -58, "-58 dBm \u00b7 Excellent"),
        (True, True, False, -65, "-65 dBm \u00b7 Good"),
        (True, True, False, -75, "-75 dBm \u00b7 Fair"),
        (True, True, False, -90, "-90 dBm \u00b7 Weak"),
        (True, True, False, None, "Connected"),
        (False, False, True, None, "Not configured"),
        (True, False, True, None, "Disconnected"),
        (True, False, False, None, "Connecting..."),
    ],
)
def test_wifi_text(rig, configured, up, ever_failed, rssi, text):
    wifi = rig.link.wifi
    wifi.is_configured, wifi.up, wifi.ever_failed, wifi.rssi_value = configured, up, ever_failed, rssi
    rig.tick()
    assert v.wifi_text(rig.console) == text


@pytest.mark.parametrize(
    ("percent", "usb", "text"),
    [(None, False, "-"), (87, True, "87% \u00b7 charging (USB)"), (40, False, "40% \u00b7 on battery")],
)
def test_battery_text(rig, percent, usb, text):
    rig.console.set_battery(percent, usb)
    assert v.battery_text(rig.console) == text


@pytest.mark.parametrize(
    ("synced_ms", "trusted", "text"),
    [(1000, True, "NTP, 15s ago"), (None, True, "RTC, waiting for NTP"), (None, False, "waiting for NTP")],
)
def test_clock_sync_text(rig, synced_ms, trusted, text):
    rig.link.timesync.synced_ms = synced_ms
    rig.link.timesync.trusted = trusted
    assert v.clock_sync_text(rig.console, 16000) == text


@pytest.mark.parametrize(
    ("status", "success_ago", "text"),
    [
        (None, None, "-"),
        (503, None, "HTTP 503"),
        (200, 2400, "HTTP 200 \u00b7 ok 2.4s ago"),
        (None, 2400, "ok 2.4s ago"),
    ],
)
def test_last_poll_text(rig, status, success_ago, text):
    rig.engine.dispatcher.last_status = status
    if success_ago is not None:
        rig.model.last_success_ms = rig.now() - success_ago
    assert v.last_poll_text(rig.console, rig.now()) == text


@pytest.mark.parametrize(
    ("state", "text"),
    [((e.STOPPED, 0), "stopped"), ((e.IN_FLIGHT, 0), "in flight"), ((e.WAITING, 1234), "1.2s")],
)
def test_next_poll_text(rig, state, text):
    rig.engine.poll_state = state
    assert v.next_poll_text(rig.console, rig.now()) == text


def test_pending_text_names_what_is_on_its_way(live):
    console = live.console
    assert v.pending_text(console) == "none"
    live.console.hold(b.A)
    live.console.selection[c.DEVICES] = 1
    live.console.click(b.B)
    assert v.pending_text(console) == "transfer to MacBook"
    console.back()
    console.step(b.UP)
    console.step_release()
    assert v.pending_text(console) == "volume 79%"
    console.click(b.C)
    assert v.pending_text(console) == "next \u00b7 sending"
    console.transport.accepted = True
    assert v.pending_text(console) == "next \u00b7 accepted"


@pytest.mark.parametrize(
    ("error", "text"),
    [(None, "none"), (("Wi-Fi join failed", 1000), "4s ago: Wi-Fi join failed")],
)
def test_last_error_text(rig, error, text):
    rig.engine.error = error
    assert v.last_error_text(rig.console, 5000) == text


@pytest.mark.parametrize(
    ("block", "status"),
    [
        pytest.param(None, "Connected", id="ok"),
        pytest.param(lose_clock, "Connecting...", id="connecting"),
        pytest.param(set_status(m.OFFLINE), "Wi-Fi unreachable", id="wifi"),
        pytest.param(set_status(m.SPOTIFY_UNAVAILABLE), "Spotify unavailable", id="spotify"),
        pytest.param(set_status(m.AUTH_EXPIRED), "Authorization expired", id="auth"),
        pytest.param(set_status(m.UNPROVISIONED), "Not set up", id="setup"),
        pytest.param(rate_limit, "Rate limited \u00b7 5s", id="rate"),
    ],
)
def test_diagnostics_status_row(live, block, status):
    if block is not None:
        block(live)
    rows = dict(v.diag_rows(live.console, live.now()))
    assert rows["Status"] == status


def test_diagnostics_rows(live):
    live.link.timesync.synced_ms = live.now() - 15000
    live.engine.dispatcher.last_status = 200
    live.engine.poll_state = (e.WAITING, 2400)
    rows = v.diag_rows(live.console, live.now())
    assert rows == [
        ("Mode", "Live"),
        ("Status", "Connected"),
        ("Wi-Fi", "-58 dBm \u00b7 Excellent"),
        ("Battery", "-"),
        ("Clock", "NTP, 15s ago"),
        ("Last poll", "HTTP 200 \u00b7 ok 0.0s ago"),
        ("Next poll", "2.4s"),
        ("Pending", "none"),
        ("Last error", "none"),
    ]
    live.console.set_mode(True)
    assert v.diag_rows(live.console, live.now())[0] == ("Mode", "Simulator - sends nothing")


@pytest.mark.parametrize(
    ("block", "banner"),
    [
        pytest.param(None, None, id="ok"),
        pytest.param(set_status(m.OFFLINE), None, id="wifi"),
        pytest.param(set_status(m.AUTH_EXPIRED), v.SETUP_BANNER, id="auth"),
        pytest.param(set_status(m.UNPROVISIONED), v.SETUP_BANNER, id="setup"),
        pytest.param(unconfigure, v.WIFI_BANNER, id="setup-no-wifi"),
    ],
)
def test_diagnostics_banner(live, block, banner):
    if block is not None:
        block(live)
    assert v.diag_banner(live.console) == banner


def test_log_lines_newest_first(rig):
    log = rig.engine.log
    rig.clock.t = 1000
    log.write(up.INFO, "Wi-Fi connected")
    rig.clock.t = 61000
    log.write(up.WARN, "Wi-Fi password rejected")
    assert v.log_lines(rig.console, 121000) == ["1m warn Wi-Fi password rejected", "2m info Wi-Fi connected"]


def test_log_lines_empty(rig):
    assert v.log_lines(rig.console, rig.now()) == []


# -- with the real simulator engine


def test_view_of_a_simulator_session():
    clock = Clock()
    log = up.Log(clock)
    link = e.Link(FakeWifi(), FakeSync(), log, lambda: 0)
    fs = MemFS()

    def make_engine(simulated):
        world = sim.SimWorld(clock())
        manager = tokens.TokenManager(sim.SIM_REFRESH_TOKEN)
        return e.Engine(sim.SimSender(world), manager, sim.SIM_CLIENT_ID, e.NullStore(), clock, lambda: 0, log, True)

    console = c.Console(link, make_engine, st.Store(fs, opener=fs.open), clock, lambda: NOW_FIELDS)
    console.set_mode(True)
    for _ in range(25):
        clock.advance(20)
        console.tick()
    assert console.conn == c.OK
    h = v.header(console)
    assert (h.out_name, h.clock_text, h.simulated) == ("Bang & Olufsen Speakers", "14:07", True)
    nv = v.now_view(console, clock())
    assert (nv.title, nv.artist, nv.chip, v.volume_readout(nv.volume)) == ("Pneuma", "Tool", "Now Playing", "74%")
    assert len(v.device_rows(console)) == len(sim.DEVICES)
    rows = dict(v.diag_rows(console, clock()))
    assert rows["Last poll"].startswith("HTTP 200 \u00b7 ok ")
    assert rows["Last error"] == "none"

"""Tests for loco.app: the RTC setter, the cover host check, ``build``'s
wiring of the real modules to (fake) hardware, and the per-frame ``App``."""

import json
import types

import pytest
from conftest import Clock, MemFS

from loco import app, lights, roots, sim
from loco import buttons as b
from loco import clock as ck
from loco import console as c
from loco import store as st

CLIENT_ID = "client-1234"
TOKEN = "refresh-AAAA"
ROTATED = "refresh-BBBB"
COVER = "https://i.scdn.co/image/cover-1"
YEAR_2026_UTC_S = 1767225600  # 2026-01-01 00:00:00 UTC, a Thursday


# -- fakes for what the badge provides


class FakeRtc:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def datetime(self, fields):
        if self.fail is not None:
            raise self.fail
        self.calls.append(("datetime", fields))


class FakeBoardRtc:
    def __init__(self):
        self.copies = 0

    def localtime_to_rtc(self):
        self.copies += 1


class FakeWlan:
    def __init__(self, up=True):
        self.up = up
        self.joins = []

    def isconnected(self):
        return self.up

    def status(self, what=None):
        return -55 if what == "rssi" else 3

    def active(self, on):
        pass

    def connect(self, ssid, password):
        self.joins.append((ssid, password))

    def disconnect(self):
        pass


def ntp_reply(utc_s):
    packet = bytearray(ck.NTP_PACKET_SIZE)
    packet[0] = 0x24  # version 4, server mode
    packet[1] = 1
    packet[40:44] = (utc_s + ck.NTP_DELTA).to_bytes(4, "big")
    return bytes(packet)


class FakeUdp:
    def __init__(self, reply=None):
        self.reply = reply
        self.sent = []
        self.closed = 0

    def send(self, host, port, packet):
        self.sent.append((host, port))

    def receive(self, size):
        reply, self.reply = self.reply, None
        return reply

    def close(self):
        self.closed += 1


def http(status, body=b"", reason="OK"):
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    head = "HTTP/1.1 %d %s\r\nContent-Length: %d\r\n\r\n" % (status, reason, len(body))
    return head.encode() + body


def player_body(cover=COVER):
    return {
        "is_playing": True,
        "progress_ms": 1000,
        "device": {"id": "d1", "name": "Kitchen", "type": "Speaker", "is_active": True, "volume_percent": 40},
        "item": {
            "type": "track",
            "name": "Clocks",
            "duration_ms": 300000,
            "artists": [{"name": "Coldplay"}],
            "album": {"images": [{"url": cover, "width": 300, "height": 300}]},
        },
    }


class FakeSpotify:
    """Answers each complete request sent over a fake TLS socket."""

    def __init__(self, cover=COVER, rotate=""):
        self.cover = cover
        self.rotate = rotate
        self.requests = []

    def answer(self, host, head, body):
        line = head.split(b"\r\n", 1)[0].decode()
        method, path = line.split(" ")[:2]
        path = path.split("?")[0]
        self.requests.append((host, method, path, body))
        if host == "accounts.spotify.com":
            token = {"access_token": "access-1", "token_type": "Bearer", "expires_in": 3600}
            if self.rotate:
                token["refresh_token"] = self.rotate
            return http(200, token)
        if path == "/v1/me/player":
            return http(200, player_body(self.cover))
        if path == "/v1/me/player/devices":
            return http(200, {"devices": [{"id": "d1", "name": "Kitchen", "type": "Speaker", "is_active": True}]})
        if host == "i.scdn.co":
            return http(200, b"\xff\xd8jpeg")
        return http(404)

    def hosts(self):
        return [host for host, _, _, _ in self.requests]

    def token_bodies(self):
        return [body.decode() for host, _, _, body in self.requests if host == "accounts.spotify.com"]


class FakeSock:
    def __init__(self, server, host):
        self.server = server
        self.host = host
        self.out = bytearray()
        self.inbox = bytearray()

    def write(self, data):
        self.out.extend(bytes(data))
        cut = self.out.find(b"\r\n\r\n")
        if cut >= 0:
            head = bytes(self.out[:cut])
            length = 0
            for line in head.split(b"\r\n")[1:]:
                name, _, value = line.partition(b":")
                if name.strip().lower() == b"content-length":
                    length = int(value)
            end = cut + 4 + length
            if len(self.out) >= end:
                body = bytes(self.out[cut + 4 : end])
                del self.out[:end]
                self.inbox.extend(self.server.answer(self.host, head, body))
        return len(data)

    def readinto(self, buf):
        if not self.inbox:
            return None
        count = min(len(buf), len(self.inbox))
        buf[:count] = self.inbox[:count]
        del self.inbox[:count]
        return count


class FakePlatform:
    def __init__(self, server):
        self.server = server
        self.secured = []
        self.closed = []

    def resolve(self, host, port):
        return (host, port)

    def connect(self, address):
        return ("pending", address)

    def connected(self, pending):
        return True

    def secure(self, pending, host, trusted_roots):
        self.secured.append((host, trusted_roots))
        return FakeSock(self.server, host)

    def close(self, sock):
        self.closed.append(sock.host)


class Decoder:
    def __init__(self):
        self.calls = []

    def __call__(self, data, width, height):
        self.calls.append((bytes(data), width, height))
        return ("image", width, height)


def secrets_module(**overrides):
    values = {
        "WIFI_SSID": "home",
        "WIFI_PASSWORD": "pw",
        "SPOTIFY_CLIENT_ID": CLIENT_ID,
        "SPOTIFY_REFRESH_TOKEN": TOKEN,
    }
    values.update(overrides)
    return types.SimpleNamespace(**{k: v for k, v in values.items() if v is not None})


def stored(theme=st.MACCHIATO, token="", bound_to=""):
    data = {"theme": theme, "token": token, "secret": st.fingerprint(bound_to) if bound_to else ""}
    return MemFS({st.PATH: json.dumps(data)}, dirs={"/state"})


class Badge:
    """``build`` with fakes for everything the badge provides."""

    def __init__(self, secrets=None, year=2026, fs=None, server=None, udp=None, set_clock=None, wlan=None):
        self.clock = Clock()
        self.fs = fs if fs is not None else MemFS()
        self.server = server if server is not None else FakeSpotify()
        self.platform = FakePlatform(self.server)
        self.udp = udp if udp is not None else FakeUdp()
        self.wlan = wlan if wlan is not None else FakeWlan()
        self.decode = Decoder()
        self.set_clock_calls = []
        self.console = app.build(
            secrets,
            self.clock,
            lambda: 0,
            lambda: (year, 1, 1, 12, 0, 0, 3, 1),
            set_clock if set_clock is not None else self.set_clock_calls.append,
            self.wlan,
            self.udp,
            self.platform,
            self.decode,
            self.fs,
            opener=self.fs.open,
        )

    def run(self, ms, step=20):
        for _ in range(ms // step):
            self.clock.advance(step)
            self.console.tick()


# -- clock_setter


def test_clock_setter_orders_fields_as_the_mcu_rtc_expects():
    rtc = FakeRtc()
    app.clock_setter(rtc)((2026, 3, 29, 14, 5, 9, 6))
    assert rtc.calls == [("datetime", (2026, 3, 29, 6, 14, 5, 9, 0))]


def test_clock_setter_copies_into_the_battery_backed_rtc_after_setting_the_mcu():
    rtc, board = FakeRtc(), FakeBoardRtc()
    app.clock_setter(rtc, board)((2026, 1, 1, 0, 0, 0, 3))
    assert rtc.calls and board.copies == 1


def test_clock_setter_leaves_the_battery_backed_rtc_alone_when_the_mcu_refuses():
    board = FakeBoardRtc()
    with pytest.raises(OSError):
        app.clock_setter(FakeRtc(fail=OSError(5)), board)((2026, 1, 1, 0, 0, 0, 3))
    assert board.copies == 0


# -- trusted_art_host


@pytest.mark.parametrize(
    ("host", "trusted"),
    [
        ("i.scdn.co", True),
        ("scdn.co", False),
        ("evil.i.scdn.co", False),
        ("i.scdn.co.evil.com", False),
        ("mosaic.scdn.co", False),
        ("api.spotify.com", False),
        ("", False),
    ],
)
def test_only_spotifys_image_cdn_is_trusted_for_covers(host, trusted):
    assert app.trusted_art_host(host) is trusted


# -- build


@pytest.mark.parametrize(
    "secrets",
    [
        pytest.param(None, id="no-secrets-module"),
        pytest.param(secrets_module(SPOTIFY_CLIENT_ID=None, SPOTIFY_REFRESH_TOKEN=None), id="no-spotify-keys"),
        pytest.param(secrets_module(SPOTIFY_REFRESH_TOKEN='bad "token"'), id="malformed-token"),
        pytest.param(secrets_module(WIFI_SSID=None), id="no-wifi"),
    ],
)
def test_badge_without_usable_secrets_boots_into_setup_without_touching_the_network(secrets):
    badge = Badge(secrets)
    badge.run(200)
    assert badge.console.conn == c.SETUP
    assert badge.platform.secured == []


def test_theme_is_restored_from_the_store_and_saved_back_to_flash():
    badge = Badge(None, fs=stored(theme=st.LATTE))
    assert badge.console.theme == st.LATTE

    badge.console.toggle_theme()

    assert json.loads(badge.fs.files[st.PATH])["theme"] == st.MACCHIATO


def test_live_session_refreshes_the_secrets_token_over_pinned_tls():
    badge = Badge(secrets_module())
    badge.run(200)

    assert badge.platform.secured[0] == ("accounts.spotify.com", roots.roots_for("accounts.spotify.com"))
    assert badge.platform.secured[0][1]
    body = badge.server.token_bodies()[0]
    assert "refresh_token=%s" % TOKEN in body
    assert "client_id=%s" % CLIENT_ID in body


@pytest.mark.parametrize(
    ("bound_to", "used"),
    [
        pytest.param(TOKEN, ROTATED, id="descends-from-secrets-token"),
        pytest.param("refresh-OLD", TOKEN, id="secrets-token-replaced"),
    ],
)
def test_live_session_starts_from_the_stored_rotated_token_only_if_it_descends_from_secrets(bound_to, used):
    badge = Badge(secrets_module(), fs=stored(token=ROTATED, bound_to=bound_to))
    badge.run(200)
    assert "refresh_token=%s&" % used in badge.server.token_bodies()[0]


def test_rotated_token_from_spotify_is_saved_bound_to_the_secrets_token():
    badge = Badge(secrets_module(), server=FakeSpotify(rotate=ROTATED))
    badge.run(200)

    saved = json.loads(badge.fs.files[st.PATH])
    assert saved["token"] == ROTATED
    assert saved["secret"] == st.fingerprint(TOKEN)


def test_live_session_reaches_spotify_and_decodes_the_cover_from_the_cdn():
    badge = Badge(secrets_module())
    badge.run(600)

    console = badge.console
    assert console.conn == c.OK
    assert console.shown_track().title == "Clocks"
    assert ("i.scdn.co", roots.roots_for("i.scdn.co")) in badge.platform.secured
    assert badge.decode.calls == [(b"\xff\xd8jpeg", 100, 100)]
    assert console.engine.artwork.current() == ("image", 100, 100)


def test_cover_from_an_untrusted_host_is_never_fetched():
    badge = Badge(secrets_module(), server=FakeSpotify(cover="https://evil.example/cover.jpg"))
    badge.run(600)

    assert badge.console.conn == c.OK
    assert "evil.example" not in badge.server.hosts()
    assert badge.decode.calls == []
    assert badge.console.engine.artwork.current() is None


def test_untrusted_rtc_holds_spotify_back_until_ntp_sets_the_clock():
    udp = FakeUdp()
    badge = Badge(secrets_module(), year=2024, udp=udp)
    badge.run(200)
    assert badge.console.conn == c.CONNECTING
    assert badge.platform.secured == []
    assert udp.sent

    udp.reply = ntp_reply(YEAR_2026_UTC_S)
    badge.run(200)

    assert badge.set_clock_calls
    assert badge.platform.secured


def test_ntp_time_reaches_both_rtcs_in_the_configured_zone():
    udp = FakeUdp(ntp_reply(YEAR_2026_UTC_S))
    rtc, board = FakeRtc(), FakeBoardRtc()
    badge = Badge(secrets_module(TIMEZONE=2), udp=udp, set_clock=app.clock_setter(rtc, board))
    badge.run(100)

    assert rtc.calls == [("datetime", (2026, 1, 1, 3, 2, 0, 0, 0))]
    assert board.copies == 1


def test_ntp_time_follows_the_configured_regions_daylight_saving():
    july_utc_s = YEAR_2026_UTC_S + 181 * 86400  # 2026-07-01, a Wednesday
    udp = FakeUdp(ntp_reply(july_utc_s))
    rtc = FakeRtc()
    Badge(secrets_module(TIMEZONE=1, REGION="EU"), udp=udp, set_clock=app.clock_setter(rtc)).run(100)
    assert rtc.calls == [("datetime", (2026, 7, 1, 2, 2, 0, 0, 0))]


def test_wifi_join_uses_the_secrets_credentials():
    wlan = FakeWlan(up=False)
    Badge(secrets_module(), wlan=wlan).run(100)
    assert wlan.joins == [("home", "pw")]


def test_simulator_mode_needs_neither_secrets_nor_network_and_live_mode_returns_to_setup():
    badge = Badge(None)
    badge.run(100)

    badge.console.set_mode(True)
    badge.run(1000)
    assert badge.console.simulated
    assert badge.console.conn == c.OK
    assert badge.console.shown_track() is not None
    assert badge.console.engine.tokens.refresh_token == sim.SIM_REFRESH_TOKEN

    badge.console.set_mode(False)
    badge.run(100)
    assert badge.console.conn == c.SETUP
    assert badge.platform.secured == []


def test_each_live_session_gets_fresh_connections():
    badge = Badge(secrets_module())
    badge.run(600)
    opened = len(badge.platform.secured)

    badge.console.set_mode(True)
    assert sorted(badge.platform.closed) == ["accounts.spotify.com", "api.spotify.com", "i.scdn.co"]
    badge.console.set_mode(False)
    badge.run(600)

    assert len(badge.platform.secured) > opened
    assert badge.platform.secured[opened][0] == "accounts.spotify.com"


# -- App


class RecordingConsole:
    """Records what App does to the console, in order."""

    # The case lights stay dark without asking about playback.
    leds = False

    def __init__(self, events, screen=c.NOW):
        self.events = events
        self.screen = screen

    def screen_id(self):
        return self.screen

    def has_hold(self, key):
        return True

    def hold(self, key):
        self.events.append(("hold", key))

    def click(self, key):
        self.events.append(("click", key))

    def step(self, button):
        self.events.append(("step", button))

    def step_release(self):
        self.events.append(("step_release",))

    def set_battery(self, percent, usb):
        self.events.append(("battery", percent, usb))

    def tick(self):
        self.events.append(("tick",))

    def stop(self):
        self.events.append(("stop",))


class RecordingRenderer:
    def __init__(self, events):
        self.events = events

    def render(self, console, now, held):
        self.events.append(("render", now, frozenset(held)))


class FakeBadge:
    def __init__(self, events=None):
        self.down = set()
        self.level = 80
        self.usb = False
        self.reads = 0
        self.events = events if events is not None else []

    def caselights(self, level):
        self.events.append(("lights", level))

    def held(self, pin):
        return pin in self.down

    def battery_level(self):
        self.reads += 1
        return self.level

    def usb_connected(self):
        return self.usb


PINS = ((10, b.A), (11, b.B), (12, b.C), (13, b.UP), (14, b.DOWN))


@pytest.fixture
def frame():
    events = []
    clock = Clock()
    badge = FakeBadge(events)
    tufty = app.App(RecordingConsole(events), RecordingRenderer(events), badge, PINS, clock)
    return types.SimpleNamespace(events=events, clock=clock, badge=badge, app=tufty)


def test_each_frame_reads_buttons_then_ticks_the_console_then_lights_and_draws(frame):
    frame.badge.down = {13}
    frame.app.update()
    assert frame.events == [
        ("battery", 80, False),
        ("step", b.UP),
        ("tick",),
        ("lights", 0.0),
        ("render", 1000, frozenset({b.UP})),
    ]


def test_battery_is_read_on_the_first_frame_and_then_every_five_seconds(frame):
    reads = []
    for at in (0, 100, app.BATTERY_EVERY_MS - 1, app.BATTERY_EVERY_MS, 2 * app.BATTERY_EVERY_MS - 1):
        frame.clock.t = 1000 + at
        frame.app.update()
        reads.append(frame.badge.reads)
    assert reads == [1, 1, 1, 2, 2]


def test_battery_reading_reports_level_and_usb_power(frame):
    frame.app.update()
    frame.badge.level, frame.badge.usb = 55, True
    frame.clock.advance(app.BATTERY_EVERY_MS)
    frame.app.update()
    batteries = [e for e in frame.events if e[0] == "battery"]
    assert batteries == [("battery", 80, False), ("battery", 55, True)]


def test_held_pins_reach_the_keypad_by_button_name(frame):
    frame.badge.down = {11}
    frame.app.update()
    frame.clock.advance(b.HOLD_MS)
    frame.app.update()
    frame.badge.down = {12, 99}
    frame.clock.advance(20)
    frame.app.update()
    frame.badge.down = set()
    frame.clock.advance(20)
    frame.app.update()

    keys = [e for e in frame.events if e[0] in ("hold", "click")]
    assert keys == [("hold", b.B), ("click", b.C)]
    assert ("render", frame.clock.t - 20, frozenset({b.C})) in frame.events


def test_stop_puts_the_lights_out_then_stops_the_console(frame):
    frame.app.stop()
    assert frame.events == [("lights", 0.0), ("stop",)]


def test_holding_a_on_a_built_badge_opens_the_speakers_screen():
    built = Badge(None)
    badge = FakeBadge()
    events = []
    tufty = app.App(built.console, RecordingRenderer(events), badge, PINS, built.clock)
    tufty.update()

    badge.down = {10}
    for _ in range(b.HOLD_MS // 20 + 2):
        built.clock.advance(20)
        tufty.update()

    assert built.console.screen_id() == c.DEVICES


def test_case_lights_follow_the_simulators_playback_and_the_menu_switch():
    built = Badge(None)
    built.console.set_mode(True)
    badge = FakeBadge()
    tufty = app.App(built.console, RecordingRenderer([]), badge, PINS, built.clock)

    def run(ms):
        start = len(badge.events)
        for _ in range(ms // 20):
            built.clock.advance(20)
            tufty.update()
        return [level for _, level in badge.events[start:]]

    assert run(1000)[-1] == 1.0
    built.console.click(b.B)
    breath = run(lights.PULSE_MS + 2000)
    assert not built.console.is_playing()
    assert 0.9 < breath[0] < 1.0
    assert min(breath) < 0.01
    assert breath[-1] > 0.5

    built.console.hold(b.B)
    built.console.step(b.DOWN)
    built.console.click(b.B)
    assert run(1000) == [0.0]
    assert not built.console.leds


def test_stop_closes_live_connections_and_the_ntp_socket():
    udp = FakeUdp()
    badge = Badge(secrets_module(), udp=udp)
    badge.run(600)
    tufty = app.App(badge.console, RecordingRenderer([]), FakeBadge(), PINS, badge.clock)

    tufty.stop()

    assert set(badge.platform.closed) >= {"accounts.spotify.com", "api.spotify.com"}
    assert udp.closed >= 1

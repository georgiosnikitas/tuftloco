"""Tests for loco.engine: the Wi-Fi/clock link and one Spotify session,
driven end to end through the simulator's pretend Spotify."""

import pytest
from conftest import Clock

from loco import engine, sim, tokens, wlan
from loco import model as m
from loco import upstream as up
from loco.http import Response

STEP_MS = 10
COVER = "https://i.scdn.co/image/cover-%d"


# -- fakes


class FakeWifi:
    def __init__(self, last_error="", linked=False):
        self.last_error = last_error
        self.up = linked
        self.events = []
        self.ticks = []

    def tick(self, now_ms, random):
        self.ticks.append((now_ms, random))
        return self.events.pop(0) if self.events else None

    def linked(self):
        return self.up


class FakeTimeSync:
    def __init__(self, trusted=False):
        self.trusted = trusted
        self.last_error = ""
        self.set_clock = False
        self.ticks = []
        self.stopped = False

    def tick(self, now_ms, linked, random):
        self.ticks.append((now_ms, linked, random))
        return self.set_clock

    def stop(self):
        self.stopped = True


class FakeLink:
    def __init__(self, ready=True):
        self.up = ready

    def ready(self):
        return self.up


class FakeArtwork:
    def __init__(self):
        self.wanted = []
        self.ticks = []

    def want(self, url):
        self.wanted.append(url)

    def tick(self, now_ms):
        self.ticks.append(now_ms)


class CoverWorld(sim.SimWorld):
    """The simulator's world with album covers, like the live API."""

    def player_json(self, now_ms):
        body = super().player_json(now_ms)
        if body is not None:
            body["item"]["album"]["images"] = [{"url": COVER % self.track, "width": 300, "height": 300}]
        return body


class ScriptedSender(sim.SimSender):
    """The simulator's sender, with scripted answers for chosen paths and
    a record of what the engine asked of it."""

    def __init__(self, world):
        super().__init__(world)
        self.scripted = []
        self.closed = []
        self.error = None

    def script(self, path, status, body=b"", headers=None):
        response = Response()
        response.status = status
        response.body = body
        response.headers = dict(headers or {})
        self.scripted.append((path, response))

    def answer(self, request, now_ms):
        for i, (path, response) in enumerate(self.scripted):
            if request.path.startswith(path):
                del self.scripted[i]
                return response
        return super().answer(request, now_ms)

    def close_all(self, reason="closed"):
        self.closed.append(reason)
        super().close_all(reason)

    def last_error(self):
        return self.error


# -- helpers


def run_for(eng, clock, ms):
    end = clock.t + ms
    while clock.t < end:
        eng.tick()
        clock.advance(STEP_MS)
    eng.tick()


def simulated(clock, world=None):
    world = world or sim.SimWorld(clock())
    sender = ScriptedSender(world)
    eng = engine.Engine(
        sender,
        tokens.TokenManager(sim.SIM_REFRESH_TOKEN),
        sim.SIM_CLIENT_ID,
        engine.NullStore(),
        clock,
        lambda: 0,
        up.Log(clock),
        True,
    )
    return eng, world


def live(clock, link=None, artwork=None):
    world = CoverWorld(clock())
    sender = ScriptedSender(world)
    eng = engine.Engine(
        sender,
        tokens.TokenManager("AQ-refresh-token"),
        "client-id",
        engine.NullStore(),
        clock,
        lambda: 0,
        up.Log(clock),
        False,
        link,
        artwork,
    )
    return eng, world


def poll_in_flight(eng, clock):
    while eng.next_poll(clock())[0] != engine.IN_FLIGHT:
        clock.advance(STEP_MS)
        eng.tick()


@pytest.fixture
def clock():
    return Clock(1000)


@pytest.fixture
def playing(clock):
    eng, world = simulated(clock)
    run_for(eng, clock, 200)
    assert eng.model.status == m.PLAYING
    return eng, world


# -- Link


def test_link_logs_a_wifi_error_present_at_start():
    log = up.Log(Clock())
    engine.Link(FakeWifi("WIFI_SSID is missing from secrets.py"), FakeTimeSync(), log, lambda: 0)
    assert [(level, text) for _, level, text in log.entries] == [(up.ERROR, "WIFI_SSID is missing from secrets.py")]


def test_link_starts_quietly_without_a_wifi_error():
    log = up.Log(Clock())
    engine.Link(FakeWifi(), FakeTimeSync(), log, lambda: 0)
    assert log.entries == []


def test_link_tick_drives_wifi_then_the_clock_with_fresh_jitter():
    wifi, timesync = FakeWifi(linked=True), FakeTimeSync()
    jitter = iter([11, 22])
    link = engine.Link(wifi, timesync, up.Log(Clock()), lambda: next(jitter))
    link.tick(1234)
    assert wifi.ticks == [(1234, 11)]
    assert timesync.ticks == [(1234, True, 22)]


@pytest.mark.parametrize("event", [wlan.UP, wlan.DOWN, None])
def test_link_tick_reports_the_wifi_event(event):
    wifi = FakeWifi()
    wifi.events = [event]
    link = engine.Link(wifi, FakeTimeSync(), up.Log(Clock()), lambda: 0)
    assert link.tick(0) == event


def test_link_logs_wifi_connecting():
    wifi = FakeWifi()
    log = up.Log(Clock())
    link = engine.Link(wifi, FakeTimeSync(), log, lambda: 0)
    wifi.events = [wlan.UP]
    link.tick(0)
    link.tick(10)
    assert [(level, text) for _, level, text in log.entries] == [(up.INFO, "Wi-Fi connected")]


def test_link_logs_each_new_wifi_error_once():
    wifi = FakeWifi()
    log = up.Log(Clock())
    link = engine.Link(wifi, FakeTimeSync(), log, lambda: 0)
    for error in ["Wi-Fi link lost", "Wi-Fi link lost", "", "", "Wi-Fi link lost", "wrong password"]:
        wifi.last_error = error
        link.tick(0)
    assert [(level, text) for _, level, text in log.entries] == [
        (up.WARN, "Wi-Fi link lost"),
        (up.WARN, "Wi-Fi link lost"),
        (up.WARN, "wrong password"),
    ]


def test_link_does_not_log_the_start_error_again():
    log = up.Log(Clock())
    link = engine.Link(FakeWifi("no SSID"), FakeTimeSync(), log, lambda: 0)
    link.tick(0)
    assert len(log.entries) == 1


def test_link_logs_the_clock_being_set():
    timesync = FakeTimeSync()
    log = up.Log(Clock())
    link = engine.Link(FakeWifi(linked=True), timesync, log, lambda: 0)
    link.tick(0)
    timesync.set_clock = True
    link.tick(10)
    assert [(level, text) for _, level, text in log.entries] == [(up.INFO, "clock set from NTP")]


def test_link_logs_each_new_time_error_once():
    timesync = FakeTimeSync()
    log = up.Log(Clock())
    link = engine.Link(FakeWifi(), timesync, log, lambda: 0)
    for error in ["NTP timeout", "NTP timeout", "", "NTP bad reply"]:
        timesync.last_error = error
        link.tick(0)
    assert [(level, text) for _, level, text in log.entries] == [
        (up.WARN, "NTP timeout"),
        (up.WARN, "NTP bad reply"),
    ]


@pytest.mark.parametrize(
    ("linked", "trusted", "ready"),
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
def test_link_is_ready_with_wifi_and_a_trusted_clock(linked, trusted, ready):
    link = engine.Link(FakeWifi(linked=linked), FakeTimeSync(trusted), up.Log(Clock()), lambda: 0)
    assert bool(link.ready()) is ready


def test_link_stop_stops_time_sync():
    timesync = FakeTimeSync()
    engine.Link(FakeWifi(), timesync, up.Log(Clock()), lambda: 0).stop()
    assert timesync.stopped


# -- boot


@pytest.mark.parametrize(
    ("refresh_token", "client_id", "expired", "status"),
    [
        ("AQ-refresh", "client-id", False, m.STARTING),
        ("", "client-id", False, m.UNPROVISIONED),
        ("AQ-refresh", "", False, m.UNPROVISIONED),
        ("", "", False, m.UNPROVISIONED),
        ("", "client-id", True, m.AUTH_EXPIRED),
    ],
)
def test_boot_status(clock, refresh_token, client_id, expired, status):
    manager = tokens.TokenManager(refresh_token)
    manager.auth_expired = expired
    eng = engine.Engine(
        sim.SimSender(sim.SimWorld(0)), manager, client_id, engine.NullStore(), clock, lambda: 0, up.Log(clock), True
    )
    assert eng.model.status == status
    assert eng.playback() == status


def test_an_unprovisioned_engine_sends_nothing_and_refuses_commands(clock):
    sender = ScriptedSender(sim.SimWorld(0))
    eng = engine.Engine(
        sender, tokens.TokenManager(""), "client-id", engine.NullStore(), clock, lambda: 0, up.Log(clock), True
    )
    run_for(eng, clock, 500)
    assert sender.pending == []
    assert eng.next_poll(clock()) == (engine.STOPPED, 0)
    assert eng.transport(m.PLAY) == (0, m.ERR_UNPROVISIONED)


# -- the simulated session


def test_the_simulator_starts_playing(clock):
    eng, _ = simulated(clock)
    eng.tick()
    assert eng.model.status == m.STARTING
    assert eng.devices_known() is False
    run_for(eng, clock, 200)
    model = eng.model
    assert model.status == m.PLAYING
    assert (model.track.title, model.track.artist) == ("Pneuma", "Tool")
    assert m.active_device(model).id == "bo"
    assert model.volume.key() == (True, 74)
    assert [d.id for d in model.devices] == [seed[0] for seed in sim.DEVICES]
    assert eng.devices_known() is True
    assert eng.log.latest(up.INFO)[2] == "token renewed"


def test_commands_are_refused_until_the_first_answer(clock):
    eng, _ = simulated(clock)
    eng.tick()
    assert eng.transport(m.PAUSE) == (0, m.ERR_STARTING)
    assert eng.set_volume(50) == (0, m.ERR_STARTING)
    assert eng.transfer("bo") == (0, m.ERR_STARTING)
    assert eng.pending() is None


def test_pause_is_sent_and_then_shown(playing, clock):
    eng, world = playing
    command_id, error = eng.transport(m.PAUSE)
    assert error is None
    assert eng.command_state(command_id, m.PAUSE) == (m.QUEUED, None)
    assert eng.pending().id == command_id
    run_for(eng, clock, 3000)
    assert eng.command_state(command_id, m.PAUSE) == (m.DONE, None)
    assert world.playing is False
    assert eng.model.status == m.PAUSED
    assert eng.pending() is None


def test_next_moves_to_the_following_track(playing, clock):
    eng, _ = playing
    command_id, _ = eng.transport(m.NEXT)
    run_for(eng, clock, 3000)
    assert eng.command_state(command_id, m.NEXT) == (m.DONE, None)
    assert eng.model.track.title == "Teardrop"
    assert eng.model.progress_ms < 3500


def test_previous_late_in_a_track_restarts_it(playing, clock):
    eng, _ = playing
    command_id, _ = eng.transport(m.PREV)
    run_for(eng, clock, 3000)
    assert eng.command_state(command_id, m.PREV) == (m.DONE, None)
    assert eng.model.track.title == "Pneuma"
    assert eng.model.progress_ms < 3500


def test_the_latest_of_rapid_presses_wins(playing, clock):
    eng, world = playing
    first, _ = eng.transport(m.NEXT)
    second, _ = eng.transport(m.NEXT)
    run_for(eng, clock, 3000)
    assert eng.command_state(first, m.NEXT) == (m.SUPERSEDED, None)
    assert eng.command_state(second, m.NEXT) == (m.DONE, None)
    assert world.track == 1


def test_volume_is_sent_and_then_shown(playing, clock):
    eng, world = playing
    command_id, error = eng.set_volume(30)
    assert error is None
    run_for(eng, clock, 3000)
    assert eng.command_state(command_id, m.VOLUME) == (m.DONE, None)
    assert world.find("bo").volume == 30
    assert eng.model.volume.key() == (True, 30)


@pytest.mark.parametrize("percent", [-1, 101, 255])
def test_volume_out_of_range_is_refused(playing, percent):
    eng, _ = playing
    assert eng.set_volume(percent) == (0, m.BAD_REQUEST)
    assert eng.pending() is None


def test_transfer_moves_playback_to_another_device(playing, clock):
    eng, _ = playing
    command_id, error = eng.transfer("sonos")
    assert error is None
    run_for(eng, clock, 3000)
    assert eng.command_state(command_id, m.DEVICE) == (m.DONE, None)
    assert m.active_device(eng.model).id == "sonos"
    assert eng.model.volume.key() == (True, 40)


@pytest.mark.parametrize(
    ("device_id", "error"), [("nowhere", m.ERR_NO_ACTIVE_DEVICE), ("kitchen", m.ERR_RESTRICTED_DEVICE)]
)
def test_transfer_to_an_unusable_device_is_refused(playing, device_id, error):
    eng, _ = playing
    assert eng.transfer(device_id) == (0, error)


def test_volume_is_refused_on_a_device_without_volume_control(playing, clock):
    eng, _ = playing
    eng.transfer("tv")
    run_for(eng, clock, 3000)
    assert m.active_device(eng.model).id == "tv"
    assert eng.set_volume(50) == (0, m.ERR_VOLUME_UNSUPPORTED)


def test_transport_is_refused_on_a_restricted_device(playing, clock):
    eng, world = playing
    world.active_id = "kitchen"
    run_for(eng, clock, 3000)
    assert eng.transport(m.NEXT) == (0, m.ERR_RESTRICTED_DEVICE)


def test_with_nothing_playing_anywhere_only_a_transfer_is_accepted(playing, clock):
    eng, world = playing
    world.active_id = ""
    run_for(eng, clock, 3000)
    # Spotify answers 204 when no device is active.
    assert eng.model.status == m.IDLE
    assert eng.transport(m.PLAY) == (0, m.ERR_NO_ACTIVE_DEVICE)
    command_id, error = eng.transfer("mbp")
    assert error is None
    run_for(eng, clock, 3000)
    assert eng.command_state(command_id, m.DEVICE) == (m.DONE, None)
    assert eng.model.status == m.PLAYING


def test_spotify_refusing_a_command_fails_it(playing, clock):
    eng, _ = playing
    command_id, error = eng.transport(m.PLAY)
    assert error is None
    run_for(eng, clock, 100)
    assert eng.command_state(command_id, m.PLAY) == (m.FAILED, m.ERR_UPSTREAM_REJECTED)
    assert eng.last_error()[0] == "play command failed: HTTP 403"
    assert eng.model.status == m.PLAYING


def test_pending_shows_the_command_on_the_wire(playing, clock):
    eng, _ = playing
    command_id, _ = eng.transport(m.PAUSE)
    eng.tick()
    assert eng.commands.in_flight() is not None
    assert eng.pending().id == command_id


def test_sync_fetches_changes_made_elsewhere_without_waiting(playing, clock):
    eng, world = playing
    run_for(eng, clock, 3000)
    world.find("mbp").name = "Renamed MacBook"
    eng.sync()
    run_for(eng, clock, 100)
    assert m.find_device(eng.model, "mbp").name == "Renamed MacBook"


def test_without_sync_device_changes_wait_for_the_device_cadence(playing, clock):
    eng, world = playing
    run_for(eng, clock, 3000)
    world.find("mbp").name = "Renamed MacBook"
    run_for(eng, clock, 100)
    assert m.find_device(eng.model, "mbp").name == "MacBook Pro M4"


def test_progress_follows_the_simulated_clock(playing, clock):
    eng, _ = playing
    before = eng.model.progress_ms
    run_for(eng, clock, 5000)
    assert 4000 <= eng.model.progress_ms - before <= 5100


# -- diagnostics


def test_next_poll_follows_the_poll_cycle(clock):
    eng, _ = simulated(clock)
    eng.tick()
    assert eng.next_poll(clock()) == (engine.WAITING, 0)
    poll_in_flight(eng, clock)
    assert eng.next_poll(clock()) == (engine.IN_FLIGHT, 0)
    while eng.next_poll(clock())[0] == engine.IN_FLIGHT:
        clock.advance(STEP_MS)
        eng.tick()
    assert eng.next_poll(clock()) == (engine.WAITING, 2500)
    assert eng.next_poll(clock() + 1000) == (engine.WAITING, 1500)
    assert eng.next_poll(clock() + 9000) == (engine.WAITING, 0)


def test_a_rate_limit_shows_above_the_playback_state(playing, clock):
    eng, _ = playing
    eng.sender.script("/v1/me/player?", 429, b"", {"retry-after": "30"})
    run_for(eng, clock, 3000)
    assert eng.model.status == m.RATE_LIMITED
    assert eng.playback() == m.PLAYING
    state, wait_ms = eng.next_poll(clock())
    assert state == engine.WAITING
    assert 27000 <= wait_ms <= 30000
    assert eng.last_error()[0] == "playback poll rate limited for 30 s"
    assert eng.transport(m.PAUSE) == (0, m.ERR_RATE_LIMITED)
    run_for(eng, clock, 30000)
    assert eng.model.status == m.PLAYING


def test_a_spotify_outage_shows_above_the_playback_state(playing, clock):
    eng, _ = playing
    eng.sender.script("/v1/me/player?", 503)
    run_for(eng, clock, 3000)
    assert eng.model.status == m.SPOTIFY_UNAVAILABLE
    assert eng.playback() == m.PLAYING
    assert eng.last_error()[0] == "playback poll failed: HTTP 503"
    run_for(eng, clock, 3000)
    assert eng.model.status == m.PLAYING


def test_a_revoked_refresh_token_stops_the_session(clock):
    eng, _ = simulated(clock)
    eng.sender.script("/api/token", 400, b'{"error":"invalid_grant"}')
    run_for(eng, clock, 500)
    assert eng.model.status == m.AUTH_EXPIRED
    assert eng.next_poll(clock()) == (engine.STOPPED, 0)
    assert eng.last_error()[0] == "authorization expired; run tools/auth_helper.py"
    assert eng.sender.pending == []


def test_last_error_is_none_while_all_is_well(playing):
    eng, _ = playing
    assert eng.last_error() is None


def test_last_error_skips_newer_info_entries(playing, clock):
    eng, _ = playing
    eng.log.write(up.WARN, "older warning")
    clock.advance(500)
    eng.log.write(up.INFO, "token renewed")
    assert eng.last_error() == ("older warning", clock() - 500)


@pytest.mark.parametrize(("offset_ms", "sender_wins"), [(1, True), (0, True), (-1, False)])
def test_last_error_prefers_the_newer_of_log_and_sender(playing, clock, offset_ms, sender_wins):
    eng, _ = playing
    eng.log.write(up.ERROR, "logged")
    eng.sender.error = ("TLS handshake failed", clock() + offset_ms)
    expected = eng.sender.error if sender_wins else ("logged", clock())
    assert eng.last_error() == expected


def test_last_error_reports_a_sender_error_alone(playing, clock):
    eng, _ = playing
    eng.sender.error = ("DNS lookup failed", clock())
    assert eng.last_error() == ("DNS lookup failed", clock())


def test_the_simulator_store_accepts_a_rotated_refresh_token(playing, clock):
    eng, _ = playing
    eng.tokens.persist_due = True
    eng.tick()
    assert eng.tokens.persist_due is False
    assert eng.log.latest()[1:] == (up.INFO, "refresh token saved")


# -- stopping


def test_stop_drops_requests_in_flight_and_ends_the_session(playing, clock):
    eng, world = playing
    poll_in_flight(eng, clock)
    eng.transport(m.NEXT)
    eng.stop()
    assert eng.sender.closed == ["stopped"]
    assert eng.sender.pending == []
    run_for(eng, clock, 5000)
    assert eng.sender.pending == []
    assert world.track == 0


def test_stopping_logs_nothing_for_the_next_engine_to_report(playing, clock):
    eng, _ = playing
    poll_in_flight(eng, clock)
    entries = list(eng.log.entries)
    eng.stop()
    assert eng.log.entries == entries
    assert eng.last_error() is None


# -- live mode


def test_live_mode_sends_nothing_until_the_link_is_ready(clock):
    link = FakeLink(ready=False)
    eng, _ = live(clock, link)
    run_for(eng, clock, 500)
    assert eng.sender.trusted is False
    assert eng.sender.pending == []
    assert eng.next_poll(clock()) == (engine.STOPPED, 0)
    link.up = True
    run_for(eng, clock, 200)
    assert eng.sender.trusted is True
    assert eng.model.status == m.PLAYING


def test_live_mode_without_a_link_is_never_ready(clock):
    eng, _ = live(clock, link=None)
    run_for(eng, clock, 500)
    assert eng.ready() is False
    assert eng.sender.pending == []
    assert eng.model.status == m.STARTING


def test_losing_wifi_drops_connections_and_shows_offline(clock):
    eng, _ = live(clock, FakeLink())
    run_for(eng, clock, 200)
    poll_in_flight(eng, clock)
    eng.tick(wlan.DOWN)
    assert eng.sender.closed == ["Wi-Fi link lost"]
    assert eng.sender.pending == []
    assert eng.model.status == m.OFFLINE
    assert eng.playback() == m.PLAYING
    run_for(eng, clock, 3000)
    assert eng.model.status == m.PLAYING


def test_the_simulator_ignores_wifi_going_down(playing, clock):
    eng, _ = playing
    poll_in_flight(eng, clock)
    eng.tick(wlan.DOWN)
    assert eng.sender.closed == []
    assert len(eng.sender.pending) == 1
    assert eng.model.status == m.PLAYING


def test_live_mode_fetches_the_playing_tracks_cover(clock):
    artwork = FakeArtwork()
    eng, _ = live(clock, FakeLink(), artwork)
    eng.tick()
    assert artwork.wanted == [""]
    run_for(eng, clock, 200)
    assert artwork.wanted[-1] == COVER % 0
    assert artwork.ticks[-1] == clock()
    eng.transport(m.NEXT)
    run_for(eng, clock, 3000)
    assert artwork.wanted[-1] == COVER % 1


def test_live_mode_wants_no_cover_without_a_track(clock):
    artwork = FakeArtwork()
    eng, world = live(clock, FakeLink(), artwork)
    run_for(eng, clock, 200)
    world.active_id = ""
    run_for(eng, clock, 3000)
    assert eng.model.track is None
    assert artwork.wanted[-1] == ""


def test_covers_are_not_fetched_while_the_link_is_down(clock):
    link = FakeLink()
    artwork = FakeArtwork()
    eng, _ = live(clock, link, artwork)
    run_for(eng, clock, 200)
    link.up = False
    ticks = len(artwork.ticks)
    run_for(eng, clock, 500)
    assert len(artwork.ticks) == ticks
    assert artwork.wanted[-1] == COVER % 0

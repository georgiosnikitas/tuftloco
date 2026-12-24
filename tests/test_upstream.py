import json

import pytest
from conftest import Clock

from loco import http, net
from loco import model as m
from loco import upstream as up
from loco.commands import SEND_DEADLINE_MS, CommandQueue
from loco.poller import Poller
from loco.scheduler import Scheduler
from loco.tokens import TokenManager

REFRESH_TOKEN = "AQ-refresh"
CLIENT_ID = "client123"
PLAYER_PATH = "/v1/me/player?market=from_token&additional_types=track"
DEVICES_PATH = "/v1/me/player/devices"

KITCHEN = {"id": "d1", "name": "Kitchen", "type": "Speaker", "is_active": True, "supports_volume": True}
PHONE = {"id": "d2", "name": "Phone", "type": "Smartphone"}
PLAYER = {
    "is_playing": True,
    "progress_ms": 1000,
    "item": {"type": "track", "name": "Song", "duration_ms": 200000, "artists": [{"name": "Band"}]},
    "device": dict(KITCHEN, volume_percent=40),
}


def grant(access="tok1", refresh=None):
    body = {"access_token": access, "token_type": "Bearer", "expires_in": 3600}
    if refresh is not None:
        body["refresh_token"] = refresh
    return json.dumps(body).encode()


INVALID_GRANT = b'{"error":"invalid_grant","error_description":"Refresh token revoked"}'


class FakeSender:
    def __init__(self):
        self.results = []
        self.sent = []

    def send(self, request, listener, max_body, now):
        self.sent.append((request, max_body, now))
        return self.results.pop(0) if self.results else net.ACCEPTED


class FakeStore:
    def __init__(self):
        self.results = []
        self.saved = []

    def save_refresh_token(self, token):
        self.saved.append(token)
        return self.results.pop(0) if self.results else True


class Rig:
    """A dispatcher wired to the real scheduler, tokens, poller and queue."""

    def __init__(self, client_id=CLIENT_ID):
        self.clock = Clock()
        self.log = up.Log(self.clock)
        self.tokens = TokenManager(REFRESH_TOKEN)
        self.model = m.Model()
        self.poller = Poller(self.model, m.STARTING)
        self.commands = CommandQueue()
        self.sender = FakeSender()
        self.store = FakeStore()
        self.dispatcher = up.Dispatcher(
            self.sender,
            Scheduler(self.tokens),
            self.tokens,
            self.poller,
            self.commands,
            self.store,
            client_id,
            self.clock,
            lambda: 0,
            self.log,
        )

    def tick(self, ready=True):
        self.poller.state_read(self.clock())
        self.dispatcher.poll(ready)

    def sends(self):
        return len(self.sender.sent)

    def last(self):
        return self.sender.sent[-1][0]

    def respond(self, status, body=b"", headers=None):
        response = http.Response()
        response.version = "HTTP/1.1"
        response.status = status
        response.headers = headers or {}
        response.body = body
        self.dispatcher.on_response(response)

    def respond_json(self, status, obj):
        self.respond(status, json.dumps(obj).encode())

    def fail(self, failure):
        self.dispatcher.on_failure(failure)

    def texts(self):
        return [text for _, _, text in self.log.entries]

    def authorize(self, access="tok1", refresh=None):
        self.tick()
        assert self.last().path == "/api/token"
        self.respond(200, grant(access, refresh))

    def playing(self):
        """Authorized, devices listed and Kitchen playing at 40 %."""
        self.authorize()
        self.tick()
        assert self.last().path == DEVICES_PATH
        self.respond_json(200, {"devices": [KITCHEN, PHONE]})
        self.tick()
        assert self.last().path == PLAYER_PATH
        self.respond_json(200, PLAYER)
        assert self.model.status == m.PLAYING

    def queue(self, kind, device_id="", percent=40):
        if kind == m.DEVICE:
            return self.commands.enqueue_device(device_id, self.clock())[0]
        if kind == m.VOLUME:
            return self.commands.enqueue_volume(percent, self.clock())[0]
        return self.commands.enqueue(kind, self.clock())[0]

    def state(self, command_id, kind):
        return self.commands.state_of(command_id, m.class_of(kind))

    def first(self, path, until, step=100):
        """Ticks until ``until``, answering every poll, and returns when a
        request for ``path`` next went out (or None)."""
        while self.clock() < until:
            self.clock.advance(step)
            sends = self.sends()
            self.tick()
            if self.sends() == sends:
                continue
            sent = self.last().path
            if sent == path:
                return self.clock()
            if sent == DEVICES_PATH:
                self.respond_json(200, {"devices": []})
            elif sent == PLAYER_PATH:
                self.respond(204)
        return None


def authorization(request):
    return dict(request.headers).get("Authorization")


@pytest.fixture
def rig():
    return Rig()


# --- Log ---------------------------------------------------------------------


def test_log_stamps_entries_with_the_clock_newest_last():
    clock = Clock(500)
    log = up.Log(clock)
    log.write(up.INFO, "one")
    clock.advance(250)
    log.write(up.WARN, "two")
    assert log.entries == [(500, up.INFO, "one"), (750, up.WARN, "two")]


def test_log_keeps_only_the_newest_entries():
    log = up.Log(Clock(), capacity=3)
    for i in range(5):
        log.write(up.INFO, "e%d" % i)
    assert [text for _, _, text in log.entries] == ["e2", "e3", "e4"]
    default = up.Log(Clock())
    for i in range(40):
        default.write(up.INFO, "e%d" % i)
    assert len(default.entries) == 32
    assert default.entries[0][2] == "e8"


def test_log_latest_finds_the_newest_entry_of_a_level():
    log = up.Log(Clock())
    assert log.latest() is None
    log.write(up.ERROR, "bad")
    log.write(up.INFO, "fine")
    log.write(up.WARN, "hmm")
    log.write(up.INFO, "fine again")
    assert log.latest()[2] == "fine again"
    assert log.latest(up.INFO)[2] == "fine again"
    assert log.latest(up.ERROR)[2] == "bad"
    assert log.latest("debug") is None


# --- sending order and request shapes ----------------------------------------


def test_nothing_is_sent_until_ready(rig):
    for _ in range(3):
        rig.tick(ready=False)
        rig.clock.advance(1000)
    assert rig.sends() == 0
    rig.tick()
    assert rig.sends() == 1


def test_token_renewal_goes_first_and_alone(rig):
    rig.tick()
    request, max_body, now = rig.sender.sent[0]
    assert (request.method, request.host, request.path) == ("POST", "accounts.spotify.com", "/api/token")
    assert request.body == b"grant_type=refresh_token&refresh_token=AQ-refresh&client_id=client123"
    assert max_body == up.ACCOUNTS_MAX_BODY
    assert now == rig.clock()
    rig.clock.advance(100)
    rig.tick()
    assert rig.sends() == 1


def test_after_renewal_devices_then_playback_are_polled_with_the_token(rig):
    rig.authorize("tok1")
    assert rig.texts() == ["token renewed"]
    assert rig.log.latest()[1] == up.INFO
    rig.tick()
    request, max_body, _ = rig.sender.sent[-1]
    assert (request.method, request.host, request.path) == ("GET", "api.spotify.com", DEVICES_PATH)
    assert authorization(request) == "Bearer tok1"
    assert max_body == up.API_MAX_BODY
    rig.respond_json(200, {"devices": [KITCHEN, PHONE]})
    rig.tick()
    request, max_body, _ = rig.sender.sent[-1]
    assert (request.method, request.path) == ("GET", PLAYER_PATH)
    assert authorization(request) == "Bearer tok1"
    assert max_body == up.API_MAX_BODY
    rig.respond_json(200, PLAYER)
    assert rig.model.status == m.PLAYING
    assert rig.model.track.title == "Song"
    assert [d.id for d in rig.model.devices] == ["d1", "d2"]
    assert rig.dispatcher.last_status == 200


def test_only_one_request_is_on_the_wire(rig):
    rig.playing()
    rig.clock.advance(3000)
    rig.tick()
    rig.queue(m.PAUSE)
    rig.tick()
    rig.clock.advance(1000)
    rig.tick()
    assert rig.last().path == PLAYER_PATH
    assert rig.sends() == 4


def test_queued_commands_go_before_due_polls(rig):
    rig.playing()
    rig.clock.advance(20000)
    rig.queue(m.NEXT)
    rig.tick()
    assert (rig.last().method, rig.last().path) == ("POST", "/v1/me/player/next")
    assert authorization(rig.last()) == "Bearer tok1"


@pytest.mark.parametrize(
    ("kind", "device_id", "method", "path", "body"),
    [
        (m.PLAY, "", "PUT", "/v1/me/player/play", b""),
        (m.PREV, "", "POST", "/v1/me/player/previous", b""),
        (m.VOLUME, "", "PUT", "/v1/me/player/volume?volume_percent=40", b""),
        (m.DEVICE, "d2", "PUT", "/v1/me/player", b'{"device_ids":["d2"],"play":true}'),
    ],
)
def test_valid_commands_are_sent_as_spotify_requests(rig, kind, device_id, method, path, body):
    rig.playing()
    command = rig.queue(kind, device_id=device_id)
    rig.tick()
    request = rig.last()
    assert (request.method, request.path, request.body) == (method, path, body)
    assert rig.state(command, kind) == (m.SENT, None)


# --- token renewal answers ---------------------------------------------------


@pytest.mark.parametrize(
    ("status", "body", "text", "outage"),
    [
        (200, b"{}", "token renewal failed: unusable reply", m.SPOTIFY_UNAVAILABLE),
        (200, grant(access="bad token"), "token renewal failed: unusable reply", m.SPOTIFY_UNAVAILABLE),
        (500, b"", "token renewal failed: HTTP 500", m.SPOTIFY_UNAVAILABLE),
        (400, b'{"error":"invalid_client"}', "token renewal failed: HTTP 400", m.SPOTIFY_UNAVAILABLE),
    ],
)
def test_failed_renewal_is_logged_and_retried_after_backoff(rig, status, body, text, outage):
    rig.tick()
    rig.respond(status, body)
    assert rig.texts() == [text]
    assert rig.log.latest()[1] == up.WARN
    assert rig.model.status == outage
    rig.clock.advance(999)
    rig.tick()
    assert rig.sends() == 1
    rig.clock.advance(1)
    rig.tick()
    assert rig.last().path == "/api/token"


def test_rate_limited_renewal_holds_everything_for_the_wait(rig):
    rig.tick()
    rig.respond(429, headers={"retry-after": "30"})
    assert rig.texts() == ["token renewal rate limited for 30 s"]
    assert rig.model.status == m.RATE_LIMITED
    assert rig.model.retry_after_s(rig.clock()) == 30
    rig.clock.advance(29999)
    rig.tick()
    assert rig.sends() == 1
    rig.clock.advance(1)
    rig.tick()
    assert rig.sends() == 2
    assert rig.last().path == "/api/token"


def test_invalid_grant_expires_authorization_for_good(rig):
    play = rig.queue(m.PLAY)
    volume = rig.queue(m.VOLUME)
    rig.tick()
    rig.respond(400, INVALID_GRANT)
    assert rig.log.entries[0][1:] == (up.ERROR, "authorization expired; run tools/auth_helper.py")
    assert rig.texts()[1:] == ["play command failed: auth_expired", "volume command failed: auth_expired"]
    assert rig.state(play, m.PLAY) == (m.FAILED, m.ERR_AUTH_EXPIRED)
    assert rig.state(volume, m.VOLUME) == (m.FAILED, m.ERR_AUTH_EXPIRED)
    assert rig.model.status == m.AUTH_EXPIRED
    rig.queue(m.PAUSE)
    for _ in range(5):
        rig.clock.advance(60000)
        rig.tick()
    assert rig.sends() == 1


@pytest.mark.parametrize("result", [net.BUSY, net.NOT_TRUSTED])
def test_renewal_the_sender_cannot_take_is_simply_tried_again(rig, result):
    rig.sender.results = [result]
    rig.tick()
    assert rig.texts() == []
    assert rig.model.status == m.STARTING
    rig.tick()
    assert rig.sends() == 2
    assert rig.last().path == "/api/token"


def test_renewal_without_a_connection_is_a_failed_attempt(rig):
    rig.sender.results = [net.NO_CONNECTION]
    rig.tick()
    assert rig.texts() == ["token renewal failed: connection"]
    assert rig.model.status == m.OFFLINE
    rig.clock.advance(999)
    rig.tick()
    assert rig.sends() == 1
    rig.clock.advance(1)
    rig.tick()
    assert rig.sends() == 2


def test_renewal_without_a_client_id_never_reaches_the_sender():
    rig = Rig(client_id="")
    rig.tick()
    assert rig.sends() == 0
    assert rig.texts() == ["token renewal failed: connection"]
    assert rig.model.status == m.OFFLINE


def test_rotated_refresh_token_is_saved_outside_the_callback(rig):
    rig.authorize(refresh="AQ-rotated")
    assert rig.store.saved == []
    rig.tick(ready=False)
    assert rig.store.saved == ["AQ-rotated"]
    assert rig.log.latest()[1:] == (up.INFO, "refresh token saved")
    rig.tick(ready=False)
    assert rig.store.saved == ["AQ-rotated"]


def test_failed_save_is_logged_and_retried_after_the_next_renewal(rig):
    rig.store.results = [False]
    rig.authorize(refresh="AQ-rotated")
    rig.tick()
    assert rig.log.latest(up.ERROR)[2] == "refresh token save failed"
    assert rig.store.saved == ["AQ-rotated"]
    rig.tick()
    assert rig.store.saved == ["AQ-rotated"]
    rig.clock.advance(3300 * 1000)
    rig.respond_json(200, {"devices": []})
    rig.tick()
    assert rig.last().path == "/api/token"
    rig.respond(200, grant("tok2"))
    rig.tick()
    assert rig.store.saved == ["AQ-rotated", "AQ-rotated"]
    assert rig.log.latest()[2] == "refresh token saved"


# --- poll answers ------------------------------------------------------------


@pytest.mark.parametrize(
    ("which", "path", "name"),
    [("devices", DEVICES_PATH, "device poll"), ("player", PLAYER_PATH, "playback poll")],
)
@pytest.mark.parametrize(
    ("status", "body", "detail", "outage"),
    [
        (200, b"not json", "unusable reply", m.SPOTIFY_UNAVAILABLE),
        (200, b"[1, 2]", "unusable reply", m.SPOTIFY_UNAVAILABLE),
        (503, b"", "HTTP 503", m.SPOTIFY_UNAVAILABLE),
        (403, b"{}", "HTTP 403", m.SPOTIFY_UNAVAILABLE),
    ],
)
def test_failed_polls_are_logged_and_mark_spotify_unavailable(rig, which, path, name, status, body, detail, outage):
    rig.authorize()
    rig.tick()
    if which == "player":
        rig.respond_json(200, {"devices": []})
        rig.tick()
    assert rig.last().path == path
    rig.respond(status, body)
    assert rig.texts()[-1] == "%s failed: %s" % (name, detail)
    assert rig.model.status == outage


@pytest.mark.parametrize(
    ("which", "name"),
    [("devices", "device poll"), ("player", "playback poll")],
)
def test_rate_limited_poll_stops_all_traffic_and_expires_waiting_commands(rig, which, name):
    rig.authorize()
    rig.tick()
    if which == "player":
        rig.respond_json(200, {"devices": [KITCHEN]})
        rig.tick()
    rig.respond(429, headers={"retry-after": "7"})
    assert rig.texts()[-1] == "%s rate limited for 7 s" % name
    assert rig.model.status == m.RATE_LIMITED
    sends = rig.sends()
    command = rig.queue(m.PAUSE)
    rig.clock.advance(SEND_DEADLINE_MS)
    rig.tick()
    assert rig.state(command, m.PAUSE) == (m.FAILED, m.ERR_RATE_LIMITED)
    assert rig.texts()[-1] == "pause command failed: rate_limited"
    rig.clock.advance(1999)
    rig.tick()
    assert rig.sends() == sends
    rig.clock.advance(1)
    rig.tick()
    assert rig.sends() == sends + 1


def test_no_playback_answer_is_not_a_failure(rig):
    rig.authorize()
    rig.tick()
    rig.respond_json(200, {"devices": []})
    rig.tick()
    rig.respond(204)
    assert rig.model.status == m.IDLE
    assert rig.texts() == ["token renewed"]


@pytest.mark.parametrize(
    ("which", "path", "name", "wait_ms"),
    [("devices", DEVICES_PATH, "device poll", 10000), ("player", PLAYER_PATH, "playback poll", 2500)],
)
def test_poll_without_a_connection_fails_and_waits_for_its_next_slot(rig, which, path, name, wait_ms):
    rig.authorize()
    if which == "player":
        rig.tick()
        rig.respond_json(200, {"devices": []})
    rig.sender.results = [net.NO_CONNECTION]
    rig.tick()
    failed_at = rig.clock()
    assert rig.last().path == path
    assert rig.texts()[-1] == "%s failed: connection" % name
    assert rig.model.status == m.OFFLINE
    assert rig.first(path, until=failed_at + 20000) == failed_at + wait_ms


@pytest.mark.parametrize(("which", "path"), [("devices", DEVICES_PATH), ("player", PLAYER_PATH)])
@pytest.mark.parametrize("result", [net.BUSY, net.NOT_TRUSTED])
def test_poll_the_sender_cannot_take_stays_due(rig, result, which, path):
    rig.authorize()
    if which == "player":
        rig.tick()
        rig.respond_json(200, {"devices": []})
    rig.sender.results = [result]
    rig.tick()
    rig.tick()
    assert [r.path for r, _, _ in rig.sender.sent[-2:]] == [path, path]
    assert rig.texts() == ["token renewed"]
    assert rig.model.status == m.STARTING


# --- failures reported by the sender -----------------------------------------

FAILURES = [
    (net.TIMEOUT, "timeout", m.SPOTIFY_UNAVAILABLE, m.ERR_UPSTREAM_TIMEOUT),
    (net.BAD_RESPONSE, "bad_response", m.SPOTIFY_UNAVAILABLE, m.ERR_UPSTREAM_REJECTED),
    (net.CONNECTION_LOST, "connection", m.OFFLINE, m.ERR_OFFLINE),
]


@pytest.mark.parametrize(("failure", "reason", "status", "error"), FAILURES)
def test_failed_renewal_request_is_classified(rig, failure, reason, status, error):
    rig.tick()
    rig.fail(failure)
    assert rig.texts() == ["token renewal failed: " + reason]
    assert rig.model.status == status
    rig.clock.advance(1000)
    rig.tick()
    assert rig.sends() == 2


@pytest.mark.parametrize(("failure", "reason", "status", "error"), FAILURES)
@pytest.mark.parametrize(("which", "name"), [("devices", "device poll"), ("player", "playback poll")])
def test_failed_poll_request_is_classified(rig, failure, reason, status, error, which, name):
    rig.authorize()
    rig.tick()
    if which == "player":
        rig.respond_json(200, {"devices": []})
        rig.tick()
    rig.fail(failure)
    assert rig.texts()[-1] == "%s failed: %s" % (name, reason)
    assert rig.model.status == status
    rig.clock.advance(10000)
    sends = rig.sends()
    rig.tick()
    assert rig.sends() == sends + 1


@pytest.mark.parametrize(("failure", "reason", "status", "error"), FAILURES)
def test_failed_command_request_is_classified(rig, failure, reason, status, error):
    rig.playing()
    command = rig.queue(m.PLAY)
    rig.tick()
    rig.fail(failure)
    assert rig.state(command, m.PLAY) == (m.FAILED, error)
    assert rig.texts()[-1] == "play command failed: " + reason
    assert rig.model.status == status
    rig.clock.advance(10000)
    sends = rig.sends()
    rig.tick()
    assert rig.sends() == sends + 1


def test_answers_with_nothing_in_flight_are_ignored(rig):
    rig.respond(200, grant())
    rig.fail(net.TIMEOUT)
    assert rig.texts() == []
    assert rig.dispatcher.last_status is None
    assert rig.model.status == m.STARTING
    assert not rig.tokens.authorized(rig.clock())


# --- command answers ---------------------------------------------------------


def test_accepted_command_is_done_and_brings_the_polls_forward(rig):
    rig.playing()
    rig.clock.advance(3000)
    command = rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(204)
    assert rig.state(command, m.PAUSE) == (m.DONE, None)
    rig.tick()
    assert rig.last().path == DEVICES_PATH  # due in 10 s, brought forward


def test_refused_command_leaves_the_poll_schedule_alone(rig):
    rig.playing()
    rig.clock.advance(3000)
    rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(403)
    rig.tick()
    assert rig.last().path == PLAYER_PATH


@pytest.mark.parametrize(
    ("status", "headers", "error", "model_status"),
    [
        (404, None, m.ERR_NO_ACTIVE_DEVICE, m.PLAYING),
        (403, None, m.ERR_UPSTREAM_REJECTED, m.PLAYING),
        (400, None, m.ERR_UPSTREAM_REJECTED, m.PLAYING),
        (502, None, m.ERR_UPSTREAM_REJECTED, m.SPOTIFY_UNAVAILABLE),
        (429, {"retry-after": "9"}, m.ERR_RATE_LIMITED, m.RATE_LIMITED),
    ],
)
def test_refused_command_fails_with_the_matching_error(rig, status, headers, error, model_status):
    rig.playing()
    command = rig.queue(m.NEXT)
    rig.tick()
    rig.respond(status, headers=headers)
    assert rig.state(command, m.NEXT) == (m.FAILED, error)
    assert rig.texts()[-1] == "next command failed: HTTP %d" % status
    assert rig.model.status == model_status


def test_rate_limited_command_starts_the_shared_wait(rig):
    rig.playing()
    rig.queue(m.NEXT)
    rig.tick()
    rig.respond(429, headers={"retry-after": "9"})
    assert rig.model.retry_after_s(rig.clock()) == 9
    sends = rig.sends()
    rig.clock.advance(8999)
    rig.tick()
    assert rig.sends() == sends


def test_command_without_a_connection_fails_offline(rig):
    rig.playing()
    command = rig.queue(m.PLAY)
    rig.sender.results = [net.NO_CONNECTION]
    rig.tick()
    assert rig.state(command, m.PLAY) == (m.FAILED, m.ERR_OFFLINE)
    assert rig.texts()[-1] == "play command failed: connection"
    assert rig.model.status == m.OFFLINE


@pytest.mark.parametrize("result", [net.BUSY, net.NOT_TRUSTED])
def test_command_the_sender_cannot_take_stays_queued(rig, result):
    rig.playing()
    command = rig.queue(m.PLAY)
    rig.sender.results = [result]
    rig.tick()
    assert rig.state(command, m.PLAY) == (m.QUEUED, None)
    rig.tick()
    assert rig.state(command, m.PLAY) == (m.SENT, None)


@pytest.mark.parametrize(
    ("kind", "device_id", "devices", "volume", "error", "reason"),
    [
        (m.PLAY, "", [m.Device("d1")], m.Volume(), m.ERR_NO_ACTIVE_DEVICE, "no_active_device"),
        (m.PAUSE, "", [], m.Volume(), m.ERR_NO_ACTIVE_DEVICE, "no_active_device"),
        (
            m.NEXT,
            "",
            [m.Device("d1", active=True, restricted=True)],
            m.Volume(),
            m.ERR_RESTRICTED_DEVICE,
            "restricted_device",
        ),
        (m.VOLUME, "", [m.Device("d1")], m.Volume(True, 40), m.ERR_NO_ACTIVE_DEVICE, "no_active_device"),
        (
            m.VOLUME,
            "",
            [m.Device("d1", active=True)],
            m.Volume(False, None),
            m.ERR_VOLUME_UNSUPPORTED,
            "volume_unsupported",
        ),
        (
            m.VOLUME,
            "",
            [m.Device("d1", active=True)],
            m.Volume(True, None),
            m.ERR_VOLUME_UNSUPPORTED,
            "volume_unsupported",
        ),
        (m.DEVICE, "d9", [m.Device("d1", active=True)], m.Volume(), m.ERR_NO_ACTIVE_DEVICE, "device_gone"),
        (
            m.DEVICE,
            "d2",
            [m.Device("d1", active=True), m.Device("d2", restricted=True)],
            m.Volume(),
            m.ERR_RESTRICTED_DEVICE,
            "restricted_device",
        ),
    ],
    ids=[
        "play-no-active",
        "pause-no-devices",
        "next-restricted",
        "volume-no-active",
        "volume-unsupported",
        "volume-unknown-level",
        "transfer-target-gone",
        "transfer-target-restricted",
    ],
)
def test_command_no_longer_valid_fails_unsent(rig, kind, device_id, devices, volume, error, reason):
    rig.authorize()
    rig.model.devices = devices
    rig.model.volume = volume
    command = rig.queue(kind, device_id=device_id)
    rig.tick()
    assert rig.state(command, kind) == (m.FAILED, error)
    assert rig.texts()[-1] == "%s command failed: %s" % (kind, reason)
    assert rig.sends() == 1


def test_transfer_to_an_inactive_listed_device_is_sent(rig):
    rig.authorize()
    rig.model.devices = [m.Device("d2")]
    command = rig.queue(m.DEVICE, device_id="d2")
    rig.tick()
    assert rig.state(command, m.DEVICE) == (m.SENT, None)


def test_command_that_cannot_be_encoded_fails_unsent(rig):
    rig.playing()
    command = rig.queue(m.VOLUME, percent=101)
    rig.tick()
    assert rig.state(command, m.VOLUME)[0] == m.FAILED
    assert rig.sends() == 3


# --- command deadlines -------------------------------------------------------


def test_queued_command_expires_when_it_cannot_be_sent_in_time(rig):
    rig.playing()
    command = rig.queue(m.PLAY)
    rig.clock.advance(SEND_DEADLINE_MS - 1)
    rig.tick(ready=False)
    assert rig.state(command, m.PLAY) == (m.QUEUED, None)
    rig.clock.advance(1)
    rig.tick(ready=False)
    assert rig.state(command, m.PLAY) == (m.FAILED, m.ERR_UPSTREAM_TIMEOUT)
    assert rig.texts()[-1] == "play command failed: expired"
    rig.tick()
    assert rig.last().path != "/v1/me/player/play"


def test_every_overdue_command_expires_at_once(rig):
    rig.playing()
    ids = [(rig.queue(kind), kind) for kind in (m.PLAY, m.VOLUME)]
    rig.clock.advance(SEND_DEADLINE_MS)
    rig.tick(ready=False)
    assert [rig.state(i, kind) for i, kind in ids] == [(m.FAILED, m.ERR_UPSTREAM_TIMEOUT)] * 2


def test_command_in_flight_is_left_to_the_sender_deadline(rig):
    rig.playing()
    command = rig.queue(m.PLAY)
    rig.tick()
    rig.clock.advance(SEND_DEADLINE_MS * 2)
    rig.tick()
    assert rig.state(command, m.PLAY) == (m.SENT, None)


# --- 401: renew and replay once ----------------------------------------------


@pytest.mark.parametrize(
    ("which", "path", "name"),
    [("devices", DEVICES_PATH, "device poll"), ("player", PLAYER_PATH, "playback poll")],
)
def test_poll_answered_401_is_replayed_once_after_renewal(rig, which, path, name):
    rig.authorize("tok1")
    rig.tick()
    if which == "player":
        rig.respond_json(200, {"devices": []})
        rig.tick()
    assert rig.last().path == path
    rig.respond(401)
    assert rig.texts() == ["token renewed"]
    rig.tick()
    assert rig.last().path == "/api/token"
    rig.respond(200, grant("tok2"))
    rig.tick()
    assert rig.last().path == path
    assert authorization(rig.last()) == "Bearer tok2"
    rig.respond(401)
    assert rig.texts()[-1] == "%s failed: HTTP 401" % name
    rig.tick()
    assert rig.last().path != "/api/token"


def test_command_answered_401_is_replayed_without_revalidation(rig):
    rig.playing()
    command = rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(401)
    assert rig.state(command, m.PAUSE) == (m.SENT, None)
    rig.tick()
    rig.respond(200, grant("tok2"))
    rig.model.devices = []  # a replay continues the command already sent
    rig.tick()
    assert (rig.last().path, authorization(rig.last())) == ("/v1/me/player/pause", "Bearer tok2")
    rig.respond(204)
    assert rig.state(command, m.PAUSE) == (m.DONE, None)


def test_command_answered_401_twice_fails(rig):
    rig.playing()
    command = rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(401)
    rig.tick()
    rig.respond(200, grant("tok2"))
    rig.tick()
    rig.respond(401)
    assert rig.state(command, m.PAUSE) == (m.FAILED, m.ERR_UPSTREAM_REJECTED)
    assert rig.texts()[-1] == "pause command failed: HTTP 401"


def test_replay_goes_before_newer_commands(rig):
    rig.playing()
    first = rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(401)
    second = rig.queue(m.VOLUME)
    rig.tick()
    rig.respond(200, grant("tok2"))
    rig.tick()
    assert rig.last().path == "/v1/me/player/pause"
    rig.respond(204)
    rig.tick()
    assert rig.last().path.startswith("/v1/me/player/volume")
    assert rig.state(first, m.PAUSE) == (m.DONE, None)
    assert rig.state(second, m.VOLUME) == (m.SENT, None)


@pytest.mark.parametrize(
    ("answer", "error", "reason"),
    [
        ((500, b"", None), m.ERR_UPSTREAM_REJECTED, "renewal_failed"),
        ((200, b"{}", None), m.ERR_UPSTREAM_REJECTED, "renewal_failed"),
        ((429, b"", {"retry-after": "5"}), m.ERR_RATE_LIMITED, "renewal_failed"),
        ((400, INVALID_GRANT, None), m.ERR_AUTH_EXPIRED, "auth_expired"),
        (net.TIMEOUT, m.ERR_UPSTREAM_REJECTED, "renewal_failed"),
        (net.NO_CONNECTION, m.ERR_UPSTREAM_REJECTED, "renewal_failed"),
    ],
    ids=["http-500", "unusable", "rate-limited", "invalid-grant", "timeout", "no-connection"],
)
def test_held_command_fails_when_its_renewal_does(rig, answer, error, reason):
    rig.playing()
    command = rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(401)
    if answer == net.NO_CONNECTION:
        rig.sender.results = [net.NO_CONNECTION]
        rig.tick()
    else:
        rig.tick()
        if answer == net.TIMEOUT:
            rig.fail(net.TIMEOUT)
        else:
            rig.respond(*answer)
    assert rig.state(command, m.PAUSE) == (m.FAILED, error)
    assert rig.texts()[-1] == "pause command failed: " + reason
    rig.clock.advance(60000)
    rig.tick()
    assert rig.last().path != "/v1/me/player/pause"


@pytest.mark.parametrize(
    ("which", "path", "wait_ms"),
    [("devices", DEVICES_PATH, 10000), ("player", PLAYER_PATH, 2500)],
)
def test_held_poll_is_rescheduled_when_its_renewal_fails(rig, which, path, wait_ms):
    rig.authorize("tok1")
    rig.tick()
    if which == "player":
        rig.respond_json(200, {"devices": []})
        rig.tick()
    rig.respond(401)
    rig.tick()
    rig.respond(500)
    failed_at = rig.clock()
    assert rig.texts()[-1] == "token renewal failed: HTTP 500"
    rig.clock.advance(1000)
    rig.tick()
    assert rig.last().path == "/api/token"
    rig.respond(200, grant("tok2"))
    assert rig.first(path, until=failed_at + 20000) == failed_at + wait_ms
    assert authorization(rig.last()) == "Bearer tok2"


def test_held_command_expires_and_is_not_replayed(rig):
    rig.playing()
    command = rig.queue(m.PAUSE)
    rig.tick()
    rig.respond(401)
    rig.tick()
    assert rig.last().path == "/api/token"
    rig.clock.advance(SEND_DEADLINE_MS)
    rig.tick()
    assert rig.state(command, m.PAUSE) == (m.FAILED, m.ERR_UPSTREAM_TIMEOUT)
    assert rig.texts()[-1] == "pause command failed: expired"
    rig.respond(200, grant("tok2"))
    rig.tick()
    assert rig.last().path != "/v1/me/player/pause"

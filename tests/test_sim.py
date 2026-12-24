"""Tests for loco.sim: the simulated Spotify account behind simulator mode."""

import json

import pytest

from loco import model as m
from loco import net, sim, spotify
from loco import poller as p
from loco import tokens as t
from loco.commands import Command
from loco.spotify import Request

T0 = 50000
PNEUMA_MS = sim.TRACKS[0][2]
TEARDROP_MS = sim.TRACKS[1][2]


class Listener:
    def __init__(self, on_response=None):
        self.responses = []
        self.failures = []
        self.hook = on_response

    def on_response(self, response):
        self.responses.append(response)
        if self.hook is not None:
            self.hook(response)

    def on_failure(self, failure):
        self.failures.append(failure)


@pytest.fixture
def world():
    return sim.SimWorld(T0)


@pytest.fixture
def sender(world):
    return sim.SimSender(world)


def command(kind, volume_percent=0, device_id=""):
    queued = Command(1, kind, 0)
    queued.volume_percent = volume_percent
    queued.device_id = device_id
    return queued


def ask(sender, request, at=T0):
    """Send ``request`` and return its answer once the latency has passed."""
    listener = Listener()
    assert sender.send(request, listener, 4096, at) == net.ACCEPTED
    sender.poll(at + sim.LATENCY_MS)
    assert listener.failures == []
    (response,) = listener.responses
    return response


def run(sender, kind, at=T0, **args):
    return ask(sender, spotify.command_request(command(kind, **args), sim.SIM_ACCESS_TOKEN), at)


def state(world):
    return world.track, world.playing, world.progress_ms, world.active_id


# -- the world on its own


def test_the_world_starts_playing_pneuma_on_the_bo_speakers(world):
    assert state(world) == (0, True, 168000, "bo")
    assert world.active().name == "Bang & Olufsen Speakers"


def test_progress_follows_the_clock_while_playing(world):
    world.advance(T0 + 1500)
    world.advance(T0 + 4000)
    assert world.progress_ms == 172000


def test_progress_stands_still_while_paused(world):
    world.playing = False
    world.advance(T0 + 60000)
    world.playing = True
    world.advance(T0 + 61000)
    assert world.progress_ms == 169000


def test_progress_stands_still_without_an_active_device(world):
    world.active_id = "gone"
    world.advance(T0 + 60000)
    world.active_id = "bo"
    world.advance(T0 + 61000)
    assert world.progress_ms == 169000


def test_a_clock_going_backwards_never_rewinds_progress(world):
    world.advance(T0 - 10000)
    assert world.progress_ms == 168000
    world.advance(T0 - 9000)
    assert world.progress_ms == 169000


def test_the_next_track_starts_when_one_ends(world):
    world.advance(T0 + PNEUMA_MS - 168000 + 500)
    assert (world.track, world.progress_ms) == (1, 500)


def test_a_long_gap_can_cross_several_tracks(world):
    world.advance(T0 + PNEUMA_MS - 168000 + TEARDROP_MS + 7)
    assert (world.track, world.progress_ms) == (2, 7)


def test_the_playlist_wraps_after_the_last_track(world):
    world.track = len(sim.TRACKS) - 1
    world.progress_ms = sim.TRACKS[-1][2] - 1
    world.advance(T0 + 1)
    assert (world.track, world.progress_ms) == (0, 0)


@pytest.mark.parametrize(
    ("setup", "command", "argument", "status"),
    [
        ({}, "pause", None, None),
        ({}, "play", None, 403),
        ({"playing": False}, "play", None, None),
        ({"playing": False}, "pause", None, 403),
        ({}, "next", None, None),
        ({"playing": False}, "previous", None, None),
        ({}, "volume", 20, None),
        ({"active_id": "tv"}, "volume", 20, 403),
        ({"active_id": "tv"}, "next", None, None),
        ({"active_id": "kitchen"}, "next", None, 403),
        ({"active_id": "kitchen"}, "volume", 20, 403),
        ({"active_id": None}, "pause", None, 404),
        ({"active_id": None}, "volume", 20, 404),
        ({}, "transfer", "sonos", None),
        ({}, "transfer", "bo", None),
        ({}, "transfer", "kitchen", 403),
        ({}, "transfer", "nowhere", 404),
        ({"active_id": None}, "transfer", "tv", None),
        ({"active_id": "kitchen"}, "transfer", "mbp", None),
    ],
)
def test_validate_refuses_like_spotify(world, setup, command, argument, status):
    for name, value in setup.items():
        setattr(world, name, value)
    assert world.validate(command, argument) == status


def test_play_and_pause(world):
    world.apply("pause", None, T0 + 1000)
    assert (world.playing, world.progress_ms) == (False, 169000)
    world.apply("play", None, T0 + 5000)
    assert (world.playing, world.progress_ms) == (True, 169000)


def test_next_starts_the_following_track_from_the_top(world):
    world.apply("next", None, T0)
    assert (world.track, world.progress_ms) == (1, 0)


def test_next_on_the_last_track_wraps(world):
    world.track = len(sim.TRACKS) - 1
    world.apply("next", None, T0)
    assert world.track == 0


@pytest.mark.parametrize(
    ("track", "progress_ms", "expected_track"),
    [(2, 3001, 2), (2, 3000, 1), (2, 0, 1), (0, 0, len(sim.TRACKS) - 1), (0, 168000, 0)],
)
def test_previous_restarts_the_track_unless_it_just_began(world, track, progress_ms, expected_track):
    world.playing = False
    world.track = track
    world.progress_ms = progress_ms
    world.apply("previous", None, T0)
    assert (world.track, world.progress_ms) == (expected_track, 0)


def test_previous_counts_progress_made_up_to_the_press(world):
    world.progress_ms = 0
    world.apply("previous", None, T0 + 3500)
    assert (world.track, world.progress_ms) == (0, 0)


def test_volume_changes_the_active_device_only(world):
    world.apply("volume", 12, T0)
    assert world.find("bo").volume == 12
    assert world.find("mbp").volume == 55


def test_transfer_moves_playback_and_starts_it(world):
    world.playing = False
    world.apply("transfer", "sonos", T0 + 1000)
    assert (world.active_id, world.playing, world.progress_ms) == ("sonos", True, 168000)


def test_player_json_has_the_shape_of_get_me_player(world):
    body = world.player_json(T0 + 2000)
    assert body == {
        "device": {
            "id": "bo",
            "name": "Bang & Olufsen Speakers",
            "type": "Speaker",
            "is_active": True,
            "is_restricted": False,
            "supports_volume": True,
            "volume_percent": 74,
        },
        "is_playing": True,
        "progress_ms": 170000,
        "currently_playing_type": "track",
        "item": {
            "type": "track",
            "name": "Pneuma",
            "artists": [{"name": "Tool"}],
            "duration_ms": PNEUMA_MS,
            "album": {"images": []},
        },
    }


def test_player_json_is_empty_without_an_active_device(world):
    world.active_id = ""
    assert world.player_json(T0) is None


def test_a_device_without_volume_control_reports_no_level(world):
    world.find("bo").supports_volume = False
    assert world.player_json(T0)["device"]["volume_percent"] is None


def test_devices_json_lists_every_device_with_one_active(world):
    listed = world.devices_json()["devices"]
    assert [d["id"] for d in listed] == [seed[0] for seed in sim.DEVICES]
    assert [d["id"] for d in listed if d["is_active"]] == ["bo"]
    tv = next(d for d in listed if d["id"] == "tv")
    assert (tv["supports_volume"], tv["volume_percent"]) == (False, None)


# -- the sender's timing


def test_an_answer_arrives_after_the_latency(sender):
    listener = Listener()
    sender.send(spotify.devices_request("x"), listener, 4096, T0)
    sender.poll(T0)
    sender.poll(T0 + sim.LATENCY_MS - 1)
    assert listener.responses == []
    sender.poll(T0 + sim.LATENCY_MS)
    assert [r.status for r in listener.responses] == [200]
    sender.poll(T0 + 10 * sim.LATENCY_MS)
    assert len(listener.responses) == 1


def test_one_request_per_host_at_a_time(sender):
    first = Listener()
    assert sender.send(spotify.devices_request("x"), first, 4096, T0) == net.ACCEPTED
    assert sender.send(spotify.player_request("x"), Listener(), 4096, T0) == net.BUSY
    assert sender.busy(spotify.API_HOST)
    other = Listener()
    assert sender.send(spotify.refresh_request("id", "r"), other, 4096, T0) == net.ACCEPTED
    sender.poll(T0 + sim.LATENCY_MS)
    assert (len(first.responses), len(other.responses)) == (1, 1)
    assert not sender.busy(spotify.API_HOST)
    assert sender.send(spotify.player_request("x"), Listener(), 4096, T0 + sim.LATENCY_MS) == net.ACCEPTED


def test_requests_are_answered_in_due_order_and_later_ones_wait(sender):
    early, late = Listener(), Listener()
    sender.send(spotify.devices_request("x"), early, 4096, T0)
    sender.send(spotify.refresh_request("id", "r"), late, 4096, T0 + 30)
    sender.poll(T0 + sim.LATENCY_MS)
    assert (len(early.responses), len(late.responses)) == (1, 0)
    sender.poll(T0 + 30 + sim.LATENCY_MS)
    assert len(late.responses) == 1


def test_a_listener_can_send_a_follow_up_from_its_answer(sender):
    follow_up = Listener()

    def send_again(_):
        assert sender.send(spotify.player_request("x"), follow_up, 4096, T0 + sim.LATENCY_MS) == net.ACCEPTED

    sender.send(spotify.devices_request("x"), Listener(send_again), 4096, T0)
    sender.poll(T0 + sim.LATENCY_MS)
    sender.poll(T0 + 2 * sim.LATENCY_MS)
    assert [r.status for r in follow_up.responses] == [200]


def test_close_all_fails_every_pending_request(sender):
    first, second = Listener(), Listener()
    sender.send(spotify.devices_request("x"), first, 4096, T0)
    sender.send(spotify.refresh_request("id", "r"), second, 4096, T0)
    sender.close_all("stopped")
    sender.poll(T0 + sim.LATENCY_MS)
    assert (first.failures, second.failures) == ([net.CONNECTION_LOST], [net.CONNECTION_LOST])
    assert first.responses == second.responses == []
    assert not sender.busy(spotify.API_HOST)


def test_the_token_endpoint_grants_the_simulator_token(sender):
    response = ask(sender, spotify.refresh_request(sim.SIM_CLIENT_ID, sim.SIM_REFRESH_TOKEN))
    reply = spotify.parse_token_reply(response)
    assert reply.kind == t.GRANTED
    assert (reply.access_token, reply.expires_in_s, reply.refresh_token) == (sim.SIM_ACCESS_TOKEN, 3600, "")


@pytest.mark.parametrize(("method", "path"), [("GET", spotify.TOKEN_PATH), ("POST", "/authorize")])
def test_the_accounts_host_knows_only_the_token_endpoint(sender, method, path):
    response = ask(sender, Request(spotify.ACCOUNTS_HOST, method, path))
    assert response.status == 404
    assert json.loads(response.body) == {"error": "not_found"}
    assert spotify.parse_token_reply(response).kind == t.FAILED


def test_an_unknown_host_is_not_found(sender):
    response = ask(sender, Request("i.scdn.co", "GET", "/image/x"))
    assert (response.status, response.body) == (404, b"")


def test_the_player_endpoint_reports_the_world(sender, world):
    reply = spotify.parse_player_reply(ask(sender, spotify.player_request(sim.SIM_ACCESS_TOKEN), T0 + 960))
    assert reply.kind == p.PLAYBACK
    assert reply.is_playing is True
    assert reply.progress_ms == 169000
    assert reply.track.key() == ("Pneuma", "Tool", "", PNEUMA_MS)
    assert reply.device.key() == ("bo", "Bang & Olufsen Speakers", "Speaker", True, False, True)
    assert reply.volume_percent == 74


def test_the_player_endpoint_answers_204_without_an_active_device(sender, world):
    world.active_id = ""
    response = ask(sender, spotify.player_request(sim.SIM_ACCESS_TOKEN))
    assert (response.status, response.body) == (204, b"")
    assert spotify.parse_player_reply(response).kind == p.NO_PLAYBACK


def test_the_devices_endpoint_lists_every_device(sender):
    response = ask(sender, spotify.devices_request(sim.SIM_ACCESS_TOKEN))
    assert response.header("content-type") == "application/json"
    reply = spotify.parse_devices_reply(response)
    assert reply.kind == p.DEVICES
    assert [d.key() for d in reply.devices] == [
        ("bo", "Bang & Olufsen Speakers", "Speaker", False, False, True),
        ("mbp", "MacBook Pro M4", "Computer", False, False, True),
        ("sonos", "Living Room Sonos", "Speaker", False, False, True),
        ("pixel", "Eleni's Pixel 9", "Smartphone", False, False, True),
        ("tv", "Bedroom TV", "TV", False, False, False),
        ("kitchen", "Kitchen Speaker", "Speaker", False, True, True),
    ]


@pytest.mark.parametrize(
    ("kind", "args", "expected"),
    [
        (m.PAUSE, {}, (0, False, 168000 + sim.LATENCY_MS, "bo")),
        (m.NEXT, {}, (1, True, 0, "bo")),
        (m.PREV, {}, (0, True, 0, "bo")),
        (m.DEVICE, {"device_id": "pixel"}, (0, True, 168000 + sim.LATENCY_MS, "pixel")),
    ],
)
def test_accepted_commands_answer_204_and_change_the_world(sender, world, kind, args, expected):
    response = run(sender, kind, **args)
    assert (response.status, response.body) == (204, b"")
    assert spotify.command_reply_error(response.status) is None
    assert state(world) == expected


def test_play_resumes_a_paused_world(sender, world):
    world.playing = False
    assert run(sender, m.PLAY).status == 204
    assert world.playing is True


@pytest.mark.parametrize("percent", [0, 63, 100])
def test_volume_sets_the_active_device_level(sender, world, percent):
    assert run(sender, m.VOLUME, volume_percent=percent).status == 204
    assert world.find("bo").volume == percent


def test_commands_apply_at_the_time_they_arrive(sender, world):
    run(sender, m.PAUSE, at=T0 + 10000)
    assert world.progress_ms == 168000 + 10000 + sim.LATENCY_MS


@pytest.mark.parametrize(
    ("setup", "kind", "args", "status", "error"),
    [
        ({}, m.PLAY, {}, 403, m.ERR_UPSTREAM_REJECTED),
        ({"playing": False}, m.PAUSE, {}, 403, m.ERR_UPSTREAM_REJECTED),
        ({"active_id": "tv"}, m.VOLUME, {"volume_percent": 10}, 403, m.ERR_UPSTREAM_REJECTED),
        ({"active_id": "kitchen"}, m.NEXT, {}, 403, m.ERR_UPSTREAM_REJECTED),
        ({"active_id": ""}, m.PREV, {}, 404, m.ERR_NO_ACTIVE_DEVICE),
        ({}, m.DEVICE, {"device_id": "kitchen"}, 403, m.ERR_UPSTREAM_REJECTED),
        ({}, m.DEVICE, {"device_id": "nowhere"}, 404, m.ERR_NO_ACTIVE_DEVICE),
    ],
)
def test_refused_commands_answer_like_spotify_and_change_nothing(sender, world, setup, kind, args, status, error):
    for name, value in setup.items():
        setattr(world, name, value)
    before = (world.track, world.playing, world.active_id, [d.volume for d in world.devices])
    response = run(sender, kind, **args)
    assert response.status == status
    assert json.loads(response.body)["error"]["status"] == status
    assert spotify.command_reply_error(response.status) == error
    assert (world.track, world.playing, world.active_id, [d.volume for d in world.devices]) == before


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/v1/me", b""),
        ("GET", "/v1/me/player/play", b""),
        ("POST", "/v1/me/player/pause", b""),
        ("PUT", "/v1/me/player/next", b""),
        ("GET", "/v1/me/player", b""),
        ("GET", "/v1/me/player/devices?x=1", b""),
        ("PUT", "/v1/me/player/volume", b""),
        ("PUT", "/v1/me/player/volume?", b""),
        ("PUT", "/v1/me/player/volume?device_id=bo", b""),
        ("PUT", "/v1/me/player/volume?volume_percent", b""),
        ("PUT", "/v1/me/player/volume?volume_percent=", b""),
        ("PUT", "/v1/me/player/volume?volume_percent=-5", b""),
        ("PUT", "/v1/me/player/volume?volume_percent=101", b""),
        ("PUT", "/v1/me/player/volume?volume_percent=5.5", b""),
        ("POST", "/v1/me/player/volume?volume_percent=5", b""),
        ("PUT", "/v1/me/player", b""),
        ("PUT", "/v1/me/player", b"{not json"),
        ("PUT", "/v1/me/player", b"\xff\xfe"),
        ("PUT", "/v1/me/player", b"{}"),
        ("PUT", "/v1/me/player", b'["sonos"]'),
        ("PUT", "/v1/me/player", b'{"device_ids": "sonos"}'),
        ("PUT", "/v1/me/player", b'{"device_ids": []}'),
        ("PUT", "/v1/me/player", b'{"device_ids": ["sonos", "mbp"]}'),
        ("PUT", "/v1/me/player", b'{"device_ids": [7]}'),
    ],
)
def test_malformed_player_requests_answer_400_and_change_nothing(sender, world, method, path, body):
    before = (world.track, world.playing, world.active_id, [d.volume for d in world.devices])
    response = ask(sender, Request(spotify.API_HOST, method, path, body=body))
    assert response.status == 400
    assert json.loads(response.body)["error"]["status"] == 400
    assert spotify.command_reply_error(response.status) == m.ERR_UPSTREAM_REJECTED
    assert (world.track, world.playing, world.active_id, [d.volume for d in world.devices]) == before


def test_a_volume_query_is_found_among_other_parameters(sender, world):
    request = Request(spotify.API_HOST, "PUT", "/v1/me/player/volume?device_id=bo&volume_percent=9")
    assert ask(sender, request).status == 204
    assert world.find("bo").volume == 9

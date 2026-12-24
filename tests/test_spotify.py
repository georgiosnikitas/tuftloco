"""Tests for loco.spotify: building Web API requests and parsing replies."""

import json

import pytest

from loco import model as m
from loco import poller as p
from loco import spotify
from loco import tokens as t
from loco.commands import Command
from loco.http import Response

COVER_640 = "https://i.scdn.co/image/ab67616d0000b273cover640"
COVER_300 = "https://i.scdn.co/image/ab67616d00001e02cover300"
COVER_64 = "https://i.scdn.co/image/ab67616d00004851cover64"
DEVICE_ID = "0000000000000000000000000000000000000001"


# -- fixtures shaped like the Spotify Web API's answers


def images(*sizes):
    return [{"url": url, "width": width, "height": width} for url, width in sizes]


def album_json(**over):
    album = {
        "album_type": "album",
        "id": "0000000000000000000a01",
        "name": "Mezzanine",
        "images": images((COVER_640, 640), (COVER_300, 300), (COVER_64, 64)),
        "release_date": "1998-04-20",
        "type": "album",
        "uri": "spotify:album:0000000000000000000a01",
    }
    album.update(over)
    return album


def track_json(**over):
    item = {
        "album": album_json(),
        "artists": [
            {"id": "b01", "name": "Massive Attack", "type": "artist"},
            {"id": "b02", "name": "Elizabeth Fraser", "type": "artist"},
        ],
        "duration_ms": 329000,
        "explicit": False,
        "id": "0000000000000000000t01",
        "is_local": False,
        "name": "Teardrop",
        "type": "track",
        "uri": "spotify:track:0000000000000000000t01",
    }
    item.update(over)
    return item


def episode_json():
    return {
        "description": "An episode.",
        "duration_ms": 1800000,
        "id": "0000000000000000000e01",
        "images": images((COVER_640, 640)),
        "name": "Placeholder Episode",
        "show": {"name": "Placeholder Show", "publisher": "Someone", "type": "show"},
        "type": "episode",
        "uri": "spotify:episode:0000000000000000000e01",
    }


def device_json(**over):
    device = {
        "id": DEVICE_ID,
        "is_active": True,
        "is_private_session": False,
        "is_restricted": False,
        "name": "Living Room Sonos",
        "supports_volume": True,
        "type": "Speaker",
        "volume_percent": 59,
    }
    device.update(over)
    return device


def player_json(**over):
    body = {
        "device": device_json(),
        "shuffle_state": False,
        "smart_shuffle": False,
        "repeat_state": "off",
        "timestamp": 1796000000000,
        "context": {"type": "album", "uri": "spotify:album:0000000000000000000a01"},
        "progress_ms": 168000,
        "item": track_json(),
        "currently_playing_type": "track",
        "actions": {"disallows": {"resuming": True}},
        "is_playing": True,
    }
    body.update(over)
    return body


def response(status, body=None, headers=None):
    reply = Response()
    reply.version = "HTTP/1.1"
    reply.status = status
    reply.headers = {name.lower(): value for name, value in (headers or {}).items()}
    if isinstance(body, bytes):
        reply.body = body
    elif body is not None:
        reply.body = json.dumps(body).encode()
    return reply


def player(body, status=200, headers=None):
    return spotify.parse_player_reply(response(status, body, headers))


def devices(body, status=200, headers=None):
    return spotify.parse_devices_reply(response(status, body, headers))


def token(body, status=200, headers=None):
    return spotify.parse_token_reply(response(status, body, headers))


def command(kind, volume_percent=0, device_id=""):
    queued = Command(1, kind, 0)
    queued.volume_percent = volume_percent
    queued.device_id = device_id
    return queued


# -- requests


def test_refresh_request_posts_a_form_to_the_token_endpoint():
    request = spotify.refresh_request("client123", "refresh456")
    assert (request.host, request.method, request.path) == ("accounts.spotify.com", "POST", "/api/token")
    assert ("Content-Type", "application/x-www-form-urlencoded") in request.headers
    assert request.body == b"grant_type=refresh_token&refresh_token=refresh456&client_id=client123"
    assert not any(name == "Authorization" for name, _ in request.headers)


def test_refresh_request_percent_encodes_its_values():
    request = spotify.refresh_request("id/+=", "AQ-._~ b&é")
    assert request.body == b"grant_type=refresh_token&refresh_token=AQ-._~%20b%26%C3%A9&client_id=id%2F%2B%3D"


@pytest.mark.parametrize(("client_id", "refresh_token"), [("", "tok"), ("id", ""), ("", "")])
def test_refresh_request_needs_both_the_client_id_and_the_refresh_token(client_id, refresh_token):
    assert spotify.refresh_request(client_id, refresh_token) is None


@pytest.mark.parametrize(
    ("text", "encoded"),
    [
        ("AZaz09-._~", "AZaz09-._~"),
        ("a b", "a%20b"),
        ("%", "%25"),
        ("?&=#+/", "%3F%26%3D%23%2B%2F"),
        ("é", "%C3%A9"),
        ("🎵", "%F0%9F%8E%B5"),
        ("", ""),
    ],
)
def test_url_encode_escapes_everything_but_unreserved_characters(text, encoded):
    assert spotify.url_encode(text) == encoded


def test_player_request_asks_for_the_playback_state_with_the_bearer_token():
    request = spotify.player_request("acc-token")
    assert (request.host, request.method) == ("api.spotify.com", "GET")
    assert request.path == "/v1/me/player?market=from_token&additional_types=track"
    assert request.headers == [("Authorization", "Bearer acc-token")]
    assert request.body == b""


def test_devices_request_asks_for_the_device_list_with_the_bearer_token():
    request = spotify.devices_request("acc-token")
    assert (request.host, request.method, request.path) == ("api.spotify.com", "GET", "/v1/me/player/devices")
    assert request.headers == [("Authorization", "Bearer acc-token")]


def test_request_repr_shows_method_host_and_path():
    assert repr(spotify.devices_request("x")) == "Request(GET api.spotify.com /v1/me/player/devices)"


@pytest.mark.parametrize(
    ("kind", "method", "path"),
    [
        (m.PLAY, "PUT", "/v1/me/player/play"),
        (m.PAUSE, "PUT", "/v1/me/player/pause"),
        (m.NEXT, "POST", "/v1/me/player/next"),
        (m.PREV, "POST", "/v1/me/player/previous"),
    ],
)
def test_transport_command_requests(kind, method, path):
    request = spotify.command_request(command(kind), "tok")
    assert (request.host, request.method, request.path) == ("api.spotify.com", method, path)
    assert request.headers == [("Authorization", "Bearer tok")]
    assert request.body == b""


@pytest.mark.parametrize("percent", [0, 1, 55, 100])
def test_volume_command_request_puts_the_level_in_the_query(percent):
    request = spotify.command_request(command(m.VOLUME, volume_percent=percent), "tok")
    assert (request.method, request.path) == ("PUT", "/v1/me/player/volume?volume_percent=%d" % percent)
    assert request.headers == [("Authorization", "Bearer tok")]


@pytest.mark.parametrize("percent", [-1, 101, 1000])
def test_volume_command_out_of_range_cannot_be_sent(percent):
    assert spotify.command_request(command(m.VOLUME, volume_percent=percent), "tok") is None


@pytest.mark.parametrize("device_id", [DEVICE_ID, 'quo"te\\back/slash', "Café ☕ 🎵", "a" * 64])
def test_transfer_command_request_carries_the_device_id_as_json(device_id):
    request = spotify.command_request(command(m.DEVICE, device_id=device_id), "tok")
    assert (request.host, request.method, request.path) == ("api.spotify.com", "PUT", "/v1/me/player")
    assert ("Authorization", "Bearer tok") in request.headers
    assert ("Content-Type", "application/json") in request.headers
    assert json.loads(request.body.decode()) == {"device_ids": [device_id], "play": True}


@pytest.mark.parametrize("device_id", ["", "line\nbreak", "nul\x00", "tab\tid", "del\x7f"])
def test_transfer_command_without_a_clean_device_id_cannot_be_sent(device_id):
    assert spotify.command_request(command(m.DEVICE, device_id=device_id), "tok") is None


def test_unknown_command_kind_cannot_be_sent():
    assert spotify.command_request(command("shuffle"), "tok") is None


# -- Retry-After


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, None),
        ({"Retry-After": "30"}, 30),
        ({"Retry-After": " 7 "}, 7),
        ({"Retry-After": "0"}, 0),
        ({"Retry-After": "999999999"}, 999999999),
        ({"Retry-After": "1000000000"}, None),
        ({"Retry-After": ""}, None),
        ({"Retry-After": "   "}, None),
        ({"Retry-After": "1.5"}, None),
        ({"Retry-After": "-1"}, None),
        ({"Retry-After": "+5"}, None),
        ({"Retry-After": "5, 5"}, None),
        ({"Retry-After": "\u0661\u0662"}, None),
        ({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, None),
    ],
)
def test_retry_after_accepts_only_plain_decimal_seconds(headers, expected):
    assert spotify.retry_after_s(response(429, headers=headers)) == expected


# -- the playback state


def test_parses_a_playing_track():
    reply = player(player_json())
    assert reply.kind == p.PLAYBACK
    assert reply.is_playing is True
    assert reply.progress_ms == 168000
    assert reply.track.key() == ("Teardrop", "Massive Attack, Elizabeth Fraser", COVER_300, 329000)
    assert reply.device.key() == (DEVICE_ID, "Living Room Sonos", "Speaker", True, False, True)
    assert reply.volume_percent == 59
    assert reply.retry_after_s is None


def test_parses_a_paused_track():
    reply = player(player_json(is_playing=False, progress_ms=5000))
    assert reply.kind == p.PLAYBACK
    assert reply.is_playing is False
    assert reply.progress_ms == 5000
    assert reply.track.title == "Teardrop"


@pytest.mark.parametrize(
    "res",
    [response(204), response(200), response(200, b"")],
    ids=["204", "200-no-body", "200-empty-body"],
)
def test_no_content_means_nothing_is_playing(res):
    assert spotify.parse_player_reply(res).kind == p.NO_PLAYBACK


@pytest.mark.parametrize(("headers", "seconds"), [({"Retry-After": "12"}, 12), ({}, None)])
def test_player_429_is_rate_limited_with_retry_after(headers, seconds):
    reply = player({"error": {"status": 429, "message": "API rate limit exceeded"}}, 429, headers)
    assert reply.kind == p.RATE_LIMITED
    assert reply.retry_after_s == seconds


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 502, 503])
def test_player_error_statuses_fail_even_with_a_playback_body(status):
    assert player(player_json(), status).kind == p.FAILED


@pytest.mark.parametrize(
    "body",
    [b"{not json", b"\xff\xfe\x00", b"[]", b"null", b'"playing"', b"42", b"   "],
    ids=["malformed", "not-utf8", "array", "null", "string", "number", "blank"],
)
def test_player_unusable_body_fails(body):
    assert player(body).kind == p.FAILED


@pytest.mark.parametrize("is_playing", [None, "true", 1, 0], ids=["null", "string", "one", "zero"])
def test_player_without_a_boolean_is_playing_fails(is_playing):
    assert player(player_json(is_playing=is_playing)).kind == p.FAILED


def test_player_missing_is_playing_fails():
    body = player_json()
    del body["is_playing"]
    assert player(body).kind == p.FAILED


@pytest.mark.parametrize(
    ("progress", "expected"),
    [(None, 0), (-5, 0), ("1000", 0), (1000.5, 0), (True, 0), (0, 0), (2**40, 0xFFFFFFFF)],
)
def test_player_progress_must_be_a_non_negative_integer(progress, expected):
    assert player(player_json(progress_ms=progress)).progress_ms == expected


def test_player_missing_progress_reads_zero():
    body = player_json()
    del body["progress_ms"]
    assert player(body).progress_ms == 0


def test_an_episode_is_playback_without_a_track():
    reply = player(player_json(item=episode_json(), currently_playing_type="episode", progress_ms=120000))
    assert reply.kind == p.PLAYBACK
    assert reply.is_playing is True
    assert reply.track is None
    assert reply.progress_ms == 120000
    assert reply.device.id == DEVICE_ID


@pytest.mark.parametrize("kind", ["episode", "ad", "unknown"])
def test_playback_with_a_null_item_has_no_track(kind):
    reply = player(player_json(item=None, currently_playing_type=kind))
    assert reply.kind == p.PLAYBACK
    assert reply.track is None
    assert reply.volume_percent == 59


@pytest.mark.parametrize("item", [[], "Teardrop", 7, track_json(type="episode"), {"name": "Untyped"}])
def test_an_item_that_is_not_a_track_object_is_ignored(item):
    assert player(player_json(item=item)).track is None


def test_nothing_loaded_on_an_active_device():
    reply = player(player_json(item=None, is_playing=False, progress_ms=0, currently_playing_type="unknown"))
    assert reply.kind == p.PLAYBACK
    assert reply.is_playing is False
    assert reply.track is None
    assert reply.device.active is True


@pytest.mark.parametrize("device", [None, "speaker", []], ids=["null", "string", "list"])
def test_playback_without_a_device_object(device):
    reply = player(player_json(device=device))
    assert reply.kind == p.PLAYBACK
    assert reply.device is None
    assert reply.volume_percent is None


def test_playback_with_no_device_key():
    body = player_json()
    del body["device"]
    assert player(body).device is None


def test_a_private_session_device_parses_like_any_other():
    reply = player(player_json(device=device_json(is_private_session=True)))
    assert reply.device.key() == (DEVICE_ID, "Living Room Sonos", "Speaker", True, False, True)
    assert reply.track.title == "Teardrop"


def test_a_restricted_device():
    reply = player(player_json(device=device_json(is_restricted=True, supports_volume=False, volume_percent=None)))
    assert reply.device.restricted is True
    assert reply.device.supports_volume is False
    assert reply.volume_percent is None


def test_a_device_without_volume_control():
    reply = player(player_json(device=device_json(supports_volume=False, volume_percent=100)))
    assert reply.device.supports_volume is False
    assert reply.volume_percent == 100


@pytest.mark.parametrize(
    ("volume", "expected"),
    [(0, 0), (100, 100), (37, 37), (101, None), (-1, None), (None, None), ("50", None), (50.0, None), (True, None)],
)
def test_volume_percent_must_be_an_integer_from_0_to_100(volume, expected):
    assert player(player_json(device=device_json(volume_percent=volume))).volume_percent == expected


@pytest.mark.parametrize(
    ("device_id", "expected"),
    [
        (None, ""),
        (42, ""),
        ("", ""),
        ("a" * 64, "a" * 64),
        ("a" * 65, ""),
        ("é" * 32, "é" * 32),
        ("é" * 33, ""),
    ],
)
def test_a_device_id_that_does_not_fit_is_dropped_not_cut(device_id, expected):
    assert player(player_json(device=device_json(id=device_id))).device.id == expected


def test_device_text_is_cleaned():
    body = player_json(device=device_json(name="Kitchen \u201cSpeaker\u201d\u0000", type="Smart\tSpeaker"))
    device = player(body).device
    assert device.name == "Kitchen \u201cSpeaker\u201d "
    assert device.type == "Smart Speaker"


def test_device_text_is_cut_to_capacity():
    body = player_json(device=device_json(name="é" * 40, type="T" * 40))
    device = player(body).device
    assert device.name == "é" * 32
    assert device.type == "T" * m.DEVICE_TYPE_CAPACITY


@pytest.mark.parametrize("flag", [None, "true", 1])
def test_device_flags_that_are_not_booleans_read_false(flag):
    body = player_json(device=device_json(is_active=flag, is_restricted=flag, supports_volume=flag))
    device = player(body).device
    assert (device.active, device.restricted, device.supports_volume) == (False, False, False)


def test_device_with_only_an_id():
    device = player(player_json(device={"id": "x"})).device
    assert device.key() == ("x", "", "", False, False, False)


# -- the track


def test_track_title_is_cleaned_and_cut():
    title = "Line\nBreak " + "é" * 200
    track = player(player_json(item=track_json(name=title))).track
    assert track.title.startswith("Line Break ")
    assert m.utf8_len(track.title) <= m.TITLE_CAPACITY
    assert title.replace("\n", " ").startswith(track.title)


@pytest.mark.parametrize("name", [None, 7, ["Teardrop"]])
def test_track_title_that_is_not_text_is_empty(name):
    assert player(player_json(item=track_json(name=name))).track.title == ""


def test_track_title_joins_a_surrogate_pair_and_replaces_a_lone_one():
    body = json.dumps(player_json(item=track_json(name="NAME"))).replace("NAME", "\\ud83c\\udfb5 \\ud83c")
    assert player(body.encode()).track.title == "🎵 \ufffd"


def test_raw_lone_surrogates_in_ids_and_urls_are_measured_not_fatal():
    body = json.dumps({"devices": [device_json(id="ID")]}).replace('"ID"', '"dev\\ud800"')
    assert [device.id for device in devices(body.encode()).devices] == ["dev\ud800"]
    cover = COVER_640 + "\\udc00"
    body = json.dumps(player_json(item=track_json(album={"images": images(("URL", 640))})))
    assert player(body.replace('"URL"', '"' + cover + '"').encode()).track.cover_url == COVER_640 + "\udc00"


@pytest.mark.parametrize(
    ("duration", "expected"), [(None, 0), (-1, 0), ("329000", 0), (0, 0), (329000, 329000), (2**33, 0xFFFFFFFF)]
)
def test_track_duration_must_be_a_non_negative_integer(duration, expected):
    assert player(player_json(item=track_json(duration_ms=duration))).track.duration_ms == expected


@pytest.mark.parametrize(
    ("artists", "expected"),
    [
        ([{"name": "Tool"}], "Tool"),
        ([{"name": "A"}, {"name": "B"}, {"name": "C"}], "A, B, C"),
        ([{"name": "A"}, {"name": ""}, {"name": None}, {}, "B", None, {"name": 5}, {"name": "C"}], "A, C"),
        ([{"name": "Line\nBreak"}, {"name": "Bj\u00f6rk"}], "Line Break, Björk"),
        ([], ""),
        (None, ""),
        ("Tool", ""),
        ({"name": "Tool"}, ""),
    ],
)
def test_artists_are_joined_skipping_unusable_entries(artists, expected):
    assert player(player_json(item=track_json(artists=artists))).track.artist == expected


def test_artists_stop_at_the_first_name_that_is_cut():
    artists = [{"name": "A" * 250}, {"name": "Massive Attack"}, {"name": "Tool"}]
    artist = player(player_json(item=track_json(artists=artists))).track.artist
    assert artist == "A" * 250 + ", Mass"
    assert m.utf8_len(artist) == m.ARTIST_CAPACITY


def test_artists_cut_a_multibyte_name_on_a_character_boundary():
    artists = [{"name": "A" * 251}, {"name": "ééé"}]
    artist = player(player_json(item=track_json(artists=artists))).track.artist
    assert artist == "A" * 251 + ", é"
    assert m.utf8_len(artist) == 255


def test_artists_never_add_a_separator_that_does_not_fit():
    artists = [{"name": "A" * 255}, {"name": "B"}]
    assert player(player_json(item=track_json(artists=artists))).track.artist == "A" * 255


@pytest.mark.parametrize(
    ("first", "second"),
    [
        # The separator fits but no byte of the next name does.
        ("A" * 254, "B"),
        # The separator fits but only part of a 2-byte character would.
        ("A" * 253, "éé"),
    ],
)
def test_artists_never_end_with_a_dangling_separator(first, second):
    artists = [{"name": first}, {"name": second}, {"name": "C"}]
    assert player(player_json(item=track_json(artists=artists))).track.artist == first


def test_a_single_oversized_artist_is_cut_to_capacity():
    artists = [{"name": "Z" * 300}, {"name": "B"}]
    assert player(player_json(item=track_json(artists=artists))).track.artist == "Z" * m.ARTIST_CAPACITY


@pytest.mark.parametrize(
    ("covers", "expected"),
    [
        (images((COVER_640, 640), (COVER_300, 300), (COVER_64, 64)), COVER_300),
        (images((COVER_64, 64), (COVER_640, 640), (COVER_300, 300)), COVER_300),
        (images((COVER_640, 640), (COVER_64, 64)), COVER_640),
        (images((COVER_64, 64), ("https://i.scdn.co/image/120", 120)), COVER_64),
        ([{"url": COVER_640}, {"url": COVER_300, "width": None}], COVER_640),
        ([{"url": COVER_64, "width": "640"}, {"url": COVER_300, "width": 300}], COVER_300),
        (["junk", {"url": COVER_640, "width": 640}], COVER_640),
        ([{"url": COVER_640, "width": 640, "height": 640}], COVER_640),
        (["junk"], ""),
        ([], ""),
        (None, ""),
        ({"url": COVER_640}, ""),
    ],
)
def test_cover_is_the_smallest_image_at_least_300_wide_else_the_first(covers, expected):
    item = track_json(album=album_json(images=covers))
    assert player(player_json(item=item)).track.cover_url == expected


@pytest.mark.parametrize("album", [None, "Mezzanine", album_json(images=None)])
def test_cover_is_empty_without_album_images(album):
    assert player(player_json(item=track_json(album=album))).track.cover_url == ""


def test_cover_is_empty_without_an_album_key():
    item = track_json()
    del item["album"]
    track = player(player_json(item=item)).track
    assert track.cover_url == ""
    assert track.title == "Teardrop"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://i.scdn.co/image/insecure", ""),
        ("ftp://i.scdn.co/image/x", ""),
        ("//i.scdn.co/image/x", ""),
        (None, ""),
        (640, ""),
        ("https://i.scdn.co/" + "x" * (256 - len("https://i.scdn.co/")), None),
        ("https://i.scdn.co/" + "x" * (257 - len("https://i.scdn.co/")), ""),
    ],
)
def test_cover_url_must_be_https_and_is_dropped_rather_than_cut(url, expected):
    item = track_json(album=album_json(images=[{"url": url, "width": 640, "height": 640}]))
    cover = player(player_json(item=item)).track.cover_url
    assert cover == (url if expected is None else expected)


# -- the device list


def devices_list_json():
    return {
        "devices": [
            device_json(id="dev-1", name="Placeholder Computer", type="Computer", volume_percent=59),
            device_json(id="dev-2", is_active=False, name="Phone", type="Smartphone", supports_volume=False),
            device_json(id="dev-3", is_active=False, is_restricted=True, name="Kitchen", volume_percent=None),
            device_json(id="dev-4", is_active=False, name='Caf\u00e9 "Cast" \\ Living\tRoom', type="CastAudio"),
            device_json(id=None, name="Without An Id"),
            device_json(id="x" * 65, name="With A Long Id"),
            device_json(id="", name="With An Empty Id"),
            "Not A Device",
            None,
        ]
    }


def test_parses_the_device_list_keeping_only_devices_with_usable_ids():
    reply = devices(devices_list_json())
    assert reply.kind == p.DEVICES
    assert [d.key() for d in reply.devices] == [
        ("dev-1", "Placeholder Computer", "Computer", False, False, True),
        ("dev-2", "Phone", "Smartphone", False, False, False),
        ("dev-3", "Kitchen", "Speaker", False, True, True),
        ("dev-4", 'Café "Cast" \\ Living Room', "CastAudio", False, False, True),
    ]


def test_the_device_list_never_says_which_device_is_active():
    reply = devices({"devices": [device_json(id="a", is_active=True)]})
    assert reply.devices[0].active is False


def test_an_empty_device_list():
    reply = devices({"devices": []})
    assert reply.kind == p.DEVICES
    assert reply.devices == []


def test_the_device_list_keeps_at_most_16_usable_devices():
    unusable = [device_json(id=None)] * 5
    usable = [device_json(id="dev-%02d" % i) for i in range(20)]
    reply = devices({"devices": unusable + usable})
    assert [d.id for d in reply.devices] == ["dev-%02d" % i for i in range(m.MAX_DEVICES)]


@pytest.mark.parametrize(("headers", "seconds"), [({"Retry-After": "4"}, 4), ({}, None)])
def test_devices_429_is_rate_limited(headers, seconds):
    reply = devices({"error": {"status": 429}}, 429, headers)
    assert reply.kind == p.RATE_LIMITED
    assert reply.retry_after_s == seconds
    assert reply.devices == []


@pytest.mark.parametrize("status", [204, 401, 403, 404, 500, 503])
def test_devices_error_statuses_fail(status):
    reply = devices(devices_list_json(), status)
    assert reply.kind == p.FAILED
    assert reply.devices == []


@pytest.mark.parametrize(
    "body",
    [b"", b"{oops", b"[]", b"null", {}, {"devices": None}, {"devices": {"id": "a"}}, {"devices": "dev-1"}],
    ids=["empty", "malformed", "array", "null", "no-devices", "devices-null", "devices-object", "devices-string"],
)
def test_devices_unusable_body_fails(body):
    assert devices(body).kind == p.FAILED


# -- the token endpoint


def test_token_granted_without_a_rotated_refresh_token():
    reply = token({"access_token": "BQD-acc", "token_type": "Bearer", "expires_in": 3600, "scope": "x"})
    assert reply.kind == t.GRANTED
    assert (reply.access_token, reply.refresh_token, reply.expires_in_s) == ("BQD-acc", "", 3600)


def test_token_granted_with_a_rotated_refresh_token():
    body = {"access_token": "acc-2", "token_type": "Bearer", "expires_in": 3600, "refresh_token": "ref-3"}
    reply = token(body)
    assert reply.kind == t.GRANTED
    assert reply.refresh_token == "ref-3"


@pytest.mark.parametrize("token_type", ["bearer", "BEARER", "Bearer"])
def test_token_type_is_matched_case_insensitively(token_type):
    assert token({"access_token": "a", "token_type": token_type, "expires_in": 60}).kind == t.GRANTED


GRANT = {"access_token": "acc", "token_type": "Bearer", "expires_in": 3600}


@pytest.mark.parametrize(
    "change",
    [
        {"access_token": None},
        {"access_token": 5},
        {"access_token": ""},
        {"access_token": "acc\r\nX-Injected: 1"},
        {"access_token": "acc def"},
        {"access_token": "acc\u00e9"},
        {"token_type": None},
        {"token_type": "MAC"},
        {"expires_in": None},
        {"expires_in": -1},
        {"expires_in": "3600"},
        {"expires_in": True},
        {"refresh_token": None},
        {"refresh_token": 7},
    ],
)
def test_token_grant_with_a_bad_field_fails(change):
    assert token({**GRANT, **change}).kind == t.FAILED


@pytest.mark.parametrize("missing", ["access_token", "token_type", "expires_in"])
def test_token_grant_missing_a_required_field_fails(missing):
    body = dict(GRANT)
    del body[missing]
    assert token(body).kind == t.FAILED


@pytest.mark.parametrize("body", [b"", b"<html>", b"[]", b"null"], ids=["empty", "html", "array", "null"])
def test_token_grant_with_an_unusable_body_fails(body):
    assert token(body).kind == t.FAILED


@pytest.mark.parametrize(("headers", "seconds"), [({"Retry-After": "20"}, 20), ({}, None)])
def test_token_429_is_rate_limited(headers, seconds):
    reply = token({"error": "too_many_requests"}, 429, headers)
    assert reply.kind == t.RATE_LIMITED
    assert reply.retry_after_s == seconds


@pytest.mark.parametrize("status", [400, 401])
def test_token_invalid_grant_means_the_refresh_token_was_revoked(status):
    body = {"error": "invalid_grant", "error_description": "Refresh token revoked"}
    assert token(body, status).kind == t.INVALID_GRANT


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (400, {"error": "invalid_client", "error_description": "Invalid client"}),
        (400, {"error": {"status": 400, "message": "invalid_grant"}}),
        (400, b"invalid_grant"),
        (400, [{"error": "invalid_grant"}]),
        (500, {"error": "invalid_grant"}),
        (503, b""),
        (302, b""),
    ],
)
def test_other_token_errors_fail(status, body):
    assert token(body, status).kind == t.FAILED


# -- command answers


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (200, None),
        (202, None),
        (204, None),
        (299, None),
        (300, m.ERR_UPSTREAM_REJECTED),
        (400, m.ERR_UPSTREAM_REJECTED),
        (401, m.ERR_UPSTREAM_REJECTED),
        (403, m.ERR_UPSTREAM_REJECTED),
        (404, m.ERR_NO_ACTIVE_DEVICE),
        (429, m.ERR_RATE_LIMITED),
        (500, m.ERR_UPSTREAM_REJECTED),
        (503, m.ERR_UPSTREAM_REJECTED),
    ],
)
def test_command_reply_error(status, error):
    assert spotify.command_reply_error(status) == error

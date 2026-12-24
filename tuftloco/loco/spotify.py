"""Spotify Web API requests and replies (PicoLoco adapters/spotify).

Requests are built as ``Request`` objects for the sender; replies are parsed
from ``http.Response`` objects into the core's reply types. Every string
from Spotify is size-limited and cleaned before it reaches the model.
"""

import json

from loco import model as m
from loco import poller as p
from loco import tokens as t

API_HOST = "api.spotify.com"
ACCOUNTS_HOST = "accounts.spotify.com"

PLAYER_PATH = "/v1/me/player?market=from_token&additional_types=track"
DEVICES_PATH = "/v1/me/player/devices"
TOKEN_PATH = "/api/token"

MIN_COVER_WIDTH = 300
MAX_RETRY_AFTER_DIGITS = 9
MAX_U32 = 0xFFFFFFFF
HTTPS = "https://"

_TRANSPORT = {
    m.PLAY: ("PUT", "/v1/me/player/play"),
    m.PAUSE: ("PUT", "/v1/me/player/pause"),
    m.NEXT: ("POST", "/v1/me/player/next"),
    m.PREV: ("POST", "/v1/me/player/previous"),
}


class Request:
    def __init__(self, host, method, path, headers=None, body=b""):
        self.host = host
        self.method = method
        self.path = path
        self.headers = headers or []
        self.body = body

    def __repr__(self):
        return "Request(%s %s %s)" % (self.method, self.host, self.path)


# -- building


def url_encode(text):
    out = []
    for byte in text.encode():
        ch = chr(byte)
        if ("0" <= ch <= "9") or ("A" <= ch <= "Z") or ("a" <= ch <= "z") or ch in "-._~":
            out.append(ch)
        else:
            out.append("%%%02X" % byte)
    return "".join(out)


def json_string(text):
    """``text`` as a quoted, escaped JSON string."""
    return json.dumps(text)


def bearer(access_token):
    return [("Authorization", "Bearer " + access_token)]


def header_safe(token):
    """True for a non-empty string of visible ASCII, which can go into a
    request header as it is."""
    if not isinstance(token, str) or not token:
        return False
    return all("!" <= ch <= "~" for ch in token)


def refresh_request(client_id, refresh_token):
    if not client_id or not refresh_token:
        return None
    body = "grant_type=refresh_token&refresh_token=%s&client_id=%s" % (url_encode(refresh_token), url_encode(client_id))
    headers = [("Content-Type", "application/x-www-form-urlencoded")]
    return Request(ACCOUNTS_HOST, "POST", TOKEN_PATH, headers, body.encode())


def player_request(access_token):
    return Request(API_HOST, "GET", PLAYER_PATH, bearer(access_token))


def devices_request(access_token):
    return Request(API_HOST, "GET", DEVICES_PATH, bearer(access_token))


def command_request(command, access_token):
    """The request for a queued command, or None when it cannot be sent."""
    kind = command.kind
    if kind in _TRANSPORT:
        method, path = _TRANSPORT[kind]
        return Request(API_HOST, method, path, bearer(access_token))
    if kind == m.VOLUME:
        percent = command.volume_percent
        if not 0 <= percent <= 100:
            return None
        return Request(API_HOST, "PUT", "/v1/me/player/volume?volume_percent=%d" % percent, bearer(access_token))
    if kind == m.DEVICE:
        device_id = command.device_id
        if not device_id:
            return None
        for ch in device_id:
            if ord(ch) < 0x20 or ord(ch) == 0x7F:
                return None
        body = '{"device_ids":[%s],"play":true}' % json_string(device_id)
        headers = bearer(access_token) + [("Content-Type", "application/json")]
        return Request(API_HOST, "PUT", "/v1/me/player", headers, body.encode())
    return None


# -- parsing helpers


def digits(value):
    """A non-negative JSON integer, saturated at 2**32 - 1; None otherwise."""
    if value is True or value is False or not isinstance(value, int) or value < 0:
        return None
    return min(value, MAX_U32)


def boolean(value):
    if value is True or value is False:
        return value
    return None


def text_of(value, capacity):
    if not isinstance(value, str):
        return ""
    return m.fit(m.clean_text(value), capacity)


def retry_after_s(response):
    value = response.header("retry-after")
    if value is None:
        return None
    value = value.strip()
    if not value or len(value) > MAX_RETRY_AFTER_DIGITS:
        return None
    for ch in value:
        if not "0" <= ch <= "9":
            return None
    return int(value)


def json_body(response):
    """The parsed JSON body, or None when it is malformed or too big for the
    heap to parse right now (the reply then counts as unusable)."""
    try:
        return json.loads(bytes(response.body).decode())
    except (ValueError, UnicodeError, MemoryError):
        return None


def join_artists(artists):
    if not isinstance(artists, list):
        return ""
    out = ""
    used = 0
    for artist in artists:
        name = artist.get("name") if isinstance(artist, dict) else None
        if not isinstance(name, str) or not name:
            continue
        name = m.clean_text(name)
        separator = m.ARTIST_SEPARATOR if out else ""
        room = m.ARTIST_CAPACITY - used - len(separator)
        piece = m.fit(name, room)
        # A separator only goes in front of a name that at least partly fits.
        if piece:
            out += separator + piece
            used += len(separator) + m.utf8_len(piece)
        if len(piece) != len(name):
            break
    return out


def choose_cover(images):
    """The smallest image at least 300 px wide, else the first one."""
    if not isinstance(images, list) or not images:
        return ""
    chosen = None
    chosen_width = 0
    for image in images:
        width = digits(image.get("width")) if isinstance(image, dict) else None
        if width is not None and width >= MIN_COVER_WIDTH and (chosen is None or width < chosen_width):
            chosen = image
            chosen_width = width
    if chosen is None:
        chosen = images[0]
    url = chosen.get("url") if isinstance(chosen, dict) else None
    if not isinstance(url, str) or m.utf8_len(url) > m.COVER_URL_CAPACITY or not url.startswith(HTTPS):
        return ""
    return url


def parse_track(item):
    album = item.get("album")
    images = album.get("images") if isinstance(album, dict) else None
    duration = digits(item.get("duration_ms"))
    return m.Track(
        text_of(item.get("name"), m.TITLE_CAPACITY),
        join_artists(item.get("artists")),
        choose_cover(images),
        duration if duration is not None else 0,
    )


def parse_device(obj, with_active):
    device_id = obj.get("id")
    if not isinstance(device_id, str) or m.utf8_len(device_id) > m.DEVICE_ID_CAPACITY:
        device_id = ""
    return m.Device(
        device_id,
        text_of(obj.get("name"), m.DEVICE_NAME_CAPACITY),
        text_of(obj.get("type"), m.DEVICE_TYPE_CAPACITY),
        bool(boolean(obj.get("is_active"))) if with_active else False,
        bool(boolean(obj.get("is_restricted"))),
        bool(boolean(obj.get("supports_volume"))),
    )


def listable(obj):
    if not isinstance(obj, dict):
        return False
    device_id = obj.get("id")
    return isinstance(device_id, str) and 0 < m.utf8_len(device_id) <= m.DEVICE_ID_CAPACITY


def percent(value):
    value = digits(value)
    if value is None or value > 100:
        return None
    return value


# -- replies


def parse_player_reply(response):
    status = response.status
    if status == 204 or (status == 200 and not response.body):
        return p.PlayerReply(p.NO_PLAYBACK)
    if status == 429:
        reply = p.PlayerReply(p.RATE_LIMITED)
        reply.retry_after_s = retry_after_s(response)
        return reply
    reply = p.PlayerReply(p.FAILED)
    body = json_body(response) if status == 200 else None
    if not isinstance(body, dict):
        return reply
    is_playing = boolean(body.get("is_playing"))
    if is_playing is None:
        return reply
    reply.kind = p.PLAYBACK
    reply.is_playing = is_playing
    progress = digits(body.get("progress_ms"))
    reply.progress_ms = progress if progress is not None else 0
    item = body.get("item")
    if isinstance(item, dict) and item.get("type") == "track":
        reply.track = parse_track(item)
    device = body.get("device")
    if isinstance(device, dict):
        reply.device = parse_device(device, True)
        reply.volume_percent = percent(device.get("volume_percent"))
    return reply


def parse_devices_reply(response):
    status = response.status
    if status == 429:
        reply = p.DevicesReply(p.RATE_LIMITED)
        reply.retry_after_s = retry_after_s(response)
        return reply
    reply = p.DevicesReply(p.FAILED)
    body = json_body(response) if status == 200 else None
    if not isinstance(body, dict):
        return reply
    devices = body.get("devices")
    if not isinstance(devices, list):
        return reply
    reply.kind = p.DEVICES
    for obj in devices:
        if len(reply.devices) >= m.MAX_DEVICES:
            break
        if listable(obj):
            reply.devices.append(parse_device(obj, False))
    return reply


def parse_token_reply(response):
    status = response.status
    if status == 200:
        body = json_body(response)
        if not isinstance(body, dict):
            return t.TokenReply(t.FAILED)
        access_token = body.get("access_token")
        token_type = body.get("token_type")
        expires_in = digits(body.get("expires_in"))
        refresh_token = body.get("refresh_token", "")
        if (
            not header_safe(access_token)
            or not isinstance(token_type, str)
            or token_type.lower() != "bearer"
            or expires_in is None
            or not isinstance(refresh_token, str)
        ):
            return t.TokenReply(t.FAILED)
        return t.TokenReply(t.GRANTED, access_token, refresh_token, expires_in)
    if status == 429:
        return t.TokenReply(t.RATE_LIMITED, retry_after_s=retry_after_s(response))
    if 400 <= status < 500:
        body = json_body(response)
        if isinstance(body, dict) and body.get("error") == "invalid_grant":
            return t.TokenReply(t.INVALID_GRANT)
    return t.TokenReply(t.FAILED)


def command_reply_error(status):
    if 200 <= status < 300:
        return None
    if status == 404:
        return m.ERR_NO_ACTIVE_DEVICE
    if status == 429:
        return m.ERR_RATE_LIMITED
    return m.ERR_UPSTREAM_REJECTED

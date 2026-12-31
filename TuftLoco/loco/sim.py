"""Simulator mode: a pretend Spotify account that never leaves the badge.

``SimSender`` stands in for ``net.Sender``. It answers the same requests
the live app sends with the same HTTP replies Spotify would give (JSON
bodies, 204s, 403s and 404s), so simulator mode runs the real parsing,
polling and command pipeline, just without a network.
"""

import json

from loco import net, spotify
from loco.http import Response

LATENCY_MS = 40
SIM_CLIENT_ID = "simulator"
SIM_REFRESH_TOKEN = "simulator-refresh-token"
SIM_ACCESS_TOKEN = "simulator-access-token"
RESTART_THRESHOLD_MS = 3000

# (title, artist, duration ms)
TRACKS = (
    ("Pneuma", "Tool", 713000),
    ("Teardrop", "Massive Attack", 329000),
    ("Strobe", "deadmau5", 637000),
    ("Innerbloom", "RÜFÜS DU SOL", 578000),
    ("Midnight City", "M83", 243000),
    ("Windowlicker", "Aphex Twin", 367000),
)

# (id, name, type, volume or None, supports volume, restricted)
DEVICES = (
    ("bo", "Bang & Olufsen Speakers", "Speaker", 74, True, False),
    ("mbp", "MacBook Pro M4", "Computer", 55, True, False),
    ("sonos", "Living Room Sonos", "Speaker", 40, True, False),
    ("pixel", "Eleni's Pixel 9", "Smartphone", 80, True, False),
    ("tv", "Bedroom TV", "TV", None, False, False),
    ("kitchen", "Kitchen Speaker", "Speaker", 30, True, True),
)


class SimDevice:
    def __init__(self, id, name, type, volume, supports_volume, restricted):
        self.id = id
        self.name = name
        self.type = type
        self.volume = volume
        self.supports_volume = supports_volume
        self.restricted = restricted


class SimWorld:
    def __init__(self, now_ms):
        self.devices = [SimDevice(*seed) for seed in DEVICES]
        self.active_id = "bo"
        self.track = 0
        self.playing = True
        self.progress_ms = 168000
        self.at_ms = now_ms

    def active(self):
        return self.find(self.active_id)

    def find(self, device_id):
        for device in self.devices:
            if device.id == device_id:
                return device
        return None

    def advance(self, now_ms):
        if self.playing and self.active() is not None:
            self.progress_ms += max(0, now_ms - self.at_ms)
            while self.progress_ms >= TRACKS[self.track][2]:
                self.progress_ms -= TRACKS[self.track][2]
                self.track = (self.track + 1) % len(TRACKS)
        self.at_ms = now_ms

    def validate(self, command, argument):
        """The HTTP status Spotify would refuse ``command`` with, or None."""
        if command == "transfer":
            target = self.find(argument)
            if target is None:
                return 404
            return 403 if target.restricted else None
        device = self.active()
        if device is None:
            return 404
        if device.restricted:
            return 403
        if command == "volume" and not device.supports_volume:
            return 403
        # Spotify refuses to play what plays, or pause what is paused.
        if command == "play" and self.playing:
            return 403
        if command == "pause" and not self.playing:
            return 403
        return None

    def apply(self, command, argument, now_ms):
        self.advance(now_ms)
        if command == "play":
            self.playing = True
        elif command == "pause":
            self.playing = False
        elif command == "next":
            self.track = (self.track + 1) % len(TRACKS)
            self.progress_ms = 0
        elif command == "previous":
            if self.progress_ms <= RESTART_THRESHOLD_MS:
                self.track = (self.track - 1) % len(TRACKS)
            self.progress_ms = 0
        elif command == "volume":
            self.active().volume = argument
        elif command == "transfer":
            self.active_id = argument
            self.playing = True

    def device_json(self, device):
        return {
            "id": device.id,
            "name": device.name,
            "type": device.type,
            "is_active": device.id == self.active_id,
            "is_restricted": device.restricted,
            "supports_volume": device.supports_volume,
            "volume_percent": device.volume if device.supports_volume else None,
        }

    def player_json(self, now_ms):
        """GET /v1/me/player's body, or None for its 204."""
        self.advance(now_ms)
        device = self.active()
        if device is None:
            return None
        title, artist, duration_ms = TRACKS[self.track]
        return {
            "device": self.device_json(device),
            "is_playing": self.playing,
            "progress_ms": self.progress_ms,
            "currently_playing_type": "track",
            "item": {
                "type": "track",
                "name": title,
                "artists": [{"name": artist}],
                "duration_ms": duration_ms,
                "album": {"images": []},
            },
        }

    def devices_json(self):
        return {"devices": [self.device_json(device) for device in self.devices]}


def _reply(status, body=None, headers=None):
    response = Response()
    response.version = "HTTP/1.1"
    response.status = status
    response.headers = dict(headers or {})
    if body is not None:
        response.body = json.dumps(body).encode()
        response.headers["content-type"] = "application/json"
    return response


def _query(path, name):
    cut = path.find("?")
    if cut < 0:
        return None
    for pair in path[cut + 1 :].split("&"):
        parts = pair.split("=", 1)
        if parts[0] == name:
            return parts[1] if len(parts) == 2 else ""
    return None


def _command(request):
    """``(command, argument)`` a player request carries, or None."""
    method = request.method
    path = request.path
    if path == "/v1/me/player/play" and method == "PUT":
        return "play", None
    if path == "/v1/me/player/pause" and method == "PUT":
        return "pause", None
    if path == "/v1/me/player/next" and method == "POST":
        return "next", None
    if path == "/v1/me/player/previous" and method == "POST":
        return "previous", None
    if path.startswith("/v1/me/player/volume?") and method == "PUT":
        value = _query(path, "volume_percent")
        if value is None or not value.isdigit() or int(value) > 100:
            return None
        return "volume", int(value)
    if path == "/v1/me/player" and method == "PUT":
        try:
            body = json.loads(bytes(request.body).decode())
            ids = body["device_ids"]
        except (ValueError, UnicodeError, KeyError, TypeError):
            return None
        if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str):
            return None
        return "transfer", ids[0]
    return None


class SimSender:
    """``net.Sender``'s interface over a ``SimWorld``: every request is
    answered ``LATENCY_MS`` later."""

    def __init__(self, world):
        self.world = world
        self.pending = []
        self.trusted = True

    def send(self, request, listener, max_body, now_ms):
        if self.busy(request.host):
            return net.BUSY
        self.pending.append((now_ms + LATENCY_MS, request, listener))
        return net.ACCEPTED

    def poll(self, now_ms):
        due = [entry for entry in self.pending if now_ms >= entry[0]]
        if not due:
            return
        self.pending = [entry for entry in self.pending if now_ms < entry[0]]
        for _, request, listener in due:
            listener.on_response(self.answer(request, now_ms))

    def close_all(self, reason="closed"):
        dropped = self.pending
        self.pending = []
        for _, _, listener in dropped:
            listener.on_failure(net.CONNECTION_LOST)

    def busy(self, host):
        return any(entry[1].host == host for entry in self.pending)

    def last_error(self):
        return None

    def answer(self, request, now_ms):
        world = self.world
        if request.host == spotify.ACCOUNTS_HOST:
            if request.method == "POST" and request.path == spotify.TOKEN_PATH:
                return _reply(200, {"access_token": SIM_ACCESS_TOKEN, "token_type": "Bearer", "expires_in": 3600})
            return _reply(404, {"error": "not_found"})
        if request.host != spotify.API_HOST:
            return _reply(404)
        if request.method == "GET" and request.path == spotify.PLAYER_PATH:
            body = world.player_json(now_ms)
            return _reply(204) if body is None else _reply(200, body)
        if request.method == "GET" and request.path == spotify.DEVICES_PATH:
            return _reply(200, world.devices_json())
        command = _command(request)
        if command is None:
            return _reply(400, {"error": {"status": 400, "message": "Bad request"}})
        world.advance(now_ms)
        refused = world.validate(*command)
        if refused is not None:
            return _reply(refused, {"error": {"status": refused, "message": "Player command failed"}})
        world.apply(command[0], command[1], now_ms)
        return _reply(204)

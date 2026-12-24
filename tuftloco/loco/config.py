"""Settings from secrets.py.

TuftLoco reads the firmware's ``secrets`` module: the Wi-Fi details,
``REGION`` and ``TIMEZONE`` the clock app uses too, plus the Spotify client
ID and refresh token that tools/auth_helper.py writes.
"""

from loco import clock
from loco import model as m
from loco.tokens import REFRESH_TOKEN_CAPACITY, valid_token

CLIENT_ID_CAPACITY = 64


class Config:
    def __init__(self, ssid="", password="", region="", zone_minutes=0, client_id="", refresh_token=""):
        self.ssid = ssid
        self.password = password
        self.region = region
        self.zone_minutes = zone_minutes
        self.client_id = client_id
        self.refresh_token = refresh_token

    def provisioned(self):
        return bool(self.client_id) and bool(self.refresh_token)


def _text(module, name):
    value = getattr(module, name, None)
    return value.strip() if isinstance(value, str) else ""


def load(module):
    """The settings in ``module``; malformed Spotify values count as missing."""
    client_id = _text(module, "SPOTIFY_CLIENT_ID")
    refresh_token = _text(module, "SPOTIFY_REFRESH_TOKEN")
    zone = clock.zone_minutes(getattr(module, "TIMEZONE", None))
    password = getattr(module, "WIFI_PASSWORD", None)
    return Config(
        _text(module, "WIFI_SSID"),
        password if isinstance(password, str) else "",
        clock.region_of(getattr(module, "REGION", None)),
        zone if zone is not None else 0,
        client_id if valid_token(client_id, CLIENT_ID_CAPACITY) else "",
        refresh_token if valid_token(refresh_token, REFRESH_TOKEN_CAPACITY) else "",
    )


def boot_status(refresh_token, client_id):
    return m.STARTING if refresh_token and client_id else m.UNPROVISIONED

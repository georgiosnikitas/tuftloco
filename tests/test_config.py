from types import SimpleNamespace

import pytest

from loco import config
from loco import model as m

CLIENT_ID = "0123456789abcdef0123456789abcdef"
REFRESH = "AQD-refresh_token.value~1"


def secrets(**values):
    return SimpleNamespace(**values)


def test_reads_a_complete_secrets_module():
    cfg = config.load(
        secrets(
            WIFI_SSID="Home",
            WIFI_PASSWORD="hunter2",
            REGION="eu",
            TIMEZONE=2,
            SPOTIFY_CLIENT_ID=CLIENT_ID,
            SPOTIFY_REFRESH_TOKEN=REFRESH,
        )
    )
    assert (cfg.ssid, cfg.password, cfg.region, cfg.zone_minutes) == ("Home", "hunter2", "eu", 120)
    assert (cfg.client_id, cfg.refresh_token) == (CLIENT_ID, REFRESH)
    assert cfg.provisioned()


def test_an_empty_module_gives_an_unprovisioned_config():
    cfg = config.load(secrets())
    assert (cfg.ssid, cfg.password, cfg.region, cfg.zone_minutes) == ("", "", "", 0)
    assert (cfg.client_id, cfg.refresh_token) == ("", "")
    assert not cfg.provisioned()


def test_text_settings_are_stripped_but_the_password_is_kept_verbatim():
    cfg = config.load(
        secrets(
            WIFI_SSID="  Home \n",
            WIFI_PASSWORD="  spaced pass  ",
            REGION=" US ",
            SPOTIFY_CLIENT_ID=" %s\n" % CLIENT_ID,
            SPOTIFY_REFRESH_TOKEN="\t%s " % REFRESH,
        )
    )
    assert cfg.ssid == "Home"
    assert cfg.password == "  spaced pass  "
    assert cfg.region == "us"
    assert (cfg.client_id, cfg.refresh_token) == (CLIENT_ID, REFRESH)


@pytest.mark.parametrize("value", [None, 42, b"Home", ["Home"], True])
def test_non_string_values_count_as_missing(value):
    cfg = config.load(
        secrets(
            WIFI_SSID=value,
            WIFI_PASSWORD=value,
            REGION=value,
            SPOTIFY_CLIENT_ID=value,
            SPOTIFY_REFRESH_TOKEN=value,
        )
    )
    assert (cfg.ssid, cfg.password, cfg.region, cfg.client_id, cfg.refresh_token) == ("", "", "", "", "")


@pytest.mark.parametrize(
    ("timezone", "minutes"),
    [
        (0, 0),
        (-7, -420),
        ("5.5", 330),
        (5.75, 345),
        ("not a number", 0),
        (15, 0),
        (None, 0),
    ],
)
def test_timezone_becomes_minutes_with_bad_values_meaning_utc(timezone, minutes):
    assert config.load(secrets(TIMEZONE=timezone)).zone_minutes == minutes


@pytest.mark.parametrize(
    "bad",
    [
        "has space",
        'has"quote',
        "has\\backslash",
        "caf\u00e9",
        "x" * (config.CLIENT_ID_CAPACITY + 1),
    ],
)
def test_malformed_client_id_counts_as_missing(bad):
    cfg = config.load(secrets(SPOTIFY_CLIENT_ID=bad, SPOTIFY_REFRESH_TOKEN=REFRESH))
    assert cfg.client_id == ""
    assert cfg.refresh_token == REFRESH
    assert not cfg.provisioned()


def test_client_id_at_capacity_is_accepted():
    client_id = "x" * config.CLIENT_ID_CAPACITY
    assert config.load(secrets(SPOTIFY_CLIENT_ID=client_id)).client_id == client_id


def test_refresh_token_longer_than_its_capacity_counts_as_missing():
    cfg = config.load(secrets(SPOTIFY_CLIENT_ID=CLIENT_ID, SPOTIFY_REFRESH_TOKEN="r" * 513))
    assert cfg.refresh_token == ""
    assert cfg.client_id == CLIENT_ID
    assert not cfg.provisioned()


@pytest.mark.parametrize(
    ("refresh_token", "client_id", "status"),
    [
        (REFRESH, CLIENT_ID, m.STARTING),
        ("", CLIENT_ID, m.UNPROVISIONED),
        (REFRESH, "", m.UNPROVISIONED),
        ("", "", m.UNPROVISIONED),
    ],
)
def test_boot_status_needs_both_the_token_and_the_client_id(refresh_token, client_id, status):
    assert config.boot_status(refresh_token, client_id) == status

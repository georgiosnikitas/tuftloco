import datetime as dt

import pytest

from loco import clock as c

UTC = dt.timezone.utc
HALF = c.TICKS_PERIOD // 2


def ticks_diff(a, b):
    """MicroPython's ``time.ticks_diff`` for a counter of ``TICKS_PERIOD``."""
    return ((a - b + HALF) % c.TICKS_PERIOD) - HALF


class Counter:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value

    def move(self, ms):
        self.value = (self.value + ms) % c.TICKS_PERIOD


def utc_s(*fields):
    return int(dt.datetime(*fields, tzinfo=UTC).timestamp())


# -- Ticks


def test_ticks_count_up_from_zero_across_the_counter_wrapping():
    counter = Counter(c.TICKS_PERIOD - 100)
    ticks = c.Ticks(counter, ticks_diff)
    assert ticks() == 0
    counter.move(50)
    assert ticks() == 50
    counter.move(80)  # wraps past zero
    assert counter.value == 30
    assert ticks() == 130


def test_ticks_keep_growing_over_many_wraps():
    counter = Counter(0)
    ticks = c.Ticks(counter, ticks_diff)
    step = c.TICKS_PERIOD // 4 - 1
    for n in range(1, 21):
        counter.move(step)
        assert ticks() == n * step
    assert ticks() > 4 * c.TICKS_PERIOD


def test_ticks_never_go_backwards():
    counter = Counter(5000)
    ticks = c.Ticks(counter, ticks_diff)
    counter.move(1000)
    assert ticks() == 1000
    counter.move(-300)
    assert ticks() == 1000
    counter.move(500)
    assert ticks() == 1500


# -- Civil dates


@pytest.mark.parametrize(
    ("year", "leap"),
    [(2024, True), (2025, False), (2000, True), (1900, False), (2100, False), (2400, True)],
)
def test_leap_years_follow_the_gregorian_rule(year, leap):
    assert c.is_leap(year) is leap


@pytest.mark.parametrize(
    ("year", "month", "days"),
    [(2024, 2, 29), (2025, 2, 28), (1900, 2, 28), (2000, 2, 29), (2025, 1, 31), (2025, 4, 30), (2025, 12, 31)],
)
def test_days_in_month(year, month, days):
    assert c.days_in_month(year, month) == days


def test_every_month_length_matches_the_calendar():
    for year in (1900, 2000, 2023, 2024):
        for month in range(1, 13):
            following = dt.date(year + month // 12, month % 12 + 1, 1)
            assert c.days_in_month(year, month) == (following - dt.date(year, month, 1)).days


@pytest.mark.parametrize(
    "date",
    [
        dt.date(1970, 1, 1),
        dt.date(1969, 12, 31),
        dt.date(2000, 2, 29),
        dt.date(2000, 3, 1),
        dt.date(2036, 2, 7),
        dt.date(2100, 3, 1),
        dt.date(1, 1, 1),
        dt.date(9999, 12, 31),
    ],
)
def test_civil_dates_round_trip_through_day_counts(date):
    days = (date - dt.date(1970, 1, 1)).days
    assert c.days_from_civil(date.year, date.month, date.day) == days
    assert c.civil_from_days(days) == (date.year, date.month, date.day)
    assert c.weekday_of(days) == date.weekday()


def test_every_day_from_1960_to_2110_matches_the_calendar():
    epoch = dt.date(1970, 1, 1)
    date = dt.date(1960, 1, 1)
    days = (date - epoch).days
    while date.year < 2110:
        assert c.civil_from_days(days) == (date.year, date.month, date.day)
        assert c.days_from_civil(date.year, date.month, date.day) == days
        assert c.weekday_of(days) == date.weekday()
        date += dt.timedelta(days=1)
        days += 1


def test_proleptic_dates_before_year_zero_round_trip():
    # 0000-01-01 is day -719528 (year 0 is a leap year); year -1 has 365 days.
    assert c.days_from_civil(0, 1, 1) == -719528
    assert c.civil_from_days(-719528) == (0, 1, 1)
    assert c.days_from_civil(-1, 1, 1) == -719528 - 365
    assert c.civil_from_days(-719470) == (0, 2, 28)


def test_nth_weekday_matches_the_calendar():
    for year in range(2020, 2041):
        for month in range(1, 13):
            for weekday in range(7):
                matching = [
                    day
                    for day in range(1, c.days_in_month(year, month) + 1)
                    if dt.date(year, month, day).weekday() == weekday
                ]
                assert c.nth_weekday(year, month, 0, weekday) == matching[-1]
                for week in range(1, 5):
                    assert c.nth_weekday(year, month, week, weekday) == matching[week - 1]


@pytest.mark.parametrize(
    ("year", "rule", "offset", "expected"),
    [
        (2025, (0, 3, 6, 1), 0, (2025, 3, 30, 1)),  # EU start, in UTC
        (2025, (2, 3, 6, 2), -300, (2025, 3, 9, 7)),  # US start, New York standard time
        (2025, (1, 11, 6, 2), -240, (2025, 11, 2, 6)),  # US end, New York daylight time
        (2025, (0, 10, 3, 24), 180, (2025, 10, 30, 21)),  # Egypt end: hour 24 ends the day
    ],
)
def test_transition_moment_in_utc(year, rule, offset, expected):
    assert c.transition_s(year, rule, offset) == utc_s(*expected)


# -- Daylight saving


@pytest.mark.parametrize(
    ("region", "zone", "moment", "offset"),
    [
        # EU: last Sunday of March and October at 01:00 UTC, whatever the zone.
        ("eu", 60, (2025, 3, 30, 0, 59, 59), 60),
        ("eu", 60, (2025, 3, 30, 1), 120),
        ("eu", 60, (2025, 10, 26, 0, 59, 59), 120),
        ("eu", 60, (2025, 10, 26, 1), 60),
        ("eu", 0, (2025, 3, 30, 0, 59, 59), 0),
        ("eu", 0, (2025, 3, 30, 1), 60),
        ("eu", 120, (2025, 10, 26, 0, 59, 59), 180),
        ("eu", 120, (2025, 10, 26, 1), 120),
        ("eu", 60, (2024, 3, 31, 0, 59, 59), 60),  # leap year
        ("eu", 60, (2024, 3, 31, 1), 120),
        ("eu", 60, (2024, 10, 27, 1), 60),
        ("eu", 60, (2025, 1, 15), 60),
        ("eu", 60, (2025, 7, 15), 120),
        # US: second Sunday of March and first of November at 02:00 local.
        ("us", -300, (2025, 3, 9, 6, 59, 59), -300),
        ("us", -300, (2025, 3, 9, 7), -240),
        ("us", -300, (2025, 11, 2, 5, 59, 59), -240),
        ("us", -300, (2025, 11, 2, 6), -300),
        ("us", -480, (2025, 3, 9, 9, 59, 59), -480),
        ("us", -480, (2025, 3, 9, 10), -420),
        ("us", -480, (2025, 11, 2, 8, 59, 59), -420),
        ("us", -480, (2025, 11, 2, 9), -480),
        ("us", -300, (2024, 3, 10, 7), -240),
        ("us", -300, (2024, 11, 3, 6), -300),
        # Southern rules: saving runs from the spring of one year into the next.
        ("australia", 600, (2025, 4, 5, 15, 59, 59), 660),
        ("australia", 600, (2025, 4, 5, 16), 600),
        ("australia", 600, (2025, 10, 4, 15, 59, 59), 600),
        ("australia", 600, (2025, 10, 4, 16), 660),
        ("australia", 600, (2025, 12, 31, 23), 660),
        ("australia", 600, (2025, 1, 1), 660),
        ("australia", 600, (2025, 7, 1), 600),
        ("nz", 720, (2025, 4, 5, 13, 59, 59), 780),
        ("nz", 720, (2025, 4, 5, 14), 720),
        ("nz", 720, (2025, 9, 27, 13, 59, 59), 720),
        ("nz", 720, (2025, 9, 27, 14), 780),
        ("chile", -240, (2025, 4, 6, 2, 59, 59), -180),
        ("chile", -240, (2025, 4, 6, 3), -240),
        ("chile", -240, (2025, 9, 7, 3, 59, 59), -240),
        ("chile", -240, (2025, 9, 7, 4), -180),
        ("moldova", 120, (2025, 1, 15), 120),
        ("moldova", 120, (2025, 7, 15), 180),
        # No rules: the zone alone.
        ("", 330, (2025, 7, 1), 330),
        ("mars", -60, (2025, 7, 1), -60),
    ],
)
def test_offset_minutes_at_daylight_saving_boundaries(region, zone, moment, offset):
    assert c.offset_minutes(utc_s(*moment), region, zone) == offset


# A representative zone for each region, cross-checked against the tz
# database.
TZ_REGIONS = [
    ("us", "America/New_York", -300),
    ("cuba", "America/Havana", -300),
    ("eu", "Europe/Berlin", 60),
    ("eu", "Europe/London", 0),
    ("moldova", "Europe/Chisinau", 120),
    ("lebanon", "Asia/Beirut", 120),
    ("egypt", "Africa/Cairo", 120),
    ("chile", "America/Santiago", -240),
    ("australia", "Australia/Sydney", 600),
    ("nz", "Pacific/Auckland", 720),
]


@pytest.mark.parametrize(("region", "zone_name", "zone"), TZ_REGIONS)
def test_offsets_agree_with_the_tz_database(region, zone_name, zone):
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        tz = zoneinfo.ZoneInfo(zone_name)
    except zoneinfo.ZoneInfoNotFoundError:
        tz = None
    if tz is None:
        pytest.skip("no tz data for " + zone_name)
    start = utc_s(2023, 6, 1)
    end = utc_s(2026, 1, 1)
    for moment in range(start, end, 3600):
        expected = dt.datetime.fromtimestamp(moment, tz).utcoffset() // dt.timedelta(minutes=1)
        assert c.offset_minutes(moment, region, zone) == expected, dt.datetime.fromtimestamp(moment, UTC)


# -- Local time fields


@pytest.mark.parametrize(
    ("moment", "offset"),
    [
        ((2025, 6, 15, 12, 34, 56), 0),
        ((2025, 1, 1, 3, 0, 0), -300),  # back into the previous year
        ((2024, 2, 28, 20, 30, 0), 300),  # forward onto a leap day
        ((2024, 12, 31, 23, 59, 59), 1),
        ((2025, 3, 30, 1, 0, 0), 345),
        ((1969, 12, 31, 23, 59, 59), 0),
    ],
)
def test_local_fields_match_the_calendar(moment, offset):
    local = dt.datetime(*moment, tzinfo=UTC) + dt.timedelta(minutes=offset)
    expected = (local.year, local.month, local.day, local.hour, local.minute, local.second, local.weekday())
    assert c.local_fields(utc_s(*moment), offset) == expected


# -- secrets.py values


@pytest.mark.parametrize(
    ("value", "minutes"),
    [
        (0, 0),
        (1, 60),
        (-7, -420),
        (5.5, 330),
        (5.75, 345),
        ("2", 120),
        (" -3.5 ", -210),
        ("+9", 540),
        (14, 840),
        (-14, -840),
        (14.01, None),
        (-15, None),
        ("abc", None),
        ("", None),
        ("nan", None),
        (float("nan"), None),
        (float("inf"), None),
        ("-inf", None),
        (None, None),
        (True, None),
        (False, None),
        ([1], None),
        ({}, None),
    ],
)
def test_zone_minutes_reads_hours_and_rejects_bad_values(value, minutes):
    assert c.zone_minutes(value) == minutes


@pytest.mark.parametrize(
    ("value", "region"),
    [("eu", "eu"), (" EU\n", "eu"), ("Australia", "australia"), ("", ""), (None, ""), (1, ""), (b"eu", "")],
)
def test_region_of_normalises_the_name(value, region):
    assert c.region_of(value) == region


# -- NTP


def ntp_reply(seconds, leap=0, mode=4, stratum=2, size=c.NTP_PACKET_SIZE):
    packet = bytearray(size)
    packet[0] = (leap << 6) | (4 << 3) | mode
    packet[1] = stratum
    packet[40:44] = seconds.to_bytes(4, "big")
    return packet


def test_ntp_request_is_a_version_4_client_packet():
    packet = c.ntp_request()
    assert len(packet) == c.NTP_PACKET_SIZE
    assert packet[0] >> 6 == 0  # no leap warning
    assert (packet[0] >> 3) & 0x07 == 4
    assert packet[0] & 0x07 == 3
    assert not any(packet[1:])


def test_parses_the_transmit_time_of_a_server_reply():
    now = utc_s(2025, 6, 15, 12, 0, 0)
    assert c.parse_ntp(ntp_reply(now + c.NTP_DELTA)) == now
    assert c.parse_ntp(bytes(ntp_reply(now + c.NTP_DELTA))) == now


@pytest.mark.parametrize(
    "packet",
    [
        ntp_reply(3_960_000_000, mode=5),  # broadcast
        ntp_reply(3_960_000_000, stratum=1),
        ntp_reply(3_960_000_000, stratum=15),
        ntp_reply(3_960_000_000, leap=1),
        ntp_reply(3_960_000_000, size=68),  # with an extension
    ],
)
def test_accepts_usable_replies(packet):
    assert c.parse_ntp(packet) == 3_960_000_000 - c.NTP_DELTA


@pytest.mark.parametrize(
    "packet",
    [
        None,
        b"",
        ntp_reply(3_960_000_000)[:47],
        ntp_reply(3_960_000_000, leap=3),  # unsynchronised
        ntp_reply(3_960_000_000, mode=3),  # a client request
        ntp_reply(3_960_000_000, mode=0),
        ntp_reply(3_960_000_000, stratum=0),  # kiss-of-death
        ntp_reply(3_960_000_000, stratum=16),
        ntp_reply(0),
    ],
)
def test_rejects_unusable_replies(packet):
    assert c.parse_ntp(packet) is None


def test_replies_after_2036_continue_in_the_next_era():
    # NTP era 1 starts at 2036-02-07 06:28:16 UTC.
    era1 = utc_s(2036, 2, 7, 6, 28, 16)
    assert c.parse_ntp(ntp_reply(0xFFFFFFFF)) == era1 - 1
    assert c.parse_ntp(ntp_reply(1)) == era1 + 1
    # The pivot is 1970: anything earlier in era 0 must be era 1 instead.
    assert c.parse_ntp(ntp_reply(c.NTP_DELTA)) == 0
    assert c.parse_ntp(ntp_reply(c.NTP_DELTA - 1)) == utc_s(2106, 2, 7, 6, 28, 15)


@pytest.mark.parametrize(
    ("fields", "text"),
    [
        ((2025, 6, 15, 9, 5, 0, 6, 166), "09:05"),
        ((2030, 1, 1, 23, 59, 59, 1, 1), "23:59"),
        ((2025, 1, 1, 0, 0, 0, 2, 1), "00:00"),
        ((2024, 12, 31, 12, 0, 0, 1, 366), None),  # an unset clock
        ((2000, 1, 1, 0, 0, 0, 5, 1), None),
        (None, None),
    ],
)
def test_clock_text(fields, text):
    assert c.clock_text(fields) == text

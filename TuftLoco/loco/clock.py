"""Time arithmetic: monotonic ticks, civil dates, daylight saving and NTP.

The badge's RTC keeps local wall time, as the firmware's clock app does, so
the header clock reads ``time.localtime()`` directly. This module turns the
UTC seconds from an NTP reply into those local fields, applying the
``TIMEZONE`` offset from secrets.py and the daylight-saving rules of its
``REGION``.
"""

NTP_DELTA = 2208988800  # seconds from 1900-01-01 to 1970-01-01
NTP_PACKET_SIZE = 48
TICKS_PERIOD = 1 << 30
MAX_OFFSET_MINUTES = 14 * 60

# region: (hemisphere, start, end, shift minutes, transition hours are UTC)
# start and end are (week, month, weekday, hour): week 0 is the last week
# of the month, 1-4 the first to fourth; weekday 0 is Monday; hour 24 is
# the end of that day. Start hours are local standard time and end hours
# local daylight time, unless the rule is in UTC. Southern rules start in
# the spring of one year and end in the autumn of the next.
REGIONS = {
    "us": (0, (2, 3, 6, 2), (1, 11, 6, 2), 60, False),
    "cuba": (0, (2, 3, 6, 0), (1, 11, 6, 1), 60, False),
    "eu": (0, (0, 3, 6, 1), (0, 10, 6, 1), 60, True),
    # Moldova has changed at the same instant as the EU since 2022.
    "moldova": (0, (0, 3, 6, 1), (0, 10, 6, 1), 60, True),
    "lebanon": (0, (0, 3, 6, 0), (0, 10, 6, 0), 60, False),
    "egypt": (0, (0, 4, 4, 0), (0, 10, 3, 24), 60, False),
    "chile": (1, (1, 9, 5, 24), (1, 4, 5, 24), 60, False),
    "australia": (1, (1, 10, 6, 2), (1, 4, 6, 3), 60, False),
    "nz": (1, (0, 9, 6, 2), (1, 4, 6, 3), 60, False),
}


class Ticks:
    """Milliseconds since construction from a wrapping tick counter, as an
    ever-growing integer: ``time.ticks_ms`` wraps after about 12 days."""

    def __init__(self, read, diff):
        self.read = read
        self.diff = diff
        self.last = read()
        self.now = 0

    def __call__(self):
        current = self.read()
        self.now += max(0, self.diff(current, self.last))
        self.last = current
        return self.now


def is_leap(year):
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def days_in_month(year, month):
    if month == 2:
        return 29 if is_leap(year) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def days_from_civil(year, month, day):
    """Days from 1970-01-01 to the given proleptic Gregorian date."""
    if month <= 2:
        year -= 1
    era = year // 400
    yoe = year - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def civil_from_days(days):
    """``(year, month, day)`` of a day count from 1970-01-01."""
    days += 719468
    era = days // 146097
    doe = days - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    day = doy - (153 * mp + 2) // 5 + 1
    month = mp + (3 if mp < 10 else -9)
    return yoe + era * 400 + (1 if month <= 2 else 0), month, day


def weekday_of(days):
    """0 for Monday: 1970-01-01 was a Thursday."""
    return (days + 3) % 7


def nth_weekday(year, month, week, weekday):
    """Day of the month of the ``week``-th ``weekday`` (0 means the last)."""
    if week == 0:
        last = days_in_month(year, month)
        back = (weekday_of(days_from_civil(year, month, last)) - weekday) % 7
        return last - back
    first = (weekday - weekday_of(days_from_civil(year, month, 1))) % 7 + 1
    return first + (week - 1) * 7


def transition_s(year, rule, offset_minutes):
    """UTC seconds of a rule's moment in ``year``, given the wall-clock
    offset in force just before it."""
    week, month, weekday, hour = rule
    day = nth_weekday(year, month, week, weekday)
    return (days_from_civil(year, month, day) * 24 + hour) * 3600 - offset_minutes * 60


def offset_minutes(utc_s, region, zone_minutes):
    """The local offset from UTC at ``utc_s``: the zone plus any daylight
    saving its region observes then."""
    rules = REGIONS.get(region)
    if rules is None:
        return zone_minutes
    southern, start, end, shift, in_utc = rules
    year = civil_from_days(utc_s // 86400)[0]
    start_s = transition_s(year, start, 0 if in_utc else zone_minutes)
    end_s = transition_s(year, end, 0 if in_utc else zone_minutes + shift)
    if southern:
        saving = utc_s >= start_s or utc_s < end_s
    else:
        saving = start_s <= utc_s < end_s
    return zone_minutes + (shift if saving else 0)


def local_fields(utc_s, offset):
    """``(year, month, day, hour, minute, second, weekday)`` at ``utc_s``
    shifted by ``offset`` minutes; weekday 0 is Monday."""
    local = utc_s + offset * 60
    days = local // 86400
    seconds = local - days * 86400
    year, month, day = civil_from_days(days)
    return year, month, day, seconds // 3600, seconds // 60 % 60, seconds % 60, weekday_of(days)


def zone_minutes(value):
    """The secrets.py ``TIMEZONE`` (hours, possibly fractional, as a number
    or a string) in minutes, or None when it is missing or out of range."""
    if value is None or value is True or value is False:
        return None
    try:
        hours = float(value)
    except (TypeError, ValueError):
        return None
    # NaN fails every comparison, so this also rejects NaN and infinity.
    if not -MAX_OFFSET_MINUTES <= hours * 60 <= MAX_OFFSET_MINUTES:
        return None
    return int(round(hours * 60))


def region_of(value):
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def ntp_request():
    """A client request: no leap warning, version 4, mode 3."""
    packet = bytearray(NTP_PACKET_SIZE)
    packet[0] = 0x23
    return packet


def parse_ntp(data):
    """UTC seconds since 1970 from a server reply, or None if it is not a
    usable answer (short, not from a server, unsynchronised or a
    kiss-of-death)."""
    if data is None or len(data) < NTP_PACKET_SIZE:
        return None
    leap = data[0] >> 6
    mode = data[0] & 0x07
    stratum = data[1]
    if leap == 3 or mode not in (4, 5) or not 1 <= stratum <= 15:
        return None
    seconds = (data[40] << 24) | (data[41] << 16) | (data[42] << 8) | data[43]
    if seconds == 0:
        return None
    # Era 0 ends in 2036; later replies have wrapped into era 1.
    if seconds < NTP_DELTA:
        seconds += 1 << 32
    return seconds - NTP_DELTA


def clock_text(fields):
    """``HH:MM`` of local time fields, or None when the clock is unset."""
    if fields is None or fields[0] < 2025:
        return None
    return "%02d:%02d" % (fields[3], fields[4])

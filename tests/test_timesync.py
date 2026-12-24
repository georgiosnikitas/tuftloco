import sys
from types import SimpleNamespace

import pytest

from loco import timesync

NTP_DELTA = 2208988800
HOUR_MS = 3600 * 1000

# Wall-clock instants and their NTP transmit seconds.
JAN_15 = 0xED135D70  # 2026-01-15 12:34:56Z, a Thursday
JUL_1 = 0xEDEF7FC0  # 2026-07-01 12:00:00Z, a Wednesday
EU_SPRING = 0xED72F810  # 2026-03-29 01:00:00Z, clocks go forward
EU_AUTUMN = 0xEE87D310  # 2026-10-25 01:00:00Z, clocks go back
ERA_0_LAST = 0xFFFFFFFF  # 2036-02-07 06:28:15Z
ERA_1_100 = 100  # 2036-02-07 06:29:56Z, after the NTP era rolled over


def reply(seconds=JAN_15, first=0x24, stratum=2, size=48):
    """A server reply: leap 0, version 4, mode 4 unless ``first`` says otherwise."""
    data = bytearray(size)
    data[0] = first
    if size > 1:
        data[1] = stratum
    if size >= 44:
        data[40:44] = seconds.to_bytes(4, "big")
    return bytes(data)


class FakeUdp:
    def __init__(self):
        self.sent = []
        self.replies = []
        self.sizes = []
        self.closes = 0
        self.send_error = None

    def send(self, host, port, packet):
        if self.send_error:
            raise self.send_error
        self.sent.append((host, port, bytes(packet)))

    def receive(self, size):
        self.sizes.append(size)
        if not self.replies:
            return None
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closes += 1


class ClockSetter:
    def __init__(self):
        self.fields = []
        self.error = None

    def __call__(self, fields):
        if self.error:
            raise self.error
        self.fields.append(fields)


@pytest.fixture
def udp():
    return FakeUdp()


@pytest.fixture
def setter():
    return ClockSetter()


def make_sync(udp, setter, region="", zone=0, rtc_year=2000):
    return timesync.TimeSync(udp, setter, region, zone, rtc_year)


@pytest.fixture
def sync(udp, setter):
    return make_sync(udp, setter)


def exchange(sync, udp, answer, now=0):
    """Sends a request at ``now`` and lets the answer arrive 50 ms later."""
    assert sync.tick(now, True, 0) is False
    udp.replies.append(answer)
    return sync.tick(now + 50, True, 0)


def test_nothing_is_sent_while_offline(sync, udp):
    for now in (0, 1000, 10**9):
        assert sync.tick(now, False, 0) is False
    assert udp.sent == []
    assert udp.sizes == []


def test_first_linked_tick_sends_one_client_request(sync, udp):
    assert sync.tick(0, True, 0) is False
    assert len(udp.sent) == 1
    host, port, packet = udp.sent[0]
    assert (host, port) == ("pool.ntp.org", 123)
    assert packet == b"\x23" + bytes(47)
    sync.tick(10, True, 0)
    assert len(udp.sent) == 1
    assert udp.sizes == [48]


@pytest.mark.parametrize(
    ("seconds", "fields"),
    [
        (JAN_15, (2026, 1, 15, 12, 34, 56, 3)),
        (JUL_1, (2026, 7, 1, 12, 0, 0, 2)),
        (ERA_0_LAST, (2036, 2, 7, 6, 28, 15, 3)),
        (ERA_1_100, (2036, 2, 7, 6, 29, 56, 3)),
        (NTP_DELTA, (1970, 1, 1, 0, 0, 0, 3)),
    ],
    ids=["2026-jan", "2026-jul", "era0-last-second", "era1", "unix-epoch"],
)
def test_reply_sets_the_clock_to_utc_fields(sync, udp, setter, seconds, fields):
    assert exchange(sync, udp, reply(seconds)) is True
    assert setter.fields == [fields]


@pytest.mark.parametrize(
    ("region", "zone", "seconds", "fields"),
    [
        ("", 120, JAN_15, (2026, 1, 15, 14, 34, 56, 3)),
        ("", 120, JUL_1, (2026, 7, 1, 14, 0, 0, 2)),
        ("eu", 120, JAN_15, (2026, 1, 15, 14, 34, 56, 3)),
        ("eu", 120, JUL_1, (2026, 7, 1, 15, 0, 0, 2)),
        ("eu", 60, EU_SPRING - 1, (2026, 3, 29, 1, 59, 59, 6)),
        ("eu", 60, EU_SPRING, (2026, 3, 29, 3, 0, 0, 6)),
        ("eu", 60, EU_AUTUMN - 1, (2026, 10, 25, 2, 59, 59, 6)),
        ("eu", 60, EU_AUTUMN, (2026, 10, 25, 2, 0, 0, 6)),
        ("us", -300, JAN_15, (2026, 1, 15, 7, 34, 56, 3)),
        ("us", -300, JUL_1, (2026, 7, 1, 8, 0, 0, 2)),
        ("australia", 600, JAN_15, (2026, 1, 15, 23, 34, 56, 3)),
        ("australia", 600, JUL_1, (2026, 7, 1, 22, 0, 0, 2)),
        ("mars", 330, JUL_1, (2026, 7, 1, 17, 30, 0, 2)),
        ("", 840, JAN_15, (2026, 1, 16, 2, 34, 56, 4)),
        ("", -720, JAN_15, (2026, 1, 15, 0, 34, 56, 3)),
        ("", -760, JAN_15, (2026, 1, 14, 23, 54, 56, 2)),
    ],
)
def test_clock_is_set_to_local_time_with_daylight_saving(udp, setter, region, zone, seconds, fields):
    sync = make_sync(udp, setter, region, zone)
    assert exchange(sync, udp, reply(seconds)) is True
    assert setter.fields == [fields]


@pytest.mark.parametrize(
    "answer",
    [
        reply(first=0x1C),  # version 3, mode 4
        reply(first=0x25),  # broadcast
        reply(first=0x64),  # leap second warning
        reply(stratum=1),
        reply(stratum=15),
        reply() + b"extension",
        bytearray(reply()),
    ],
    ids=["v3", "broadcast", "leap-warning", "stratum-1", "stratum-15", "longer", "bytearray"],
)
def test_server_replies_are_accepted(sync, udp, setter, answer):
    assert exchange(sync, udp, answer) is True
    assert setter.fields == [(2026, 1, 15, 12, 34, 56, 3)]


@pytest.mark.parametrize(
    "answer",
    [
        reply(size=47),
        reply(size=1),
        reply(first=0xE4),  # leap 3: server unsynchronised
        reply(first=0x23),  # a client request echoed back
        reply(first=0x26),  # control message
        reply(first=0x20),  # reserved mode
        reply(stratum=0),  # kiss-of-death
        reply(stratum=16),
        reply(seconds=0),
    ],
    ids=["short", "one-byte", "unsynchronised", "mode-3", "mode-6", "mode-0", "kiss", "stratum-16", "zero-time"],
)
def test_unusable_replies_are_refused_without_touching_the_clock(sync, udp, setter, answer):
    assert exchange(sync, udp, answer, now=1000) is False
    assert setter.fields == []
    assert sync.last_error == "NTP reply unusable"
    assert not sync.trusted
    assert sync.synced_ms is None
    assert udp.closes == 1
    assert sync.tick(2049, True, 0) is False
    assert len(udp.sent) == 1
    sync.tick(2050, True, 0)
    assert len(udp.sent) == 2


def test_success_trusts_the_clock_and_resyncs_six_hours_later(sync, udp):
    assert exchange(sync, udp, reply(), now=5000) is True
    assert sync.trusted
    assert sync.synced_ms == 5050
    assert sync.last_error == ""
    assert udp.closes == 1
    sync.tick(5050 + 6 * HOUR_MS - 1, True, 0)
    assert len(udp.sent) == 1
    sync.tick(5050 + 6 * HOUR_MS, True, 0)
    assert len(udp.sent) == 2


def test_resync_waits_for_the_link(sync, udp):
    exchange(sync, udp, reply())
    late = 7 * HOUR_MS
    sync.tick(late, False, 0)
    assert len(udp.sent) == 1
    sync.tick(late + 1, True, 0)
    assert len(udp.sent) == 2


@pytest.mark.parametrize("nothing", [None, b""])
def test_silence_times_out_after_three_seconds(sync, udp, nothing):
    sync.tick(1000, True, 0)
    udp.replies.extend([nothing, nothing])
    assert sync.tick(3999, True, 0) is False
    assert sync.last_error == ""
    assert udp.closes == 0
    assert sync.tick(4000, True, 0) is False
    assert sync.last_error == "NTP timed out"
    assert udp.closes == 1
    sync.tick(4999, True, 0)
    assert len(udp.sent) == 1
    sync.tick(5000, True, 0)
    assert len(udp.sent) == 2


def test_a_late_reply_is_still_accepted_before_the_deadline_check(sync, udp, setter):
    sync.tick(0, True, 0)
    udp.replies.append(reply())
    assert sync.tick(60000, True, 0) is True
    assert setter.fields


def test_waiting_continues_while_the_link_is_down(sync, udp):
    sync.tick(0, True, 0)
    udp.replies.append(reply())
    assert sync.tick(100, False, 0) is True


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (OSError("EHOSTUNREACH"), "NTP send failed: EHOSTUNREACH"),
        (IndexError("list index out of range"), "NTP send failed: list index out of range"),
    ],
)
def test_send_failure_is_retried_after_backoff(sync, udp, error, text):
    udp.send_error = error
    assert sync.tick(100, True, 0) is False
    assert sync.last_error == text
    assert sync.state == timesync.IDLE
    assert udp.closes == 1
    udp.send_error = None
    sync.tick(1099, True, 0)
    assert udp.sent == []
    sync.tick(1100, True, 0)
    assert len(udp.sent) == 1


def test_receive_failure_abandons_the_exchange(sync, udp):
    sync.tick(0, True, 0)
    udp.replies.append(OSError("ECONNREFUSED"))
    assert sync.tick(10, True, 0) is False
    assert sync.last_error == "NTP receive failed: ECONNREFUSED"
    assert udp.closes == 1
    sync.tick(20, True, 0)
    assert udp.sizes == [48]


@pytest.mark.parametrize("error", [OSError("rtc busy"), ValueError("year out of range")])
def test_clock_that_cannot_be_set_is_not_trusted(sync, udp, setter, error):
    setter.error = error
    assert exchange(sync, udp, reply(), now=0) is False
    assert sync.last_error == "setting the clock failed: %s" % error
    assert not sync.trusted
    assert sync.synced_ms is None
    sync.tick(1049, True, 0)
    assert len(udp.sent) == 1
    sync.tick(1050, True, 0)
    assert len(udp.sent) == 2


@pytest.mark.parametrize(("rtc_year", "trusted"), [(1970, False), (2024, False), (2025, True), (2031, True)])
def test_rtc_year_decides_initial_trust_and_failures_keep_it(udp, setter, rtc_year, trusted):
    sync = make_sync(udp, setter, rtc_year=rtc_year)
    assert sync.trusted is trusted
    udp.send_error = OSError("down")
    sync.tick(0, True, 0)
    assert sync.trusted is trusted


def test_failures_back_off_and_success_resets_the_backoff(sync, udp):
    udp.send_error = OSError("down")
    now = 0
    waits = []
    for _ in range(5):
        sync.tick(now, True, 0)
        waits.append(sync.next_at_ms - now)
        now = sync.next_at_ms
    assert waits == [1000, 1000, 2000, 4000, 8000]
    udp.send_error = None
    assert exchange(sync, udp, reply(), now=now) is True
    later = now + 50 + 6 * HOUR_MS
    sync.tick(later, True, 0)
    udp.replies.append(b"junk")
    sync.tick(later + 1, True, 0)
    assert sync.next_at_ms == later + 1 + 1000


def test_backoff_jitter_comes_from_the_random_argument(sync, udp):
    udp.send_error = OSError("down")
    sync.tick(0, True, 0)
    sync.tick(1000, True, 250)
    assert sync.next_at_ms == 1000 + 1000 + 250


def test_success_clears_the_previous_error(sync, udp):
    udp.send_error = OSError("down")
    sync.tick(0, True, 0)
    udp.send_error = None
    assert exchange(sync, udp, reply(), now=1000) is True
    assert sync.last_error == ""


def test_stop_closes_the_socket_and_abandons_the_exchange(sync, udp, setter):
    sync.tick(0, True, 0)
    sync.stop()
    assert udp.closes == 1
    udp.replies.append(reply())
    sync.tick(10, False, 0)
    assert udp.sizes == []
    assert setter.fields == []
    sync.tick(20, True, 0)
    assert len(udp.sent) == 2


# --- Udp over a fake MicroPython socket module ------------------------------

EAGAIN = 11
EWOULDBLOCK = 140
SOCKADDR = ("162.159.200.1", 123)


class FakeDatagramSocket:
    def __init__(self, family, kind):
        self.family = family
        self.kind = kind
        self.blocking = None
        self.sent = []
        self.inbox = []
        self.closed = False
        self.close_error = None

    def setblocking(self, flag):
        self.blocking = flag

    def sendto(self, packet, address):
        self.sent.append((bytes(packet), address))

    def recv(self, size):
        item = self.inbox.pop(0)
        if isinstance(item, Exception):
            raise item
        return item[:size]

    def close(self):
        self.closed = True
        if self.close_error:
            raise self.close_error


class FakeSocketModule:
    SOCK_DGRAM = 2

    def __init__(self):
        self.addresses = [(10, 2, 17, "", SOCKADDR)]
        self.lookups = []
        self.sockets = []

    def getaddrinfo(self, host, port, family, kind):
        self.lookups.append((host, port, family, kind))
        return self.addresses

    def socket(self, family, kind):
        sock = FakeDatagramSocket(family, kind)
        self.sockets.append(sock)
        return sock


@pytest.fixture
def sockets(monkeypatch):
    module = FakeSocketModule()
    monkeypatch.setitem(sys.modules, "socket", module)
    monkeypatch.setitem(sys.modules, "errno", SimpleNamespace(EAGAIN=EAGAIN, EWOULDBLOCK=EWOULDBLOCK))
    return module


def test_udp_send_resolves_and_sends_without_blocking(sockets):
    link = timesync.Udp()
    link.send("pool.ntp.org", 123, bytearray(b"\x23" + bytes(47)))
    assert sockets.lookups == [("pool.ntp.org", 123, 0, FakeSocketModule.SOCK_DGRAM)]
    (sock,) = sockets.sockets
    assert (sock.family, sock.kind) == (10, FakeSocketModule.SOCK_DGRAM)
    assert sock.blocking is False
    assert sock.sent == [(b"\x23" + bytes(47), SOCKADDR)]


def test_udp_send_replaces_the_previous_socket(sockets):
    link = timesync.Udp()
    link.send("a", 123, b"x")
    link.send("b", 123, b"y")
    first, second = sockets.sockets
    assert first.closed
    assert not second.closed


def test_udp_receive_returns_data_and_none_while_nothing_waits(sockets):
    link = timesync.Udp()
    link.send("a", 123, b"x")
    sock = sockets.sockets[0]
    sock.inbox.extend([OSError(EAGAIN, "again"), OSError(EWOULDBLOCK, "would block"), b"0123456789"])
    assert link.receive(48) is None
    assert link.receive(48) is None
    assert link.receive(4) == b"0123"


def test_udp_receive_raises_real_errors(sockets):
    link = timesync.Udp()
    link.send("a", 123, b"x")
    sockets.sockets[0].inbox.append(OSError(104, "reset"))
    with pytest.raises(OSError) as raised:
        link.receive(48)
    assert raised.value.errno == 104


def test_udp_receive_copes_without_ewouldblock(monkeypatch, sockets):
    monkeypatch.setitem(sys.modules, "errno", SimpleNamespace(EAGAIN=EAGAIN))
    link = timesync.Udp()
    link.send("a", 123, b"x")
    sockets.sockets[0].inbox.extend([OSError(EAGAIN, "again"), OSError(EWOULDBLOCK, "other")])
    assert link.receive(48) is None
    with pytest.raises(OSError):
        link.receive(48)


def test_udp_close_is_idempotent_and_ignores_close_errors(sockets):
    link = timesync.Udp()
    link.close()
    link.send("a", 123, b"x")
    sockets.sockets[0].close_error = OSError("EBADF")
    link.close()
    link.close()
    assert sockets.sockets[0].closed
    assert link.sock is None


def test_time_sync_over_udp_sets_the_clock(sockets, setter):
    sync = timesync.TimeSync(timesync.Udp(), setter, "eu", 60, 2000)
    sync.tick(0, True, 0)
    sock = sockets.sockets[0]
    sock.inbox.extend([OSError(EAGAIN, "again"), reply(JAN_15)])
    assert sync.tick(10, True, 0) is False
    assert sync.tick(20, True, 0) is True
    assert setter.fields == [(2026, 1, 15, 13, 34, 56, 3)]
    assert sock.closed
    assert sync.trusted


def test_time_sync_reports_a_name_that_does_not_resolve(sockets, setter):
    sockets.addresses = []
    sync = timesync.TimeSync(timesync.Udp(), setter, "", 0, 2000)
    assert sync.tick(0, True, 0) is False
    assert sync.last_error.startswith("NTP send failed: ")
    assert sockets.sockets == []

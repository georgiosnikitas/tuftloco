import pytest

from loco import wlan

SSID = "home"
PASSWORD = "hunter22"
CONNECTING = 1


class FakeWlan:
    """network.WLAN: ``up`` and ``stat`` drive isconnected()/status(); any
    of the ``*_error`` attributes makes that call raise."""

    def __init__(self):
        self.up = False
        self.stat = CONNECTING
        self.signal = -55
        self.calls = []
        self.connect_error = None
        self.active_error = None
        self.isconnected_error = None
        self.status_error = None
        self.rssi_error = None
        self.disconnect_error = None

    def active(self, flag):
        self.calls.append(("active", flag))
        if self.active_error:
            raise self.active_error

    def connect(self, ssid, password):
        self.calls.append(("connect", ssid, password))
        if self.connect_error:
            raise self.connect_error

    def isconnected(self):
        if self.isconnected_error:
            raise self.isconnected_error
        return self.up

    def status(self, param=None):
        if param == "rssi":
            if self.rssi_error:
                raise self.rssi_error
            return self.signal
        assert param is None
        if self.status_error:
            raise self.status_error
        return self.stat

    def disconnect(self):
        self.calls.append(("disconnect",))
        if self.disconnect_error:
            raise self.disconnect_error

    def joins(self):
        return sum(1 for call in self.calls if call[0] == "connect")

    def disconnects(self):
        return self.calls.count(("disconnect",))


@pytest.fixture
def radio():
    return FakeWlan()


@pytest.fixture
def wifi(radio):
    return wlan.WifiSupervisor(radio, SSID, PASSWORD)


def linked(radio, wifi, now=0):
    wifi.tick(now, 0)
    radio.up = True
    assert wifi.tick(now, 0) == wlan.UP
    return wifi


@pytest.mark.parametrize(
    ("rssi", "level"),
    [(None, None), (-30, 3), (-60, 3), (-61, 2), (-70, 2), (-71, 1), (-80, 1), (-81, 0), (-120, 0)],
)
def test_signal_level_buckets_rssi_into_bars(rssi, level):
    assert wlan.signal_level(rssi) == level


@pytest.mark.parametrize("ssid", [None, ""])
def test_missing_ssid_leaves_the_radio_alone_and_says_why(radio, ssid):
    wifi = wlan.WifiSupervisor(radio, ssid, PASSWORD)
    radio.up = True
    for now in (0, 60000, 10**9):
        assert wifi.tick(now, 0) is None
    assert not wifi.configured()
    assert not wifi.linked()
    assert wifi.rssi() is None
    assert wifi.last_error == "WIFI_SSID is missing from secrets.py"
    assert radio.calls == []


def test_first_tick_powers_up_and_joins_with_the_configured_credentials(radio, wifi):
    assert wifi.configured()
    assert wifi.last_error == ""
    assert wifi.tick(0, 0) is None
    assert radio.calls == [("active", True), ("connect", SSID, PASSWORD)]
    assert not wifi.linked()


def test_link_coming_up_reports_up_once(radio, wifi):
    wifi.tick(0, 0)
    radio.up = True
    assert wifi.tick(500, 0) == wlan.UP
    assert wifi.linked()
    for now in (600, 5000, 10**8):
        assert wifi.tick(now, 0) is None
    assert radio.joins() == 1
    assert not wifi.ever_failed


def test_radio_already_associated_at_boot_is_adopted_without_joining(radio, wifi):
    radio.up = True
    assert wifi.tick(0, 0) == wlan.UP
    assert radio.calls == []


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (wlan.STAT_CONNECT_FAIL, "Wi-Fi join failed"),
        (wlan.STAT_NO_AP_FOUND, "Wi-Fi network not found"),
        (wlan.STAT_WRONG_PASSWORD, "Wi-Fi password rejected"),
    ],
)
def test_failed_join_is_reported_abandoned_and_retried_after_backoff(radio, wifi, status, text):
    wifi.tick(0, 0)
    radio.stat = status
    assert wifi.tick(200, 0) is None
    assert wifi.last_error == text
    assert wifi.ever_failed
    assert radio.disconnects() == 1
    assert wifi.tick(1199, 0) is None
    assert radio.joins() == 1
    wifi.tick(1200, 0)
    assert radio.joins() == 2


@pytest.mark.parametrize("status", [0, CONNECTING, 2, 3])
def test_join_in_progress_is_given_thirty_seconds(radio, wifi, status):
    wifi.tick(1000, 0)
    radio.stat = status
    wifi.tick(1000 + wlan.JOIN_TIMEOUT_MS - 1, 0)
    assert wifi.last_error == ""
    assert radio.disconnects() == 0
    wifi.tick(1000 + wlan.JOIN_TIMEOUT_MS, 0)
    assert wifi.last_error == "Wi-Fi join timed out"
    assert radio.disconnects() == 1
    assert not wifi.linked()


def test_link_after_join_timeout_cancels_the_pending_rejoin(radio, wifi):
    wifi.tick(0, 0)
    wifi.tick(wlan.JOIN_TIMEOUT_MS, 0)
    radio.up = True
    assert wifi.tick(wlan.JOIN_TIMEOUT_MS + 10, 0) == wlan.UP
    wifi.tick(wlan.JOIN_TIMEOUT_MS + 5000, 0)
    assert radio.joins() == 1


def test_consecutive_failures_back_off_exponentially_to_the_cap(radio, wifi):
    radio.stat = wlan.STAT_NO_AP_FOUND
    now = 0
    wifi.tick(now, 0)
    waits = []
    for _ in range(9):
        wifi.tick(now, 0)  # the join fails at once
        joins = radio.joins()
        start = now
        while radio.joins() == joins:
            now += 500
            wifi.tick(now, 0)
        waits.append(now - start)
    assert waits == [1000, 1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]


def test_backoff_jitter_comes_from_the_random_argument(radio, wifi):
    radio.stat = wlan.STAT_CONNECT_FAIL
    wifi.tick(0, 0)
    wifi.tick(0, 0)
    wifi.tick(1000, 0)
    wifi.tick(1000, 7)  # second failure: 1 s to 2 s, here 1 s + 7 ms
    assert wifi.tick(2006, 0) is None
    assert radio.joins() == 2
    wifi.tick(2007, 0)
    assert radio.joins() == 3


def test_a_successful_link_resets_the_backoff(radio, wifi):
    radio.stat = wlan.STAT_CONNECT_FAIL
    now = 0
    for _ in range(5):
        wifi.tick(now, 0)
        wifi.tick(now, 0)
        now = wifi.retry_at_ms
    wifi.tick(now, 0)
    radio.up = True
    assert wifi.tick(now, 0) == wlan.UP
    radio.up = False
    assert wifi.tick(now + 1, 0) == wlan.DOWN
    # The first delay again, not the sixth.
    joins = radio.joins()
    wifi.tick(now + 1 + 999, 0)
    assert radio.joins() == joins
    wifi.tick(now + 1 + 1000, 0)
    assert radio.joins() == joins + 1


def test_lost_link_is_reported_down_and_rejoined_after_a_backoff_delay(radio, wifi):
    linked(radio, wifi)
    radio.up = False
    assert wifi.tick(1000, 0) == wlan.DOWN
    assert not wifi.linked()
    assert wifi.ever_failed
    assert wifi.last_error == "Wi-Fi link lost"
    assert radio.disconnects() == 1
    assert wifi.tick(1999, 0) is None
    assert radio.joins() == 1
    wifi.tick(2000, 0)
    assert radio.joins() == 2
    radio.up = True
    assert wifi.tick(2500, 0) == wlan.UP
    assert wifi.last_error == ""


def test_a_link_that_keeps_dropping_rejoins_no_faster_than_the_first_delay(radio, wifi):
    linked(radio, wifi)
    now = 0
    for _ in range(3):
        radio.up = False
        now += 10
        assert wifi.tick(now, 0) == wlan.DOWN
        joins = radio.joins()
        wifi.tick(now + 999, 0)
        assert radio.joins() == joins
        now += 1000
        wifi.tick(now, 0)
        assert radio.joins() == joins + 1
        radio.up = True
        assert wifi.tick(now, 0) == wlan.UP


def test_isconnected_raising_counts_as_link_down(radio, wifi):
    linked(radio, wifi)
    radio.isconnected_error = OSError("radio gone")
    assert wifi.tick(1000, 0) == wlan.DOWN
    assert wifi.tick(2000, 0) is None
    assert not wifi.linked()


def test_isconnected_truthy_values_count_as_up(radio, wifi):
    radio.up = 1
    assert wifi.tick(0, 0) == wlan.UP


@pytest.mark.parametrize("failing", ["active_error", "connect_error"])
def test_join_that_cannot_start_waits_for_the_next_backoff(radio, wifi, failing):
    setattr(radio, failing, OSError("EPERM"))
    wifi.tick(0, 0)
    assert wifi.last_error == "Wi-Fi join failed: EPERM"
    assert wifi.ever_failed
    assert radio.disconnects() == 1
    attempts = len(radio.calls)
    wifi.tick(999, 0)
    assert len(radio.calls) == attempts
    setattr(radio, failing, None)
    wifi.tick(1000, 0)
    assert radio.calls[-1] == ("connect", SSID, PASSWORD)


def test_status_raising_counts_as_a_failed_join(radio, wifi):
    wifi.tick(0, 0)
    radio.status_error = OSError("busy")
    wifi.tick(10, 0)
    assert wifi.last_error == "Wi-Fi join failed"
    assert radio.disconnects() == 1


def test_disconnect_raising_is_ignored(radio, wifi):
    radio.disconnect_error = OSError("not associated")
    radio.stat = wlan.STAT_WRONG_PASSWORD
    wifi.tick(0, 0)
    wifi.tick(0, 0)
    assert wifi.last_error == "Wi-Fi password rejected"
    wifi.tick(1000, 0)
    assert radio.joins() == 2


def test_rssi_is_read_only_while_linked(radio, wifi):
    assert wifi.rssi() is None
    wifi.tick(0, 0)
    assert wifi.rssi() is None
    linked(radio, wifi)
    radio.signal = -67
    assert wifi.rssi() == -67


@pytest.mark.parametrize(
    "value",
    [0, 5, True, -60.5, "-60", None, OSError("no rssi"), ValueError("bad param"), TypeError("no args")],
)
def test_rssi_ignores_implausible_or_failing_readings(radio, wifi, value):
    linked(radio, wifi)
    if isinstance(value, Exception):
        radio.rssi_error = value
    else:
        radio.signal = value
    assert wifi.rssi() is None

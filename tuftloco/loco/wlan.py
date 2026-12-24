"""Keeps the badge on Wi-Fi: joins the network from secrets.py, notices when
the link drops and rejoins with backoff."""

from loco.backoff import Backoff

JOIN_TIMEOUT_MS = 30000

# What ``network.WLAN.status()`` reports.
STAT_CONNECT_FAIL = -1
STAT_NO_AP_FOUND = -2
STAT_WRONG_PASSWORD = -3

UNCONFIGURED = "unconfigured"
JOINING = "joining"
WAITING = "waiting"
LINKED = "linked"

# What a tick reports.
UP = "up"
DOWN = "down"

_FAILURES = {
    STAT_CONNECT_FAIL: "Wi-Fi join failed",
    STAT_NO_AP_FOUND: "Wi-Fi network not found",
    STAT_WRONG_PASSWORD: "Wi-Fi password rejected",
}

SIGNAL_LEVELS = ((-60, 3), (-70, 2), (-80, 1))
SIGNAL_WORDS = ("Weak", "Fair", "Good", "Excellent")


def signal_level(rssi):
    """0 (weak) to 3 (excellent) bars for an RSSI in dBm, or None."""
    if rssi is None:
        return None
    for floor, level in SIGNAL_LEVELS:
        if rssi >= floor:
            return level
    return 0


class WifiSupervisor:
    def __init__(self, wlan, ssid, password):
        self.wlan = wlan
        self.ssid = ssid
        self.password = password
        self.state = UNCONFIGURED if not ssid else WAITING
        self.ever_failed = False
        self.deadline_ms = 0
        self.retry_at_ms = 0
        self.backoff = Backoff()
        self.last_error = "" if ssid else "WIFI_SSID is missing from secrets.py"

    def configured(self):
        return self.state != UNCONFIGURED

    def linked(self):
        return self.state == LINKED

    def tick(self, now_ms, random):
        """Advances the join; returns UP or DOWN when the link changes."""
        if self.state == UNCONFIGURED:
            return None
        up = self._up()
        if self.state == LINKED:
            if up:
                return None
            self._failed("Wi-Fi link lost", now_ms, random)
            return DOWN
        if up:
            self.state = LINKED
            self.last_error = ""
            self.backoff.reset()
            return UP
        if self.state == JOINING:
            status = self._status()
            if status in _FAILURES:
                self._failed(_FAILURES[status], now_ms, random)
            elif now_ms >= self.deadline_ms:
                self._failed("Wi-Fi join timed out", now_ms, random)
        elif now_ms >= self.retry_at_ms:
            self._join(now_ms, random)
        return None

    def rssi(self):
        if self.state != LINKED:
            return None
        try:
            value = self.wlan.status("rssi")
        except (OSError, ValueError, TypeError):
            return None
        return value if isinstance(value, int) and value < 0 else None

    def _up(self):
        try:
            return bool(self.wlan.isconnected())
        except OSError:
            return False

    def _status(self):
        try:
            return self.wlan.status()
        except OSError:
            return STAT_CONNECT_FAIL

    def _join(self, now_ms, random):
        self.state = JOINING
        self.deadline_ms = now_ms + JOIN_TIMEOUT_MS
        try:
            self.wlan.active(True)
            self.wlan.connect(self.ssid, self.password)
        except OSError as error:
            self._failed("Wi-Fi join failed: %s" % error, now_ms, random)

    def _failed(self, text, now_ms, random):
        self.ever_failed = True
        self.last_error = text
        try:
            self.wlan.disconnect()
        except OSError:
            pass  # Already down; the retry below starts from scratch either way.
        self.state = WAITING
        self.retry_at_ms = now_ms + self.backoff.next_delay_ms(random)

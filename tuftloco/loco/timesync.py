"""Sets the clock from NTP without blocking the UI.

TLS checks certificate dates, so nothing goes to Spotify until the clock is
trusted: either the RTC already held a plausible date at boot (the badge's
battery-backed RTC keeps time between apps) or an NTP answer arrived. The
clock is resynchronised every six hours.
"""

from loco import clock
from loco.backoff import Backoff

NTP_HOST = "pool.ntp.org"
NTP_PORT = 123
REPLY_TIMEOUT_MS = 3000
RESYNC_MS = 6 * 3600 * 1000
MIN_TRUSTED_YEAR = 2025

IDLE = "idle"
WAITING = "waiting"


class Udp:
    """One NTP exchange over a non-blocking MicroPython UDP socket."""

    def __init__(self):
        import errno
        import socket

        self.errno = errno
        self.socket = socket
        self.sock = None

    def send(self, host, port, packet):
        self.close()
        address = self.socket.getaddrinfo(host, port, 0, self.socket.SOCK_DGRAM)[0]
        self.sock = self.socket.socket(address[0], self.socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.sendto(packet, address[-1])

    def receive(self, size):
        try:
            return self.sock.recv(size)
        except OSError as error:
            if error.errno in (self.errno.EAGAIN, getattr(self.errno, "EWOULDBLOCK", self.errno.EAGAIN)):
                return None
            raise

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass  # The socket is dropped either way.
            self.sock = None


class TimeSync:
    def __init__(self, udp, set_clock, region, zone_minutes, rtc_year):
        self.udp = udp
        self.set_clock = set_clock
        self.region = region
        self.zone_minutes = zone_minutes
        self.trusted = rtc_year >= MIN_TRUSTED_YEAR
        self.state = IDLE
        self.next_at_ms = 0
        self.deadline_ms = 0
        self.synced_ms = None
        self.backoff = Backoff()
        self.last_error = ""

    def tick(self, now_ms, linked, random):
        """Returns True when this tick set the clock."""
        if self.state == WAITING:
            try:
                data = self.udp.receive(clock.NTP_PACKET_SIZE)
            except OSError as error:
                self._failed("NTP receive failed: %s" % error, now_ms, random)
                return False
            if data:
                utc_s = clock.parse_ntp(data)
                if utc_s is None:
                    self._failed("NTP reply unusable", now_ms, random)
                    return False
                return self._adopt(utc_s, now_ms, random)
            if now_ms >= self.deadline_ms:
                self._failed("NTP timed out", now_ms, random)
            return False
        if linked and now_ms >= self.next_at_ms:
            try:
                self.udp.send(NTP_HOST, NTP_PORT, clock.ntp_request())
            except (OSError, IndexError) as error:
                self._failed("NTP send failed: %s" % error, now_ms, random)
                return False
            self.state = WAITING
            self.deadline_ms = now_ms + REPLY_TIMEOUT_MS
        return False

    def stop(self):
        self.udp.close()
        self.state = IDLE

    def _adopt(self, utc_s, now_ms, random):
        self.udp.close()
        self.state = IDLE
        offset = clock.offset_minutes(utc_s, self.region, self.zone_minutes)
        try:
            self.set_clock(clock.local_fields(utc_s, offset))
        except (OSError, ValueError) as error:
            self._failed("setting the clock failed: %s" % error, now_ms, random)
            return False
        self.trusted = True
        self.synced_ms = now_ms
        self.backoff.reset()
        self.last_error = ""
        self.next_at_ms = now_ms + RESYNC_MS
        return True

    def _failed(self, text, now_ms, random):
        self.udp.close()
        self.state = IDLE
        self.last_error = text
        self.next_at_ms = now_ms + self.backoff.next_delay_ms(random)

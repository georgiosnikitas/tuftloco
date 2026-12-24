"""Album art: fetches the playing track's cover from Spotify's image CDN and
decodes it to the size the screen shows it at.

One cover is fetched at a time; when the track changes mid-download the old
answer is discarded. A cover that cannot be fetched or decoded after a few
attempts stays on the generated design for that track.
"""

from loco import net
from loco.backoff import Backoff
from loco.spotify import Request

ART_SIZE = 100
MAX_BODY = 192 * 1024
MAX_ATTEMPTS = 3
HTTPS = "https://"


def split_url(url):
    """``(host, path)`` of an https URL, or None. Host names ignore case,
    so the host comes back lowercased for the trusted-host check."""
    if not isinstance(url, str) or not url.startswith(HTTPS):
        return None
    rest = url[len(HTTPS) :]
    cut = rest.find("/")
    host = (rest if cut < 0 else rest[:cut]).lower()
    path = "/" if cut < 0 else rest[cut:]
    if not host or ":" in host or "@" in host:
        return None
    for ch in path:
        if ord(ch) <= 0x20 or ord(ch) >= 0x7F:
            return None
    return host, path


class Artwork:
    def __init__(self, sender, decode, trusted_host, clock, random):
        self.sender = sender
        self.decode = decode
        self.trusted_host = trusted_host
        self.clock = clock
        self.random = random
        self.url = ""
        self.image = None
        self.loaded_url = ""
        self.requested = ""
        self.attempts = 0
        self.retry_at_ms = 0
        self.backoff = Backoff()
        self.last_error = ""

    def want(self, url):
        """Asks for the cover at ``url`` ("" for none)."""
        if url == self.url:
            return
        self.url = url
        self.attempts = 0
        self.retry_at_ms = 0
        self.backoff.reset()
        if url != self.loaded_url:
            self.image = None
            self.loaded_url = ""

    def current(self):
        """The decoded cover for the wanted URL, or None."""
        return self.image if self.url and self.loaded_url == self.url else None

    def tick(self, now_ms):
        if not self.url or self.loaded_url == self.url or self.requested:
            return
        if self.attempts >= MAX_ATTEMPTS or now_ms < self.retry_at_ms:
            return
        parts = split_url(self.url)
        if parts is None or not self.trusted_host(parts[0]):
            self.attempts = MAX_ATTEMPTS
            self.last_error = "cover host not allowed"
            return
        request = Request(parts[0], "GET", parts[1], [("Accept", "image/jpeg, image/png")])
        sent = self.sender.send(request, self, MAX_BODY, now_ms)
        if sent == net.ACCEPTED:
            self.requested = self.url
        elif sent == net.NO_CONNECTION:
            self._failed("cover connection failed", now_ms)

    def on_response(self, response):
        url = self.requested
        self.requested = ""
        if url != self.url:
            return
        now = self.clock()
        if response.status != 200 or not response.body:
            self._failed("cover HTTP %d" % response.status, now)
            return
        # Free the old cover before decoding the new one.
        self.image = None
        try:
            image = self.decode(response.body, ART_SIZE, ART_SIZE)
        except (ValueError, OSError, MemoryError) as error:
            self._failed("cover decode failed: %s" % error, now)
            return
        self.image = image
        self.loaded_url = url
        self.last_error = ""

    def on_failure(self, failure):
        url = self.requested
        self.requested = ""
        if url == self.url:
            self._failed("cover " + failure, self.clock())

    def _failed(self, text, now_ms):
        self.attempts += 1
        self.last_error = text
        self.retry_at_ms = now_ms + self.backoff.next_delay_ms(self.random())

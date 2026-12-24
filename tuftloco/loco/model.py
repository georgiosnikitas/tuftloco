"""Shared vocabulary, the playback model and the command checks.

Ported from PicoLoco's core (playback_model, command, fixed_string). Text
fields hold at most a fixed number of UTF-8 bytes and are cut on a character
boundary, exactly like PicoLoco's FixedString.
"""

# Status of the remote as a whole.
STARTING = "starting"
UNPROVISIONED = "unprovisioned"
OFFLINE = "offline"
SPOTIFY_UNAVAILABLE = "spotify_unavailable"
AUTH_EXPIRED = "auth_expired"
RATE_LIMITED = "rate_limited"
IDLE = "idle"
NO_ACTIVE_DEVICE = "no_active_device"
PAUSED = "paused"
PLAYING = "playing"

# Command classes: the queue keeps only the latest command of each class.
CLASS_TRANSPORT = "transport"
CLASS_VOLUME = "volume"
CLASS_DEVICE = "device"
CLASSES = (CLASS_TRANSPORT, CLASS_VOLUME, CLASS_DEVICE)

# Command kinds.
PLAY = "play"
PAUSE = "pause"
NEXT = "next"
PREV = "prev"
VOLUME = "volume"
DEVICE = "device"

# Command states.
QUEUED = "queued"
SENT = "sent"
DONE = "done"
FAILED = "failed"
SUPERSEDED = "superseded"

# Why a command was refused or failed.
BAD_REQUEST = "BAD_REQUEST"
ERR_NO_ACTIVE_DEVICE = "NO_ACTIVE_DEVICE"
ERR_RESTRICTED_DEVICE = "RESTRICTED_DEVICE"
ERR_VOLUME_UNSUPPORTED = "VOLUME_UNSUPPORTED"
ERR_RATE_LIMITED = "RATE_LIMITED"
ERR_UNPROVISIONED = "UNPROVISIONED"
ERR_OFFLINE = "OFFLINE"
ERR_AUTH_EXPIRED = "AUTH_EXPIRED"
ERR_STARTING = "STARTING"
ERR_UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT"
ERR_UPSTREAM_REJECTED = "UPSTREAM_REJECTED"

# Upstream outages.
OUTAGE_OFFLINE = "offline"
OUTAGE_SPOTIFY = "spotify_unavailable"

TITLE_CAPACITY = 256
ARTIST_CAPACITY = 256
COVER_URL_CAPACITY = 256
DEVICE_ID_CAPACITY = 64
DEVICE_NAME_CAPACITY = 64
DEVICE_TYPE_CAPACITY = 32
MAX_DEVICES = 16
ARTIST_SEPARATOR = ", "


def class_of(kind):
    if kind == VOLUME:
        return CLASS_VOLUME
    if kind == DEVICE:
        return CLASS_DEVICE
    return CLASS_TRANSPORT


# MicroPython stores a lone surrogate as its 3-byte UTF-8 form and ignores
# the codec arguments; CPython needs "surrogatepass" to count it the same way.
def utf8_len(text):
    return len(text.encode("utf-8", "surrogatepass"))


def fit(text, capacity):
    """The longest prefix of ``text`` whose UTF-8 form fits in ``capacity``
    bytes without splitting a character."""
    data = text.encode("utf-8", "surrogatepass")
    if len(data) <= capacity:
        return text
    end = max(0, capacity)
    while end > 0 and (data[end] & 0xC0) == 0x80:
        end -= 1
    return data[:end].decode("utf-8", "surrogatepass")


def clean_text(text):
    """Display-safe text: control characters become spaces and lone UTF-16
    surrogates become U+FFFD. Surrogate pairs are joined, because
    MicroPython's json decodes ``\\ud83c\\udfb5`` as two separate code
    points."""
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or 0xD800 <= code <= 0xDFFF:
            break
    else:
        return text
    out = []
    chars = list(text)
    i = 0
    count = len(chars)
    while i < count:
        code = ord(chars[i])
        if code < 0x20 or code == 0x7F:
            out.append(" ")
        elif 0xD800 <= code <= 0xDBFF and i + 1 < count and 0xDC00 <= ord(chars[i + 1]) <= 0xDFFF:
            low = ord(chars[i + 1])
            out.append(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)))
            i += 1
        elif 0xD800 <= code <= 0xDFFF:
            out.append("\ufffd")
        else:
            out.append(chars[i])
        i += 1
    return "".join(out)


class Track:
    def __init__(self, title="", artist="", cover_url="", duration_ms=0):
        self.title = title
        self.artist = artist
        self.cover_url = cover_url
        self.duration_ms = duration_ms

    def key(self):
        return (self.title, self.artist, self.cover_url, self.duration_ms)

    def __repr__(self):
        return "Track(%r, %r, %r, %r)" % self.key()


class Device:
    def __init__(self, id="", name="", type="", active=False, restricted=False, supports_volume=False):
        self.id = id
        self.name = name
        self.type = type
        self.active = active
        self.restricted = restricted
        self.supports_volume = supports_volume

    def key(self):
        return (self.id, self.name, self.type, self.active, self.restricted, self.supports_volume)

    def copy(self):
        return Device(*self.key())

    def __repr__(self):
        return "Device(%r, %r, %r, %r, %r, %r)" % self.key()


class Volume:
    def __init__(self, supported=False, percent=None):
        self.supported = supported
        self.percent = percent

    def key(self):
        return (self.supported, self.percent)

    def __repr__(self):
        return "Volume(%r, %r)" % self.key()


class Model:
    """What the remote currently believes about Spotify. ``seq`` grows on
    every visible change."""

    def __init__(self):
        self.status = STARTING
        self.seq = 0
        self.last_success_ms = None
        self.retry_until_ms = 0
        self.track = None
        self.progress_ms = 0
        self.active_device_id = ""
        self.volume = Volume()
        self.devices = []

    def retry_after_s(self, now_ms):
        if self.status != RATE_LIMITED or now_ms >= self.retry_until_ms:
            return 0
        return (self.retry_until_ms - now_ms + 999) // 1000


def active_device(model):
    for device in model.devices:
        if device.active:
            return device
    return None


def find_device(model, device_id):
    if not device_id:
        return None
    for device in model.devices:
        if device.id == device_id:
            return device
    return None


def check_ready(status):
    if status == UNPROVISIONED:
        return ERR_UNPROVISIONED
    if status == AUTH_EXPIRED:
        return ERR_AUTH_EXPIRED
    if status == STARTING:
        return ERR_STARTING
    if status == OFFLINE:
        return ERR_OFFLINE
    if status == RATE_LIMITED:
        return ERR_RATE_LIMITED
    return None


def check_transport_target(device):
    if device is None:
        return ERR_NO_ACTIVE_DEVICE
    if device.restricted:
        return ERR_RESTRICTED_DEVICE
    return None


def check_transport(status, active):
    if status == NO_ACTIVE_DEVICE:
        return ERR_NO_ACTIVE_DEVICE
    return check_ready(status) or check_transport_target(active)


def check_device(status, target):
    return check_ready(status) or check_transport_target(target)


def check_volume_target(active, volume):
    refused = check_transport_target(active)
    if refused:
        return refused
    if not volume.supported or volume.percent is None:
        return ERR_VOLUME_UNSUPPORTED
    return None


def check_volume(status, active, volume):
    return check_transport(status, active) or check_volume_target(active, volume)

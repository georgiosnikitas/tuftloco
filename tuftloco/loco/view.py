"""What each part of the screen says, worked out from the console: plain
data for ``render`` to draw, so all the wording is unit tested.

Text from Spotify goes out as it came; ``render`` makes it printable.
"""

from loco import clock, wlan
from loco import console as c
from loco import engine as e
from loco import model as m
from loco import store as st

# Tone names (``theme.TONES`` maps them to palette colours) and LED colours.
RED = "red"
PEACH = "peach"
MAUVE = "mauve"
GREEN = "green"

# Icons (see ``icons.ICONS``) and key glyphs (``icons.GLYPHS``).
SPEAKER = "Speaker"
DEVICE_ICONS = ("Speaker", "Computer", "Smartphone", "TV")
NO_DEVICE = "None"
LOCK = "Lock"
MENU_ICONS = {c.DEVICES: SPEAKER, c.LEDS: "Leds", c.THEME: "Theme", c.DIAG: "Diag", c.COFFEE: "Coffee"}

PREV = "prev"
NEXT = "next"
PLAY = "play"
PAUSE = "pause"
BACK = "back"
ARROW = "arrow"

# The demo's inline separator; the font has the middle dot.
SEP = " \u00b7 "

LIST_TITLES = {c.DEVICES: "Devices", c.MENU: "Menu", c.DIAG: "Diagnostics", c.COFFEE: "Buy me a coffee"}

CONN_STATUS = {
    c.CONNECTING: "Connecting...",
    c.OK: "Connected",
    c.WIFI: "Wi-Fi unreachable",
    c.SPOTIFY: "Spotify unavailable",
    c.AUTH: "Authorization expired",
    c.SETUP: "Not set up",
}

SETUP_BANNER = "Run tools/auth_helper.py on your PC, update secrets.py and restart TuftLoco."
WIFI_BANNER = "Add WIFI_SSID and WIFI_PASSWORD to secrets.py and restart TuftLoco."
NO_WIFI_SETUP = "Add your Wi-Fi to secrets.py"
NO_SPOTIFY_SETUP = "Run tools/auth_helper.py on your PC."
LOOKING_TEXT = "Looking for devices..."
NO_DEVICES_TEXT = "No devices found - open Spotify on your phone, computer, or speaker."


def mmss(ms):
    s = max(0, ms // 1000)
    return "%02d:%02d" % (s // 60, s % 60)


def seconds(ms):
    """``1.2s``."""
    return "%.1fs" % (max(0, ms) / 1000)


def ago(ms):
    """A short age: ``12s``, ``4m``, ``3h``."""
    s = max(0, ms) // 1000
    if s < 60:
        return "%ds" % s
    if s < 3600:
        return "%dm" % (s // 60)
    return "%dh" % (s // 3600)


def volume_readout(percent):
    if percent is None:
        return "-"
    return "Mute" if percent == 0 else "%d%%" % percent


def battery_readout(percent):
    return "-" if percent is None else "%d%%" % percent


def device_icon(device_type):
    return device_type if device_type in DEVICE_ICONS else SPEAKER


def led_tone(console):
    conn = console.conn
    if conn in (c.WIFI, c.SPOTIFY, c.AUTH, c.SETUP):
        return RED
    if conn in (c.CONNECTING, c.RATE):
        return PEACH
    if console.active_device() is None or console.model.track is None:
        return MAUVE
    return GREEN if console.is_playing() else PEACH


# -- the header


class Header:
    def __init__(self, simulated, out_name, out_icon, led, wifi_up, wifi_level, battery, usb, clock_text):
        self.simulated = simulated
        self.out_name = out_name
        self.out_icon = out_icon
        self.led = led
        self.wifi_up = wifi_up
        # 0 (weak) to 3 bars.
        self.wifi_level = wifi_level
        self.battery = battery
        self.usb = usb
        self.clock_text = clock_text


def wifi_level(console):
    """``(up, bars)``: an unknown RSSI on a live link shows full bars."""
    if not console.link.wifi.linked():
        return False, 0
    level = wlan.signal_level(console.rssi)
    return True, 3 if level is None else level


def header(console):
    device = console.active_device()
    if console.conn == c.CONNECTING:
        name = "Connecting..."
    elif device is not None:
        name = device.name
    else:
        name = "No Active Device"
    up, level = wifi_level(console)
    return Header(
        console.simulated,
        name,
        device_icon(device.type) if device is not None else NO_DEVICE,
        led_tone(console),
        up,
        level,
        console.battery,
        console.usb,
        clock.clock_text(console.local_time()) or "--:--",
    )


def battery_tone(percent, usb):
    if usb:
        return GREEN
    if percent is not None and percent <= 10:
        return RED
    if percent is not None and percent <= 20:
        return PEACH
    return None


# -- Now Playing


class NowView:
    def __init__(self):
        self.title = ""
        self.artist = ""
        self.chip = ""
        self.chip_tone = MAUVE
        self.track = None
        self.playing = False
        self.progress_ms = 0
        self.duration_ms = 0
        self.fail_note = ""
        self.volume = None
        self.volume_off = True
        self.volume_pending = False


def now_view(console, now):
    v = NowView()
    conn = console.conn
    if conn == c.CONNECTING:
        v.title, v.artist, v.chip, v.chip_tone = "Connecting...", "Talking to Spotify over Wi-Fi", "Wait", PEACH
    elif conn == c.WIFI:
        v.title, v.artist = "Can't reach the Wi-Fi", "Check the router. Retrying..."
        v.chip, v.chip_tone = "Offline", RED
    elif conn == c.SPOTIFY:
        v.title, v.artist, v.chip, v.chip_tone = "Spotify isn't responding", "Retrying...", "Error", RED
    elif conn == c.AUTH:
        v.title, v.artist, v.chip, v.chip_tone = "Spotify needs re-authorizing", NO_SPOTIFY_SETUP, "Auth", RED
    elif conn == c.SETUP:
        hint = NO_SPOTIFY_SETUP if console.link.wifi.configured() else NO_WIFI_SETUP
        v.title, v.artist, v.chip, v.chip_tone = "Set up TuftLoco", hint, "Setup", RED
    else:
        device = console.active_device()
        track = console.model.track
        if device is None:
            v.title, v.artist, v.chip, v.chip_tone = "Nothing playing", c.NO_DEVICE_TEXT, "No device", MAUVE
        elif track is None:
            v.title, v.artist = "Spotify Idle", "Press B to play, or hold A for speakers."
            v.chip, v.chip_tone = "Idle", MAUVE
        else:
            v.track = track
            v.title = track.title
            v.artist = c.restricted_text(device) if device.restricted else track.artist
            playing = console.is_playing()
            v.chip, v.chip_tone = ("Now Playing", GREEN) if playing else ("Paused", PEACH)
            v.playing = playing
            v.progress_ms = console.progress(now)
            v.duration_ms = track.duration_ms
        if conn == c.RATE:
            v.chip, v.chip_tone = "Wait %ds" % console.rate_seconds(now), PEACH
    if console.transport is not None and conn == c.OK:
        v.chip, v.chip_tone = "Sending...", PEACH
    v.fail_note = console.fail_note
    v.volume = console.shown_volume()
    v.volume_off = v.volume is None or console.block_reason(c.VOLUME, None, now) is not None
    v.volume_pending = console.vol_target is not None
    return v


# -- the keys


class Key:
    def __init__(self, text, glyph=None, pending=False, off=False, primary=False):
        self.text = text
        self.glyph = glyph
        self.pending = pending
        self.off = off
        self.primary = primary


BLANK = Key("")


def keys(console, now):
    screen = console.screen_id()
    if screen == c.NOW:
        t = console.transport
        kind = t.kind if t is not None else None
        pause = console.toggle_kind() == m.PAUSE
        return [
            Key("Prev", PREV, kind == m.PREV, console.block_reason(c.TRANSPORT, m.PREV, now) is not None),
            Key(
                "Pause" if pause else "Play",
                PAUSE if pause else PLAY,
                kind in (m.PLAY, m.PAUSE),
                console.block_reason(c.TRANSPORT, c.TOGGLE, now) is not None,
                True,
            ),
            Key("Next", NEXT, kind == m.NEXT, console.block_reason(c.TRANSPORT, m.NEXT, now) is not None),
        ]
    back = Key("Back", BACK)
    if screen in (c.DEVICES, c.MENU):
        return [back, Key("Select", primary=True), BLANK]
    if screen == c.DIAG:
        return [back, Key("Sync", primary=True), Key("Live" if console.simulated else "Sim", ARROW)]
    return [back, BLANK, BLANK]


# -- the lists


class Row:
    def __init__(self, icon, label, sub="", selected=False, active=False, connecting=False, restricted=False):
        self.icon = icon
        self.label = label
        self.sub = sub
        self.selected = selected
        self.active = active
        self.connecting = connecting
        self.restricted = restricted


def devices_listed(console):
    return console.engine.devices_known() or bool(console.devices())


def menu_rows(console):
    selected = console.selected_index(c.MENU)
    subs = {
        c.DEVICES: "%d available" % len(console.devices()) if devices_listed(console) else "",
        c.LEDS: "On" if console.leds else "Off",
        c.THEME: "Latte" if console.theme == st.LATTE else "Macchiato",
        c.DIAG: "Simulator" if console.simulated else "Live",
        c.COFFEE: "",
    }
    labels = {
        c.DEVICES: "Devices",
        c.LEDS: "LEDs",
        c.THEME: "Theme",
        c.DIAG: "Diagnostics",
        c.COFFEE: "Buy me a coffee",
    }
    return [Row(MENU_ICONS[item], labels[item], subs[item], i == selected) for i, item in enumerate(c.MENU_ITEMS)]


def device_sub(device, connecting):
    if connecting:
        return "Connecting..."
    if device.active:
        return "Active"
    if device.restricted:
        return "Restricted"
    return device.type if device.supports_volume else device.type + SEP + "no volume"


def device_rows(console):
    selected = console.selected_index(c.DEVICES)
    switching = console.transfer.device_id if console.transfer is not None else None
    rows = []
    for i, device in enumerate(console.devices()):
        connecting = device.id == switching
        rows.append(
            Row(
                LOCK if device.restricted else device_icon(device.type),
                device.name,
                device_sub(device, connecting),
                i == selected,
                device.active,
                connecting,
                device.restricted,
            )
        )
    return rows


def devices_empty(console):
    """The card shown instead of an empty list, or None."""
    if console.devices():
        return None
    if console.conn in (c.AUTH, c.SETUP):
        return c.CONN_TEXT[console.conn]
    return NO_DEVICES_TEXT if console.engine.devices_known() else LOOKING_TEXT


def list_badge(console):
    screen = console.screen_id()
    if screen == c.DEVICES:
        return "%d available" % len(console.devices()) if devices_listed(console) else ""
    if screen == c.DIAG:
        return "Simulator" if console.simulated else "Live"
    return ""


# -- diagnostics


def wifi_text(console):
    wifi = console.link.wifi
    if wifi.linked():
        rssi = console.rssi
        if rssi is None:
            return "Connected"
        return "%d dBm%s%s" % (rssi, SEP, wlan.SIGNAL_WORDS[wlan.signal_level(rssi)])
    if not wifi.configured():
        return "Not configured"
    return "Disconnected" if wifi.ever_failed else "Connecting..."


def battery_text(console):
    if console.battery is None:
        return "-"
    return "%d%%%s%s" % (console.battery, SEP, "charging (USB)" if console.usb else "on battery")


def clock_sync_text(console, now):
    sync = console.link.timesync
    if sync.synced_ms is not None:
        return "NTP, %s ago" % ago(now - sync.synced_ms)
    return "RTC, waiting for NTP" if sync.trusted else "waiting for NTP"


def last_poll_text(console, now):
    parts = []
    status = console.engine.dispatcher.last_status
    if status is not None:
        parts.append("HTTP %d" % status)
    success = console.model.last_success_ms
    if success is not None:
        parts.append("ok %s ago" % seconds(now - success))
    return SEP.join(parts) or "-"


def next_poll_text(console, now):
    state, ms = console.engine.next_poll(now)
    if state == e.STOPPED:
        return "stopped"
    if state == e.IN_FLIGHT:
        return "in flight"
    return seconds(ms)


def pending_text(console):
    t = console.transport
    if t is not None:
        return t.kind + SEP + ("accepted" if t.accepted else "sending")
    if console.vol_pending is not None:
        return "volume %d%%" % console.vol_pending.value
    if console.transfer is not None:
        return "transfer to " + console.transfer.name
    return "none"


def last_error_text(console, now):
    last = console.engine.last_error()
    if last is None:
        return "none"
    return "%s ago: %s" % (ago(now - last[1]), last[0])


def diag_rows(console, now):
    if console.simulated:
        mode = "Simulator - sends nothing"
    else:
        mode = "Live"
    if console.conn == c.RATE:
        status = "Rate limited%s%ds" % (SEP, console.rate_seconds(now))
    else:
        status = CONN_STATUS[console.conn]
    return [
        ("Mode", mode),
        ("Status", status),
        ("Wi-Fi", wifi_text(console)),
        ("Battery", battery_text(console)),
        ("Clock", clock_sync_text(console, now)),
        ("Last poll", last_poll_text(console, now)),
        ("Next poll", next_poll_text(console, now)),
        ("Pending", pending_text(console)),
        ("Last error", last_error_text(console, now)),
    ]


def diag_banner(console):
    if console.conn == c.AUTH:
        return SETUP_BANNER
    if console.conn == c.SETUP:
        return SETUP_BANNER if console.link.wifi.configured() else WIFI_BANNER
    return None


def log_lines(console, now):
    """The event log, newest first."""
    return ["%s %s %s" % (ago(now - at), level, text) for at, level, text in reversed(console.engine.log.entries)]

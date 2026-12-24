"""Puts TuftLoco together and runs it one frame at a time.

``build`` wires the modules to what the badge provides. The entry module
(``tuftloco/__init__.py``) passes the real MicroPython objects; the tests
pass fakes. ``App.update`` is the firmware's per-frame callback: it reads
the buttons, advances the console, sets the case lights and draws.
"""

from loco import artwork as art
from loco import buttons as b
from loco import config, engine, lights, net, roots, sim, timesync, tokens, upstream, wlan
from loco import console as c
from loco import store as st

BATTERY_EVERY_MS = 5000
ART_HOST = "i.scdn.co"


def trusted_art_host(host):
    """Covers come from Spotify's image CDN, whose roots are pinned."""
    return host == ART_HOST


def clock_setter(mcu_rtc, board_rtc=None):
    """TimeSync's ``set_clock``: sets the microcontroller's RTC, which
    ``time.localtime`` reads, then copies it into the battery-backed RTC
    (the firmware's ``rtc``) so the time survives a reset. Both keep local
    time, as the firmware's clock app does."""

    def set_clock(fields):
        year, month, day, hour, minute, second, weekday = fields
        mcu_rtc.datetime((year, month, day, weekday, hour, minute, second, 0))
        if board_rtc is not None:
            board_rtc.localtime_to_rtc()

    return set_clock


def build(secrets, clock, random, local_time, set_clock, wlan_if, udp, platform, decode, fs, opener=open):
    """The console, wired up.

    - ``secrets``: the firmware's secrets module, or None;
    - ``clock()``: monotonic milliseconds; ``random()``: a non-negative int;
    - ``local_time()``: ``time.localtime()``; ``set_clock(fields)``: see
      ``clock_setter``;
    - ``wlan_if``: the station ``network.WLAN``; ``udp``: a
      ``timesync.Udp``; ``platform``: a ``net.Platform``;
    - ``decode(data, width, height)``: an image from PNG or JPEG bytes;
    - ``fs`` and ``opener``: ``os`` and ``open``, for the store.
    """
    cfg = config.load(secrets)
    log = upstream.Log(clock)
    store = st.Store(fs, opener=opener)
    store.load()
    store.bind(cfg.refresh_token)
    wifi = wlan.WifiSupervisor(wlan_if, cfg.ssid, cfg.password)
    sync = timesync.TimeSync(udp, set_clock, cfg.region, cfg.zone_minutes, local_time()[0])
    link = engine.Link(wifi, sync, log, random)

    def make_engine(simulated):
        if simulated:
            world = sim.SimWorld(clock())
            manager = tokens.TokenManager(sim.SIM_REFRESH_TOKEN)
            return engine.Engine(
                sim.SimSender(world), manager, sim.SIM_CLIENT_ID, engine.NullStore(), clock, random, log, True, link
            )
        # Each live session gets its own connections; the stopped one's are
        # closed and dropped with it.
        sender = net.Sender(platform, roots.roots_for)
        artwork = art.Artwork(sender, decode, trusted_art_host, clock, random)
        manager = tokens.TokenManager(store.refresh_token(cfg.refresh_token))
        return engine.Engine(sender, manager, cfg.client_id, store, clock, random, log, False, link, artwork)

    return c.Console(link, make_engine, store, clock, local_time)


class App:
    """One frame: buttons, then the console, then the lights and the screen."""

    def __init__(self, console, renderer, badge, pins, clock):
        """``pins`` pairs each button pin with its name in ``buttons``;
        ``badge`` provides ``held(pin)``, ``battery_level()``,
        ``usb_connected()`` and ``caselights(level)``."""
        self.console = console
        self.renderer = renderer
        self.badge = badge
        self.pins = pins
        self.clock = clock
        self.keypad = b.Keypad(console)
        self.lights = lights.CaseLights(badge)
        self.battery_due_ms = None

    def held(self):
        return {name for pin, name in self.pins if self.badge.held(pin)}

    def update(self):
        now = self.clock()
        if self.battery_due_ms is None or now >= self.battery_due_ms:
            self.battery_due_ms = now + BATTERY_EVERY_MS
            self.console.set_battery(self.badge.battery_level(), self.badge.usb_connected())
        held = self.held()
        self.keypad.update(held, now)
        self.console.tick()
        self.lights.update(self.console, now)
        self.renderer.render(self.console, now, held)

    def stop(self):
        """Puts the lights out and closes the connections; the firmware
        resets the badge next, so this has to be quick."""
        self.lights.off()
        self.console.stop()

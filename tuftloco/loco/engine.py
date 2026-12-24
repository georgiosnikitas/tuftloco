"""Everything below the screen.

``Link`` keeps the badge on Wi-Fi with a trusted clock; it runs in both
modes, so the header's Wi-Fi and clock stay live in the simulator too.
``Engine`` is one session with Spotify (or the simulator): the model, the
command queue and the dispatcher that talks upstream. Switching modes stops
one engine and starts another; the token manager outlives them, so a
rotated refresh token is never lost to a mode switch.
"""

from loco import config as cfg
from loco import model as m
from loco import upstream as up
from loco import wlan
from loco.commands import CommandQueue
from loco.poller import Poller
from loco.scheduler import Scheduler

# Where the next playback poll stands.
STOPPED = "stopped"
IN_FLIGHT = "in_flight"
WAITING = "waiting"


class NullStore:
    """The simulator's store: its tokens are not worth keeping."""

    def save_refresh_token(self, token):
        return True


class Link:
    def __init__(self, wifi, timesync, log, random):
        self.wifi = wifi
        self.timesync = timesync
        self.log = log
        self.random = random
        self.wifi_error = wifi.last_error
        self.time_error = ""
        if self.wifi_error:
            log.write(up.ERROR, self.wifi_error)

    def tick(self, now_ms):
        """Advances Wi-Fi and the clock; returns ``wlan.UP`` or
        ``wlan.DOWN`` when the link changed on this tick."""
        event = self.wifi.tick(now_ms, self.random())
        if event == wlan.UP:
            self.log.write(up.INFO, "Wi-Fi connected")
        if self.wifi.last_error != self.wifi_error:
            self.wifi_error = self.wifi.last_error
            if self.wifi_error:
                self.log.write(up.WARN, self.wifi_error)
        if self.timesync.tick(now_ms, self.wifi.linked(), self.random()):
            self.log.write(up.INFO, "clock set from NTP")
        if self.timesync.last_error != self.time_error:
            self.time_error = self.timesync.last_error
            if self.time_error:
                self.log.write(up.WARN, self.time_error)
        return event

    def ready(self):
        return self.wifi.linked() and self.timesync.trusted

    def stop(self):
        self.timesync.stop()


class Engine:
    def __init__(self, sender, tokens, client_id, store, clock, random, log, simulated, link=None, artwork=None):
        self.sender = sender
        self.tokens = tokens
        self.clock = clock
        self.random = random
        self.log = log
        self.simulated = simulated
        self.link = link
        self.artwork = artwork
        self.model = m.Model()
        self.commands = CommandQueue()
        if tokens.auth_expired:
            boot = m.AUTH_EXPIRED
        else:
            boot = cfg.boot_status(tokens.refresh_token, client_id)
        self.poller = Poller(self.model, boot)
        self.scheduler = Scheduler(tokens)
        self.dispatcher = up.Dispatcher(
            sender, self.scheduler, tokens, self.poller, self.commands, store, client_id, clock, random, log
        )
        self.stopped = False

    def ready(self):
        return self.simulated or (self.link is not None and self.link.ready())

    def tick(self, link_event=None):
        if self.stopped:
            return
        now = self.clock()
        # The simulator never touches the network, so a lost link is moot.
        if link_event == wlan.DOWN and not self.simulated:
            self.sender.close_all("Wi-Fi link lost")
            self.poller.upstream_failed(m.OUTAGE_OFFLINE, now)
        ready = self.ready()
        if not self.simulated:
            self.sender.trusted = ready
        # The screen always shows the state, so it always counts as read.
        self.poller.state_read(now)
        self.sender.poll(now)
        self.dispatcher.poll(ready)
        if self.artwork is not None:
            track = self.model.track
            self.artwork.want(track.cover_url if track is not None else "")
            if ready:
                self.artwork.tick(now)

    def stop(self):
        self.stopped = True
        # Nothing waits for the answers any more, so closing the connections
        # must not log failures into the log the next engine shares.
        self.dispatcher.abandon()
        self.sender.close_all("stopped")

    # -- commands from the screen

    def transport(self, kind):
        """Queues play, pause, next or previous: ``(id, None)``, or
        ``(0, error)`` when it cannot be sent now."""
        error = m.check_transport(self.model.status, m.active_device(self.model))
        if error:
            return 0, error
        return self.commands.enqueue(kind, self.clock())[0], None

    def set_volume(self, percent):
        model = self.model
        error = m.check_volume(model.status, m.active_device(model), model.volume)
        if error:
            return 0, error
        if not 0 <= percent <= 100:
            return 0, m.BAD_REQUEST
        return self.commands.enqueue_volume(percent, self.clock())[0], None

    def transfer(self, device_id):
        error = m.check_device(self.model.status, m.find_device(self.model, device_id))
        if error:
            return 0, error
        return self.commands.enqueue_device(device_id, self.clock())[0], None

    def command_state(self, command_id, kind):
        return self.commands.state_of(command_id, m.class_of(kind))

    def sync(self):
        self.poller.poll_now(self.clock())

    # -- diagnostics

    def playback(self):
        """The playback status from Spotify's last answer, underneath any
        outage or rate limit the published status shows instead."""
        return self.poller.base

    def devices_known(self):
        """True once a device list has arrived."""
        return self.poller.devices_known

    def next_poll(self, now_ms):
        """``(state, ms)`` of the next playback poll: STOPPED, IN_FLIGHT, or
        WAITING with the milliseconds left."""
        poller = self.poller
        if poller.blocked() or not self.ready():
            return STOPPED, 0
        if poller.in_flight:
            return IN_FLIGHT, 0
        return WAITING, max(0, max(poller.next_poll_ms, self.model.retry_until_ms) - now_ms)

    def pending(self):
        """The command on the wire or waiting, or None."""
        return self.commands.in_flight() or self.commands.next()

    def last_error(self):
        """``(text, at_ms)`` of the newest problem, or None."""
        best = None
        for entry in reversed(self.log.entries):
            if entry[1] != up.INFO:
                best = (entry[2], entry[0])
                break
        sent = self.sender.last_error()
        if sent is not None and (best is None or sent[1] >= best[1]):
            best = sent
        return best

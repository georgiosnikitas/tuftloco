"""Sends the upstream requests one at a time and folds every answer back
into the core (PicoLoco adapters/spotify/upstream_dispatcher).

The loop calls ``poll(ready)`` every frame; the sender reports each
request's end through ``on_response`` or ``on_failure``. Token renewal comes
first, a request answered 401 is replayed once after a renewal, queued
commands go before polls, and nothing is sent while Spotify's Retry-After
runs.
"""

from loco import model as m
from loco import net, spotify
from loco import poller as p
from loco import scheduler as s
from loco import tokens as t
from loco.commands import overdue

# What is on the wire, or held for a replay.
NONE = "none"
REFRESH = "refresh"
POLL = "poll"
DEVICES = "devices"
COMMAND = "command"

API_MAX_BODY = 32 * 1024
ACCOUNTS_MAX_BODY = 8 * 1024
LOG_CAPACITY = 32

INFO = "info"
WARN = "warn"
ERROR = "error"


class Log:
    """The last few events, newest last, for the Diagnostics screen."""

    def __init__(self, clock, capacity=LOG_CAPACITY):
        self.clock = clock
        self.capacity = capacity
        self.entries = []

    def write(self, level, text):
        self.entries.append((self.clock(), level, text))
        if len(self.entries) > self.capacity:
            self.entries.pop(0)

    def latest(self, level=None):
        for entry in reversed(self.entries):
            if level is None or entry[1] == level:
                return entry
        return None


def reason_for(failure):
    if failure == net.TIMEOUT:
        return "timeout"
    return "bad_response" if failure == net.BAD_RESPONSE else "connection"


def outage_for(failure):
    return m.OUTAGE_OFFLINE if failure == net.CONNECTION_LOST else m.OUTAGE_SPOTIFY


def command_error_for(failure):
    if failure == net.TIMEOUT:
        return m.ERR_UPSTREAM_TIMEOUT
    return m.ERR_UPSTREAM_REJECTED if failure == net.BAD_RESPONSE else m.ERR_OFFLINE


def revalidate(command, model):
    """Why ``command`` can no longer be sent, or None. The target, the
    active device or its volume may have changed since it was accepted."""
    if command.kind == m.DEVICE:
        return m.check_transport_target(m.find_device(model, command.device_id))
    if command.kind == m.VOLUME:
        return m.check_volume_target(m.active_device(model), model.volume)
    return m.check_transport_target(m.active_device(model))


def invalid_reason(kind, error):
    if error == m.ERR_NO_ACTIVE_DEVICE:
        return "device_gone" if kind == m.DEVICE else "no_active_device"
    return "volume_unsupported" if error == m.ERR_VOLUME_UNSUPPORTED else "restricted_device"


class Dispatcher:
    def __init__(self, sender, scheduler, tokens, poller, commands, store, client_id, clock, random, log):
        self.sender = sender
        self.scheduler = scheduler
        self.tokens = tokens
        self.poller = poller
        self.commands = commands
        self.store = store
        self.client_id = client_id
        self.clock = clock
        self.random = random
        self.log = log
        self.in_flight = NONE
        self.held = NONE
        self.last_status = None

    # -- the loop

    def poll(self, ready):
        self.save_if_due()
        now = self.clock()
        self.poller.tick(now)
        self.expire_commands(now)
        # Nothing goes to Spotify while it has asked us to slow down.
        if not ready or self.poller.rate_limit_pending(now):
            return
        due = self.poller.next_due(now)
        step = self.scheduler.next(now, self.commands.waiting(), due != p.DUE_NONE)
        if step == s.REFRESH:
            self.send_refresh(now)
        elif step == s.REPLAY:
            if self.held == COMMAND:
                self.send_command(True)
            elif self.held == DEVICES:
                self.send_devices(now)
            else:
                self.send_poll(now)
        elif step == s.COMMAND:
            self.send_command(False)
        elif step == s.POLL:
            if due == p.DUE_DEVICES:
                self.send_devices(now)
            else:
                self.send_poll(now)

    # -- sender callbacks

    def abandon(self):
        """Forgets the request on the wire, so its loss reports nothing."""
        self.in_flight = NONE
        self.held = NONE

    def on_response(self, response):
        failed = self.in_flight
        self.in_flight = NONE
        if failed != NONE:
            self.last_status = response.status
        if failed == REFRESH:
            self.finish_refresh(spotify.parse_token_reply(response), response.status)
        elif failed == POLL:
            self.finish_poll(response)
        elif failed == DEVICES:
            self.finish_devices(response)
        elif failed == COMMAND:
            self.finish_command(response)

    def on_failure(self, failure):
        failed = self.in_flight
        self.in_flight = NONE
        if failed != NONE:
            self.poller.upstream_failed(outage_for(failure), self.clock())
        reason = reason_for(failure)
        if failed == REFRESH:
            self.fail_refresh(reason)
        elif failed == POLL:
            self.scheduler.request_failed()
            self.fail_poll(reason)
        elif failed == DEVICES:
            self.scheduler.request_failed()
            self.fail_devices(reason)
        elif failed == COMMAND:
            self.scheduler.request_failed()
            self.fail_command(command_error_for(failure), reason)

    # -- sending

    def save_if_due(self):
        if not self.tokens.persist_due:
            return
        saved = self.store.save_refresh_token(self.tokens.refresh_token)
        self.tokens.persist_finished(saved)
        if saved:
            self.log.write(INFO, "refresh token saved")
        else:
            self.log.write(ERROR, "refresh token save failed")

    def expire_commands(self, now):
        waiting = self.poller.rate_limit_pending(now)
        error = m.ERR_RATE_LIMITED if waiting else m.ERR_UPSTREAM_TIMEOUT
        reason = "rate_limited" if waiting else "expired"
        queued = self.commands.next()
        while queued is not None and overdue(queued, now):
            self.fail_unsent(error, reason)
            queued = self.commands.next()
        held = self.commands.in_flight() if self.held == COMMAND else None
        if held is not None and overdue(held, now):
            self.held = NONE
            # Its renewal may still finish, but no replay follows.
            self.scheduler.drop_held()
            self.fail_command(error, reason)

    def _send(self, request, max_body):
        if request is None:
            return net.NO_CONNECTION
        return self.sender.send(request, self, max_body, self.clock())

    def send_refresh(self, now):
        sent = self._send(spotify.refresh_request(self.client_id, self.tokens.refresh_token), ACCOUNTS_MAX_BODY)
        if sent == net.ACCEPTED:
            self.scheduler.refresh_sent(now)
            self.in_flight = REFRESH
        elif sent == net.NO_CONNECTION:
            self.scheduler.refresh_sent(now)
            self.poller.upstream_failed(m.OUTAGE_OFFLINE, now)
            self.fail_refresh("connection")
        # BUSY and NOT_TRUSTED are not attempts: a later poll sends it.

    def send_poll(self, now):
        sent = self._send(spotify.player_request(self.tokens.access_token), API_MAX_BODY)
        if sent == net.ACCEPTED:
            self.scheduler.request_sent()
            self.held = NONE
            # Every send counts, a replay included, for the minimum gap.
            self.poller.poll_sent(now)
            self.in_flight = POLL
        elif sent == net.NO_CONNECTION:
            self.scheduler.request_sent()
            self.scheduler.request_failed()
            self.held = NONE
            self.poller.upstream_failed(m.OUTAGE_OFFLINE, now)
            self.fail_poll("connection")

    def send_devices(self, now):
        sent = self._send(spotify.devices_request(self.tokens.access_token), API_MAX_BODY)
        if sent == net.ACCEPTED:
            self.scheduler.request_sent()
            self.held = NONE
            self.poller.devices_sent(now)
            self.in_flight = DEVICES
        elif sent == net.NO_CONNECTION:
            self.scheduler.request_sent()
            self.scheduler.request_failed()
            self.held = NONE
            self.poller.upstream_failed(m.OUTAGE_OFFLINE, now)
            self.fail_devices("connection")

    def send_command(self, replay):
        command = self.commands.in_flight() if replay else self.commands.next()
        if command is None:
            return
        # A replay ends the command in flight; a first attempt fails it unsent.
        fail = self.fail_command if replay else self.fail_unsent
        if not replay:
            invalid = revalidate(command, self.poller.model)
            if invalid:
                fail(invalid, invalid_reason(command.kind, invalid))
                return
        sent = self._send(spotify.command_request(command, self.tokens.access_token), API_MAX_BODY)
        if sent == net.ACCEPTED:
            self.scheduler.request_sent()
            self.held = NONE
            if not replay:
                self.commands.sent()
            self.in_flight = COMMAND
        elif sent == net.NO_CONNECTION:
            self.scheduler.request_sent()
            self.scheduler.request_failed()
            self.held = NONE
            self.poller.upstream_failed(m.OUTAGE_OFFLINE, self.clock())
            fail(m.ERR_OFFLINE, "connection")
        # BUSY and NOT_TRUSTED: it stays queued, or held, and its deadline runs on.

    # -- answers

    def finish_refresh(self, reply, http_status):
        now = self.clock()
        renewal = self.scheduler.refresh_finished(reply, now, self.random())
        if renewal == t.RENEWED:
            self.log.write(INFO, "token renewed")
        elif renewal == t.FAILED:
            self.poller.upstream_failed(m.OUTAGE_SPOTIFY, now)
            if http_status == 200:
                self.log.write(WARN, "token renewal failed: unusable reply")
            else:
                self.log.write(WARN, "token renewal failed: HTTP %d" % http_status)
        elif renewal == t.RATE_LIMITED:
            self.poller.rate_limited(reply.retry_after_s, now, self.random())
            self.log.write(WARN, "token renewal rate limited for %d s" % self.tokens.retry_after_s)
        elif renewal == t.AUTH_EXPIRED:
            self.log.write(ERROR, "authorization expired; run tools/auth_helper.py")
        self.settle_renewal(renewal, now)

    def finish_poll(self, response):
        status = response.status
        if self.scheduler.request_answered(status) == s.AWAIT_REFRESH:
            # Held for one renewal and one replay.
            self.held = POLL
            return
        reply = spotify.parse_player_reply(response)
        now = self.clock()
        self.poller.poll_finished(reply, now, self.random())
        if reply.kind == p.RATE_LIMITED:
            self.log.write(WARN, "playback poll rate limited for %d s" % self.poller.retry_after_s)
        elif reply.kind == p.FAILED:
            self.poller.upstream_failed(m.OUTAGE_SPOTIFY, now)
            self.log.write(WARN, "playback poll failed: " + ("unusable reply" if status == 200 else "HTTP %d" % status))

    def finish_devices(self, response):
        status = response.status
        if self.scheduler.request_answered(status) == s.AWAIT_REFRESH:
            self.held = DEVICES
            return
        reply = spotify.parse_devices_reply(response)
        now = self.clock()
        self.poller.devices_finished(reply, now, self.random())
        if reply.kind == p.RATE_LIMITED:
            self.log.write(WARN, "device poll rate limited for %d s" % self.poller.retry_after_s)
        elif reply.kind == p.FAILED:
            self.poller.upstream_failed(m.OUTAGE_SPOTIFY, now)
            self.log.write(WARN, "device poll failed: " + ("unusable reply" if status == 200 else "HTTP %d" % status))

    def finish_command(self, response):
        status = response.status
        if self.scheduler.request_answered(status) == s.AWAIT_REFRESH:
            self.held = COMMAND
            return
        error = spotify.command_reply_error(status)
        now = self.clock()
        if error is None:
            self.commands.finished(None)
            # Spotify accepted it; only the polls can show what changed.
            self.poller.poll_now(now)
            return
        # A 429 holds everything for the shared wait, and a 5xx is Spotify
        # failing; any other refusal is about the command alone.
        if status == 429:
            self.poller.rate_limited(spotify.retry_after_s(response), now, self.random())
        elif 500 <= status <= 599:
            self.poller.upstream_failed(m.OUTAGE_SPOTIFY, now)
        self.fail_command(error, "HTTP %d" % status)

    def settle_renewal(self, renewal, now):
        if renewal != t.RENEWED:
            held = self.held
            self.held = NONE
            if held == POLL:
                self.poller.poll_failed(now, self.random())
            elif held == DEVICES:
                self.poller.devices_failed(now, self.random())
            elif held == COMMAND:
                if renewal == t.AUTH_EXPIRED:
                    self.fail_command(m.ERR_AUTH_EXPIRED, "auth_expired")
                elif renewal == t.RATE_LIMITED:
                    self.fail_command(m.ERR_RATE_LIMITED, "renewal_failed")
                else:
                    self.fail_command(m.ERR_UPSTREAM_REJECTED, "renewal_failed")
        if renewal == t.AUTH_EXPIRED:
            self.poller.authorization_expired()
            while self.commands.waiting():
                self.fail_unsent(m.ERR_AUTH_EXPIRED, "auth_expired")

    # -- failures

    def fail_refresh(self, reason):
        now = self.clock()
        renewal = self.scheduler.refresh_finished(t.TokenReply(), now, self.random())
        self.log.write(WARN, "token renewal failed: " + reason)
        self.settle_renewal(renewal, now)

    def fail_poll(self, reason):
        self.poller.poll_failed(self.clock(), self.random())
        self.log.write(WARN, "playback poll failed: " + reason)

    def fail_devices(self, reason):
        self.poller.devices_failed(self.clock(), self.random())
        self.log.write(WARN, "device poll failed: " + reason)

    def fail_command(self, error, reason):
        command = self.commands.in_flight()
        if command is None:
            return
        self.commands.finished(error)
        self.log.write(WARN, "%s command failed: %s" % (command.kind, reason))

    def fail_unsent(self, error, reason):
        command = self.commands.next()
        if command is None:
            return
        self.commands.fail_next(error)
        self.log.write(WARN, "%s command failed: %s" % (command.kind, reason))

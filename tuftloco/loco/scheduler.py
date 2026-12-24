"""Picks the next upstream request (PicoLoco core/upstream_scheduler).

Only one request is on the wire at a time. Token renewal comes first, a
request answered 401 is held and replayed once after a renewal, then queued
commands, then polls.
"""

from loco import tokens as t

WAIT = "wait"
REFRESH = "refresh"
REPLAY = "replay"
COMMAND = "command"
POLL = "poll"

DONE = "done"
AWAIT_REFRESH = "await_refresh"

UNAUTHORIZED = 401


class Scheduler:
    def __init__(self, tokens):
        self.tokens = tokens
        self.in_flight = False
        self.holding = False
        self.replaying = False

    def next(self, now_ms, command_waiting, poll_due):
        if self.in_flight or self.tokens.auth_expired:
            return WAIT
        if self.tokens.refresh_due(now_ms):
            return REFRESH
        if not self.tokens.authorized(now_ms):
            return WAIT
        if self.holding:
            return REPLAY
        if command_waiting:
            return COMMAND
        return POLL if poll_due else WAIT

    def refresh_sent(self, now_ms):
        self.in_flight = True
        self.tokens.refresh_started(now_ms)

    def refresh_finished(self, reply, now_ms, random):
        self.in_flight = False
        renewal = self.tokens.refresh_finished(reply, now_ms, random)
        if renewal != t.RENEWED:
            self.holding = False
        return renewal

    def request_sent(self):
        self.in_flight = True
        self.replaying = self.holding
        self.holding = False

    def request_failed(self):
        self.in_flight = False
        self.replaying = False

    def request_answered(self, http_status):
        self.in_flight = False
        replay = self.replaying
        self.replaying = False
        if http_status != UNAUTHORIZED or replay:
            return DONE
        self.holding = True
        self.tokens.access_token_rejected()
        return AWAIT_REFRESH

    def drop_held(self):
        self.holding = False

"""Access-token lifecycle (PicoLoco core/token_manager).

The refresh token comes from ``secrets.py`` (or the rotated copy TuftLoco
saved). Access tokens live only in memory, are renewed five minutes before
they expire, and an ``invalid_grant`` answer latches the remote into
``auth_expired`` until it is re-authorized.
"""

from loco.backoff import Backoff

ACCESS_TOKEN_CAPACITY = 1024
REFRESH_TOKEN_CAPACITY = 512
MIN_EXPIRES_IN_S = 60
MAX_EXPIRES_IN_S = 86400
RENEW_EARLY_S = 300
MIN_RETRY_AFTER_S = 1
MAX_RETRY_AFTER_S = 86400

# Token endpoint answers.
GRANTED = "granted"
INVALID_GRANT = "invalid_grant"
RATE_LIMITED = "rate_limited"
FAILED = "failed"

# Renewal outcomes.
RENEWED = "renewed"
AUTH_EXPIRED = "auth_expired"


class TokenReply:
    def __init__(self, kind=FAILED, access_token="", refresh_token="", expires_in_s=0, retry_after_s=None):
        self.kind = kind
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires_in_s = expires_in_s
        self.retry_after_s = retry_after_s


def token_char(code):
    return 0x21 <= code <= 0x7E and code not in (0x22, 0x5C)


def valid_token(token, capacity):
    if not isinstance(token, str) or not token or len(token) > capacity:
        return False
    return all(token_char(ord(ch)) for ch in token)


def usable(reply):
    return (
        valid_token(reply.access_token, ACCESS_TOKEN_CAPACITY)
        and (not reply.refresh_token or valid_token(reply.refresh_token, REFRESH_TOKEN_CAPACITY))
        and MIN_EXPIRES_IN_S <= reply.expires_in_s <= MAX_EXPIRES_IN_S
    )


def clamp_retry_after_ms(retry_after_s):
    return min(max(retry_after_s, MIN_RETRY_AFTER_S), MAX_RETRY_AFTER_S) * 1000


class TokenManager:
    def __init__(self, refresh_token):
        self.access_token = ""
        self.refresh_token = refresh_token if valid_token(refresh_token, REFRESH_TOKEN_CAPACITY) else ""
        self.refresh_at_ms = 0
        self.expires_at_ms = 0
        self.retry_at_ms = 0
        self.started_ms = 0
        self.retry_after_s = 0
        self.auth_expired = False
        self.unsaved = False
        self.persist_due = False
        self.backoff = Backoff()

    def refresh_due(self, now_ms):
        return (
            not self.auth_expired
            and bool(self.refresh_token)
            and now_ms >= self.retry_at_ms
            and (not self.access_token or now_ms >= self.refresh_at_ms)
        )

    def refresh_started(self, now_ms):
        self.started_ms = now_ms

    def refresh_finished(self, reply, now_ms, random):
        if self.auth_expired:
            return AUTH_EXPIRED
        if reply.kind == GRANTED and usable(reply):
            self._adopt(reply)
            return RENEWED
        if reply.kind == INVALID_GRANT:
            self._latch()
            return AUTH_EXPIRED
        if reply.kind == RATE_LIMITED:
            if reply.retry_after_s is not None:
                wait_ms = clamp_retry_after_ms(reply.retry_after_s)
            else:
                wait_ms = self.backoff.next_delay_ms(random)
            self.retry_after_s = (wait_ms + 999) // 1000
            self.retry_at_ms = now_ms + wait_ms
            return RATE_LIMITED
        self.retry_at_ms = now_ms + self.backoff.next_delay_ms(random)
        return FAILED

    def access_token_rejected(self):
        self.access_token = ""

    def authorized(self, now_ms):
        return not self.auth_expired and bool(self.access_token) and now_ms < self.expires_at_ms

    def persist_finished(self, saved):
        self.persist_due = False
        if saved:
            self.unsaved = False

    def _adopt(self, reply):
        self.access_token = reply.access_token
        lifetime_ms = reply.expires_in_s * 1000
        early_ms = RENEW_EARLY_S * 1000
        renew_after_ms = max(lifetime_ms - min(lifetime_ms, early_ms), lifetime_ms // 2)
        self.refresh_at_ms = self.started_ms + renew_after_ms
        self.expires_at_ms = self.started_ms + lifetime_ms
        if reply.refresh_token and reply.refresh_token != self.refresh_token:
            self.refresh_token = reply.refresh_token
            self.unsaved = True
        self.persist_due = self.unsaved
        self.backoff.reset()
        self.retry_at_ms = 0

    def _latch(self):
        self.auth_expired = True
        self.access_token = ""
        self.refresh_token = ""
        self.unsaved = False
        self.persist_due = False

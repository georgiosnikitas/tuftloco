import pytest

from loco import tokens
from loco.tokens import FAILED, GRANTED, INVALID_GRANT, RATE_LIMITED, TokenManager, TokenReply

REFRESH = "AQ-refresh.token_1"
ROTATED = "AQ-rotated.token_2"
ACCESS = "BQ-access.token_1"


def granted(access=ACCESS, refresh="", expires_in=3600):
    return TokenReply(GRANTED, access, refresh, expires_in)


def renew(manager, reply, started, finished=None, random=0):
    manager.refresh_started(started)
    return manager.refresh_finished(reply, started if finished is None else finished, random)


@pytest.fixture
def manager():
    return TokenManager(REFRESH)


@pytest.mark.parametrize(
    "refresh",
    [REFRESH, "!", "~" * 512, "".join(chr(c) for c in range(0x21, 0x7F) if c not in (0x22, 0x5C))],
    ids=["typical", "one-char", "at-capacity", "every-allowed-char"],
)
def test_valid_refresh_token_makes_a_renewal_due_at_once(refresh):
    manager = TokenManager(refresh)
    assert manager.refresh_due(0)
    assert not manager.authorized(0)


@pytest.mark.parametrize(
    "refresh",
    [None, "", "x" * 513, "has space", 'quo"te', "back\\slash", "tab\t", "new\nline", "caf\u00e9", "\x7f", 12345],
)
def test_unusable_refresh_token_is_dropped_and_never_renewed(refresh):
    manager = TokenManager(refresh)
    assert manager.refresh_token == ""
    for now in (0, 10**9):
        assert not manager.refresh_due(now)
        assert not manager.authorized(now)


@pytest.mark.parametrize(
    ("expires_in", "renew_after_s"),
    [(3600, 3300), (86400, 86100), (601, 301), (600, 300), (599, 299.5), (400, 200), (61, 30.5), (60, 30)],
)
def test_access_token_is_renewed_early_and_expires_on_time(manager, expires_in, renew_after_s):
    started = 5000
    assert renew(manager, granted(expires_in=expires_in), started, finished=started + 700) == tokens.RENEWED
    renew_at = started + int(renew_after_s * 1000)
    expires_at = started + expires_in * 1000
    assert not manager.refresh_due(renew_at - 1)
    assert manager.refresh_due(renew_at)
    assert manager.authorized(expires_at - 1)
    assert not manager.authorized(expires_at)
    assert manager.access_token == ACCESS


def test_timing_counts_from_when_the_request_started(manager):
    manager.refresh_started(1000)
    manager.refresh_finished(granted(expires_in=3600), 9000, 0)
    assert manager.refresh_due(1000 + 3300 * 1000)
    assert not manager.authorized(1000 + 3600 * 1000)


@pytest.mark.parametrize(
    "reply",
    [
        granted(access=""),
        granted(access=None),
        granted(access="a" * 1025),
        granted(access="Bearer abc"),
        granted(access='a"b'),
        granted(access="a\\b"),
        granted(access="a\r\nX-Injected: 1"),
        granted(refresh="bad token"),
        granted(refresh="r" * 513),
        granted(expires_in=59),
        granted(expires_in=0),
        granted(expires_in=-3600),
        granted(expires_in=86401),
    ],
    ids=[
        "empty-access",
        "missing-access",
        "access-too-long",
        "access-space",
        "access-quote",
        "access-backslash",
        "access-crlf",
        "refresh-space",
        "refresh-too-long",
        "expires-59",
        "expires-0",
        "expires-negative",
        "expires-over-a-day",
    ],
)
def test_unusable_grant_is_treated_as_a_failure(manager, reply):
    renew(manager, granted(), 0)
    later = 3300 * 1000
    assert renew(manager, reply, later) == FAILED
    assert manager.access_token == ACCESS
    assert manager.refresh_token == REFRESH
    assert not manager.persist_due
    assert not manager.refresh_due(later + 999)
    assert manager.refresh_due(later + 1000)


@pytest.mark.parametrize(
    "reply",
    [granted(access="a" * 1024), granted(refresh="r" * 512), granted(expires_in=60), granted(expires_in=86400)],
    ids=["access-at-capacity", "refresh-at-capacity", "expires-60", "expires-86400"],
)
def test_grants_at_the_limits_are_accepted(manager, reply):
    assert renew(manager, reply, 0) == tokens.RENEWED
    assert manager.authorized(0)


def test_rotated_refresh_token_is_adopted_and_persisted_once(manager):
    renew(manager, granted(refresh=ROTATED), 0)
    assert manager.refresh_token == ROTATED
    assert manager.persist_due
    manager.persist_finished(True)
    assert not manager.persist_due
    renew(manager, granted(refresh=ROTATED), 3300 * 1000)
    assert not manager.persist_due
    renew(manager, granted(), 6600 * 1000)
    assert manager.refresh_token == ROTATED
    assert not manager.persist_due


def test_grant_without_a_refresh_token_keeps_the_current_one(manager):
    renew(manager, granted(refresh=""), 0)
    assert manager.refresh_token == REFRESH
    assert not manager.persist_due


def test_grant_repeating_the_current_refresh_token_needs_no_save(manager):
    renew(manager, granted(refresh=REFRESH), 0)
    assert not manager.persist_due


def test_failed_save_is_retried_after_the_next_renewal(manager):
    renew(manager, granted(refresh=ROTATED), 0)
    manager.persist_finished(False)
    assert not manager.persist_due
    renew(manager, granted(), 3300 * 1000)
    assert manager.persist_due
    manager.persist_finished(True)
    renew(manager, granted(), 6600 * 1000)
    assert not manager.persist_due


def test_invalid_grant_latches_auth_expired_and_wipes_tokens(manager):
    renew(manager, granted(refresh=ROTATED), 0)
    assert renew(manager, TokenReply(INVALID_GRANT), 1000) == tokens.AUTH_EXPIRED
    assert manager.auth_expired
    assert manager.access_token == ""
    assert manager.refresh_token == ""
    assert not manager.persist_due
    assert not manager.unsaved
    assert not manager.authorized(1000)
    assert not manager.refresh_due(10**9)


@pytest.mark.parametrize(
    "reply",
    [granted(), TokenReply(INVALID_GRANT), TokenReply(RATE_LIMITED, retry_after_s=5), TokenReply(FAILED)],
)
def test_auth_expired_latch_survives_any_later_answer(manager, reply):
    renew(manager, TokenReply(INVALID_GRANT), 0)
    assert renew(manager, reply, 1000) == tokens.AUTH_EXPIRED
    assert manager.access_token == ""
    assert not manager.authorized(1000)
    assert not manager.refresh_due(10**9)


@pytest.mark.parametrize(
    ("retry_after", "wait_s"),
    [(None, 1), (-5, 1), (0, 1), (1, 1), (30, 30), (86400, 86400), (10**7, 86400)],
)
def test_rate_limited_renewal_waits_for_the_clamped_retry_after(manager, retry_after, wait_s):
    now = 7000
    reply = TokenReply(RATE_LIMITED, retry_after_s=retry_after)
    assert renew(manager, reply, now) == RATE_LIMITED
    assert manager.retry_after_s == wait_s
    assert not manager.refresh_due(now + wait_s * 1000 - 1)
    assert manager.refresh_due(now + wait_s * 1000)


def test_rate_limit_without_retry_after_backs_off_and_rounds_the_wait_up(manager):
    reply = TokenReply(RATE_LIMITED)
    renew(manager, reply, 0)
    renew(manager, reply, 1000, random=1)
    assert manager.retry_at_ms == 1000 + 1001
    assert manager.retry_after_s == 2


def test_retry_after_does_not_count_as_a_backoff_failure(manager):
    renew(manager, TokenReply(FAILED), 0)
    renew(manager, TokenReply(FAILED), 1000)
    renew(manager, TokenReply(RATE_LIMITED, retry_after_s=5), 2000)
    renew(manager, TokenReply(FAILED), 7000)
    assert manager.retry_at_ms == 7000 + 2000


def test_failures_back_off_exponentially_and_success_resets(manager):
    now = 0
    waits = []
    for _ in range(8):
        assert renew(manager, TokenReply(FAILED), now) == FAILED
        waits.append(manager.retry_at_ms - now)
        assert not manager.refresh_due(manager.retry_at_ms - 1)
        now = manager.retry_at_ms
    assert waits == [1000, 1000, 2000, 4000, 8000, 16000, 30000, 30000]
    renew(manager, granted(), now)
    assert manager.retry_at_ms == 0
    renew(manager, TokenReply(FAILED), now + 3300 * 1000)
    assert manager.retry_at_ms == now + 3300 * 1000 + 1000


def test_transient_failure_keeps_the_current_access_token(manager):
    renew(manager, granted(expires_in=3600), 0)
    renew(manager, TokenReply(FAILED), 3300 * 1000)
    assert manager.authorized(3599 * 1000)
    assert not manager.authorized(3600 * 1000)


def test_rejected_access_token_forces_a_renewal(manager):
    renew(manager, granted(), 0)
    assert not manager.refresh_due(10)
    manager.access_token_rejected()
    assert not manager.authorized(10)
    assert manager.refresh_due(10)


def test_rejected_access_token_still_honours_a_retry_wait(manager):
    renew(manager, granted(), 0)
    renew(manager, TokenReply(RATE_LIMITED, retry_after_s=60), 3300 * 1000)
    manager.access_token_rejected()
    assert not manager.refresh_due(3300 * 1000 + 59999)
    assert manager.refresh_due(3300 * 1000 + 60000)

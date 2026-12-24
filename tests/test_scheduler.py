import pytest

from loco import scheduler as s
from loco import tokens as t

ACCESS = "access-1"
RENEW_DUE_MS = 3300 * 1000  # a 3600 s token renews 300 s early


def granted():
    return t.TokenReply(t.GRANTED, ACCESS, "", 3600)


def of_kind(kind, retry_after_s=None):
    return t.TokenReply(kind, retry_after_s=retry_after_s)


@pytest.fixture
def tokens():
    return t.TokenManager("refresh-1")


@pytest.fixture
def sched(tokens):
    return s.Scheduler(tokens)


def refresh(sched, reply, now_ms):
    """One renewal, sent and answered at ``now_ms``."""
    assert sched.next(now_ms, False, True) == s.REFRESH
    sched.refresh_sent(now_ms)
    assert sched.next(now_ms, False, True) == s.WAIT
    return sched.refresh_finished(reply, now_ms, 0)


def hold_a_request(sched, now_ms):
    """A request that got a 401 on its first attempt, now held."""
    assert refresh(sched, granted(), 0) == t.RENEWED
    assert sched.next(now_ms, False, True) == s.POLL
    sched.request_sent()
    assert sched.request_answered(401) == s.AWAIT_REFRESH
    assert sched.holding


def test_renewal_goes_first_and_only_one_request_is_in_flight(sched):
    assert sched.next(0, False, False) == s.REFRESH
    assert refresh(sched, granted(), 0) == t.RENEWED
    assert sched.next(1, False, False) == s.WAIT
    assert sched.next(1, False, True) == s.POLL

    sched.request_sent()
    assert sched.next(1, False, True) == s.WAIT
    assert sched.next(RENEW_DUE_MS, False, True) == s.WAIT  # even with a renewal due
    assert sched.request_answered(200) == s.DONE
    assert sched.next(2, False, True) == s.POLL
    assert sched.next(RENEW_DUE_MS, False, True) == s.REFRESH


def test_waits_forever_without_a_refresh_token():
    sched = s.Scheduler(t.TokenManager(""))
    assert sched.next(0, True, True) == s.WAIT
    assert sched.next(24 * 3600 * 1000, True, True) == s.WAIT


def test_failed_first_renewal_waits_for_its_retry(sched):
    assert refresh(sched, of_kind(t.FAILED), 0) == t.FAILED
    assert sched.next(999, True, True) == s.WAIT
    assert sched.next(1000, True, True) == s.REFRESH


def test_renewal_retries_back_off_with_jitter(sched):
    assert refresh(sched, of_kind(t.FAILED), 0) == t.FAILED
    assert sched.next(1000, False, False) == s.REFRESH
    sched.refresh_sent(1000)
    # The second failure waits the top of [1 s, 2 s].
    assert sched.refresh_finished(of_kind(t.FAILED), 1000, 1000) == t.FAILED
    assert sched.next(2999, False, False) == s.WAIT
    assert sched.next(3000, False, False) == s.REFRESH


def test_waits_for_the_rest_of_the_boot_once_authorization_expired(sched):
    assert refresh(sched, of_kind(t.INVALID_GRANT), 0) == t.AUTH_EXPIRED
    assert sched.next(0, True, True) == s.WAIT
    assert sched.next(24 * 3600 * 1000, True, True) == s.WAIT


def test_first_401_gets_one_renewal_then_one_replay(sched, tokens):
    hold_a_request(sched, 1000)
    assert tokens.access_token == ""
    assert sched.next(1000, False, True) == s.REFRESH
    assert refresh(sched, granted(), 1000) == t.RENEWED
    assert sched.holding

    # The replay goes before anything new, even with nothing else due.
    assert sched.next(1000, False, True) == s.REPLAY
    assert sched.next(1000, False, False) == s.REPLAY
    sched.request_sent()
    assert not sched.holding
    assert sched.next(1000, False, True) == s.WAIT

    # A 401 on the replay is final and keeps the fresh token.
    assert sched.request_answered(401) == s.DONE
    assert not sched.holding
    assert tokens.access_token == ACCESS
    assert sched.next(1000, False, True) == s.POLL

    # The next request is a first attempt again.
    sched.request_sent()
    assert sched.request_answered(401) == s.AWAIT_REFRESH


@pytest.mark.parametrize(
    ("reply", "renewal"),
    [
        (of_kind(t.FAILED), t.FAILED),
        (of_kind(t.INVALID_GRANT), t.AUTH_EXPIRED),
        (of_kind(t.RATE_LIMITED, retry_after_s=5), t.RATE_LIMITED),
    ],
)
def test_held_request_is_dropped_when_the_renewal_does_not_succeed(sched, reply, renewal):
    hold_a_request(sched, 1000)
    assert refresh(sched, reply, 1000) == renewal
    assert not sched.holding
    assert sched.next(1000, False, True) == s.WAIT


def test_after_a_dropped_hold_the_next_renewal_resumes_polling(sched):
    hold_a_request(sched, 1000)
    assert refresh(sched, of_kind(t.FAILED), 1000) == t.FAILED
    assert refresh(sched, granted(), 2000) == t.RENEWED
    assert sched.next(2000, False, True) == s.POLL


def test_failed_request_frees_the_slot(sched):
    assert refresh(sched, granted(), 0) == t.RENEWED
    sched.request_sent()
    sched.request_failed()
    assert not sched.holding
    assert sched.next(1, False, True) == s.POLL


def test_failed_replay_ends_the_request_and_the_next_one_is_a_first_attempt(sched):
    hold_a_request(sched, 1000)
    assert refresh(sched, granted(), 1000) == t.RENEWED
    assert sched.next(1000, False, True) == s.REPLAY
    sched.request_sent()
    sched.request_failed()
    assert not sched.holding
    assert sched.next(1000, False, True) == s.POLL
    sched.request_sent()
    assert sched.request_answered(401) == s.AWAIT_REFRESH


def test_commands_go_after_a_renewal_and_before_a_poll(sched):
    assert sched.next(0, True, True) == s.REFRESH
    assert refresh(sched, granted(), 0) == t.RENEWED
    assert sched.next(1, True, True) == s.COMMAND
    assert sched.next(1, True, False) == s.COMMAND
    assert sched.next(1, False, True) == s.POLL
    assert sched.next(1, False, False) == s.WAIT
    assert sched.next(RENEW_DUE_MS, True, True) == s.REFRESH

    sched.request_sent()
    assert sched.next(2, True, True) == s.WAIT
    assert sched.request_answered(204) == s.DONE
    assert sched.next(2, True, True) == s.COMMAND


def test_a_replay_goes_before_a_waiting_command(sched):
    hold_a_request(sched, 1000)
    assert sched.next(1000, True, True) == s.REFRESH
    assert refresh(sched, granted(), 1000) == t.RENEWED
    assert sched.next(1000, True, True) == s.REPLAY
    sched.request_sent()
    assert sched.request_answered(204) == s.DONE
    assert sched.next(1000, True, True) == s.COMMAND


def test_waits_once_the_access_token_has_expired_without_a_renewal(sched, tokens):
    assert refresh(sched, granted(), 0) == t.RENEWED
    # The renewal is due but held off by a retry, and the token has run out.
    tokens.retry_at_ms = 10_000_000
    assert sched.next(3600 * 1000 - 1, False, True) == s.POLL
    assert sched.next(3600 * 1000, False, True) == s.WAIT


def test_dropped_held_request_is_never_replayed(sched):
    hold_a_request(sched, 1000)
    sched.drop_held()
    assert not sched.holding
    assert refresh(sched, granted(), 1000) == t.RENEWED
    assert sched.next(1000, True, True) == s.COMMAND
    assert sched.next(1000, False, False) == s.WAIT


def test_held_request_dropped_during_its_renewal_is_never_replayed(sched):
    hold_a_request(sched, 1000)
    assert sched.next(1000, False, False) == s.REFRESH
    sched.refresh_sent(1000)
    sched.drop_held()
    assert sched.refresh_finished(granted(), 1000, 0) == t.RENEWED
    assert not sched.holding
    assert sched.next(1000, False, True) == s.POLL


@pytest.mark.parametrize("status", [200, 204, 400, 403, 404, 429, 500, 503])
def test_answers_other_than_401_are_done_and_keep_the_token(sched, tokens, status):
    assert refresh(sched, granted(), 0) == t.RENEWED
    sched.request_sent()
    assert sched.request_answered(status) == s.DONE
    assert not sched.holding
    assert tokens.access_token == ACCESS

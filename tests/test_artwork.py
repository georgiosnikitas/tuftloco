"""Tests for loco.artwork: fetching, decoding and caching album covers."""

import pytest
from conftest import Clock

from loco import artwork as art
from loco import net
from loco.http import Response

COVER_A = "https://i.scdn.co/image/ab67616d00001e02aaaa"
COVER_B = "https://i.scdn.co/image/ab67616d00001e02bbbb"
JPEG = b"\xff\xd8\xff\xe0 fake jpeg"


class FakeSender:
    def __init__(self):
        self.result = net.ACCEPTED
        self.sent = []

    def send(self, request, listener, max_body, now_ms):
        self.sent.append((request, listener, max_body, now_ms))
        return self.result


class FakeDecode:
    def __init__(self):
        self.calls = []
        self.error = None

    def __call__(self, data, width, height):
        self.calls.append((data, width, height))
        if self.error is not None:
            raise self.error
        return ("image", data)


def response(status=200, body=JPEG):
    reply = Response()
    reply.status = status
    reply.body = body
    return reply


@pytest.fixture
def clock():
    return Clock(5000)


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def decode():
    return FakeDecode()


@pytest.fixture
def artwork(sender, decode, clock):
    return art.Artwork(sender, decode, lambda host: host == "i.scdn.co", clock, lambda: 0)


def fetch(artwork, clock, url=COVER_A):
    """Want ``url`` and tick so its request goes out."""
    artwork.want(url)
    artwork.tick(clock())


def fail_until_exhausted(artwork, clock):
    for _ in range(art.MAX_ATTEMPTS):
        clock.advance(60000)
        artwork.tick(clock())
        artwork.on_response(response(500))


# -- split_url


@pytest.mark.parametrize(
    ("url", "parts"),
    [
        ("https://i.scdn.co/image/abc", ("i.scdn.co", "/image/abc")),
        ("https://i.scdn.co", ("i.scdn.co", "/")),
        ("https://i.scdn.co/", ("i.scdn.co", "/")),
        ("https://i.scdn.co/image?size=300&x=%20", ("i.scdn.co", "/image?size=300&x=%20")),
        ("https://i.scdn.co/~a-b_c.d!", ("i.scdn.co", "/~a-b_c.d!")),
        ("https://I.SCDN.co/Image/ABC", ("i.scdn.co", "/Image/ABC")),
        ("http://i.scdn.co/image/abc", None),
        ("HTTPS://i.scdn.co/image/abc", None),
        ("i.scdn.co/image/abc", None),
        ("https://", None),
        ("https:///image/abc", None),
        ("https://i.scdn.co:443/image/abc", None),
        ("https://user@i.scdn.co/image/abc", None),
        ("https://evil.example@i.scdn.co/x", None),
        ("https://i.scdn.co/image abc", None),
        ("https://i.scdn.co/image\tabc", None),
        ("https://i.scdn.co/image\r\nHost: evil", None),
        ("https://i.scdn.co/image\x7f", None),
        ("https://i.scdn.co/imagé", None),
        ("", None),
        (None, None),
        (b"https://i.scdn.co/image/abc", None),
    ],
)
def test_split_url(url, parts):
    assert art.split_url(url) == parts


# -- fetching


def test_the_cover_is_fetched_decoded_and_shown(artwork, sender, decode, clock):
    fetch(artwork, clock)
    ((request, listener, max_body, sent_at),) = sender.sent
    assert (request.host, request.method, request.path) == ("i.scdn.co", "GET", "/image/ab67616d00001e02aaaa")
    assert request.headers == [("Accept", "image/jpeg, image/png")]
    assert (listener, max_body, sent_at) == (artwork, art.MAX_BODY, 5000)
    assert artwork.current() is None
    listener.on_response(response())
    assert decode.calls == [(JPEG, art.ART_SIZE, art.ART_SIZE)]
    assert artwork.current() == ("image", JPEG)
    assert artwork.last_error == ""


def test_nothing_is_fetched_without_a_cover(artwork, sender, clock):
    artwork.want("")
    artwork.tick(clock())
    assert sender.sent == []
    assert artwork.current() is None


def test_a_shown_cover_is_not_fetched_again(artwork, sender, clock):
    fetch(artwork, clock)
    artwork.on_response(response())
    artwork.want(COVER_A)
    clock.advance(60000)
    artwork.tick(clock())
    assert len(sender.sent) == 1
    assert artwork.current() == ("image", JPEG)


def test_one_cover_is_fetched_at_a_time(artwork, sender, clock):
    fetch(artwork, clock)
    artwork.tick(clock())
    artwork.want(COVER_B)
    artwork.tick(clock())
    assert len(sender.sent) == 1


def test_a_cover_that_arrives_after_the_track_changed_is_discarded(artwork, sender, decode, clock):
    fetch(artwork, clock, COVER_A)
    artwork.want(COVER_B)
    artwork.on_response(response(body=b"cover a"))
    assert decode.calls == []
    assert artwork.current() is None
    assert artwork.last_error == ""
    artwork.tick(clock())
    assert [s[0].path for s in sender.sent] == ["/image/ab67616d00001e02aaaa", "/image/ab67616d00001e02bbbb"]
    artwork.on_response(response(body=b"cover b"))
    assert artwork.current() == ("image", b"cover b")


def test_switching_away_and_back_mid_download_keeps_the_answer(artwork, decode, clock):
    fetch(artwork, clock, COVER_A)
    artwork.want(COVER_B)
    artwork.want(COVER_A)
    artwork.on_response(response())
    assert artwork.current() == ("image", JPEG)


def test_a_new_track_hides_the_previous_cover(artwork, clock):
    fetch(artwork, clock, COVER_A)
    artwork.on_response(response())
    artwork.want(COVER_B)
    assert artwork.current() is None
    artwork.want("")
    assert artwork.current() is None


def test_returning_to_a_previous_track_fetches_its_cover_again(artwork, sender, clock):
    fetch(artwork, clock, COVER_A)
    artwork.on_response(response())
    artwork.want(COVER_B)
    artwork.want(COVER_A)
    assert artwork.current() is None
    artwork.tick(clock())
    assert len(sender.sent) == 2


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/image/abc",
        "https://i.scdn.co.evil.example/image/abc",
        "http://i.scdn.co/image/abc",
        "https://i.scdn.co:8443/image/abc",
        "https://i.scdn.co/bad path",
    ],
)
def test_a_cover_from_an_untrusted_or_invalid_url_is_never_fetched(artwork, sender, clock, url):
    artwork.want(url)
    artwork.tick(clock())
    clock.advance(3600000)
    artwork.tick(clock())
    assert sender.sent == []
    assert artwork.last_error == "cover host not allowed"
    assert artwork.current() is None


@pytest.mark.parametrize("result", [net.BUSY, net.NOT_TRUSTED])
def test_a_request_the_sender_cannot_take_yet_is_retried_on_the_next_tick(artwork, sender, clock, result):
    sender.result = result
    fetch(artwork, clock)
    artwork.tick(clock())
    assert len(sender.sent) == 2
    assert artwork.last_error == ""
    sender.result = net.ACCEPTED
    artwork.tick(clock())
    artwork.tick(clock())
    assert len(sender.sent) == 3


def test_no_connection_counts_as_a_failed_attempt(artwork, sender, clock):
    sender.result = net.NO_CONNECTION
    fetch(artwork, clock)
    assert artwork.last_error == "cover connection failed"
    artwork.tick(clock())
    assert len(sender.sent) == 1
    clock.advance(1000)
    artwork.tick(clock())
    assert len(sender.sent) == 2


# -- failures


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (404, b"not found", "cover HTTP 404"),
        (500, b"", "cover HTTP 500"),
        (301, b"", "cover HTTP 301"),
        (200, b"", "cover HTTP 200"),
    ],
)
def test_an_unusable_answer_is_a_failed_attempt(artwork, decode, clock, status, body, error):
    fetch(artwork, clock)
    artwork.on_response(response(status, body))
    assert artwork.last_error == error
    assert decode.calls == []
    assert artwork.current() is None


@pytest.mark.parametrize(
    "error",
    [ValueError("unsupported format"), OSError("corrupt data"), MemoryError("out of memory")],
    ids=["value", "os", "memory"],
)
def test_a_cover_that_cannot_be_decoded_is_a_failed_attempt(artwork, decode, clock, error):
    decode.error = error
    fetch(artwork, clock)
    artwork.on_response(response())
    assert artwork.last_error == "cover decode failed: %s" % error
    assert artwork.current() is None


@pytest.mark.parametrize("failure", [net.TIMEOUT, net.CONNECTION_LOST, net.BAD_RESPONSE])
def test_a_transport_failure_is_a_failed_attempt(artwork, clock, failure):
    fetch(artwork, clock)
    artwork.on_failure(failure)
    assert artwork.last_error == "cover " + failure


def test_a_transport_failure_for_an_unwanted_cover_is_ignored(artwork, sender, clock):
    fetch(artwork, clock, COVER_A)
    artwork.want(COVER_B)
    artwork.on_failure(net.TIMEOUT)
    assert artwork.last_error == ""
    artwork.tick(clock())
    assert len(sender.sent) == 2


@pytest.mark.parametrize(("jitter", "second_wait_ms"), [(0, 1000), (700, 1700), (1000, 2000)])
def test_retries_wait_out_a_backoff_with_jitter(sender, decode, clock, jitter, second_wait_ms):
    artwork = art.Artwork(sender, decode, lambda host: True, clock, lambda: jitter)
    fetch(artwork, clock)
    for wait_ms in (1000, second_wait_ms):
        artwork.on_failure(net.TIMEOUT)
        sent = len(sender.sent)
        clock.advance(wait_ms - 1)
        artwork.tick(clock())
        assert len(sender.sent) == sent
        clock.advance(1)
        artwork.tick(clock())
        assert len(sender.sent) == sent + 1


def test_the_retry_wait_starts_from_the_failure(artwork, sender, clock):
    fetch(artwork, clock)
    clock.advance(7000)
    artwork.on_response(response(503))
    clock.advance(999)
    artwork.tick(clock())
    assert len(sender.sent) == 1
    clock.advance(1)
    artwork.tick(clock())
    assert len(sender.sent) == 2


def test_a_cover_is_given_up_after_three_attempts(artwork, sender, clock):
    artwork.want(COVER_A)
    fail_until_exhausted(artwork, clock)
    assert len(sender.sent) == art.MAX_ATTEMPTS
    clock.advance(3600000)
    artwork.tick(clock())
    assert len(sender.sent) == art.MAX_ATTEMPTS
    assert artwork.last_error == "cover HTTP 500"


def test_a_new_track_gets_fresh_attempts(artwork, sender, clock):
    artwork.want(COVER_A)
    fail_until_exhausted(artwork, clock)
    artwork.want(COVER_B)
    artwork.tick(clock())
    assert len(sender.sent) == art.MAX_ATTEMPTS + 1
    assert sender.sent[-1][0].path == "/image/ab67616d00001e02bbbb"


def test_a_new_track_is_fetched_at_once_even_during_a_backoff(artwork, sender, clock):
    fetch(artwork, clock, COVER_A)
    artwork.on_response(response(500))
    artwork.want(COVER_B)
    artwork.tick(clock())
    assert sender.sent[-1][0].path == "/image/ab67616d00001e02bbbb"


def test_a_new_track_restarts_the_backoff(artwork, sender, clock):
    fetch(artwork, clock, COVER_A)
    for _ in range(2):
        artwork.on_failure(net.TIMEOUT)
        clock.advance(60000)
        artwork.tick(clock())
    artwork.on_failure(net.TIMEOUT)
    artwork.want(COVER_B)
    artwork.tick(clock())
    artwork.on_failure(net.TIMEOUT)
    clock.advance(1000)
    artwork.tick(clock())
    assert [s[0].path[-4:] for s in sender.sent] == ["aaaa", "aaaa", "aaaa", "bbbb", "bbbb"]


def test_a_success_after_failures_clears_the_error(artwork, sender, clock):
    fetch(artwork, clock)
    artwork.on_response(response(500))
    clock.advance(1000)
    artwork.tick(clock())
    artwork.on_response(response())
    assert artwork.last_error == ""
    assert artwork.current() == ("image", JPEG)

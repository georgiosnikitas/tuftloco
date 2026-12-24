import sys
from types import SimpleNamespace

import pytest

from loco import net
from loco.http import encode_request

HOST = "api.example.com"
OTHER = "accounts.example.com"
ROOTS = {HOST: [b"root-a", b"root-b"], OTHER: [b"root-c"]}
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
OK_CLOSE = b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 2\r\n\r\nok"
# CPython would turn OSError(ECONNRESET) into ConnectionResetError; MicroPython does not.
RESET = OSError("connection reset")


class Script(list):
    """Results handed out in order; ``default`` once they run out.
    Exceptions are raised instead of returned."""

    def __init__(self, items=(), default=None):
        super().__init__(items)
        self.default = default

    def next(self):
        item = self.pop(0) if self else self.default
        if isinstance(item, BaseException):
            raise item
        return item


class FakeTls:
    """The TLS socket: ``writes`` scripts what each write accepts (an int
    caps the count, None/0 means try again), ``reads`` what each readinto
    gets (bytes, b"" for EOF, None for nothing yet)."""

    def __init__(self, name):
        self.name = name
        self.writes = Script()
        self.reads = Script()
        self.sent = bytearray()
        self.write_calls = 0
        self.read_bytes = 0

    def write(self, view):
        self.write_calls += 1
        cap = self.writes.next() if self.writes else len(view)
        if not cap:
            return cap
        count = min(cap, len(view))
        self.sent += bytes(view[:count])
        return count

    def readinto(self, buf):
        item = self.reads.next()
        if item is None:
            return None
        count = min(len(item), len(buf))
        if count < len(item):
            self.reads.insert(0, item[count:])
        buf[:count] = item[:count]
        self.read_bytes += count
        return count

    def __repr__(self):
        return "FakeTls(%s)" % self.name


class FakePlatform:
    def __init__(self):
        self.resolves = Script()
        self.connects = Script()
        self.connecteds = Script(default=True)
        self.secures = Script()
        self.resolved = []
        self.pending = []
        self.secured = []
        self.closed = []
        self.sockets = []

    def resolve(self, host, port):
        self.resolved.append((host, port))
        return self.resolves.next() or ("address", host, port)

    def connect(self, address):
        self.connects.next()
        pending = ("pending%d" % len(self.pending), address)
        self.pending.append(pending)
        return pending

    def connected(self, pending):
        return self.connecteds.next()

    def secure(self, pending, host, roots):
        self.secures.next()
        sock = self.sockets.pop(0) if self.sockets else FakeTls(pending[0])
        self.secured.append((pending, host, list(roots), sock))
        return sock

    def close(self, sock):
        self.closed.append(sock)

    def tls(self, index=-1):
        return self.secured[index][3]

    def prepare(self, *reads):
        """The next connection's socket, answering with ``reads``."""
        sock = FakeTls("prepared%d" % len(self.sockets))
        sock.reads.extend(reads)
        self.sockets.append(sock)
        return sock


class Listener:
    def __init__(self):
        self.responses = []
        self.failures = []

    def on_response(self, response):
        self.responses.append(response)

    def on_failure(self, failure):
        self.failures.append(failure)

    def outcomes(self):
        return len(self.responses) + len(self.failures)


def request(method="GET", host=HOST, path="/v1/thing", body=b""):
    return SimpleNamespace(method=method, host=host, path=path, headers=[("Authorization", "Bearer t")], body=body)


@pytest.fixture
def platform():
    return FakePlatform()


@pytest.fixture
def sender(platform):
    sender = net.Sender(platform, lambda host: ROOTS.get(host, []))
    sender.trusted = True
    return sender


def run(sender, listener, now=0, polls=1):
    for _ in range(polls):
        sender.poll(now)
    return listener


# -- send results


def test_nothing_is_sent_before_the_clock_is_trusted(platform, sender):
    sender.trusted = False
    listener = Listener()
    assert sender.send(request(), listener, 100, 0) == net.NOT_TRUSTED
    sender.poll(0)
    assert platform.resolved == []
    assert listener.outcomes() == 0


def test_hosts_without_pinned_roots_never_get_a_connection(platform, sender):
    assert sender.send(request(host="evil.example"), Listener(), 100, 0) == net.NO_CONNECTION
    sender.poll(0)
    assert platform.resolved == []
    assert not sender.busy("evil.example")


def test_requests_that_cannot_be_encoded_are_refused(platform, sender):
    assert sender.send(request(path="/caf\u00e9"), Listener(), 100, 0) == net.NO_CONNECTION
    assert not sender.busy(HOST)


def test_one_request_at_a_time_per_host(sender):
    first, second = Listener(), Listener()
    assert sender.send(request(), first, 100, 0) == net.ACCEPTED
    assert sender.busy(HOST)
    assert sender.send(request(), second, 100, 0) == net.BUSY
    assert sender.send(request(host=OTHER), second, 100, 0) == net.ACCEPTED
    assert not sender.busy("unknown.example")


def test_busy_channel_refuses_directly():
    channel = net.Channel(HOST, ROOTS[HOST], FakePlatform())
    assert channel.send(b"x", Listener(), 10, "GET", 0) == net.ACCEPTED
    assert channel.send(b"y", Listener(), 10, "GET", 0) == net.BUSY


# -- the happy path


def test_request_goes_out_over_tls_to_the_pinned_roots_and_the_answer_comes_back(platform, sender):
    platform.prepare(OK)
    listener = Listener()
    req = request()
    sender.send(req, listener, 100, 0)
    sender.poll(1)
    assert platform.resolved == [(HOST, 443)]
    assert platform.pending[0][1] == ("address", HOST, 443)
    pending, host, roots, sock = platform.secured[0]
    assert pending is platform.pending[0]
    assert (host, roots) == (HOST, ROOTS[HOST])
    assert bytes(sock.sent) == encode_request(req)
    assert [r.status for r in listener.responses] == [200]
    assert listener.responses[0].body == b"ok"
    assert listener.failures == []
    assert not sender.busy(HOST)
    assert sender.channel(HOST).connected()


def test_answer_split_across_reads_and_polls_is_reassembled(platform, sender):
    platform.prepare(b"HTTP/1.1 200 OK\r\nCon", None, b"tent-Length: 5\r\n\r\nhe", None, b"llo")
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    sender.poll(1)
    assert listener.outcomes() == 0
    sender.poll(2)
    assert listener.outcomes() == 0
    sender.poll(3)
    assert listener.responses[0].body == b"hello"


def test_pending_connect_is_polled_until_it_completes(platform, sender):
    platform.connecteds.extend([False, False, True])
    platform.prepare(OK)
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    run(sender, listener, polls=2)
    assert platform.secured == []
    assert listener.outcomes() == 0
    sender.poll(0)
    assert len(listener.responses) == 1
    assert len(platform.pending) == 1


def test_partial_writes_send_the_whole_request_in_order(platform, sender):
    sock = platform.prepare()
    sock.writes.extend([7, None, 5, 0, 3, 1000])
    req = request("POST", body=b"x" * 50)
    listener = Listener()
    sender.send(req, listener, 100, 0)
    sender.poll(0)
    assert bytes(sock.sent) == encode_request(req)[:7]
    sender.poll(0)
    assert bytes(sock.sent) == encode_request(req)[:12]
    sender.poll(0)
    assert bytes(sock.sent) == encode_request(req)
    sock.reads.append(OK)
    sender.poll(0)
    assert len(listener.responses) == 1


def test_nothing_is_read_before_the_request_is_written(platform, sender):
    sock = platform.prepare(OK)
    sock.writes.append(None)
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    sender.poll(0)
    assert sock.read_bytes == 0
    sender.poll(0)
    assert len(listener.responses) == 1


def test_large_answers_are_read_a_bounded_amount_per_poll(platform, sender):
    body = b"z" * 20000
    sock = platform.prepare(b"HTTP/1.1 200 OK\r\nContent-Length: 20000\r\n\r\n" + body)
    listener = Listener()
    sender.send(request(), listener, 32768, 0)
    sender.poll(0)
    assert listener.outcomes() == 0
    assert sock.read_bytes <= net.READ_BUDGET + net.READ_CHUNK
    run(sender, listener, polls=5)
    assert listener.responses[0].body == body


def test_head_requests_take_no_body(platform, sender):
    platform.prepare(b"HTTP/1.1 200 OK\r\nContent-Length: 9999\r\n\r\n")
    listener = Listener()
    sender.send(request("HEAD"), listener, 10, 0)
    sender.poll(0)
    assert listener.responses[0].body == b""
    assert sender.channel(HOST).connected()


def test_close_delimited_answer_ends_with_the_connection(platform, sender):
    platform.prepare(b"HTTP/1.1 200 OK\r\n\r\npart", b"ial", b"")
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    sender.poll(0)
    assert listener.responses[0].body == b"partial"
    assert not sender.channel(HOST).connected()


# -- connection reuse


def test_kept_alive_connection_carries_the_next_request(platform, sender):
    sock = platform.prepare(OK)
    first, second = Listener(), Listener()
    sender.send(request(), first, 100, 0)
    sender.poll(0)
    sock.reads.append(None)
    sender.poll(10)
    sock.reads.append(OK)
    assert sender.send(request(path="/next"), second, 100, 20) == net.ACCEPTED
    sender.poll(20)
    assert len(second.responses) == 1
    assert platform.resolved == [(HOST, 443)]
    assert sender.channel(HOST).connections_opened == 1
    assert sock.sent.count(b"GET ") == 2


@pytest.mark.parametrize(
    "answer",
    [
        OK_CLOSE,
        b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\nok",
        OK + b"HTTP/1.1 408 Request Timeout\r\n\r\n",
    ],
    ids=["connection-close", "http-1.0", "unsolicited-extra"],
)
def test_connection_is_closed_after_answers_that_end_it(platform, sender, answer):
    sock = platform.prepare(answer)
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    sender.poll(0)
    assert len(listener.responses) == 1
    assert platform.closed == [sock]
    assert not sender.channel(HOST).connected()
    platform.prepare(OK)
    again = Listener()
    sender.send(request(), again, 100, 10)
    sender.poll(10)
    assert len(again.responses) == 1
    assert sender.channel(HOST).connections_opened == 2


def test_listener_may_send_the_next_request_from_its_callback(platform, sender):
    platform.prepare(OK, OK)
    results = []

    class Chained(Listener):
        def on_response(self, response):
            super().on_response(response)
            if len(self.responses) == 1:
                results.append(sender.send(request(path="/second"), self, 100, 0))

    listener = Chained()
    sender.send(request(), listener, 100, 0)
    sender.poll(0)
    assert results == [net.ACCEPTED]
    sender.poll(0)
    assert len(listener.responses) == 2
    assert sender.channel(HOST).connections_opened == 1


@pytest.mark.parametrize("error", [OSError("flash full"), ValueError("bad json"), MemoryError()])
def test_error_raised_by_the_listener_is_not_a_connection_failure(platform, sender, error):
    platform.prepare(OK, None, OK)

    class Raising(Listener):
        def on_response(self, response):
            super().on_response(response)
            raise error

    listener = Raising()
    sender.send(request(), listener, 100, 0)
    with pytest.raises(type(error)):
        sender.poll(0)
    assert len(listener.responses) == 1
    assert listener.failures == []
    assert sender.last_error() is None
    assert not sender.busy(HOST)
    sender.poll(1)
    assert len(listener.responses) == 1
    again = Listener()
    sender.send(request(), again, 100, 2)
    sender.poll(2)
    assert len(again.responses) == 1
    assert sender.channel(HOST).connections_opened == 1


def test_error_raised_by_the_listener_on_close_all_propagates(platform, sender):
    class Raising(Listener):
        def on_failure(self, failure):
            super().on_failure(failure)
            raise RuntimeError("listener broke")

    listener = Raising()
    sender.send(request(), listener, 100, 0)
    with pytest.raises(RuntimeError):
        sender.close_all("Wi-Fi link lost")
    assert listener.failures == [net.CONNECTION_LOST]
    assert not sender.busy(HOST)


# -- idle connections


@pytest.mark.parametrize(
    "probe",
    [b"", b"HTTP/1.1 408 Request Timeout\r\n\r\n", RESET, ValueError("tls")],
    ids=["closed-by-server", "unsolicited", "reset", "tls-error"],
)
def test_idle_connection_is_dropped_when_the_server_speaks_or_closes(platform, sender, probe):
    sock = platform.prepare(OK)
    sender.send(request(), Listener(), 100, 0)
    sender.poll(0)
    sock.reads.append(probe)
    sender.poll(1000)
    assert platform.closed == [sock]
    assert not sender.channel(HOST).connected()


def test_quiet_idle_connection_stays_open_until_sixty_seconds(platform, sender):
    sock = platform.prepare(OK)
    sender.send(request(), Listener(), 100, 0)
    sender.poll(500)
    sender.poll(500 + net.IDLE_CLOSE_MS - 1)
    assert sender.channel(HOST).connected()
    sender.poll(500 + net.IDLE_CLOSE_MS)
    assert platform.closed == [sock]
    assert not sender.channel(HOST).connected()


def test_closed_channels_without_requests_do_nothing_on_poll(platform, sender):
    sender.channel(HOST)
    sender.poll(0)
    assert platform.resolved == []


# -- failures


def failure_of(platform, sender, now=0, req=None, polls=1):
    listener = Listener()
    assert sender.send(req or request(), listener, 100, 0) == net.ACCEPTED
    for _ in range(polls):
        sender.poll(now)
    return listener


def test_request_without_an_answer_times_out_after_ten_seconds(platform, sender):
    sock = platform.prepare()
    listener = Listener()
    sender.send(request(), listener, 100, 1000)
    sender.poll(1000 + net.REQUEST_TIMEOUT_MS - 1)
    assert listener.outcomes() == 0
    sender.poll(1000 + net.REQUEST_TIMEOUT_MS)
    assert listener.failures == [net.TIMEOUT]
    assert platform.closed == [sock]
    assert sender.last_error() == (HOST + ": no answer in 10 s", 1000 + net.REQUEST_TIMEOUT_MS)
    sender.poll(1000 + net.REQUEST_TIMEOUT_MS + 1)
    assert listener.outcomes() == 1
    assert not sender.busy(HOST)


def test_deadline_covers_a_connect_that_never_completes(platform, sender):
    platform.connecteds.default = False
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    sender.poll(0)
    sender.poll(net.REQUEST_TIMEOUT_MS - 1)
    assert listener.outcomes() == 0
    sender.poll(net.REQUEST_TIMEOUT_MS)
    assert listener.failures == [net.TIMEOUT]
    assert platform.secured == []
    assert platform.closed == [platform.pending[0]]


@pytest.mark.parametrize(
    ("script", "error_text"),
    [
        ("resolves", "OSError: [Errno -2] name not known"),
        ("connects", "OSError: [Errno 113] no route"),
        ("connecteds", "OSError: connect failed"),
        ("secures", "MemoryError"),
    ],
)
def test_connection_setup_failures_lose_the_request(platform, sender, script, error_text):
    errors = {
        "resolves": OSError(-2, "name not known"),
        "connects": OSError(113, "no route"),
        "connecteds": OSError("connect failed"),
        "secures": MemoryError(),
    }
    getattr(platform, script).append(errors[script])
    listener = failure_of(platform, sender, now=5)
    assert listener.failures == [net.CONNECTION_LOST]
    assert sender.last_error() == (HOST + ": " + error_text, 5)
    assert not sender.channel(HOST).connected()
    assert not sender.busy(HOST)


def test_pending_socket_is_closed_when_the_connect_fails(platform, sender):
    platform.connecteds.append(OSError("connect failed"))
    failure_of(platform, sender)
    assert platform.closed == [platform.pending[0]]


@pytest.mark.parametrize(
    ("where", "error", "text"),
    [
        ("writes", ValueError("certificate verify failed"), "ValueError: certificate verify failed"),
        ("writes", RESET, "OSError: connection reset"),
        ("reads", RESET, "OSError: connection reset"),
        ("reads", MemoryError(), "MemoryError"),
    ],
)
def test_tls_and_socket_errors_on_a_fresh_connection_lose_the_request(platform, sender, where, error, text):
    sock = platform.prepare()
    getattr(sock, where).append(error)
    listener = failure_of(platform, sender, req=request("GET"))
    assert listener.failures == [net.CONNECTION_LOST]
    assert sender.last_error()[0] == HOST + ": " + text
    assert platform.closed == [sock]
    assert len(platform.resolved) == 1


def test_fresh_connection_closed_before_answering_loses_the_request(platform, sender):
    platform.prepare(b"")
    listener = failure_of(platform, sender)
    assert listener.failures == [net.CONNECTION_LOST]
    assert sender.last_error()[0] == HOST + ": closed before answering"


def test_connection_closed_mid_answer_loses_the_request(platform, sender):
    platform.prepare(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nshort", b"")
    listener = failure_of(platform, sender)
    assert listener.failures == [net.CONNECTION_LOST]
    assert sender.last_error()[0] == HOST + ": closed mid-response"


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (b"SPDY/3 200 OK\r\n\r\n", "bad response: bad status line"),
        (b"HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n", "bad response: body too large"),
    ],
)
def test_bad_answers_fail_and_drop_the_connection(platform, sender, answer, text):
    sock = platform.prepare(answer)
    listener = failure_of(platform, sender)
    assert listener.failures == [net.BAD_RESPONSE]
    assert sender.last_error()[0] == HOST + ": " + text
    assert platform.closed == [sock]


# -- stale kept-alive connections


def kept_alive(platform, sender):
    sock = platform.prepare(OK)
    sender.send(request(), Listener(), 100, 0)
    sender.poll(0)
    assert sender.channel(HOST).connected()
    return sock


STALE = [
    ("reads", b"", "closed before answering"),
    ("reads", RESET, "OSError: connection reset"),
    ("writes", OSError("broken pipe"), "OSError: broken pipe"),
]


@pytest.mark.parametrize(("where", "death", "text"), STALE)
@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_idempotent_request_on_a_dead_reused_connection_is_retried_once_fresh(
    platform, sender, where, death, text, method
):
    old = kept_alive(platform, sender)
    getattr(old, where).append(death)
    fresh = platform.prepare(OK)
    listener = Listener()
    req = request(method)
    sender.send(req, listener, 100, 100)
    sender.poll(100)
    sender.poll(101)
    assert [r.status for r in listener.responses] == [200]
    assert listener.failures == []
    assert platform.closed == [old]
    assert len(platform.resolved) == 2
    assert bytes(fresh.sent) == encode_request(req)
    assert sender.last_error() == (HOST + ": stale connection: " + text, 100)


@pytest.mark.parametrize(("where", "death", "text"), STALE)
def test_non_idempotent_request_on_a_dead_reused_connection_is_not_retried(platform, sender, where, death, text):
    old = kept_alive(platform, sender)
    getattr(old, where).append(death)
    listener = Listener()
    sender.send(request("POST", body=b"x"), listener, 100, 100)
    sender.poll(100)
    sender.poll(101)
    assert listener.failures == [net.CONNECTION_LOST]
    assert len(platform.resolved) == 1
    assert sender.last_error() == (HOST + ": " + text, 100)


def test_retry_happens_only_once(platform, sender):
    old = kept_alive(platform, sender)
    old.reads.append(b"")
    platform.prepare(b"")
    listener = Listener()
    sender.send(request(), listener, 100, 100)
    run(sender, listener, now=100, polls=3)
    assert listener.failures == [net.CONNECTION_LOST]
    assert len(platform.resolved) == 2


def test_reused_connection_dying_after_reply_bytes_is_not_retried(platform, sender):
    old = kept_alive(platform, sender)
    old.reads.extend([b"HTTP/1.1 200 OK\r\n", RESET])
    listener = Listener()
    sender.send(request(), listener, 100, 100)
    sender.poll(100)
    assert listener.failures == [net.CONNECTION_LOST]
    assert len(platform.resolved) == 1


def test_retry_keeps_the_original_deadline(platform, sender):
    old = kept_alive(platform, sender)
    old.reads.append(b"")
    platform.prepare()
    listener = Listener()
    sender.send(request(), listener, 100, 100)
    sender.poll(100)
    sender.poll(100 + net.REQUEST_TIMEOUT_MS - 1)
    assert listener.outcomes() == 0
    sender.poll(100 + net.REQUEST_TIMEOUT_MS)
    assert listener.failures == [net.TIMEOUT]


# -- closing


def test_close_all_fails_requests_in_flight_exactly_once(platform, sender):
    platform.prepare()
    on_api, on_accounts = Listener(), Listener()
    sender.send(request(), on_api, 100, 0)
    sender.send(request(host=OTHER), on_accounts, 100, 0)
    sender.poll(50)
    sender.close_all("Wi-Fi link lost")
    assert on_api.failures == [net.CONNECTION_LOST]
    assert on_accounts.failures == [net.CONNECTION_LOST]
    assert len(platform.closed) == 2
    assert sender.last_error()[0].endswith(": Wi-Fi link lost")
    sender.poll(net.REQUEST_TIMEOUT_MS + 1)
    sender.close_all()
    assert on_api.outcomes() == on_accounts.outcomes() == 1


def test_close_all_drops_idle_connections_silently(platform, sender):
    sock = kept_alive(platform, sender)
    sender.close_all()
    assert platform.closed == [sock]
    assert not sender.channel(HOST).connected()
    assert sender.last_error() is None


def test_closing_a_request_before_it_connects_reports_it_lost(platform, sender):
    listener = Listener()
    sender.send(request(), listener, 100, 0)
    sender.close_all("stopped")
    assert listener.failures == [net.CONNECTION_LOST]
    assert platform.resolved == []
    assert platform.closed == []


def test_last_error_names_the_most_recent_problem_across_hosts(platform, sender):
    assert sender.last_error() is None
    platform.resolves.extend([OSError("api down"), OSError("accounts down")])
    failure_of(platform, sender, now=10)
    failure_of(platform, sender, now=20, req=request(host=OTHER))
    assert sender.last_error() == (OTHER + ": OSError: accounts down", 20)
    platform.resolves.append(OSError("api again"))
    failure_of(platform, sender, now=30)
    assert sender.last_error() == (HOST + ": OSError: api again", 30)


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (OSError("boom"), "OSError: boom"),
        (ValueError("  padded  "), "ValueError: padded"),
        (MemoryError(), "MemoryError"),
        (OSError(""), "OSError"),
    ],
)
def test_describe_names_the_error_and_its_message(error, text):
    assert net.describe(error) == text


# -- the MicroPython platform, over fake modules


class FakeSocket:
    def __init__(self, log, family, kind, proto, connect_error=None, setblocking_error=None):
        self.log = log
        self.args = (family, kind, proto)
        self.connect_error = connect_error
        self.setblocking_error = setblocking_error
        self.closed = 0
        self.blocking = None

    def setblocking(self, flag):
        if self.setblocking_error:
            raise self.setblocking_error
        self.blocking = flag

    def connect(self, address):
        self.log.append(("connect", address))
        if self.connect_error:
            raise self.connect_error

    def close(self):
        self.closed += 1


class FakePoll:
    def __init__(self):
        self.registered = []
        self.events = []

    def register(self, sock, mask):
        self.registered.append((sock, mask))

    def unregister(self, sock):
        self.registered = [r for r in self.registered if r[0] is not sock]

    def poll(self, timeout):
        assert timeout == 0
        return self.events


class FakeContext:
    def __init__(self, protocol):
        self.protocol = protocol
        self.verify_mode = None
        self.loaded = []
        self.wrapped = None

    def load_verify_locations(self, der):
        self.loaded.append(der)

    def wrap_socket(self, sock, **kwargs):
        self.wrapped = (sock, kwargs)
        return ("tls", sock)


@pytest.fixture
def modules(monkeypatch):
    log = []
    made = {"sockets": [], "polls": [], "contexts": []}
    connect_errors = []

    def make_socket(family, kind, proto):
        sock = FakeSocket(log, family, kind, proto, *(connect_errors.pop(0) if connect_errors else (None, None)))
        made["sockets"].append(sock)
        return sock

    def make_poll():
        watch = FakePoll()
        made["polls"].append(watch)
        return watch

    def make_context(protocol):
        context = FakeContext(protocol)
        made["contexts"].append(context)
        return context

    def getaddrinfo(host, port, family, kind):
        log.append(("getaddrinfo", host, port, family, kind))
        return [(2, kind, 6, "", ("93.184.216.34", port)), (10, kind, 6, "", ("::1", port))]

    socket = SimpleNamespace(SOCK_STREAM=1, getaddrinfo=getaddrinfo, socket=make_socket)
    select = SimpleNamespace(POLLOUT=4, POLLERR=8, POLLHUP=16, poll=make_poll)
    tls = SimpleNamespace(PROTOCOL_TLS_CLIENT=2, CERT_REQUIRED=3, SSLContext=make_context)
    fake_errno = SimpleNamespace(EINPROGRESS=115)
    monkeypatch.setitem(sys.modules, "socket", socket)
    monkeypatch.setitem(sys.modules, "select", select)
    monkeypatch.setitem(sys.modules, "tls", tls)
    monkeypatch.setitem(sys.modules, "errno", fake_errno)
    return SimpleNamespace(log=log, made=made, connect_errors=connect_errors, platform=net.Platform())


def test_platform_resolves_the_first_stream_address(modules):
    address = modules.platform.resolve(HOST, 443)
    assert modules.log == [("getaddrinfo", HOST, 443, 0, 1)]
    assert address == (2, 1, 6, "", ("93.184.216.34", 443))


def test_platform_reports_no_address_as_a_network_error(modules, monkeypatch):
    monkeypatch.setattr(modules.platform.socket, "getaddrinfo", lambda *args: [])
    with pytest.raises(OSError, match="no address for " + HOST):
        modules.platform.resolve(HOST, 443)


def test_platform_starts_a_non_blocking_connect_and_watches_for_writability(modules):
    address = (2, 1, 6, "", ("1.2.3.4", 443))
    modules.connect_errors.append((OSError(115, "in progress"), None))
    sock, watch = modules.platform.connect(address)
    assert sock.args == (2, 1, 6)
    assert sock.blocking is False
    assert ("connect", ("1.2.3.4", 443)) in modules.log
    assert watch.registered == [(sock, 4)]
    assert sock.closed == 0


def test_platform_connect_that_completes_at_once_is_fine(modules):
    sock, _ = modules.platform.connect((2, 1, 6, "", ("1.2.3.4", 443)))
    assert sock.closed == 0


class Abort(BaseException):
    pass


@pytest.mark.parametrize(
    "errors",
    [(OSError(111, "refused"), None), (None, OSError(9, "bad fd")), (Abort(), None)],
    ids=["refused", "setblocking-fails", "interrupted"],
)
def test_platform_closes_the_socket_when_the_connect_cannot_start(modules, errors):
    modules.connect_errors.append(errors)
    with pytest.raises(type(errors[0] or errors[1])):
        modules.platform.connect((2, 1, 6, "", ("1.2.3.4", 443)))
    assert modules.made["sockets"][0].closed == 1
    assert modules.made["polls"] == []


def test_platform_reports_connect_progress(modules):
    platform = modules.platform
    pending = platform.connect((2, 1, 6, "", ("1.2.3.4", 443)))
    watch = pending[1]
    assert platform.connected(pending) is False
    watch.events = [(pending[0], 4)]
    assert platform.connected(pending) is True
    assert watch.registered == []


@pytest.mark.parametrize("event", [8, 16, 4 | 8])
def test_platform_raises_when_the_connect_failed(modules, event):
    pending = modules.platform.connect((2, 1, 6, "", ("1.2.3.4", 443)))
    pending[1].events = [(pending[0], event)]
    with pytest.raises(OSError, match="connect failed"):
        modules.platform.connected(pending)


def test_platform_secures_with_only_the_given_roots_and_the_host_name(modules):
    pending = modules.platform.connect((2, 1, 6, "", ("1.2.3.4", 443)))
    wrapped = modules.platform.secure(pending, HOST, [b"der-1", b"der-2"])
    (context,) = modules.made["contexts"]
    assert context.protocol == 2
    assert context.verify_mode == 3
    assert context.loaded == [b"der-1", b"der-2"]
    assert context.wrapped == (pending[0], {"server_hostname": HOST, "do_handshake_on_connect": False})
    assert wrapped == ("tls", pending[0])


def test_platform_close_takes_sockets_or_pending_connects_and_swallows_errors(modules):
    platform = modules.platform
    pending = platform.connect((2, 1, 6, "", ("1.2.3.4", 443)))
    platform.close(pending)
    assert pending[0].closed == 1

    class Failing:
        def close(self):
            raise OSError(9, "bad fd")

    platform.close(Failing())

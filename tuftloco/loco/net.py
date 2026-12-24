"""Non-blocking HTTPS for the upstream requests (PicoLoco upstream channel
and transport).

Each host gets one ``Channel``, which carries one request at a time over a
kept-alive TLS connection, verified against the host's pinned roots. The
loop calls ``Sender.poll()`` every frame; it advances the TCP connect, the
TLS handshake, the request and the response without blocking, and reports
each request's end to its listener exactly once: ``on_response(response)``
or ``on_failure(failure)``. Only the DNS lookup blocks (MicroPython has no
asynchronous ``getaddrinfo``); its address is kept until a connection fails.

A request has ten seconds from acceptance (DNS, connect, handshake and
response included). An idle connection is probed every poll and closed when
the server closes it, sends something unsolicited, or after 60 s. When a
reused connection turns out to be dead before any reply byte arrived, an
idempotent request (RFC 9110 9.2.2) is retried once on a fresh connection.
"""

from loco.http import HttpError, ResponseParser, encode_request

# Send results.
ACCEPTED = "accepted"
NO_CONNECTION = "no_connection"
BUSY = "busy"
NOT_TRUSTED = "not_trusted"

# Failures.
TIMEOUT = "timeout"
CONNECTION_LOST = "connection_lost"
BAD_RESPONSE = "bad_response"

REQUEST_TIMEOUT_MS = 10000
IDLE_CLOSE_MS = 60000
READ_CHUNK = 2048
READ_BUDGET = 8192
HTTPS_PORT = 443
IDEMPOTENT = ("GET", "HEAD", "PUT", "DELETE", "OPTIONS")

# Errors the platform raises for network and TLS trouble: mbedtls reports
# certificate problems as ValueError, and a full heap as MemoryError.
NET_ERRORS = (OSError, ValueError, MemoryError)

# Channel states.
CLOSED = "closed"
RESOLVE = "resolve"
CONNECT = "connect"
SEND = "send"
RECEIVE = "receive"
IDLE = "idle"


def describe(error):
    text = str(error).strip()
    name = type(error).__name__
    return name + ": " + text if text else name


class Platform:
    """The MicroPython socket, tls and select modules behind four calls."""

    def __init__(self):
        import errno
        import select
        import socket

        import tls

        self.errno = errno
        self.select = select
        self.socket = socket
        self.tls = tls

    def resolve(self, host, port):
        found = self.socket.getaddrinfo(host, port, 0, self.socket.SOCK_STREAM)
        if not found:
            raise OSError("no address for " + host)
        return found[0]

    def connect(self, address):
        """A non-blocking socket with its connect started."""
        sock = self.socket.socket(address[0], address[1], address[2])
        try:
            sock.setblocking(False)
            try:
                sock.connect(address[-1])
            except OSError as error:
                if error.errno != self.errno.EINPROGRESS:
                    raise
        except BaseException:
            sock.close()
            raise
        watch = self.select.poll()
        watch.register(sock, self.select.POLLOUT)
        return (sock, watch)

    def connected(self, pending):
        """True once the connect finished; raises if it failed."""
        events = pending[1].poll(0)
        if not events:
            return False
        if events[0][1] & (self.select.POLLERR | self.select.POLLHUP):
            raise OSError("connect failed")
        pending[1].unregister(pending[0])
        return True

    def secure(self, pending, host, roots):
        """Wrap the connected socket in TLS that only trusts ``roots`` and
        checks the name. The handshake runs on the first writes."""
        context = self.tls.SSLContext(self.tls.PROTOCOL_TLS_CLIENT)
        context.verify_mode = self.tls.CERT_REQUIRED
        for der in roots:
            context.load_verify_locations(der)
        return context.wrap_socket(pending[0], server_hostname=host, do_handshake_on_connect=False)

    def close(self, sock):
        if isinstance(sock, tuple):
            sock = sock[0]
        try:
            sock.close()
        except NET_ERRORS:
            pass  # A broken socket is as closed as it gets.


class Channel:
    def __init__(self, host, roots, platform, port=HTTPS_PORT):
        self.host = host
        self.roots = roots
        self.platform = platform
        self.port = port
        self.state = CLOSED
        self.sock = None
        self.address = None
        self.listener = None
        self.data = b""
        self.offset = 0
        self.parser = None
        self.max_body = 0
        self.head = False
        self.idempotent = False
        self.reused = False
        self.deadline_ms = 0
        self.idle_since_ms = 0
        self.buf = bytearray(READ_CHUNK)
        self.now_ms = 0
        self.connections_opened = 0
        self.last_error = ""
        self.last_error_ms = 0
        # (listener, response, failure) of a request that just ended.
        self.outcome = None

    def busy(self):
        return self.listener is not None

    def connected(self):
        return self.sock is not None

    def send(self, data, listener, max_body, method, now_ms):
        if self.listener is not None:
            return BUSY
        self.listener = listener
        self.data = data
        self.max_body = max_body
        self.head = method == "HEAD"
        self.idempotent = method in IDEMPOTENT
        self.deadline_ms = now_ms + REQUEST_TIMEOUT_MS
        self._start(self.state == IDLE)
        return ACCEPTED

    def poll(self, now_ms):
        self.now_ms = now_ms
        if self.listener is None:
            if self.state == IDLE:
                self._probe(now_ms)
            return
        if now_ms >= self.deadline_ms:
            self._close()
            self._fail(TIMEOUT, "no answer in %d s" % (REQUEST_TIMEOUT_MS // 1000))
        else:
            try:
                self._step(now_ms)
            except HttpError as error:
                self._close()
                self._fail(BAD_RESPONSE, "bad response: " + str(error))
            except NET_ERRORS as error:
                self._lost(describe(error))
        # Outside the handlers above: an error raised by the listener is
        # its own, not the connection's.
        self._report()

    def close(self, reason="closed"):
        """Close the connection; a request on it is lost."""
        self._close()
        if self.listener is not None:
            self._fail(CONNECTION_LOST, reason)
            self._report()

    # -- internals

    def _start(self, reuse):
        self.offset = 0
        self.parser = ResponseParser(self.max_body, self.head)
        self.reused = reuse
        self.state = SEND if reuse else RESOLVE

    def _step(self, now_ms):
        if self.state == RESOLVE:
            if self.address is None:
                self.address = self.platform.resolve(self.host, self.port)
            self.sock = self.platform.connect(self.address)
            self.connections_opened += 1
            self.state = CONNECT
        if self.state == CONNECT:
            if not self.platform.connected(self.sock):
                return
            self.sock = self.platform.secure(self.sock, self.host, self.roots)
            self.state = SEND
        if self.state == SEND:
            view = memoryview(self.data)
            while self.offset < len(view):
                written = self.sock.write(view[self.offset :])
                if not written:
                    return
                self.offset += written
            self.state = RECEIVE
        if self.state == RECEIVE:
            budget = READ_BUDGET
            while budget > 0:
                count = self.sock.readinto(self.buf)
                if count is None:
                    return
                if count == 0:
                    self._eof(now_ms)
                    return
                budget -= count
                if self.parser.feed(self.buf[:count]):
                    self._deliver(now_ms)
                    return

    def _eof(self, now_ms):
        if self.parser.received:
            try:
                self.parser.eof()
            except HttpError:
                # Cut off mid-response: the connection was lost.
                self._lost("closed mid-response")
                return
            self._deliver(now_ms)
            return
        self._lost("closed before answering")

    def _deliver(self, now_ms):
        response = self.parser.response
        keep = response.keep_alive() and not self.parser.extra()
        if keep:
            self.state = IDLE
            self.idle_since_ms = now_ms
        else:
            self._close()
        self._end(response, None)

    def _lost(self, text):
        retry = self.reused and self.idempotent and not self.parser.received
        self._close()
        self.address = None
        if retry:
            # A kept-alive connection the server had already dropped.
            self._note("stale connection: " + text)
            self._start(False)
            return
        self._fail(CONNECTION_LOST, text)

    def _note(self, text):
        self.last_error = text
        self.last_error_ms = self.now_ms

    def _fail(self, failure, text):
        self._note(text)
        self._end(None, failure)

    def _end(self, response, failure):
        """Frees the channel for the next request; ``_report`` then tells
        the listener."""
        self.outcome = (self.listener, response, failure)
        self._clear()

    def _report(self):
        outcome = self.outcome
        if outcome is None:
            return
        self.outcome = None
        listener, response, failure = outcome
        if failure is None:
            listener.on_response(response)
        else:
            listener.on_failure(failure)

    def _clear(self):
        self.listener = None
        self.data = b""
        self.parser = None

    def _probe(self, now_ms):
        if now_ms - self.idle_since_ms >= IDLE_CLOSE_MS:
            self._close()
            return
        try:
            count = self.sock.readinto(self.buf)
        except NET_ERRORS:
            count = 0
        if count is not None:
            # Closed by the server, or something unsolicited (an idle 408).
            self._close()

    def _close(self):
        if self.sock is not None:
            self.platform.close(self.sock)
            self.sock = None
        self.state = CLOSED


class Sender:
    def __init__(self, platform, roots_for):
        self.platform = platform
        self.roots_for = roots_for
        self.channels = {}
        self.trusted = False

    def channel(self, host):
        channel = self.channels.get(host)
        if channel is None:
            channel = Channel(host, self.roots_for(host), self.platform)
            self.channels[host] = channel
        return channel

    def send(self, request, listener, max_body, now_ms):
        if not self.trusted:
            return NOT_TRUSTED
        channel = self.channel(request.host)
        if channel.busy():
            return BUSY
        if not channel.roots:
            # Never TLS without trust anchors.
            return NO_CONNECTION
        try:
            data = encode_request(request)
        except HttpError:
            return NO_CONNECTION
        return channel.send(data, listener, max_body, request.method, now_ms)

    def poll(self, now_ms):
        for channel in list(self.channels.values()):
            channel.poll(now_ms)

    def close_all(self, reason="closed"):
        """Drop every connection (the Wi-Fi went down); requests on them
        fail as lost connections."""
        for channel in list(self.channels.values()):
            channel.close(reason)

    def busy(self, host):
        channel = self.channels.get(host)
        return channel is not None and channel.busy()

    def last_error(self):
        """``(text, at_ms)`` of the most recent connection problem, or None."""
        latest = None
        for channel in self.channels.values():
            if channel.last_error and (latest is None or channel.last_error_ms >= latest[1]):
                latest = (channel.host + ": " + channel.last_error, channel.last_error_ms)
        return latest

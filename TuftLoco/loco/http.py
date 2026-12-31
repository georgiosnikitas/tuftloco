"""Minimal HTTP/1.1 client framing: request encoding and an incremental,
size-limited response parser for Content-Length, chunked and
close-delimited bodies."""

USER_AGENT = "TuftLoco/1.0 (Tufty 2350)"
MAX_HEAD_BYTES = 8192
MAX_LINE_BYTES = 1024

HEAD = 0
BODY_LENGTH = 1
CHUNK_SIZE = 2
CHUNK_DATA = 3
CHUNK_END = 4
TRAILERS = 5
BODY_EOF = 6
DONE = 7


HEX_DIGITS = "0123456789abcdefABCDEF"
DECIMAL_DIGITS = "0123456789"
MAX_SIZE_DIGITS = 9


class HttpError(Exception):
    pass


def _number(text, digits, base):
    """``text`` as a non-negative integer of at most nine ASCII ``digits``,
    or None. Stricter than ``int()``, which also takes signs, ``0x``
    prefixes, underscores and non-ASCII digits."""
    if not text or len(text) > MAX_SIZE_DIGITS:
        return None
    for ch in text:
        if ch not in digits:
            return None
    return int(text, base)


def _visible(text, spaces=False):
    """``text`` if it is printable ASCII (spaces only where allowed), so
    nothing taken from a reply can split or forge a request line."""
    for ch in text:
        code = ord(ch)
        if code > 0x7E or code < 0x20 or (code == 0x20 and not spaces):
            raise HttpError("unsafe request head")
    return text


def encode_request(request):
    lines = [
        "%s %s HTTP/1.1" % (_visible(request.method), _visible(request.path)),
        "Host: " + _visible(request.host),
        "User-Agent: " + USER_AGENT,
        "Accept-Encoding: identity",
        "Connection: keep-alive",
    ]
    for name, value in request.headers:
        lines.append(_visible(name) + ": " + _visible(value, True))
    body = request.body or b""
    if body or request.method not in ("GET", "HEAD"):
        lines.append("Content-Length: %d" % len(body))
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + bytes(body)


class Response:
    def __init__(self):
        self.version = ""
        self.status = 0
        self.headers = {}
        self.body = b""

    def header(self, name):
        return self.headers.get(name.lower())

    def keep_alive(self):
        tokens = [part.strip().lower() for part in (self.header("connection") or "").split(",")]
        if self.version == "HTTP/1.0":
            return "keep-alive" in tokens
        return "close" not in tokens


def _parse_head(data):
    try:
        text = bytes(data).decode()
    except UnicodeError:
        # Header values may carry Latin-1 bytes (obs-text); keep them as "?"
        # rather than refuse the whole response.
        text = "".join(chr(byte) if byte < 0x80 else "?" for byte in bytes(data))
    lines = text.split("\r\n")
    parts = lines[0].split(" ", 2)
    if len(parts) < 2 or not parts[0].startswith("HTTP/1.") or len(parts[1]) != 3:
        raise HttpError("bad status line")
    status = _number(parts[1], DECIMAL_DIGITS, 10)
    if status is None or status < 100:
        raise HttpError("bad status line")
    response = Response()
    response.version = parts[0]
    response.status = status
    for line in lines[1:]:
        colon = line.find(":")
        if colon <= 0:
            raise HttpError("bad header")
        name = line[:colon].strip().lower()
        value = line[colon + 1 :].strip()
        if name in response.headers:
            value = response.headers[name] + ", " + value
        response.headers[name] = value
    return response


class ResponseParser:
    def __init__(self, max_body, head_request=False):
        self.max_body = max_body
        self.head_request = head_request
        self.state = HEAD
        self.buf = bytearray()
        self.response = None
        self.body = None
        self.filled = 0
        self.remaining = 0
        self.trailer_bytes = 0
        self.received = False

    def done(self):
        return self.state == DONE

    def extra(self):
        """True when bytes arrived after the response ended."""
        return self.state == DONE and len(self.buf) > 0

    def feed(self, data):
        """Consume received bytes; True once the response is complete."""
        if len(data):
            self.received = True
            self.buf.extend(data)
        while self.state != DONE and self._step():
            pass
        return self.state == DONE

    def eof(self):
        """The peer closed the connection; True if that ends the response."""
        if self.state == BODY_EOF:
            self._finish(bytes(self.body))
        if self.state != DONE:
            raise HttpError("truncated response")
        return True

    def _take(self, count):
        data = self.buf[:count]
        self.buf = self.buf[count:]
        return data

    def _line(self, limit):
        """The next CRLF-terminated line without its CRLF, or None while it
        is incomplete; longer than ``limit`` bytes is an error however it
        arrives."""
        end = self.buf.find(b"\r\n")
        if end < 0:
            # The last byte may be the CR of a line exactly ``limit`` long.
            if len(self.buf) > limit + 1:
                raise HttpError("line too long")
            return None
        if end > limit:
            raise HttpError("line too long")
        line = self._take(end + 2)
        return bytes(line[:end])

    def _finish(self, body):
        self.response.body = body
        self.state = DONE

    def _step(self):
        state = self.state
        if state == HEAD:
            end = self.buf.find(b"\r\n\r\n")
            if end < 0:
                if len(self.buf) > MAX_HEAD_BYTES:
                    raise HttpError("head too large")
                return False
            if end + 4 > MAX_HEAD_BYTES:
                raise HttpError("head too large")
            head = self._take(end + 4)
            self._start(_parse_head(head[:end]))
            return True
        if state == BODY_LENGTH:
            if not self.buf:
                return False
            count = min(self.remaining, len(self.buf))
            memoryview(self.body)[self.filled : self.filled + count] = memoryview(self.buf)[:count]
            self.filled += count
            self.remaining -= count
            self.buf = self.buf[count:]
            if self.remaining == 0:
                self._finish(bytes(self.body))
            return True
        if state == CHUNK_SIZE:
            line = self._line(MAX_LINE_BYTES)
            if line is None:
                return False
            try:
                size_text = line.split(b";")[0].strip().decode()
            except UnicodeError:
                raise HttpError("bad chunk size")
            size = _number(size_text, HEX_DIGITS, 16)
            if size is None:
                raise HttpError("bad chunk size")
            if size == 0:
                self.state = TRAILERS
                return True
            if len(self.body) + size > self.max_body:
                raise HttpError("body too large")
            self.remaining = size
            self.state = CHUNK_DATA
            return True
        if state == CHUNK_DATA:
            if not self.buf:
                return False
            count = min(self.remaining, len(self.buf))
            self.body.extend(self._take(count))
            self.remaining -= count
            if self.remaining == 0:
                self.state = CHUNK_END
            return True
        if state == CHUNK_END:
            if len(self.buf) < 2:
                return False
            if self._take(2) != b"\r\n":
                raise HttpError("bad chunk end")
            self.state = CHUNK_SIZE
            return True
        if state == TRAILERS:
            line = self._line(MAX_LINE_BYTES)
            if line is None:
                return False
            if not line:
                self._finish(bytes(self.body))
                return True
            self.trailer_bytes += len(line) + 2
            if self.trailer_bytes > MAX_HEAD_BYTES:
                raise HttpError("trailers too large")
            return True
        if state == BODY_EOF:
            if not self.buf:
                return False
            if len(self.body) + len(self.buf) > self.max_body:
                raise HttpError("body too large")
            self.body.extend(self.buf)
            self.buf = bytearray()
            return True
        return False

    def _start(self, response):
        if 100 <= response.status < 200:
            return
        self.response = response
        if self.head_request or response.status in (204, 304):
            self._finish(b"")
            return
        encoding = response.header("transfer-encoding")
        if encoding is not None:
            if encoding.lower().split(",")[-1].strip() != "chunked":
                raise HttpError("unsupported transfer encoding")
            self.body = bytearray()
            self.state = CHUNK_SIZE
            return
        length = response.header("content-length")
        if length is not None:
            size = _number(length, DECIMAL_DIGITS, 10)
            if size is None:
                raise HttpError("bad content length")
            if size > self.max_body:
                raise HttpError("body too large")
            if size == 0:
                self._finish(b"")
                return
            self.body = bytearray(size)
            self.filled = 0
            self.remaining = size
            self.state = BODY_LENGTH
            return
        response.headers["connection"] = "close"
        self.body = bytearray()
        self.state = BODY_EOF

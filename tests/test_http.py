from types import SimpleNamespace

import pytest

from loco import http
from loco.http import HttpError, Response, ResponseParser, encode_request


def request(method="GET", path="/v1/me", host="api.example.com", headers=(), body=b""):
    return SimpleNamespace(method=method, path=path, host=host, headers=list(headers), body=body)


def parse(raw, max_body=1024, head_request=False):
    """A parser fed ``raw`` in one go."""
    parser = ResponseParser(max_body, head_request)
    parser.feed(raw)
    return parser


def feed_bytewise(parser, raw):
    """Feeds one byte at a time; returns what each feed reported."""
    return [parser.feed(raw[i : i + 1]) for i in range(len(raw))]


LENGTH_RESPONSE = b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 11\r\n\r\n{"ok":true}'
CHUNKED_RESPONSE = (
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
    b"4\r\nWiki\r\n"
    b"5;name=value\r\npedia\r\n"
    b"E\r\n in\r\n\r\nchunks.\r\n"
    b"0\r\nExpires: never\r\n\r\n"
)
CHUNKED_BODY = b"Wikipedia in\r\n\r\nchunks."


# -- requests


def test_get_request_is_encoded_with_the_fixed_headers_and_no_body():
    data = encode_request(request(headers=[("Authorization", "Bearer abc")]))
    assert data == (
        b"GET /v1/me HTTP/1.1\r\n"
        b"Host: api.example.com\r\n"
        b"User-Agent: TuftLoco/1.0 (Tufty 2350)\r\n"
        b"Accept-Encoding: identity\r\n"
        b"Connection: keep-alive\r\n"
        b"Authorization: Bearer abc\r\n"
        b"\r\n"
    )


def test_post_request_carries_its_body_after_the_content_length():
    body = b"grant_type=refresh_token&x=1"
    data = encode_request(request("POST", "/api/token", headers=[("Content-Type", "text/plain")], body=body))
    head, _, sent = data.partition(b"\r\n\r\n")
    assert sent == body
    lines = head.split(b"\r\n")
    assert lines[0] == b"POST /api/token HTTP/1.1"
    assert lines[-2:] == [b"Content-Type: text/plain", b"Content-Length: 28"]


@pytest.mark.parametrize(
    ("method", "body", "length"),
    [
        ("GET", b"", None),
        ("HEAD", b"", None),
        ("GET", None, None),
        ("PUT", b"", b"0"),
        ("POST", None, b"0"),
        ("DELETE", b"", b"0"),
        ("GET", b"abc", b"3"),
        ("PUT", bytearray(b"\x00\xff\x80"), b"3"),
    ],
)
def test_content_length_is_sent_for_bodies_and_for_methods_that_expect_one(method, body, length):
    data = encode_request(request(method, body=body))
    head, _, rest = data.partition(b"\r\n\r\n")
    lengths = [line[len(b"Content-Length: ") :] for line in head.split(b"\r\n") if line.startswith(b"Content-Length:")]
    assert lengths == ([] if length is None else [length])
    assert rest == bytes(body or b"")


@pytest.mark.parametrize(
    "bad",
    [
        request(path="/caf\u00e9"),
        request(host="h\u00f6st.example"),
        request(headers=[("X-Name", "\u2603")]),
        request(headers=[("X-Del", "a\x7fb")]),
        request(headers=[("Authorization", "Bearer abc\r\nX-Injected: 1")]),
        request(headers=[("X-Bad Name", "v")]),
        request(headers=[("X-Tab", "a\tb")]),
        request(path="/a b"),
        request(path="/a\nb"),
        request(host="h.example\r\nX: y"),
    ],
)
def test_unsafe_request_heads_are_refused(bad):
    with pytest.raises(HttpError, match="unsafe request head"):
        encode_request(bad)


# -- keep-alive


@pytest.mark.parametrize(
    ("version", "connection", "keep"),
    [
        ("HTTP/1.1", None, True),
        ("HTTP/1.1", "keep-alive", True),
        ("HTTP/1.1", "close", False),
        ("HTTP/1.1", "Close", False),
        ("HTTP/1.1", "Keep-Alive, CLOSE", False),
        ("HTTP/1.1", " upgrade , close ", False),
        ("HTTP/1.0", None, False),
        ("HTTP/1.0", "close", False),
        ("HTTP/1.0", "Keep-Alive", True),
        ("HTTP/1.0", "foo, keep-alive", True),
    ],
)
def test_keep_alive_follows_the_version_default_and_connection_tokens(version, connection, keep):
    response = Response()
    response.version = version
    if connection is not None:
        response.headers["connection"] = connection
    assert response.keep_alive() is keep


def test_parsed_connection_header_decides_keep_alive():
    parser = parse(b"HTTP/1.1 200 OK\r\nCONNECTION: Close\r\nContent-Length: 0\r\n\r\n")
    assert parser.done()
    assert parser.response.keep_alive() is False


# -- heads


def test_status_version_and_headers_are_parsed():
    parser = parse(LENGTH_RESPONSE)
    response = parser.response
    assert parser.done()
    assert response.version == "HTTP/1.1"
    assert response.status == 200
    assert response.header("content-type") == "application/json"
    assert response.body == b'{"ok":true}'


def test_header_names_are_case_insensitive_and_values_trimmed():
    parser = parse(b"HTTP/1.1 429 Too Many Requests\r\nRETRY-after:   7  \r\ncontent-LENGTH: 0\r\n\r\n")
    assert parser.response.header("retry-after") == "7"
    assert parser.response.status == 429


def test_repeated_headers_are_joined_in_order():
    parser = parse(b"HTTP/1.1 200 OK\r\nVary: a\r\nX-A: 1\r\nvary: b\r\nContent-Length: 0\r\n\r\n")
    assert parser.response.header("vary") == "a, b"


def test_header_values_may_contain_colons():
    parser = parse(b"HTTP/1.1 200 OK\r\nLocation: https://x.example:8443/a\r\nContent-Length: 0\r\n\r\n")
    assert parser.response.header("location") == "https://x.example:8443/a"


def test_status_line_without_a_reason_phrase_is_accepted():
    parser = parse(b"HTTP/1.1 204\r\n\r\n")
    assert parser.done()
    assert parser.response.status == 204


def test_interim_responses_are_skipped_until_the_final_one():
    raw = b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n" + LENGTH_RESPONSE
    parser = parse(raw)
    assert parser.done()
    assert parser.response.status == 200
    assert parser.response.header("link") is None
    assert parser.response.body == b'{"ok":true}'


@pytest.mark.parametrize(
    "status_line",
    [
        b"HTTP/2 200 OK",
        b"HTTP/1.1 20 OK",
        b"HTTP/1.1 2000 OK",
        b"HTTP/1.1 abc OK",
        b"HTTP/1.1 +20 OK",
        b"HTTP/1.1 2a0 OK",
        b"HTTP/1.1 099 Low",
        b"HTTP/1.1  200 OK",
        b"HTTP/1.1",
        b"ICY 200 OK",
        b"http/1.1 200 OK",
        b"",
    ],
)
def test_malformed_status_lines_are_rejected(status_line):
    with pytest.raises(HttpError, match="bad status line"):
        parse(status_line + b"\r\nContent-Length: 0\r\n\r\n")


@pytest.mark.parametrize("line", [b"NoColonHere", b": no name", b" "])
def test_malformed_header_lines_are_rejected(line):
    with pytest.raises(HttpError, match="bad header"):
        parse(b"HTTP/1.1 200 OK\r\n" + line + b"\r\nContent-Length: 0\r\n\r\n")


def test_latin1_header_bytes_are_kept_as_question_marks_not_refused():
    parser = parse(b"HTTP/1.1 200 OK\r\nX-Name: Caf\xe9\r\nContent-Length: 2\r\n\r\nok")
    assert parser.response.header("x-name") == "Caf?"
    assert parser.response.body == b"ok"


def test_header_lookup_ignores_case():
    assert parse(LENGTH_RESPONSE).response.header("Content-Type") == "application/json"


def test_head_of_exactly_the_limit_is_accepted_whole_and_bytewise():
    prefix = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX-Pad: "
    raw = prefix + b"a" * (http.MAX_HEAD_BYTES - len(prefix) - 4) + b"\r\n\r\n"
    assert len(raw) == http.MAX_HEAD_BYTES
    assert parse(raw).done()
    assert feed_bytewise(ResponseParser(10), raw)[-1] is True


def test_head_one_byte_over_the_limit_is_rejected_whole():
    prefix = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX-Pad: "
    raw = prefix + b"a" * (http.MAX_HEAD_BYTES - len(prefix) - 3) + b"\r\n\r\n"
    with pytest.raises(HttpError, match="head too large"):
        parse(raw)


def test_head_one_byte_over_the_limit_is_rejected_bytewise():
    prefix = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX-Pad: "
    raw = prefix + b"a" * (http.MAX_HEAD_BYTES - len(prefix) - 3) + b"\r\n\r\n"
    with pytest.raises(HttpError, match="head too large"):
        feed_bytewise(ResponseParser(10), raw)


def test_endless_head_is_rejected_once_it_passes_the_limit():
    parser = ResponseParser(10)
    assert parser.feed(b"HTTP/1.1 200 OK\r\nX: " + b"a" * (http.MAX_HEAD_BYTES - 21)) is False
    with pytest.raises(HttpError, match="head too large"):
        parser.feed(b"a" * 2)


# -- Content-Length bodies


def test_content_length_body_completes_only_with_its_last_byte():
    results = feed_bytewise(ResponseParser(100), LENGTH_RESPONSE)
    assert results == [False] * (len(LENGTH_RESPONSE) - 1) + [True]


@pytest.mark.parametrize("split", range(len(LENGTH_RESPONSE) + 1))
def test_content_length_response_parses_at_any_split(split):
    parser = ResponseParser(100)
    first = parser.feed(LENGTH_RESPONSE[:split])
    assert first is (split == len(LENGTH_RESPONSE))
    assert parser.feed(LENGTH_RESPONSE[split:]) is True
    assert parser.response.body == b'{"ok":true}'
    assert not parser.extra()


@pytest.mark.parametrize("value", ["0", "000000000"])
def test_zero_content_length_completes_with_the_head(value):
    parser = parse(b"HTTP/1.1 200 OK\r\nContent-Length: " + value.encode() + b"\r\n\r\n")
    assert parser.done()
    assert parser.response.body == b""


def test_content_length_with_nine_digits_is_accepted():
    parser = parse(b"HTTP/1.1 200 OK\r\nContent-Length: 000000003\r\n\r\nabc")
    assert parser.response.body == b"abc"


@pytest.mark.parametrize(
    "value",
    [b"abc", b"-1", b"+5", b"0x10", b"1_0", b"5, 5", b"1.5", b"0000000005", b"\xd9\xa3", b"\xef\xbc\x95"],
)
def test_malformed_content_length_is_rejected(value):
    with pytest.raises(HttpError, match="bad content length"):
        parse(b"HTTP/1.1 200 OK\r\nContent-Length: " + value + b"\r\n\r\n")


def test_empty_content_length_is_rejected():
    with pytest.raises(HttpError, match="bad content length"):
        parse(b"HTTP/1.1 200 OK\r\nContent-Length:\r\n\r\n")


def test_conflicting_content_lengths_are_rejected():
    with pytest.raises(HttpError, match="bad content length"):
        parse(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nContent-Length: 4\r\n\r\nabcd")


def test_body_of_exactly_max_body_is_accepted():
    parser = parse(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello", max_body=5)
    assert parser.response.body == b"hello"


def test_content_length_over_max_body_is_rejected_before_the_body_arrives():
    parser = ResponseParser(4)
    with pytest.raises(HttpError, match="body too large"):
        parser.feed(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n")


def test_bytes_after_the_body_are_reported_as_extra():
    parser = parse(LENGTH_RESPONSE + b"HTTP/1.1 408")
    assert parser.done()
    assert parser.response.body == b'{"ok":true}'
    assert parser.extra()


def test_bytes_arriving_after_completion_are_extra():
    parser = parse(LENGTH_RESPONSE)
    assert not parser.extra()
    assert parser.feed(b"x") is True
    assert parser.extra()


# -- responses without a body


@pytest.mark.parametrize("status", [204, 304])
def test_no_content_statuses_have_no_body_whatever_the_headers_say(status):
    raw = b"HTTP/1.1 %d X\r\nContent-Length: 10\r\nTransfer-Encoding: chunked\r\n\r\n" % status
    parser = parse(raw)
    assert parser.done()
    assert parser.response.body == b""
    assert not parser.extra()


def test_head_request_answers_have_no_body_despite_content_length():
    parser = parse(b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\n", max_body=10, head_request=True)
    assert parser.done()
    assert parser.response.body == b""


def test_head_request_answer_without_length_is_not_close_delimited():
    parser = parse(b"HTTP/1.1 200 OK\r\n\r\n", head_request=True)
    assert parser.done()
    assert parser.response.keep_alive()


# -- chunked bodies


def test_chunked_body_is_reassembled_and_trailers_skipped():
    parser = parse(CHUNKED_RESPONSE)
    assert parser.done()
    assert parser.response.body == CHUNKED_BODY
    assert parser.response.header("expires") is None
    assert not parser.extra()


@pytest.mark.parametrize("split", range(len(CHUNKED_RESPONSE) + 1))
def test_chunked_response_parses_at_any_split(split):
    parser = ResponseParser(100)
    assert parser.feed(CHUNKED_RESPONSE[:split]) is (split == len(CHUNKED_RESPONSE))
    assert parser.feed(CHUNKED_RESPONSE[split:]) is True
    assert parser.response.body == CHUNKED_BODY


def test_chunked_response_parses_bytewise_and_completes_on_the_last_byte():
    parser = ResponseParser(100)
    results = feed_bytewise(parser, CHUNKED_RESPONSE)
    assert results == [False] * (len(CHUNKED_RESPONSE) - 1) + [True]
    assert parser.response.body == CHUNKED_BODY


@pytest.mark.parametrize(
    ("chunks", "body"),
    [
        (b"a\r\n0123456789\r\n0\r\n\r\n", b"0123456789"),
        (b"A\r\n0123456789\r\n0\r\n\r\n", b"0123456789"),
        (b"00000003\r\nabc\r\n0\r\n\r\n", b"abc"),
        (b"3 \r\nabc\r\n0\r\n\r\n", b"abc"),
        (b"3;a=b;c\r\nabc\r\n000\r\n\r\n", b"abc"),
        (b"0\r\n\r\n", b""),
    ],
)
def test_chunk_sizes_are_hex_with_optional_extensions(chunks, body):
    parser = parse(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + chunks)
    assert parser.done()
    assert parser.response.body == body


@pytest.mark.parametrize("size", [b"xyz", b"", b"-1", b"+1", b"0x5", b"1234567890", b"\xff", b"\xef\xbc\x91"])
def test_malformed_chunk_sizes_are_rejected(size):
    with pytest.raises(HttpError, match="bad chunk size"):
        parse(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + size + b"\r\nabc\r\n0\r\n\r\n")


@pytest.mark.parametrize("ending", [b"XX", b"\n\r", b"c\r"])
def test_chunk_data_must_end_with_crlf(ending):
    with pytest.raises(HttpError, match="bad chunk end"):
        parse(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nab" + ending + b"0\r\n\r\n")


@pytest.mark.parametrize(
    "encoding",
    ["chunked", "Chunked", "gzip, chunked", "gzip,CHUNKED "],
)
def test_transfer_encoding_ending_in_chunked_is_chunked(encoding):
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: " + encoding.encode() + b"\r\n\r\n2\r\nok\r\n0\r\n\r\n"
    assert parse(raw).response.body == b"ok"


@pytest.mark.parametrize("encoding", ["gzip", "chunked, gzip", "identity", ""])
def test_other_transfer_encodings_are_unsupported(encoding):
    with pytest.raises(HttpError, match="unsupported transfer encoding"):
        parse(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: " + encoding.encode() + b"\r\n\r\nok")


def test_transfer_encoding_overrides_content_length():
    raw = b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n"
    parser = parse(raw)
    assert parser.done()
    assert parser.response.body == b"ok"


def test_chunked_body_of_exactly_max_body_is_accepted():
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n"
    assert parse(raw, max_body=5).response.body == b"abcde"


def test_chunked_body_over_max_body_is_rejected_at_the_chunk_size():
    parser = ResponseParser(5)
    parser.feed(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n")
    with pytest.raises(HttpError, match="body too large"):
        parser.feed(b"3\r\n")


def test_overlong_chunk_size_line_is_rejected_while_it_streams_in():
    parser = ResponseParser(100)
    parser.feed(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
    with pytest.raises(HttpError, match="line too long"):
        feed_bytewise(parser, b"1;" + b"x" * http.MAX_LINE_BYTES)


@pytest.mark.parametrize(
    "tail",
    [
        b"1;" + b"x" * 2000 + b"\r\na\r\n0\r\n\r\n",
        b"1\r\na\r\n0\r\nX-Long: " + b"x" * 2000 + b"\r\n\r\n",
    ],
    ids=["chunk-size-line", "trailer-line"],
)
def test_overlong_chunk_lines_are_rejected_however_they_arrive(tail):
    with pytest.raises(HttpError, match="line too long"):
        parse(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + tail, max_body=100)


@pytest.mark.parametrize("bytewise", [False, True], ids=["whole", "bytewise"])
@pytest.mark.parametrize(("extra", "accepted"), [(0, True), (1, False)], ids=["at-limit", "over-limit"])
def test_the_line_limit_is_exact_however_the_line_arrives(bytewise, extra, accepted):
    size_line = b"1;" + b"x" * (http.MAX_LINE_BYTES - 2 + extra)
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + size_line + b"\r\na\r\n0\r\n\r\n"
    parser = ResponseParser(100)

    def run():
        if bytewise:
            feed_bytewise(parser, raw)
        else:
            parser.feed(raw)

    if accepted:
        run()
        assert parser.done()
        assert parser.response.body == b"a"
    else:
        with pytest.raises(HttpError, match="line too long"):
            run()


def test_trailers_beyond_the_head_limit_are_rejected():
    trailers = b"".join(b"X-T%d: %s\r\n" % (i, b"v" * 100) for i in range(100))
    with pytest.raises(HttpError, match="trailers too large"):
        parse(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n" + trailers + b"\r\n")


def test_bytes_after_a_chunked_response_are_extra():
    parser = parse(CHUNKED_RESPONSE + b"\r\n")
    assert parser.done()
    assert parser.extra()


# -- close-delimited bodies


def test_body_without_length_runs_until_the_connection_closes():
    parser = ResponseParser(100)
    assert parser.feed(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nhel") is False
    assert parser.feed(b"lo") is False
    assert parser.feed(b"") is False
    assert parser.eof() is True
    assert parser.done()
    assert parser.response.body == b"hello"
    assert parser.response.keep_alive() is False


def test_close_delimited_body_without_any_bytes_is_empty():
    parser = parse(b"HTTP/1.1 200 OK\r\n\r\n")
    assert parser.eof() is True
    assert parser.response.body == b""


def test_close_delimited_body_of_exactly_max_body_is_accepted():
    parser = parse(b"HTTP/1.1 200 OK\r\n\r\n12345", max_body=5)
    parser.eof()
    assert parser.response.body == b"12345"


def test_close_delimited_body_over_max_body_is_rejected():
    parser = ResponseParser(5)
    parser.feed(b"HTTP/1.1 200 OK\r\n\r\n1234")
    with pytest.raises(HttpError, match="body too large"):
        parser.feed(b"56")


# -- end of stream


@pytest.mark.parametrize(
    "partial",
    [
        b"",
        b"HTTP/1.1 200 OK\r\nContent-Le",
        b"HTTP/1.1 100 Continue\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhel",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhel",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n",
    ],
)
def test_connection_closing_mid_response_is_a_truncation(partial):
    parser = parse(partial)
    with pytest.raises(HttpError, match="truncated response"):
        parser.eof()


def test_eof_after_a_complete_response_is_fine():
    parser = parse(LENGTH_RESPONSE)
    assert parser.eof() is True
    assert parser.response.body == b'{"ok":true}'


def test_received_reports_whether_any_byte_arrived():
    parser = ResponseParser(10)
    parser.feed(b"")
    assert parser.received is False
    parser.feed(b"H")
    assert parser.received is True

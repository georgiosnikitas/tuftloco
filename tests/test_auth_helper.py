import http.client
import io
import json
import os
import socket
import stat
import sys
import threading
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import auth_helper as ah  # noqa: E402

TOKEN = "AQD-refresh_token.value~123"
SCOPE = "user-read-playback-state user-modify-playback-state"


# -- PKCE and the authorization URL


def test_code_challenge_matches_rfc7636_appendix_b():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert ah.code_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_authorization_url_asks_for_pkce_code_with_playback_scopes():
    url = ah.authorization_url("cid", "http://127.0.0.1:8888/callback", "st", "ch")
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == ah.AUTHORIZE_URL
    assert query == {
        "response_type": "code",
        "client_id": "cid",
        "scope": SCOPE,
        "redirect_uri": "http://127.0.0.1:8888/callback",
        "state": "st",
        "code_challenge_method": "S256",
        "code_challenge": "ch",
    }


# -- client ID


def test_check_client_id_strips_whitespace():
    assert ah.check_client_id("  0123456789abcdef0123456789abcdef \n") == "0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize("bad", ["", "   ", 'has"quote', "back\\slash", "spa ce", "x" * 65, "caf\u00e9"])
def test_check_client_id_rejects_what_the_badge_would_drop(bad):
    with pytest.raises(ah.HelperError):
        ah.check_client_id(bad)


# -- the token exchange


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def opener(payload=None, raw=None, error=None):
    calls = []

    def urlopen(request, timeout):
        calls.append((request, timeout))
        if error is not None:
            raise error
        return Response(raw if raw is not None else json.dumps(payload).encode())

    urlopen.calls = calls
    return urlopen


def test_exchange_code_posts_the_pkce_grant_and_returns_the_refresh_token():
    urlopen = opener({"refresh_token": TOKEN, "scope": SCOPE, "access_token": "a"})
    assert ah.exchange_code(urlopen, "cid", "the-code", "http://127.0.0.1:8888/callback", "verifier") == TOKEN
    request, timeout = urlopen.calls[0]
    assert request.full_url == ah.TOKEN_URL
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/x-www-form-urlencoded"
    assert dict(urllib.parse.parse_qsl(request.data.decode())) == {
        "grant_type": "authorization_code",
        "code": "the-code",
        "redirect_uri": "http://127.0.0.1:8888/callback",
        "client_id": "cid",
        "code_verifier": "verifier",
    }
    assert timeout == ah.TOKEN_TIMEOUT_S


@pytest.mark.parametrize(
    ("urlopen", "message"),
    [
        (opener(error=urllib.error.HTTPError(ah.TOKEN_URL, 400, "Bad", {}, io.BytesIO(b"secret body"))), "HTTP 400"),
        (opener(error=urllib.error.URLError("down")), "could not reach Spotify"),
        (opener(error=ConnectionResetError()), "could not reach Spotify"),
        (opener(error=http.client.RemoteDisconnected()), "could not reach Spotify"),
        (opener(raw=b" " * (ah.MAX_TOKEN_RESPONSE_BYTES + 1)), "too large"),
        (opener(raw=b"{not json"), "not valid JSON"),
        (opener(raw=b"[1]"), "not a JSON object"),
        (opener({"refresh_token": TOKEN}), "scopes"),
        (opener({"refresh_token": TOKEN, "scope": "user-read-playback-state"}), "scopes"),
        (opener({"scope": SCOPE}), "no refresh token"),
        (opener({"scope": SCOPE, "refresh_token": ""}), "no refresh token"),
        (opener({"scope": SCOPE, "refresh_token": 5}), "no refresh token"),
        (opener({"scope": SCOPE, "refresh_token": 'bad"token'}), "cannot store"),
        (opener({"scope": SCOPE, "refresh_token": "x" * 513}), "cannot store"),
    ],
)
def test_exchange_code_failures_are_reported_without_upstream_bodies(urlopen, message):
    with pytest.raises(ah.HelperError) as caught:
        ah.exchange_code(urlopen, "cid", "code", "http://127.0.0.1:8888/callback", "verifier")
    assert message in str(caught.value)
    assert "secret body" not in str(caught.value)


def test_exchange_code_accepts_extra_granted_scopes():
    urlopen = opener({"refresh_token": TOKEN, "scope": SCOPE + " streaming"})
    assert ah.exchange_code(urlopen, "cid", "code", "uri", "verifier") == TOKEN


# -- editing secrets.py

NEW = {"SPOTIFY_CLIENT_ID": "cid", "SPOTIFY_REFRESH_TOKEN": TOKEN}


def settings(text):
    scope = {}
    exec(compile(text, "secrets.py", "exec"), scope)  # noqa: S102
    return {k: v for k, v in scope.items() if not k.startswith("__")}


def test_update_secrets_appends_missing_keys_and_keeps_the_rest_verbatim():
    out = ah.update_secrets(ah.TEMPLATE, NEW)
    assert out.startswith(ah.TEMPLATE)
    assert settings(out) == {"WIFI_SSID": "", "WIFI_PASSWORD": "", "REGION": "eu", "TIMEZONE": 0, **NEW}


def test_update_secrets_replaces_existing_keys_in_place():
    source = 'WIFI_SSID = "home"\nSPOTIFY_CLIENT_ID = "old"  # mine\nX = 1\nSPOTIFY_REFRESH_TOKEN = "old"\nY = 2\n'
    out = ah.update_secrets(source, NEW)
    assert out == f'WIFI_SSID = "home"\nSPOTIFY_CLIENT_ID = "cid"\nX = 1\nSPOTIFY_REFRESH_TOKEN = "{TOKEN}"\nY = 2\n'


def test_update_secrets_drops_later_duplicates_so_the_new_value_wins():
    source = 'SPOTIFY_REFRESH_TOKEN = "a"\nZ = 3\nSPOTIFY_REFRESH_TOKEN = "b"\n'
    out = ah.update_secrets(source, {"SPOTIFY_REFRESH_TOKEN": TOKEN})
    assert out == f'SPOTIFY_REFRESH_TOKEN = "{TOKEN}"\nZ = 3\n'


def test_update_secrets_replaces_a_multi_line_and_annotated_assignment():
    source = 'A = 1\nSPOTIFY_REFRESH_TOKEN = (\n    "old"\n)\nSPOTIFY_CLIENT_ID: str = "old"\nB = 2\n'
    out = ah.update_secrets(source, NEW)
    assert out == f'A = 1\nSPOTIFY_REFRESH_TOKEN = "{TOKEN}"\nSPOTIFY_CLIENT_ID = "cid"\nB = 2\n'


def test_update_secrets_keeps_crlf_line_endings():
    out = ah.update_secrets('WIFI_SSID = "x"\r\nSPOTIFY_CLIENT_ID = "old"\r\n', NEW)
    assert out == f'WIFI_SSID = "x"\r\nSPOTIFY_CLIENT_ID = "cid"\r\nSPOTIFY_REFRESH_TOKEN = "{TOKEN}"\r\n'


def test_update_secrets_adds_a_newline_before_appending_to_an_unterminated_file():
    out = ah.update_secrets('WIFI_SSID = "x"', {"SPOTIFY_CLIENT_ID": "cid"})
    assert out == 'WIFI_SSID = "x"\nSPOTIFY_CLIENT_ID = "cid"\n'


def test_update_secrets_on_an_empty_file():
    assert ah.update_secrets("", {"SPOTIFY_CLIENT_ID": "cid"}) == 'SPOTIFY_CLIENT_ID = "cid"\n'


def test_update_secrets_ignores_names_that_are_not_plain_top_level_assignments():
    source = 'if True:\n    SPOTIFY_CLIENT_ID = "nested"\nSPOTIFY_CLIENT_ID.x = 1\nA = B = 2\n'
    out = ah.update_secrets(source, {"SPOTIFY_CLIENT_ID": "cid"})
    assert out == source + 'SPOTIFY_CLIENT_ID = "cid"\n'


def test_update_secrets_refuses_a_key_sharing_a_line_with_other_code():
    with pytest.raises(ah.HelperError, match="line of its own"):
        ah.update_secrets('A = 1; SPOTIFY_CLIENT_ID = "old"\n', NEW)


def test_update_secrets_refuses_invalid_python():
    with pytest.raises(ah.HelperError, match="not valid Python"):
        ah.update_secrets('WIFI_SSID = "unterminated\n', NEW)


def test_read_secrets_falls_back_to_the_firmware_template(tmp_path):
    assert ah.read_secrets(tmp_path / "secrets.py") == (ah.TEMPLATE, False)


def test_read_secrets_reports_undecodable_files(tmp_path):
    path = tmp_path / "secrets.py"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ah.HelperError, match="cannot read"):
        ah.read_secrets(path)


def test_write_private_replaces_the_file_owner_only_and_leaves_no_temp(tmp_path):
    path = tmp_path / "secrets.py"
    path.write_text("old")
    ah.write_private(path, "new\r\n")
    assert path.read_bytes() == b"new\r\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["secrets.py"]


def test_write_private_keeps_the_old_file_and_removes_the_temp_on_failure(tmp_path, monkeypatch):
    path = tmp_path / "secrets.py"
    path.write_text("old")

    def fail(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        ah.write_private(path, "new")
    assert path.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["secrets.py"]


# -- the loopback callback


def free_port():
    with socket.socket() as s:
        s.bind((ah.CALLBACK_HOST, 0))
        return s.getsockname()[1]


@pytest.fixture
def server():
    srv = ah._CallbackServer(free_port(), "expected-state")
    yield srv
    srv.server_close()


def get(srv, path):
    """Serves one request on a thread while this thread makes it."""
    worker = threading.Thread(target=srv.handle_request)
    worker.start()
    conn = http.client.HTTPConnection(ah.CALLBACK_HOST, srv.server_address[1], timeout=5)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read().decode()
    conn.close()
    worker.join(5)
    return response.status, body


def test_callback_with_the_right_state_yields_the_code(server):
    status, body = get(server, "/callback?code=abc&state=expected-state")
    assert status == 200
    assert "abc" not in body
    assert ah.wait_for_code(server, 1) == "abc"


@pytest.mark.parametrize(
    "path",
    [
        "/elsewhere?code=abc&state=expected-state",
        "/callback?code=abc&state=wrong",
        "/callback?code=abc",
        "/callback?%%",
    ],
)
def test_callbacks_that_are_not_ours_are_ignored(server, path):
    status, _ = get(server, path)
    assert status in (400, 404)
    assert server.outcome is None


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("error=access_denied&state=expected-state", "denied"),
        ("code=&state=expected-state", "no code"),
        ("state=expected-state", "no code"),
        ("code=a&code=b&state=expected-state", "malformed"),
    ],
)
def test_failed_callbacks_end_the_wait_with_a_reason(server, query, message):
    status, _ = get(server, "/callback?" + query)
    assert status == 400
    with pytest.raises(ah.HelperError, match=message):
        ah.wait_for_code(server, 1)


def test_only_the_first_callback_counts(server):
    get(server, "/callback?code=first&state=expected-state")
    status, _ = get(server, "/callback?code=second&state=expected-state")
    assert status == 404
    assert ah.wait_for_code(server, 1) == "first"


def test_wait_for_code_times_out(server):
    with pytest.raises(ah.HelperError, match="timed out"):
        ah.wait_for_code(server, 0.05)


# -- the whole run


def browser_that_approves(code="the-code", opened=True):
    """Stands in for the user approving in a browser: calls the redirect URI."""
    seen = []

    def open_browser(url):
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        seen.append(query)
        target = urllib.parse.urlsplit(query["redirect_uri"])

        def visit():
            conn = http.client.HTTPConnection(target.hostname, target.port, timeout=5)
            conn.request("GET", f"{target.path}?code={code}&state={query['state']}")
            conn.getresponse().read()
            conn.close()

        threading.Thread(target=visit, daemon=True).start()
        return opened

    open_browser.seen = seen
    return open_browser


def test_main_authorizes_and_updates_secrets(tmp_path, capsys):
    path = tmp_path / "secrets.py"
    path.write_text('WIFI_SSID = "home"\nWIFI_PASSWORD = "pw"\nREGION = "eu"\nTIMEZONE = 2\n')
    browser = browser_that_approves()
    urlopen = opener({"refresh_token": TOKEN, "scope": SCOPE})
    port = free_port()
    code = ah.main(
        ["--secrets", str(path), "--port", str(port), "--timeout", "10"],
        read_line=lambda prompt: " 0123456789abcdef0123456789abcdef ",
        open_browser=browser,
        urlopen=urlopen,
    )
    assert code == 0
    assert settings(path.read_text()) == {
        "WIFI_SSID": "home",
        "WIFI_PASSWORD": "pw",
        "REGION": "eu",
        "TIMEZONE": 2,
        "SPOTIFY_CLIENT_ID": "0123456789abcdef0123456789abcdef",
        "SPOTIFY_REFRESH_TOKEN": TOKEN,
    }
    query = browser.seen[0]
    assert query["redirect_uri"] == f"http://127.0.0.1:{port}/callback"
    sent = dict(urllib.parse.parse_qsl(urlopen.calls[0][0].data.decode()))
    assert sent["code"] == "the-code"
    assert ah.code_challenge(sent["code_verifier"]) == query["code_challenge"]
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err
    assert "The file is new" not in out.out
    assert [p.name for p in tmp_path.iterdir()] == ["secrets.py"]


def test_main_creates_secrets_from_the_template_and_prints_the_url_without_a_browser(tmp_path, capsys):
    path = tmp_path / "secrets.py"
    code = ah.main(
        ["--secrets", str(path), "--client-id", "abc", "--port", str(free_port()), "--timeout", "10"],
        read_line=lambda prompt: pytest.fail("prompted although --client-id was given"),
        open_browser=browser_that_approves(opened=False),
        urlopen=opener({"refresh_token": TOKEN, "scope": SCOPE}),
    )
    assert code == 0
    assert settings(path.read_text())["SPOTIFY_CLIENT_ID"] == "abc"
    out = capsys.readouterr().out
    assert ah.AUTHORIZE_URL in out
    assert "The file is new" in out


def test_main_stops_before_spotify_when_secrets_is_broken(tmp_path, capsys):
    path = tmp_path / "secrets.py"
    path.write_text("WIFI_SSID = (\n")
    code = ah.main(
        ["--secrets", str(path)],
        read_line=lambda prompt: pytest.fail("prompted for a broken secrets.py"),
        open_browser=lambda url: pytest.fail("opened a browser for a broken secrets.py"),
    )
    assert code == 1
    assert "not valid Python" in capsys.readouterr().err
    assert path.read_text() == "WIFI_SSID = (\n"


def test_main_stops_before_spotify_when_the_drive_path_is_wrong(tmp_path, capsys):
    path = tmp_path / "Tufty2350" / "secrets.py"
    code = ah.main(
        ["--secrets", str(path)],
        read_line=lambda prompt: pytest.fail("prompted for a missing drive"),
        open_browser=lambda url: pytest.fail("opened a browser for a missing drive"),
    )
    assert code == 1
    assert f"{path.parent} is not a folder" in capsys.readouterr().err
    assert not path.parent.exists()


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs folder permissions to apply")
def test_main_stops_before_spotify_when_the_drive_is_read_only(tmp_path, capsys):
    path = tmp_path / "secrets.py"
    path.write_text(ah.TEMPLATE)
    tmp_path.chmod(0o500)
    try:
        code = ah.main(
            ["--secrets", str(path)],
            read_line=lambda prompt: pytest.fail("prompted for a read-only drive"),
            open_browser=lambda url: pytest.fail("opened a browser for a read-only drive"),
        )
    finally:
        tmp_path.chmod(0o700)
    assert code == 1
    assert f"cannot write to {tmp_path}: Permission denied" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["secrets.py"]


def test_main_reports_a_rejected_exchange_and_keeps_the_file(tmp_path, capsys):
    path = tmp_path / "secrets.py"
    path.write_text(ah.TEMPLATE)
    code = ah.main(
        ["--secrets", str(path), "--client-id", "abc", "--port", str(free_port()), "--timeout", "10"],
        open_browser=browser_that_approves(),
        urlopen=opener(error=urllib.error.HTTPError(ah.TOKEN_URL, 400, "Bad", {}, io.BytesIO(b""))),
    )
    assert code == 1
    assert "HTTP 400" in capsys.readouterr().err
    assert path.read_text() == ah.TEMPLATE


def test_main_survives_a_browser_backend_that_raises(tmp_path, capsys):
    approve = browser_that_approves()

    def broken_browser(url):
        approve(url)
        raise RuntimeError("no display")

    code = ah.main(
        ["--secrets", str(tmp_path / "s.py"), "--client-id", "abc", "--port", str(free_port()), "--timeout", "10"],
        open_browser=broken_browser,
        urlopen=opener({"refresh_token": TOKEN, "scope": SCOPE}),
    )
    assert code == 0
    assert ah.AUTHORIZE_URL in capsys.readouterr().out


def test_main_reports_a_write_failure_and_keeps_the_file(tmp_path, capsys, monkeypatch):
    path = tmp_path / "secrets.py"
    path.write_text(ah.TEMPLATE)

    def full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(ah, "write_private", full)
    code = ah.main(
        ["--secrets", str(path), "--client-id", "abc", "--port", str(free_port()), "--timeout", "10"],
        open_browser=browser_that_approves(),
        urlopen=opener({"refresh_token": TOKEN, "scope": SCOPE}),
    )
    assert code == 1
    err = capsys.readouterr().err
    assert "No space left on device" in err
    assert "unchanged" in err
    assert TOKEN not in err
    assert path.read_text() == ah.TEMPLATE


def test_main_reports_a_busy_port(tmp_path, capsys):
    with socket.socket() as busy:
        busy.bind((ah.CALLBACK_HOST, 0))
        busy.listen()
        code = ah.main(
            ["--secrets", str(tmp_path / "s.py"), "--client-id", "abc", "--port", str(busy.getsockname()[1])],
            open_browser=lambda url: pytest.fail("opened a browser without a listener"),
        )
    assert code == 1
    assert "cannot listen" in capsys.readouterr().err


def test_main_rejects_a_bad_client_id_and_handles_eof(tmp_path, capsys):
    args = ["--secrets", str(tmp_path / "s.py")]
    assert ah.main(args, read_line=lambda prompt: "nope nope") == 1
    assert "client ID" in capsys.readouterr().err

    def eof(prompt):
        raise EOFError

    assert ah.main(args, read_line=eof) == 1
    assert "input ended early" in capsys.readouterr().err


def test_main_handles_ctrl_c(tmp_path, capsys):
    def interrupt(prompt):
        raise KeyboardInterrupt

    assert ah.main(["--secrets", str(tmp_path / "s.py")], read_line=interrupt) == 1
    assert "cancelled" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["--port", "0"], ["--port", "70000"], ["--timeout", "0"], ["--timeout", "nan"]])
def test_main_rejects_bad_options(tmp_path, args):
    with pytest.raises(SystemExit) as caught:
        ah.main(["--secrets", str(tmp_path / "s.py"), *args])
    assert caught.value.code == 2

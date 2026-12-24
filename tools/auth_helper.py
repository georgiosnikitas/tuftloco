#!/usr/bin/env python3
"""Authorizes TuftLoco with Spotify and saves the result in the badge's secrets.py.

Runs Spotify's Authorization Code flow with PKCE (no client secret) against a
loopback callback on 127.0.0.1, then sets SPOTIFY_CLIENT_ID and
SPOTIFY_REFRESH_TOKEN in secrets.py. Every other setting in the file (Wi-Fi,
REGION, TIMEZONE, ...) is kept as it is. The file is replaced atomically and
the refresh token is never printed.

Put the badge into disk mode (tap RESET twice), then run, for example:

    python3 tools/auth_helper.py --secrets /Volumes/TUFTY/secrets.py

Register http://127.0.0.1:8888/callback as a redirect URI of your Spotify app
first (or pass --port and register that port instead).
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import http.client
import http.server
import json
import math
import os
import secrets
import socketserver
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tuftloco"))

from loco.config import CLIENT_ID_CAPACITY  # noqa: E402
from loco.tokens import REFRESH_TOKEN_CAPACITY, valid_token  # noqa: E402

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = ("user-read-playback-state", "user-modify-playback-state")
CALLBACK_HOST = "127.0.0.1"
CALLBACK_PATH = "/callback"
DEFAULT_PORT = 8888
DEFAULT_TIMEOUT_S = 300.0
TOKEN_TIMEOUT_S = 10.0
CALLBACK_READ_TIMEOUT_S = 10.0
MAX_TOKEN_RESPONSE_BYTES = 64 * 1024
KEYS = ("SPOTIFY_CLIENT_ID", "SPOTIFY_REFRESH_TOKEN")

# What the badge firmware ships in secrets.py, for a file that does not exist yet.
TEMPLATE = (
    'WIFI_SSID = ""\n'
    'WIFI_PASSWORD = ""\n'
    'REGION = "eu"  # Options are us, cuba, eu, moldova, lebanon, egypt, chile, australia, nz\n'
    "TIMEZONE = 0  # Offset from GMT as number of hours, i.e. 0, 1, -7 etc.\n"
)

_PAGE_RECEIVED = "TuftLoco received Spotify's response. Return to the terminal to see the result."
_PAGE_FAILED = "TuftLoco authorization was not completed. Return to the terminal."
_PAGE_NOT_FOUND = "Not found."


class HelperError(Exception):
    """A user-facing failure. Messages never contain credentials or upstream bodies."""


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def code_challenge(verifier: str) -> str:
    return _base64url(hashlib.sha256(verifier.encode("ascii")).digest())


def authorization_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "scope": " ".join(SCOPES),
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


class _CallbackServer(http.server.HTTPServer):
    # SO_REUSEADDR lets a rerun bind through TIME_WAIT; on Windows it would
    # also allow binding over an active listener, so it stays off there.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port: int, state: str) -> None:
        super().__init__((CALLBACK_HOST, port), _CallbackHandler)
        self.expected_state = state
        # None until a callback with the expected state arrives; then
        # ("code", value) or ("error", reason).
        self.outcome: tuple[str, str] | None = None

    def server_bind(self) -> None:
        # HTTPServer.server_bind also resolves socket.getfqdn(host), a
        # reverse DNS lookup that can stall for half a minute; the loopback
        # callback has no use for the name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    server: _CallbackServer
    timeout = CALLBACK_READ_TIMEOUT_S

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass  # Request lines carry the authorization code; never log them.

    def _reply(self, status: int, text: str) -> None:
        body = f"<!doctype html><title>TuftLoco</title><p>{text}</p>\n".encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != CALLBACK_PATH or self.server.outcome is not None:
            self._reply(404, _PAGE_NOT_FOUND)
            return
        try:
            params = urllib.parse.parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            params = {}
        states = params.get("state", [])
        if len(states) != 1 or not secrets.compare_digest(
            states[0].encode("utf-8", "surrogateescape"), self.server.expected_state.encode("ascii")
        ):
            # Not our authorization request (a stale tab or a forged request).
            self._reply(400, _PAGE_FAILED)
            return
        if any(len(values) != 1 for values in params.values()):
            self.server.outcome = ("error", "the authorization callback was malformed")
        elif "error" in params:
            self.server.outcome = ("error", "Spotify authorization was denied or failed")
        elif not params.get("code", [""])[0]:
            self.server.outcome = ("error", "the authorization callback had no code")
        else:
            self.server.outcome = ("code", params["code"][0])
            self._reply(200, _PAGE_RECEIVED)
            return
        self._reply(400, _PAGE_FAILED)


def wait_for_code(server: _CallbackServer, timeout_s: float) -> str:
    deadline = time.monotonic() + timeout_s
    while server.outcome is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise HelperError("timed out waiting for Spotify authorization; run the helper again")
        server.timeout = remaining
        server.handle_request()
    kind, value = server.outcome
    if kind != "code":
        raise HelperError(value)
    return value


Urlopen = Callable[..., object]


def exchange_code(urlopen: Urlopen, client_id: str, code: str, redirect_uri: str, verifier: str) -> str:
    """Trades the code for a refresh token the badge accepts. Upstream bodies are never shown."""
    body = urllib.parse.urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        }
    ).encode("ascii")
    request = urllib.request.Request(
        TOKEN_URL,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urlopen(request, timeout=TOKEN_TIMEOUT_S) as response:  # type: ignore[attr-defined]
            raw = response.read(MAX_TOKEN_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        raise HelperError(f"Spotify rejected the token request (HTTP {status})") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        raise HelperError("could not reach Spotify to exchange the authorization code") from None
    if len(raw) > MAX_TOKEN_RESPONSE_BYTES:
        raise HelperError("Spotify's token response was too large")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        raise HelperError("Spotify's token response was not valid JSON") from None
    if not isinstance(payload, dict):
        raise HelperError("Spotify's token response was not a JSON object")
    granted = payload.get("scope")
    if not isinstance(granted, str) or not set(SCOPES) <= set(granted.split()):
        raise HelperError("Spotify did not grant the required playback scopes")
    token = payload.get("refresh_token")
    if not isinstance(token, str) or not token:
        raise HelperError("Spotify's token response had no refresh token")
    if not valid_token(token, REFRESH_TOKEN_CAPACITY):
        raise HelperError("Spotify's refresh token is too long or has characters TuftLoco cannot store")
    return token


def check_client_id(client_id: str) -> str:
    client_id = client_id.strip()
    if not valid_token(client_id, CLIENT_ID_CAPACITY):
        raise HelperError("the client ID must be the 32-character ID from your Spotify app's dashboard")
    return client_id


def update_secrets(source: str, values: dict[str, str]) -> str:
    """``source`` with each ``values`` key assigned as a string: an existing
    top-level assignment is replaced where it stands (later duplicates are
    dropped), a missing one is appended. Everything else is kept verbatim."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise HelperError("secrets.py is not valid Python; fix it before running the helper") from None
    newline = "\r\n" if "\r\n" in source else "\n"
    lines = source.splitlines(keepends=True)
    replacements: dict[int, str | None] = {}
    seen = set()
    for node in tree.body:
        name = _assigned_name(node)
        if name not in values:
            continue
        if any(other is not node and _shares_line(node, other) for other in tree.body):
            raise HelperError(f"put {name} on a line of its own in secrets.py, then run the helper again")
        for line in range(node.lineno, node.end_lineno + 1):
            replacements[line] = None
        if name not in seen:
            seen.add(name)
            replacements[node.lineno] = f'{name} = "{values[name]}"{newline}'
    out = []
    for number, line in enumerate(lines, start=1):
        if number not in replacements:
            out.append(line)
        elif replacements[number] is not None:
            out.append(replacements[number])
    text = "".join(out)
    missing = [name for name in values if name not in seen]
    if missing and text and not text.endswith(("\n", "\r")):
        text += newline
    for name in missing:
        text += f'{name} = "{values[name]}"{newline}'
    return text


def _assigned_name(node: ast.stmt) -> str | None:
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
    elif isinstance(node, ast.AnnAssign):
        target = node.target
    else:
        return None
    return target.id if isinstance(target, ast.Name) else None


def _shares_line(node: ast.stmt, other: ast.stmt) -> bool:
    return node.lineno <= other.end_lineno and other.lineno <= node.end_lineno


def read_secrets(path: Path) -> tuple[str, bool]:
    """The text of secrets.py and whether it existed (else the firmware's template)."""
    try:
        return path.read_text(encoding="utf-8"), True
    except FileNotFoundError:
        return TEMPLATE, False
    except (OSError, UnicodeError) as error:
        raise HelperError(f"cannot read {path}: {getattr(error, 'strerror', None) or type(error).__name__}") from None


def check_folder(path: Path) -> None:
    """Fails unless a file can be created next to ``path``, so a wrong drive
    path or a read-only drive is caught before the user goes through Spotify."""
    folder = path.parent
    if not folder.is_dir():
        raise HelperError(
            f"{folder} is not a folder; put the badge into disk mode and pass the path of secrets.py on its TUFTY drive"
        )
    probe = folder / f".{path.name}.{secrets.token_hex(4)}.probe"
    try:
        os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        probe.unlink()
    except OSError as error:
        raise HelperError(f"cannot write to {folder}: {error.strerror or type(error).__name__}") from None


def write_private(path: Path, text: str) -> None:
    """Replaces ``path`` atomically with an owner-only file (where the file
    system has permissions; the badge's FAT drive has none)."""
    temp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink()
        except OSError:
            pass  # Keep the original error; a stray temp file is harmless.
        raise


def main(
    argv: list[str] | None = None,
    *,
    read_line: Callable[[str], str] = input,
    open_browser: Callable[[str], bool] = webbrowser.open,
    urlopen: Urlopen = urllib.request.urlopen,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--secrets",
        dest="secrets_path",
        metavar="PATH",
        type=Path,
        required=True,
        help="the badge's secrets.py (created if missing)",
    )
    parser.add_argument("--client-id", help="your Spotify app's client ID (prompted for when omitted)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="loopback callback port (default %(default)s)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="seconds to wait for authorization")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be a positive number of seconds")
    redirect_uri = f"http://{CALLBACK_HOST}:{args.port}{CALLBACK_PATH}"

    try:
        # Fail on a wrong path or a broken secrets.py before the user goes
        # through Spotify.
        check_folder(args.secrets_path)
        source, existed = read_secrets(args.secrets_path)
        update_secrets(source, {})
        try:
            client_id = check_client_id(args.client_id or read_line("Spotify client ID: "))
        except (EOFError, UnicodeError):
            raise HelperError("input ended early or was not valid text") from None
        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(32)
        try:
            server = _CallbackServer(args.port, state)
        except OSError:
            raise HelperError(
                f"cannot listen on {CALLBACK_HOST}:{args.port}; free the port or pass --port "
                "with a matching redirect URI registered for your Spotify app"
            ) from None
        with server:
            url = authorization_url(client_id, redirect_uri, state, code_challenge(verifier))
            print(f"Redirect URI (must be registered for your Spotify app): {redirect_uri}")
            print("Opening Spotify authorization in your browser...")
            try:
                opened = open_browser(url)
            except Exception:  # webbrowser backends raise assorted errors
                opened = False
            if not opened:
                print(f"Open this address in a browser:\n{url}")
            print("Waiting for Spotify authorization...")
            code = wait_for_code(server, args.timeout)
        token = exchange_code(urlopen, client_id, code, redirect_uri, verifier)
        text = update_secrets(source, {"SPOTIFY_CLIENT_ID": client_id, "SPOTIFY_REFRESH_TOKEN": token})
        try:
            write_private(args.secrets_path, text)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            raise HelperError(f"cannot write {args.secrets_path}: {reason}; the previous file is unchanged") from None
    except HelperError as error:
        print(f"auth_helper: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("auth_helper: cancelled", file=sys.stderr)
        return 1

    print(f"Updated {args.secrets_path}. Eject the drive, reset the badge and open TuftLoco.")
    if not existed:
        print("The file is new: fill in WIFI_SSID, WIFI_PASSWORD, REGION and TIMEZONE too.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""What TuftLoco keeps in flash: the theme, whether the case lights are on,
and Spotify's rotated refresh token.

Spotify may hand out a new refresh token with any renewal; the old one then
stops working, so the new one must survive a reboot. The file also records a
fingerprint of the token in secrets.py: when the user runs the auth helper
again and redeploys, the new secrets token wins over the stored one.
"""

import json

from loco.fnv import fnv1a32

PATH = "/state/tuftloco.json"
LATTE = "latte"
MACCHIATO = "macchiato"
THEMES = (LATTE, MACCHIATO)


def fingerprint(text):
    """FNV-1a (32-bit) of the UTF-8 text, as 8 hex digits."""
    return "%08x" % fnv1a32(text.encode())


class Store:
    def __init__(self, fs, path=PATH, opener=open):
        self.fs = fs
        self.path = path
        self.temp = path + ".tmp"
        self.opener = opener
        self.data = {"theme": MACCHIATO, "leds": True, "token": "", "secret": ""}

    def load(self):
        """Reads the file (or a finished temp file a crash left behind);
        returns whether stored data was found."""
        for path in (self.path, self.temp):
            data = self._read(path)
            if data is not None:
                self._adopt(data)
                return True
        return False

    @property
    def theme(self):
        return self.data["theme"]

    @property
    def leds(self):
        return self.data["leds"]

    def refresh_token(self, secrets_token):
        """The token to start with: the stored one if it descends from the
        token now in secrets.py, else the secrets token."""
        stored = self.data["token"]
        if stored and secrets_token and self.data["secret"] == fingerprint(secrets_token):
            return stored
        return secrets_token

    def bind(self, secrets_token):
        """Remembers which secrets token the stored token descends from;
        a new secrets token drops the stored one."""
        secret = fingerprint(secrets_token) if secrets_token else ""
        if self.data["secret"] != secret:
            self.data["secret"] = secret
            self.data["token"] = ""

    def save_refresh_token(self, token):
        self.data["token"] = token
        return self.save()

    def save_theme(self, theme):
        if theme not in THEMES:
            return False
        self.data["theme"] = theme
        return self.save()

    def save_leds(self, on):
        if not isinstance(on, bool):
            return False
        self.data["leds"] = on
        return self.save()

    def save(self):
        """Writes a temp file and renames it over the old one, so a power cut
        leaves either the old or the new file."""
        try:
            self._ensure_dir()
            with self.opener(self.temp, "w") as f:
                f.write(json.dumps(self.data))
            try:
                self.fs.rename(self.temp, self.path)
            except OSError:
                # FAT will not rename over an existing file.
                self._remove(self.path)
                self.fs.rename(self.temp, self.path)
            return True
        except (OSError, ValueError):
            return False

    def _read(self, path):
        try:
            with self.opener(path) as f:
                data = json.loads(f.read())
        except (OSError, ValueError, UnicodeError):
            return None
        return data if isinstance(data, dict) else None

    def _adopt(self, data):
        theme = data.get("theme")
        if theme in THEMES:
            self.data["theme"] = theme
        leds = data.get("leds")
        if isinstance(leds, bool):
            self.data["leds"] = leds
        token = data.get("token")
        secret = data.get("secret")
        if isinstance(token, str) and isinstance(secret, str):
            self.data["token"] = token
            self.data["secret"] = secret

    def _ensure_dir(self):
        cut = self.path.rfind("/")
        if cut <= 0:
            return
        folder = self.path[:cut]
        try:
            self.fs.stat(folder)
        except OSError:
            self.fs.mkdir(folder)

    def _remove(self, path):
        try:
            self.fs.remove(path)
        except OSError:
            pass  # The rename that follows reports any real failure.

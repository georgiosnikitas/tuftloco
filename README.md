# TuftLoco

A Spotify remote for the [Pimoroni Tufty 2350](https://shop.pimoroni.com/) — the 320×240 badge with A/B/C and Up/Down buttons. It shows what is playing on your Spotify account and lets you skip, pause, change the volume and move playback between speakers.

![TuftLoco](promo/tuftloco.jpeg)

Features follow [picoloco](https://github.com/georgiosnikitas/picoloco), adapted to the Tufty's screen, buttons and MicroPython firmware.

## What you need

- A Tufty 2350 running the stock Badgeware firmware.
- Spotify **Premium** (Spotify only lets Premium accounts control playback through its Web API).
- A free Spotify developer app, for its client ID.
- Python 3.10+ on your computer, for the one-off authorization helper.

## Install

1. **Create a Spotify app** at <https://developer.spotify.com/dashboard>. Tick *Web API*, and add `http://127.0.0.1:8888/callback` as a redirect URI. Copy the app's client ID.
2. **Put the badge into disk mode**: connect it over USB-C and double-tap RESET on the back. A drive named `Tufty2350` appears.
3. **Fill in Wi-Fi and time** in the drive's `secrets.py` — `WIFI_SSID`, `WIFI_PASSWORD`, `REGION` (for daylight saving: `eu`, `us`, …) and `TIMEZONE` (hours from GMT). Other Badgeware apps use these too.
4. **Authorize TuftLoco** from a clone of this repository:

   ```sh
   python3 tools/auth_helper.py --secrets /Volumes/Tufty2350/secrets.py
   ```

   It asks for the client ID, opens Spotify's consent page in your browser and writes `SPOTIFY_CLIENT_ID` and `SPOTIFY_REFRESH_TOKEN` into `secrets.py`, leaving every other line as it was. It uses PKCE, so there is no client secret, and it never prints the token. Run it again whenever the badge says *Spotify needs re-authorizing*.
5. **Copy the app**: copy the [`tuftloco/`](tuftloco/) folder (with `__init__.py`, `icon.png` and `loco/`) into the drive's `apps` folder.
6. **Eject the drive** safely. The badge reboots into its menu; open **TuftLoco**.

HOME leaves the app, as in every Badgeware app.

## Buttons

| Button | Now Playing | Devices / Menu | Diagnostics |
| --- | --- | --- | --- |
| A | Previous · *hold*: Devices | Back | Back |
| B | Play/Pause · *hold*: Menu | Select | Sync now |
| C | Next · *hold*: Mute / unmute | — | Live ↔ Simulator |
| Up / Down | Volume ±5 (hold to ramp) | Move | Scroll |

A, B and C act on release, or on their long-press action once held for 0.55 s. Up and Down repeat while held.

## Behaviour

- **Status bar** — from left to right: Wi-Fi signal (3 bars from RSSI, crossed out when disconnected), battery % (amber at 20%, red at 10%, a bolt on USB power) and the 24 h clock, next to the speaker that is playing.
- **Now Playing** — cover art from Spotify (or a generated cover when there is none), a vinyl that spins while music plays and rests one-third out when it doesn't, title, artist, progress, a state chip and a volume bar; 0% shows as *Mute*.
- **Honest feedback** — a press shows *Sending…* and only reports success once a poll confirms the change. If nothing is confirmed in 10 s it says the command didn't go through. Volume steps are sent at most every 120 ms while held and once more on release.
- **Latest press wins** — nothing is queued; a second Play/Pause while one is pending reverses it.
- **Polling** every 2.5 s without overlap, backing off up to 60 s when offline, honouring `Retry-After`, and stopping when the authorization is revoked. A lost Wi-Fi link is rejoined on its own, with the same backoff.
- **Clear states** for connecting, Wi-Fi down, missing setup, revoked authorization, rate limiting, idle, no active device, no devices, restricted speakers and devices without volume control.
- **Menu** — Devices (move playback to another speaker), Theme (Catppuccin Macchiato or Latte, remembered across restarts), Diagnostics (mode, status, Wi-Fi dBm, battery, clock source, last and next poll, pending commands, the last error and a log) and Buy me a coffee (a QR code for [buymeacoffee.com/georgiosnikitas](https://buymeacoffee.com/georgiosnikitas)).
- **Simulator** — Diagnostics → C swaps Spotify for a built-in simulated account, so every screen can be tried without an account or network. Nothing reaches Spotify in that mode.
- **Clock** — set from NTP once Wi-Fi is up and kept in the badge's battery-backed RTC, using `TIMEZONE` and the daylight-saving rules of `REGION`.
- **Security** — every TLS connection is verified against a small set of pinned root certificates ([`roots.py`](tuftloco/loco/roots.py), regenerated with `tools/make_roots.py`); cover art is only fetched from Spotify's image host. Spotify rotates refresh tokens; the newest one is kept in `/state/tuftloco.json` on the badge, and a token newly written by the helper always wins over it.

## Demo

[`demo/`](demo/) is a static HTML demo of every feature against a **mock Spotify** — nothing leaves the page. Open `demo/index.html` in a browser (no build, no server).

The *Demo lab* panel acts as Spotify, the network and other listeners: switch playback scenarios, inject faults (Wi-Fi down, Spotify 5xx, revoked token, dropped or rejected commands, 429 rate limiting), change latency, set the Tufty's Wi-Fi signal, battery level and USB power, or have "someone else" skip, pause, change volume or move playback. Keyboard: `A`/`←`, `B`/`Space`/`Enter`, `C`/`→`, `↑`/`↓`, plus `M` (mute), `T` (theme) and `Esc` (back).

## Development

```
tuftloco/__init__.py   the app entry: wires the badge, radio, clocks and files into loco
tuftloco/loco/         the app — plain MicroPython that also runs on CPython
tools/auth_helper.py   Spotify authorization (PKCE) into secrets.py
tools/make_roots.py    regenerates the pinned TLS roots
tests/                 pytest unit tests
```

Only `render.py` touches the firmware's graphics library and only `net.Platform` and `timesync.Udp` open sockets; everything else takes the hardware as parameters, so the whole app is unit tested on a PC with fakes.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install --group dev                 # pip 25.1+; or: pip install pytest pytest-cov ruff mpy-cross
pytest                                  # unit tests
ruff check . && ruff format --check .   # lint
for f in tuftloco/__init__.py tuftloco/loco/*.py; do mpy-cross -o /tmp/x.mpy "$f"; done   # MicroPython syntax
```

## License

[MIT](LICENSE)

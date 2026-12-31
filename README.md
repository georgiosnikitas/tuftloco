# TuftLoco for the Tufty 2350

[![CI workflow status on main](https://github.com/georgiosnikitas/tuftloco/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/georgiosnikitas/tuftloco/actions/workflows/ci.yml)
[![CodeQL workflow status on main](https://github.com/georgiosnikitas/tuftloco/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/georgiosnikitas/tuftloco/actions/workflows/codeql.yml)
[![Advanced Security enabled](https://img.shields.io/badge/Advanced%20Security-enabled-brightgreen)](https://github.com/georgiosnikitas/tuftloco/security)
[![Release workflow status](https://github.com/georgiosnikitas/tuftloco/actions/workflows/release.yml/badge.svg?event=push)](https://github.com/georgiosnikitas/tuftloco/actions/workflows/release.yml)
[![Tests: pytest](https://img.shields.io/badge/Tests-pytest-blue)](tests/)
[![Coverage: at least 99% of branches](https://img.shields.io/badge/Coverage-%E2%89%A599%25%20branches-brightgreen)](https://github.com/georgiosnikitas/tuftloco/actions/workflows/ci.yml)
[![Hardware: Pimoroni Badgeware Tufty 2350](https://img.shields.io/badge/Hardware-Pimoroni%20Badgeware%20Tufty%202350-c51a4a)](https://shop.pimoroni.com/products/tufty-2350)
[![Programming language: Python (MicroPython)](https://img.shields.io/badge/Programming%20language-Python%20%28MicroPython%29-3776ab)](TuftLoco/)
[![Demo: HTML and JavaScript](https://img.shields.io/badge/Demo-HTML%20%2B%20JavaScript-e34c26)](demo/)
[![Data: Spotify Web API](https://img.shields.io/badge/Data-Spotify%20Web%20API-1db954?logo=spotify&logoColor=white)](https://developer.spotify.com/documentation/web-api)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)
[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-support-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/georgiosnikitas)

TuftLoco turns the [Pimoroni Tufty 2350](https://shop.pimoroni.com/products/tufty-2350) badge into a Spotify Connect remote. It shows what your Spotify account is playing and lets you skip tracks, pause, change the volume and move playback between speakers, all from the badge's 320×240 screen and its A, B, C, Up and Down buttons.

The features come from [picoloco](https://github.com/georgiosnikitas/picoloco), adapted to the Tufty's screen, buttons and MicroPython firmware. The look follows the [browser demo](demo/) screen by screen.

![TuftLoco on a Tufty 2350](promo/tuftloco.jpeg)

▶️ [Watch TuftLoco in action](promo/tuftloco.mp4)

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Controls](#controls)
- [Screens](#screens)
- [Troubleshooting](#troubleshooting)
- [Security and privacy](#security-and-privacy)
- [Browser demo](#browser-demo)
- [Development](#development)
- [Acknowledgements](#acknowledgements)
- [License](#license)

## Features

- **Now Playing:** shows cover art, with a generated cover when the track has none. A vinyl spins while music plays and rests one-third out when it doesn't. Below are the title, artist, progress, a state chip and a volume bar, which reads *Mute* at 0%.
- **Transport:** Previous, Play/Pause, Next, volume in 5% steps and mute/unmute. Unmuting brings back the last volume above zero.
- **Devices:** lists your Spotify Connect speakers and moves playback to the one you pick.
- **Honest feedback:** a press shows *Sending...*. Success is only reported once Spotify's state confirms it. After 3 s the badge says *Still waiting for Spotify...*, and after 10 s it tells you the command didn't go through, and why.
- **Latest press wins:** nothing is queued. A second Play/Pause while the first is pending reverses it. Volume changes go out at most every 120 ms while you hold the button, and once more on release.
- **Status bar:** shows, from left to right, Wi-Fi signal, battery and a 24-hour clock, next to the speaker that is playing.
- **Clear states:** connecting, Wi-Fi down, missing setup, revoked authorization, rate limiting, idle, no active device, no devices, restricted speakers and devices without volume control. Each one has its own message.
- **Resilient polling:** checks playback every 2.5 s and devices every 10 s. Polls never overlap. When Spotify or the network fails, it backs off up to 60 s and honours Spotify's `Retry-After`. It rejoins a lost Wi-Fi network on its own.
- **Case lights:** the four lights on the back of the badge glow steadily at full brightness while Spotify plays, and breathe slowly from full to dark and back, every 3 s, while it is paused. They stay dark when Spotify has no track loaded, no speaker is active, or TuftLoco is connecting or can't reach Spotify. While Spotify is rate-limiting, they keep showing the last playback state. Switch them off or on from the menu; the setting is remembered across restarts.
- **Themes:** [Catppuccin](https://catppuccin.com) Macchiato (dark) or Latte (light), remembered across restarts.
- **Diagnostics:** mode, connection status, Wi-Fi dBm, battery, clock source, last and next poll, pending commands, the last error and a scrolling log.
- **Simulator:** a built-in fake Spotify account, so you can try every screen without an account or network.
- **Buy me a coffee:** a QR code for [buymeacoffee.com/georgiosnikitas](https://buymeacoffee.com/georgiosnikitas) beside the Buy Me a Coffee cup and a short note, above a button in Buy Me a Coffee's yellow.

## Requirements

- A **Tufty 2350** running the stock Badgeware firmware, with a 2.4 GHz Wi-Fi network in range.
- **Spotify Premium.** Spotify only lets Premium accounts control playback through its Web API.
- A free **Spotify developer app**, for its client ID.
- **Python 3.10 or newer** on your computer, for the one-time authorization helper. It uses only the standard library.

## Install

1. **Create a Spotify app** in the [Spotify developer dashboard](https://developer.spotify.com/dashboard).
   - Tick **Web API**.
   - Add `http://127.0.0.1:8888/callback` as a redirect URI.
   - Copy the app's **client ID**.
2. **Get TuftLoco.** Either:
   - download `tuftloco-<version>.zip` from the [latest release](https://github.com/georgiosnikitas/tuftloco/releases/latest) and unzip it, or
   - clone this repository.

   Both contain the `TuftLoco` app folder and `tools/auth_helper.py`.
3. **Put the badge into disk mode.** Connect it over USB-C and double-tap **RESET** on the back. A disk named `TUFTY` appears.
4. **Add your Wi-Fi and time zone** to `secrets.py` in the root of the disk. Other Badgeware apps share this file, so keep any lines already there.

   ```python
   WIFI_SSID = "your-network"
   WIFI_PASSWORD = "your-password"
   REGION = "eu"  # daylight-saving rules: us, eu, cuba, moldova, lebanon, egypt, chile, australia or nz
   TIMEZONE = 2  # standard time, in hours from GMT; 5.5 or "-3.5" work too
   ```

   Leave `REGION` out, or set it to anything else, to skip daylight saving. Without `TIMEZONE`, the clock shows UTC.
5. **Authorize TuftLoco** from the unzipped release or your clone:

   ```sh
   python3 tools/auth_helper.py --secrets /Volumes/TUFTY/secrets.py
   ```

   - On Windows or Linux, use the disk's path instead of `/Volumes/TUFTY`.
   - The helper checks that it can write next to `secrets.py` before it opens the browser, so a wrong path fails straight away.
   - The helper asks for the client ID and opens Spotify's consent page in your browser. It then adds `SPOTIFY_CLIENT_ID` and `SPOTIFY_REFRESH_TOKEN` to `secrets.py`, leaving every other line as it was.
   - Options:
     - `--client-id` skips the prompt.
     - `--port` changes the callback port from 8888. Register the matching redirect URI in your Spotify app.
     - `--timeout` changes how long it waits for your consent, from the default 300 s.
6. **Copy the app.** Copy the `TuftLoco` folder, with its `__init__.py`, `icon.png` and `loco` folder, into the disk's `apps` folder, so the app sits at `/system/apps/TuftLoco`.
   - The app takes about 250 KB.
   - Leave out any `__pycache__` folder; the badge does not use it.
7. **Eject the disk** safely. The badge restarts into its launcher; open **TuftLoco**. HOME leaves the app, as in every Badgeware app.

**Updating:** delete the old app folder in `apps` (`tuftloco` in earlier versions) and copy the new `TuftLoco` folder there. Your theme, case-light setting and Spotify authorization live in `/state/tuftloco.json`, outside the app folder, so they carry over.

## Controls

| Button | Now Playing | Devices and Menu | Diagnostics | Buy me a coffee |
| --- | --- | --- | --- | --- |
| **A** | Previous · *hold*: Devices | Back | Back | Back |
| **B** | Play/Pause · *hold*: Menu | Select | Sync now | – |
| **C** | Next · *hold*: Mute / unmute | – | Live ↔ Simulator | – |
| **Up / Down** | Volume ±5% | Move | Scroll | – |

- A, B and C act when you release them. If you hold one for 0.55 s, its *hold* action runs instead.
- Up and Down act as soon as you press them. If you keep holding, they repeat after 0.38 s and then every 0.11 s.

## Screens

- **Status bar:**
  - **Wi-Fi:** up to three bars, from the signal strength: one at −80 dBm, two at −70 and three at −60. The icon is crossed out when the badge is offline.
  - **Battery:** a percentage. It turns amber at 20% and red at 10%, and shows a bolt on USB power.
  - **Clock:** 24-hour time, set from NTP once Wi-Fi is up and kept in the badge's battery-backed clock.
  - **Speaker and dot:** the speaker that is playing, and a coloured dot that reflects the connection.
- **Now Playing:** the main screen. Its keys show what A, B and C do. A key dims when its action isn't available: while offline, with no active speaker, on a restricted speaker, or with nothing to skip.
- **Devices** (hold A): the speakers on your account, each with an icon for speaker, computer, phone or TV, and the active one marked. B moves playback to the selected speaker.
- **Menu** (hold B):
  - Devices
  - LEDs (On / Off): the case lights on the back
  - Theme (Macchiato / Latte)
  - Diagnostics
  - Buy me a coffee
- **Diagnostics:** the live state of the app. B polls Spotify now. C switches to the built-in **simulator**, a fake account that plays along with every press. Nothing reaches Spotify in that mode; press C again to go live.

## Troubleshooting

| The badge says | What to do |
| --- | --- |
| *Set up TuftLoco* · *Add your Wi-Fi to secrets.py* | Add `WIFI_SSID` and `WIFI_PASSWORD` to `secrets.py` and restart TuftLoco. |
| *Set up TuftLoco* · *Run tools/auth_helper.py on your PC.* | The Spotify keys are missing or malformed. Run the [authorization helper](#install) and restart TuftLoco. |
| *Can't reach the Wi-Fi* | Check the network name, password and router. Diagnostics shows the reason, such as *Wi-Fi network not found* or *Wi-Fi password rejected*. TuftLoco keeps retrying on its own. |
| *Spotify isn't responding* | Spotify or your internet connection is down. TuftLoco keeps retrying, backing off up to 60 s. |
| *Spotify needs re-authorizing* | The authorization was revoked or expired. Run the helper again and restart TuftLoco. |
| *Spotify asked us to slow down - retrying in Ns.* (chip *Wait Ns*) | Spotify is rate-limiting your developer app. TuftLoco waits as long as Spotify asks. |
| *No speaker is active - hold A to pick one.* | Hold A and pick a speaker, or start Spotify on a phone, computer or speaker. |
| *No devices found - open Spotify on your phone, computer, or speaker.* | Spotify only lists devices that are online and have Spotify open. |
| *… can't be controlled from here.* | Some speakers don't accept remote control through the Web API. Use the speaker's own app. |
| *Volume not available on this device.* | The speaker doesn't let Spotify change its volume. |
| *Next didn't go through - …* | The reason follows the dash. Press again once it's fixed. |
| The clock shows `--:--` | The clock hasn't been set yet. It sets itself once Wi-Fi is up. |

The Diagnostics screen shows the last error and a log of recent events.

## Security and privacy

- **Only the hosts it needs.** TuftLoco talks to:
  - `accounts.spotify.com`, to renew its access token
  - `api.spotify.com`, for playback
  - `i.scdn.co`, Spotify's image host, for cover art (art from any other host is ignored)
  - `pool.ntp.org`, for the time
- **Pinned certificates.** Every HTTPS connection is checked against a short list of root certificates in [`roots.py`](TuftLoco/loco/roots.py), not the whole public trust store.
- **No client secret.** The helper uses the Authorization Code flow with PKCE.
  - It asks only for the `user-read-playback-state` and `user-modify-playback-state` scopes.
  - It replaces `secrets.py` atomically and never prints the token.
- **Token rotation.** Spotify may issue a new refresh token on any renewal and retire the old one.
  - TuftLoco saves the newest token in `/state/tuftloco.json` on the badge, so it survives a restart.
  - A token newly written by the helper always wins over the saved one.
- **Secrets stay local.** `secrets.py` is listed in [`.gitignore`](.gitignore) and left out of release zips.

Revoke TuftLoco's access at any time under *Manage apps* in your [Spotify account](https://www.spotify.com/account/apps/).

## Browser demo

[`demo/`](demo/) is a static HTML version of every feature, run against a **mock Spotify**. Nothing leaves the page. Open `demo/index.html` in a browser; there is no build step and no server.

The **Demo lab** panel plays the part of Spotify, the network and other listeners. You can:

- switch between playback scenarios
- inject faults: Wi-Fi down, Spotify 5xx errors, a revoked token, dropped or rejected commands, and 429 rate limiting
- change the latency
- set the badge's Wi-Fi signal, battery level and USB power
- watch the case lights, drawn as a glow around the badge
- have "someone else" skip, pause, change the volume or move playback

Keys:

| Key | Badge button |
| --- | --- |
| `A` or `←` | A |
| `B`, `Space` or `Enter` | B |
| `C` or `→` | C |
| `↑` / `↓` | Up / Down |
| `M` | mute |
| `T` | theme |
| `L` | case lights on / off |
| `Esc` | back |

## Development

| Path | What it is |
| --- | --- |
| [`TuftLoco/__init__.py`](TuftLoco/__init__.py) | The app entry point. It connects the badge's screen, buttons, radio, clocks and files to `loco`. |
| [`TuftLoco/loco/`](TuftLoco/loco/) | The app itself: plain MicroPython that also runs on CPython. |
| [`tools/auth_helper.py`](tools/auth_helper.py) | Spotify authorization (PKCE) into `secrets.py`. |
| [`tools/make_roots.py`](tools/make_roots.py) | Regenerates the pinned TLS roots. |
| [`tools/make_bmc.py`](tools/make_bmc.py) | Regenerates the Buy Me a Coffee cup from the demo. |
| [`tests/`](tests/) | pytest unit tests, one file per module. |
| [`demo/`](demo/) | The browser demo. |
| [`promo/`](promo/) | The photo and video above. |

Only [`render.py`](TuftLoco/loco/render.py) uses the firmware's graphics library, and only `net.Platform` and `timesync.Udp` open sockets. Everything else receives the hardware as parameters, so the whole app is unit tested on a computer with fakes.

### Tests and checks

You need Python 3.10 or newer and pip 25.1 or newer, for `--group`.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install --group dev                     # pytest, pytest-cov, ruff, mpy-cross, zxing-cpp, pillow
pytest --cov=loco --cov-branch              # unit tests with branch coverage
ruff check . && ruff format --check .       # lint and formatting
for f in TuftLoco/__init__.py TuftLoco/loco/*.py; do mpy-cross -o /tmp/x.mpy "$f"; done   # MicroPython syntax
```

`zxing-cpp` and `pillow` let [`tests/test_qr.py`](tests/test_qr.py) decode the Buy me a coffee QR code with a real scanner.

### Continuous integration and releases

| Workflow | Runs on | What it does |
| --- | --- | --- |
| [ci.yml](.github/workflows/ci.yml) | Pushes to `main`, pull requests | Runs the unit tests on CPython 3.10 and 3.15 and fails below 99% branch coverage. Runs `ruff check`, `ruff format --check` and an `mpy-cross` compile of every module. Reviews dependencies on pull requests. |
| [codeql.yml](.github/workflows/codeql.yml) | Pushes to `main`, pull requests | CodeQL code scanning of the Python, the demo's JavaScript and the workflows, with the `security-and-quality` queries. Results appear under **Security → Code scanning**. |
| [release.yml](.github/workflows/release.yml) | Tags `v*`, or run manually with an existing tag | Runs both workflows above. Then it publishes a GitHub release with `tuftloco-<tag>.zip`, its SHA-256 checksum and a build-provenance attestation. The zip holds the `tuftloco` folder, the authorization helper, this README and the license. |

To release, tag and push:

```sh
git tag -a v1.0.0 -m "TuftLoco v1.0.0" && git push origin v1.0.0
```

To check a download:

```sh
gh attestation verify tuftloco-v1.0.0.zip --repo georgiosnikitas/tuftloco
```

### Pinned TLS roots

If Spotify moves a host to a different certificate authority, regenerate [`roots.py`](TuftLoco/loco/roots.py):

```sh
python3 tools/make_roots.py            # roots from certifi
python3 tools/make_roots.py bundle.pem # or from a PEM bundle of your choice
```

The script pins these roots:

| Root | Host |
| --- | --- |
| DigiCert Global Root G2 | `api.spotify.com` |
| Starfield Root G2 and Certainly Root R1 | `accounts.spotify.com` |
| DigiCert TLS ECC P384 Root G5 and DigiCert Global Root G3 | `i.scdn.co` |

[`tests/test_roots.py`](tests/test_roots.py) checks the result.

### The Buy Me a Coffee cup

The badge draws the cup from polygons in [`bmc.py`](TuftLoco/loco/bmc.py), made from the SVG paths in the demo. If the demo's logo changes, regenerate them:

```sh
python3 tools/make_bmc.py
```

The script flattens the curves to within 0.03 of a unit and drops the specks too small to see. It saves the points as whole numbers, so the badge does no curve maths. [`tests/test_make_bmc.py`](tests/test_make_bmc.py) fails if `bmc.py` no longer matches the demo.

## Acknowledgements

- [picoloco](https://github.com/georgiosnikitas/picoloco), which TuftLoco's features are based on.
- [Pimoroni](https://shop.pimoroni.com/products/tufty-2350) for the Tufty 2350 and its Badgeware firmware.
- [Catppuccin](https://catppuccin.com) for the Macchiato and Latte palettes.
- [Mona Sans](https://github.com/github/mona-sans), the firmware's typeface.

TuftLoco is not affiliated with or endorsed by Spotify, Pimoroni or Buy Me a Coffee. Spotify is a trademark of Spotify AB.

## License

[MIT](LICENSE) © Georgios Nikitas

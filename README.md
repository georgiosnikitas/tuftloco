# TuftLoco

A Spotify remote for the [Pimoroni Tufty 2350](https://shop.pimoroni.com/) — the 320×240 badge with A/B/C and Up/Down buttons. It shows what is playing on your Spotify account and lets you skip, pause, change the volume and move playback between speakers.

![TuftLoco](promo/tuftloco.jpeg)

Features follow [picoloco](https://github.com/georgiosnikitas/picoloco), adapted to the Tufty's screen and buttons.

## Demo

[`demo/`](demo/) is a static HTML demo of every feature against a **mock Spotify** — nothing leaves the page. Open `demo/index.html` in a browser (no build, no server).

The *Demo lab* panel acts as Spotify, the network and other listeners: switch playback scenarios, inject faults (Wi-Fi down, Spotify 5xx, revoked token, dropped or rejected commands, 429 rate limiting), change latency, or have "someone else" skip, pause, change volume or move playback.

## Buttons

| Tufty | Keyboard | Now Playing | Lists |
| --- | --- | --- | --- |
| A | `A` `←` | Previous · *hold*: Devices | Back |
| B | `B` `Space` `Enter` | Play/Pause · *hold*: Menu | Select |
| C | `C` `→` | Next · *hold*: Mute (0% shows as Mute) | Menu: Close · Diagnostics: Live↔Simulator |
| Up / Down | `↑` `↓` | Volume ±5 (hold to ramp) | Move / scroll |
| — | `M` `T` `Esc` | Mute · Theme · Back | |

Click the hardware buttons on the mockup, or press and hold them for the long-press action.

## Behaviour

- **Honest feedback** — a press shows *Sending…*, then *Sent — waiting for Spotify…*, and only shows success once a poll confirms the change. If nothing is confirmed in 10 s it says the command didn't go through.
- **Latest press wins** — nothing is queued; a second Play/Pause while one is pending reverses it.
- **Polling** every 2.5 s without overlap, backing off up to 30 s when offline, honouring `Retry-After`, and stopping on revoked authorization.
- **Clear states** for idle, no active device, no devices, restricted speakers and devices without volume control.
- **Menu**: Devices, Theme (Catppuccin Macchiato / Latte), Diagnostics (Sync, Live/Simulator switch and a redacted payload) and Buy me a coffee (a QR code for [buymeacoffee.com/georgiosnikitas](https://buymeacoffee.com/georgiosnikitas)).

## License

[MIT](LICENSE)

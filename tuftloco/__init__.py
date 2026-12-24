"""TuftLoco: a Spotify remote for the Pimoroni Tufty 2350.

The badge's launcher imports this module and ``run`` drives it until HOME
resets the badge. Everything but the wiring to the hardware lives in
``loco``.
"""

APP_DIR = "/system/apps/tuftloco"
FONT = "/system/assets/fonts/MonaSans-Medium.af"

import os
import sys

# Standalone bootstrap, as the firmware's own apps do: assets and modules
# resolve from the app's directory however it was started.
os.chdir(APP_DIR)
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import random
import time

import machine
import network

from loco import app, net, render, timesync
from loco import buttons as b
from loco import clock as ck

try:
    import secrets
except ImportError:
    secrets = None

# The firmware's battery-backed RTC. MicroPython only resolves names added
# to builtins as bare names (getattr(builtins, ...) never sees them).
try:
    board_rtc = rtc
except NameError:
    board_rtc = None

badge.mode(HIRES | VSYNC)
# Every frame paints the whole screen, so the firmware's clear is wasted.
badge.default_clear = None
screen.antialias = image.X4
screen.font = font.load(FONT)

ticks = ck.Ticks(time.ticks_ms, time.ticks_diff)
console = app.build(
    secrets,
    ticks,
    lambda: random.getrandbits(30),
    time.localtime,
    app.clock_setter(machine.RTC(), board_rtc),
    network.WLAN(network.STA_IF),
    timesync.Udp(),
    net.Platform(),
    image.load,
    os,
)
tuftloco = app.App(
    console,
    render.Renderer(screen),
    badge,
    ((BUTTON_A, b.A), (BUTTON_B, b.B), (BUTTON_C, b.C), (BUTTON_UP, b.UP), (BUTTON_DOWN, b.DOWN)),
    ticks,
)


def update():
    tuftloco.update()


def on_exit():
    tuftloco.stop()


run(update)

"""TuftLoco: a Spotify remote for the Pimoroni Tufty 2350.

The modules in this package are plain MicroPython that also runs under
CPython, so the behaviour is unit tested on a PC. Only ``render`` imports the
firmware's ``picovector``, and only ``net.Platform`` and ``timesync.Udp`` open
sockets; everything else receives the badge, the radio, the clocks and the
file system as parameters, so tests pass fakes. The package's parent module
wires the real hardware in.
"""

VERSION = "1.0.1"

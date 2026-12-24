"""The renderer, painting real console states onto a recording fake of
picovector (tests/fake_picovector.py)."""

import math

import fake_picovector as pv
import pytest
from conftest import Clock

from loco import bmc, covers, engine, icons, motion, qr, render, sim, theme, tokens, upstream, view
from loco import buttons as b
from loco import console as c
from loco import layout as L
from loco.model import Device
from loco.store import LATTE, MACCHIATO, Store

LOCAL_TIME = (2026, 5, 1, 14, 7, 0, 4, 121)
CLOCK_TEXT = "14:07"
FULL_SCREEN = pv.rect(0, 0, L.W, L.H)
LIST_WINDOW = pv.rect(L.LIST_X, L.LIST_Y, L.LIST_W, L.LIST_H)
SCREENS = (c.NOW, c.DEVICES, c.MENU, c.DIAG, c.COFFEE)
CONNS = (c.CONNECTING, c.OK, c.WIFI, c.SPOTIFY, c.AUTH, c.SETUP, c.RATE)


def width(text, size, bold=False):
    """What the fake measures, with the renderer's bold shift."""
    return 0.5 * size * len(text) + (L.BOLD_SHIFT if bold and text else 0)


def ui_pen(name, colour, alpha=None):
    value = theme.UI[name][colour]
    return render.rgb(value) if alpha is None else render.with_alpha(value, alpha)


class Wifi:
    def __init__(self):
        self.up = True
        self.level = -58
        self.ever_failed = False
        self.last_error = ""

    def configured(self):
        return True

    def linked(self):
        return self.up

    def rssi(self):
        return self.level if self.up else None

    def tick(self, now, random):
        return None


class Sync:
    trusted = True
    synced_ms = 500
    last_error = ""

    def tick(self, now, linked, random):
        return False

    def stop(self):
        pass


class Artwork:
    """Spotify's cover as the engine's artwork loader hands it over."""

    def __init__(self, img=None, url=""):
        self.img = img
        self.loaded_url = url

    def want(self, url):
        pass

    def tick(self, now):
        pass

    def current(self):
        return self.img


def painted(w, h, *bands):
    """An image of vertical colour bands, ``(x, width, rgb)`` each."""
    img = pv.image(w, h)
    for x, band_w, value in bands:
        img.pen = render.rgb(value)
        img.rectangle(x, 0, band_w, h)
    return img


class Rig:
    """A console on the simulator (or unprovisioned live) engine, a keypad
    and a renderer drawing onto a fake screen."""

    def __init__(self, memfs):
        self.clock = Clock()
        self.wifi = Wifi()
        self.log = upstream.Log(self.clock)
        self.link = engine.Link(self.wifi, Sync(), self.log, lambda: 0)
        store = Store(memfs, opener=memfs.open)

        def make(simulated):
            if simulated:
                return engine.Engine(
                    sim.SimSender(sim.SimWorld(self.clock())),
                    tokens.TokenManager(sim.SIM_REFRESH_TOKEN),
                    sim.SIM_CLIENT_ID,
                    engine.NullStore(),
                    self.clock,
                    lambda: 0,
                    self.log,
                    True,
                    self.link,
                )
            return engine.Engine(
                sim.SimSender(sim.SimWorld(self.clock())),
                tokens.TokenManager(""),
                "",
                store,
                self.clock,
                lambda: 0,
                self.log,
                False,
                self.link,
            )

        self.console = c.Console(self.link, make, store, self.clock, lambda: LOCAL_TIME)
        self.keypad = b.Keypad(self.console)
        self.screen = pv.image(L.W, L.H)
        self.screen.font = "mona-sans"
        self.renderer = render.Renderer(self.screen)

    @property
    def now(self):
        return self.clock.t

    def run(self, ms, held=(), draw=False):
        end = self.clock.t + ms
        while self.clock.t < end:
            self.clock.t += 20
            self.console.tick()
            self.keypad.update(set(held), self.clock.t)
            if draw:
                self.frame(held)

    def press(self, button):
        self.run(40, {button})
        self.run(20)

    def frame(self, held=()):
        self.screen.ops = []
        self.renderer.render(self.console, self.clock.t, held)
        return self.screen

    def frame_after(self, ms, held=()):
        """A frame now, to start the transitions, and another ``ms`` later."""
        self.frame(held)
        self.clock.t += ms
        return self.frame(held)

    def quiet(self):
        self.console.toast = None
        self.console.tip_due_ms = None


@pytest.fixture(autouse=True)
def fresh_images():
    pv.image.created.clear()
    pv.image.fail_sizes.clear()
    yield
    pv.image.fail_sizes.clear()


@pytest.fixture
def rig(memfs):
    """The simulator, connected and playing, with no toast showing."""
    r = Rig(memfs)
    r.console.set_mode(True)
    r.run(1500)
    assert r.console.conn == c.OK
    assert r.console.is_playing()
    r.quiet()
    return r


@pytest.fixture
def live(memfs):
    """Live mode without a Spotify token: the setup state."""
    r = Rig(memfs)
    r.run(200)
    assert r.console.conn == c.SETUP
    r.quiet()
    return r


def pause(rig):
    rig.press(b.B)
    rig.run(1500)
    assert not rig.console.is_playing()
    rig.quiet()


# -- finding things on the screen


def text_op(screen, text):
    ops = screen.text_ops(text)
    assert ops, "%r not drawn; drawn: %r" % (text, screen.texts())
    return ops[0]


def right_edge(op, bold=False):
    return op.x + width(op.text, op.size, bold)


def middle_of(op):
    return op.y + L.CAP_MIDDLE * op.size


def rrects(screen, w=None, h=None, y=None):
    out = []
    for op in screen.shapes("rrect"):
        x0, y0, w0, h0 = op.shape.args[:4]
        if (
            (w is None or w0 == pytest.approx(w))
            and (h is None or h0 == pytest.approx(h))
            and (y is None or y0 == pytest.approx(y))
        ):
            out.append(op)
    return out


def circles(screen, r):
    return [op for op in screen.shapes("circle") if op.shape.args[2] == pytest.approx(r)]


def index(screen, op):
    return next(i for i, other in enumerate(screen.ops) if other is op)


def key_texts(screen):
    """The keys' labels, left to right, one per key."""
    top = L.text_top(L.KEY_MIDDLE, L.KEY_TEXT_SIZE)
    ops = [op for op in screen.of("text") if op.size == L.KEY_TEXT_SIZE and op.y == pytest.approx(top)]
    seen = []
    for op in sorted(ops, key=lambda op: op.x):
        if not seen or seen[-1] != op.text:
            seen.append(op.text)
    return seen


def key_letters(screen):
    top = L.text_top(L.KEY_MIDDLE, L.KEY_LETTER_SIZE)
    return sorted({op.text for op in screen.of("text") if op.size == L.KEY_LETTER_SIZE and op.y == pytest.approx(top)})


def key_fill(screen, i):
    (op,) = [
        op
        for op in rrects(screen, L.KEY_W, L.KEY_H, L.KEY_Y)
        if op.shape.args[0] == L.KEY_XS[i] and op.shape.stroke_args is None
    ]
    return op


def glyph_ops(screen):
    top = L.KEY_MIDDLE - L.KEY_GLYPH / 2
    return [op for op in screen.of("shape") if op.transform is not None and op.transform.apply(0, 0)[1] == top]


def grooves_blit(rig, screen):
    (op,) = [op for op in screen.of("blit") if op.img is rig.renderer.grooves]
    return op


def label_op(screen):
    (op,) = [op for op in circles(screen, L.LABEL_R) if isinstance(op.pen, pv.ImageBrush)]
    return op


def eq_bars(screen):
    return sorted(
        (op for op in rrects(screen, L.EQ_W) if op.shape.args[0] >= L.EQ_X and op.shape.args[1] < 120),
        key=lambda op: op.shape.args[0],
    )


def volume_fill_op(screen):
    ops = [
        op
        for op in rrects(screen, L.VOL_W)
        if op.shape.args[0] == L.VOL_X and op.shape.args[3] != L.VOL_H and op.shape.stroke_args is None
    ]
    return ops[0] if ops else None


def created(w, h):
    return [img for img in pv.image.created if (img.width, img.height) == (w, h)]


# -- every screen in every state


class TestEveryScreen:
    @pytest.mark.parametrize("conn", CONNS)
    @pytest.mark.parametrize("name", [MACCHIATO, LATTE])
    @pytest.mark.parametrize("screen_id", SCREENS)
    def test_draws_without_errors_and_restores_the_screen_state(self, rig, screen_id, name, conn):
        rig.console.theme = name
        rig.console.open(screen_id)
        rig.console.conn = conn
        rig.console.model.retry_until_ms = rig.now + 5000
        rig.wifi.up = conn != c.WIFI
        s = rig.frame()
        assert text_op(s, CLOCK_TEXT).pen == ui_pen(name, "text")
        assert "A" in s.texts()
        if screen_id == c.NOW:
            assert text_op(s, view.now_view(rig.console, rig.now).artist)
        else:
            assert text_op(s, view.LIST_TITLES[screen_id])
        assert s.alpha == 255
        if screen_id != c.NOW:
            assert s.clip == FULL_SCREEN

    @pytest.mark.parametrize("screen_id", SCREENS)
    def test_live_setup_draws_every_screen(self, live, screen_id):
        live.console.open(screen_id)
        s = live.frame()
        assert text_op(s, CLOCK_TEXT)
        assert "SIM" not in "".join(s.texts())


# -- the header


class TestHeader:
    @pytest.mark.parametrize("usb", [False, True])
    def test_reads_led_icon_name_border_wifi_battery_percent_clock_left_to_right(self, rig, usb):
        rig.console.set_battery(78, usb)
        s = rig.frame()
        (led,) = circles(s, L.LED_R)
        (name,) = [op for op in s.of("text") if op.text.startswith("Bang")]
        icon = s.ops[index(s, name) + 1]
        (border,) = [op for op in s.of("rect") if op.box[2:] == (1, 9)]
        (dot,) = circles(s, icons.WIFI_DOT * render.WIFI_SCALE)
        (battery,) = rrects(s, L.BATTERY_W, L.BATTERY_H)
        pct = text_op(s, "78%")
        clock = text_op(s, CLOCK_TEXT)
        xs = [
            led.shape.args[0],
            icon.transform.apply(0, 0)[0],
            name.x,
            border.box[0],
            dot.shape.args[0],
            battery.shape.args[0],
        ]
        bolts = [op for op in s.shapes("custom") if op.shape.args[0] == pytest.approx((4.8 * 5 / 8, 0.5 * 5 / 8))]
        if usb:
            (bolt,) = bolts
            xs.append(bolt.transform.apply(0, 0)[0])
        else:
            assert bolts == []
        xs += [pct.x, clock.x]
        assert xs == sorted(xs)
        assert len(set(xs)) == len(xs)
        assert right_edge(clock, bold=True) == pytest.approx(L.CLOCK_RIGHT)
        assert right_edge(name) <= border.box[0]

    def test_sim_tag_only_in_the_simulator(self, rig, live):
        def sim_tag(s):
            return rrects(s, h=L.SIM_H, y=L.HEADER_MIDDLE - L.SIM_H / 2)

        s = rig.frame()
        (tag,) = sim_tag(s)
        assert tag.pen == ui_pen(MACCHIATO, "green")
        top = L.text_top(L.HEADER_MIDDLE, L.SIM_SIZE)
        ops = [op for op in s.of("text") if op.size == L.SIM_SIZE and op.y == pytest.approx(top)]
        assert "".join(op.text for op in ops[::2]) == "SIM"
        assert all(op.pen == ui_pen(MACCHIATO, "on_accent") for op in ops)
        (led,) = circles(s, L.LED_R)
        assert tag.shape.args[0] + tag.shape.args[2] < led.shape.args[0] - L.LED_R
        assert sim_tag(live.frame()) == []

    def test_a_long_device_name_is_cut_to_the_room_left(self, rig):
        rig.console.active_device().name = "The Extraordinarily Long Kitchen Speaker Name"
        s = rig.frame()
        (name,) = [op for op in s.of("text") if op.text.startswith("The Extra")]
        assert name.text.endswith("...")
        assert width(name.text, L.OUT_SIZE) <= L.OUT_NAME_MAX
        (border,) = [op for op in s.of("rect") if op.box[2:] == (1, 9)]
        assert right_edge(name) <= border.box[0] - L.OUT_GAP + 1e-9

    def test_says_connecting_while_connecting(self, rig):
        rig.console.conn = c.CONNECTING
        assert text_op(rig.frame(), "Connecting...")

    @pytest.mark.parametrize(
        ("up", "rssi", "tone", "lit"),
        [(True, -58, "subtext0", 3), (True, -65, "subtext0", 2), (True, -75, "subtext0", 1), (True, -90, "peach", 0)],
    )
    def test_wifi_lights_one_arc_per_bar_in_its_tone(self, rig, up, rssi, tone, lit):
        rig.wifi.up = up
        rig.console.rssi = rssi
        s = rig.frame()
        (border,) = [op for op in s.of("rect") if op.box[2:] == (1, 9)]
        (dot,) = circles(s, icons.WIFI_DOT * render.WIFI_SCALE)
        arcs = s.ops[index(s, border) + 1 : index(s, dot)]
        assert len(arcs) == len(icons.WIFI_RADII)
        bright = ui_pen(MACCHIATO, tone)
        dim = ui_pen(MACCHIATO, tone, render.DIM_WIFI)
        assert [op.pen for op in arcs] == [bright] * lit + [dim] * (3 - lit)
        assert dot.pen == bright
        assert all(op.shape.stroke_args for op in arcs)

    def test_wifi_down_is_dimmed_red_and_slashed(self, rig):
        rig.wifi.up = False
        s = rig.frame()
        (dot,) = circles(s, icons.WIFI_DOT * render.WIFI_SCALE)
        dim_red = ui_pen(MACCHIATO, "red", render.DIM_WIFI)
        assert dot.pen == dim_red
        slash = s.ops[index(s, dot) + 1]
        assert slash.pen == ui_pen(MACCHIATO, "red")
        start = (icons.WIFI_SLASH[0][0] * render.WIFI_SCALE, icons.WIFI_SLASH[0][1] * render.WIFI_SCALE)
        assert slash.shape.args[0] == pytest.approx(start)

    def test_wifi_up_has_no_slash(self, rig):
        s = rig.frame()
        (dot,) = circles(s, icons.WIFI_DOT * render.WIFI_SCALE)
        assert s.ops[index(s, dot) + 1].shape.args[2:4] == (L.BATTERY_W, L.BATTERY_H)

    @pytest.mark.parametrize(
        ("percent", "usb", "tone", "fill"),
        [
            (5, False, "red", 0.5),
            (10, False, "red", 1),
            (15, False, "peach", 1.5),
            (20, False, "peach", 2),
            (50, False, "subtext0", 5),
            (150, False, "subtext0", 10),
            (5, True, "green", 0.5),
            (0, False, "red", None),
            (None, False, "subtext0", None),
        ],
    )
    def test_battery_fills_to_its_level_in_its_tone(self, rig, percent, usb, tone, fill):
        rig.console.set_battery(percent, usb)
        s = rig.frame()
        (body,) = rrects(s, L.BATTERY_W, L.BATTERY_H)
        pen = ui_pen(MACCHIATO, tone)
        assert body.pen == pen
        x, y = body.shape.args[:2]
        fills = [op for op in rrects(s, h=L.BATTERY_H - 4) if op.shape.args[0] == x + 2]
        if fill is None:
            assert fills == []
        else:
            (bar,) = fills
            assert bar.shape.args[2] == pytest.approx(fill)
            assert bar.pen == pen
        readout = text_op(s, view.battery_readout(percent))
        assert readout.pen == pen

    def test_playing_led_is_green_pulsing_with_a_glow(self, rig):
        rig.clock.t = 10 * motion.LED_PULSE_MS + motion.LED_PULSE_MS // 2
        s = rig.frame()
        (led,) = circles(s, L.LED_R)
        assert led.pen == ui_pen(MACCHIATO, "green")
        assert led.alpha == round(255 * motion.LED_LOW)
        glow = s.ops[index(s, led) - 1]
        assert glow.kind == "blit"
        assert glow.alpha == led.alpha
        assert glow.x + glow.img.width / 2 == pytest.approx(led.shape.args[0], abs=1)
        assert glow.img.of("blur")

    def test_led_pulse_peaks_at_full_opacity(self, rig):
        rig.clock.t = 10 * motion.LED_PULSE_MS
        (led,) = circles(rig.frame(), L.LED_R)
        assert led.alpha == 255

    def test_paused_led_is_peach_with_a_tighter_glow(self, rig):
        playing = rig.frame()
        (green,) = circles(playing, L.LED_R)
        green_glow = playing.ops[index(playing, green) - 1].img
        pause(rig)
        s = rig.frame()
        (led,) = circles(s, L.LED_R)
        assert led.pen == ui_pen(MACCHIATO, "peach")
        assert led.alpha == 255
        glow = s.ops[index(s, led) - 1].img
        assert glow.width < green_glow.width

    def test_idle_led_is_mauve_without_a_glow(self, rig):
        rig.console.model.track = None
        s = rig.frame()
        (led,) = circles(s, L.LED_R)
        assert led.pen == ui_pen(MACCHIATO, "mauve")
        assert s.ops[index(s, led) - 1].kind != "blit"

    def test_problem_led_is_red(self, rig):
        rig.console.conn = c.SPOTIFY
        (led,) = circles(rig.frame(), L.LED_R)
        assert led.pen == ui_pen(MACCHIATO, "red")


# -- Now Playing


class TestDisc:
    def test_a_third_shows_past_the_art_when_paused(self, rig):
        pause(rig)
        s = rig.frame_after(motion.SLIDE_MS + 100)
        blit = grooves_blit(rig, s)
        assert blit.x + 2 * L.DISC_R - (L.ART_X + L.ART) == pytest.approx(2 * L.DISC_R / 3)

    def test_slides_out_while_playing(self, rig):
        start = grooves_blit(rig, rig.frame()).x
        rig.clock.t += motion.SLIDE_MS // 2
        middle = grooves_blit(rig, rig.frame()).x
        rig.clock.t += motion.SLIDE_MS
        end = grooves_blit(rig, rig.frame()).x
        assert start == L.disc_x(motion.VINYL_IN) - L.DISC_R
        assert start < middle < end
        assert end == L.disc_x(motion.VINYL_OUT) - L.DISC_R

    def test_the_cover_lies_over_the_disc(self, rig):
        s = rig.frame()
        (art,) = [op for op in rrects(s, L.ART, L.ART) if isinstance(op.pen, pv.ImageBrush)]
        assert index(s, art) > index(s, grooves_blit(rig, s))

    def test_label_spins_while_playing(self, rig):
        first = label_op(rig.frame()).pen.transform.angle()
        rig.clock.t += motion.SPIN_MS // 8
        second = label_op(rig.frame()).pen.transform.angle()
        assert (second - first) % 360 == pytest.approx(45)

    def test_label_stops_where_it_was_when_paused(self, rig):
        pause(rig)
        first = label_op(rig.frame()).pen.transform.angle()
        rig.clock.t += 777
        assert label_op(rig.frame()).pen.transform.angle() == pytest.approx(first)

    def test_label_turns_about_the_disc_centre(self, rig):
        s = rig.frame_after(motion.SLIDE_MS + 100)
        label = label_op(s)
        cx, cy = label.shape.args[:2]
        assert label.pen.transform.apply(L.LABEL_R, L.LABEL_R) == pytest.approx((cx, cy))
        assert (cx, cy) == (L.disc_x(motion.VINYL_OUT), L.DISC_Y)

    def test_sheen_turns_with_the_disc(self, rig):
        def sheen(s):
            (op,) = [op for op in circles(s, L.DISC_R) if isinstance(op.pen, pv.Gradient)]
            return op.pen

        first = sheen(rig.frame())
        rig.clock.t += motion.SPIN_MS // 4
        second = sheen(rig.frame())
        assert first.kind == pv.brush.CONICAL
        assert first.points != second.points


class TestArt:
    def test_generated_cover_fills_the_art(self, rig):
        s = rig.frame()
        (art,) = [op for op in rrects(s, L.ART, L.ART) if isinstance(op.pen, pv.ImageBrush)]
        assert (art.pen.img.width, art.pen.img.height) == (L.ART, L.ART)
        assert art.pen.transform.apply(0, 0) == (L.ART_X, L.ART_Y)

    def test_dimmed_without_a_track(self, rig):
        rig.console.model.track = None
        s = rig.frame()
        dim = [op for op in rrects(s, L.ART, L.ART) if op.pen == ui_pen(MACCHIATO, "base", round(255 * 0.45))]
        assert len(dim) == 1

    def test_undimmed_once_a_track_plays(self, rig):
        s = rig.frame_after(render.ART_DIM_MS + 20)
        fills = [op for op in rrects(s, L.ART, L.ART) if op.shape.stroke_args is None]
        assert [op for op in fills if isinstance(op.pen, pv.Colour) and op.pen.a < 255] == []

    def test_spotify_artwork_replaces_the_generated_cover(self, rig):
        art = painted(300, 300, (0, 150, (255, 0, 0)), (150, 150, (0, 0, 255)))
        rig.console.engine.artwork = Artwork(art, "https://i.scdn.co/1")
        s = rig.frame()
        (op,) = [op for op in rrects(s, L.ART, L.ART) if isinstance(op.pen, pv.ImageBrush)]
        assert op.pen.img is art
        assert op.pen.transform.apply(300, 300) == pytest.approx((L.ART_X + L.ART, L.ART_Y + L.ART))
        label = label_op(s).pen.img
        assert (label.width, label.height) == (2 * L.LABEL_R, 2 * L.LABEL_R)

    def test_artwork_is_sampled_once_per_cover(self, rig):
        art = painted(300, 300, (0, 300, (10, 20, 30)))
        artwork = Artwork(art, "https://i.scdn.co/1")
        rig.console.engine.artwork = artwork
        rig.frame()
        first_label = label_op(rig.screen).pen.img
        made = len(pv.image.created)
        rig.frame()
        assert len(pv.image.created) == made
        assert label_op(rig.screen).pen.img is first_label
        artwork.img = painted(300, 300, (0, 300, (200, 100, 0)))
        artwork.loaded_url = "https://i.scdn.co/2"
        rig.frame()
        assert label_op(rig.screen).pen.img is not first_label

    def test_backdrop_glows_with_the_artworks_colour(self, rig):
        art = painted(100, 100, (0, 50, (255, 0, 0)), (50, 50, (0, 0, 255)))
        rig.console.engine.artwork = Artwork(art, "u")
        rig.frame()
        backdrop = rig.screen.ops[0].img
        ambient = backdrop.of("rect")[1].pen
        assert ambient.stops[0][1] == pv.Colour(102, 0, 153, 51)

    def test_artwork_not_yet_loaded_keeps_the_generated_cover(self, rig):
        rig.console.engine.artwork = Artwork(None, "")
        s = rig.frame()
        (op,) = [op for op in rrects(s, L.ART, L.ART) if isinstance(op.pen, pv.ImageBrush)]
        assert op.pen.img.width == L.ART

    def test_without_a_track_the_artwork_is_ignored(self, rig):
        art = painted(300, 300, (0, 300, (10, 20, 30)))
        rig.console.engine.artwork = Artwork(art, "u")
        rig.console.model.track = None
        s = rig.frame()
        (op,) = [op for op in rrects(s, L.ART, L.ART) if isinstance(op.pen, pv.ImageBrush)]
        assert op.pen.img is not art

    def test_no_room_for_the_label_copy_borrows_the_generated_label(self, rig):
        art = painted(300, 300, (0, 300, (10, 20, 30)))
        rig.console.engine.artwork = Artwork(art, "https://i.scdn.co/1")
        pv.image.fail_sizes.add((4 * L.LABEL_R, 4 * L.LABEL_R))
        s = rig.frame()
        (op,) = [op for op in rrects(s, L.ART, L.ART) if isinstance(op.pen, pv.ImageBrush)]
        assert op.pen.img is art
        generated = rig.renderer.generated(covers.design_for(rig.console.model.track))[1]
        assert label_op(s).pen.img is generated
        # The next frame does not retry the copy.
        made = len(pv.image.created)
        pv.image.fail_sizes.clear()
        rig.frame()
        assert len(pv.image.created) == made
        assert label_op(rig.screen).pen.img is generated


class TestEqualiser:
    def test_bars_move_while_playing(self, rig):
        first = eq_bars(rig.frame())
        rig.clock.t += 300
        second = eq_bars(rig.frame())
        assert len(first) == len(motion.EQ_HEIGHTS)
        assert all(op.alpha == 255 for op in first)
        assert [op.shape.args[3] for op in first] != [op.shape.args[3] for op in second]

    def test_bars_freeze_dimmed_when_paused(self, rig):
        pause(rig)
        first = eq_bars(rig.frame())
        rig.clock.t += 300
        second = eq_bars(rig.frame())
        assert all(op.alpha == render.DIM_EQ for op in first)
        assert [op.shape.args[3] for op in first] == [op.shape.args[3] for op in second]

    def test_bars_are_painted_with_a_gradient_spanning_each_bar(self, rig):
        for op in eq_bars(rig.frame()):
            _, y, _, h = op.shape.args[:4]
            assert op.pen.points == pytest.approx((0, y, 0, y + h))


class TestVolume:
    def test_fill_rises_to_the_volume_with_a_centred_readout(self, rig):
        s = rig.frame_after(render.VOLUME_MS + 20)
        fill = volume_fill_op(s)
        assert fill.shape.args[3] == pytest.approx(L.VOL_H * 0.74)
        assert fill.shape.args[1] + fill.shape.args[3] == pytest.approx(L.VOL_Y + L.VOL_H)
        assert isinstance(fill.pen, pv.Gradient)
        readout = text_op(s, "74%")
        assert readout.pen == ui_pen(MACCHIATO, "text")
        assert (readout.x + right_edge(readout, bold=True)) / 2 == pytest.approx(L.VOL_X + L.VOL_W / 2)
        assert readout.alpha == 255

    def test_muted_reads_mute_without_a_fill(self, rig):
        rig.console.model.volume.percent = 0
        s = rig.frame_after(render.VOLUME_MS + 20)
        assert text_op(s, "Mute").pen == ui_pen(MACCHIATO, "subtext0")
        assert volume_fill_op(s) is None

    def test_a_pending_change_shows_in_peach(self, rig):
        rig.console.vol_target = 40
        s = rig.frame_after(render.VOLUME_MS + 20)
        assert text_op(s, "40%").pen == ui_pen(MACCHIATO, "peach")
        assert volume_fill_op(s).pen == ui_pen(MACCHIATO, "peach")

    def test_a_device_without_volume_dims_the_bar(self, rig):
        rig.console.model.volume.supported = False
        s = rig.frame()
        (track,) = rrects(s, L.VOL_W, L.VOL_H)
        assert track.alpha == render.DIM_VOLUME
        (readout, _) = [op for op in s.text_ops("-") if op.size == L.VOL_SIZE]
        assert readout.alpha == render.DIM_VOLUME

    def test_fill_eases_to_a_new_volume(self, rig):
        rig.frame_after(render.VOLUME_MS + 20)
        rig.console.model.volume.percent = 20
        rig.frame()
        rig.clock.t += render.VOLUME_MS // 2
        middle = volume_fill_op(rig.frame()).shape.args[3]
        assert L.VOL_H * 0.2 < middle < L.VOL_H * 0.74


class TestMeta:
    def chip(self, s):
        (op,) = rrects(s, h=L.CHIP_H, y=L.CHIP_Y)
        return op

    def chip_text(self, s, chip):
        return "".join(op.text for op in s.of("text") if op.pen == chip.pen and op.size == L.CHIP_SIZE)[::2]

    def test_title_and_artist(self, rig):
        s = rig.frame()
        titles = s.text_ops("Pneuma")
        assert [op.x for op in titles] == pytest.approx([L.TEXT_X, L.TEXT_X + L.BOLD_SHIFT])
        assert titles[0].size == L.TITLE_SIZE
        artist = text_op(s, "Tool")
        assert artist.pen == ui_pen(MACCHIATO, "subtext0")
        assert middle_of(artist) > middle_of(titles[0])

    def test_playing_chip_is_green_and_uppercase_at_the_right(self, rig):
        s = rig.frame()
        chip = self.chip(s)
        assert chip.pen == ui_pen(MACCHIATO, "green")
        assert chip.shape.args[0] + chip.shape.args[2] == pytest.approx(L.TEXT_X + L.TEXT_W)
        assert self.chip_text(s, chip) == "NOW PLAYING"

    def test_paused_chip_is_peach(self, rig):
        pause(rig)
        s = rig.frame()
        chip = self.chip(s)
        assert chip.pen == ui_pen(MACCHIATO, "peach")
        assert self.chip_text(s, chip) == "PAUSED"

    def test_a_long_title_is_cut_before_the_chip(self, rig):
        rig.console.model.track.title = "A Song With A Remarkably Long Title (Remastered Deluxe Edition)"
        s = rig.frame()
        (title, _) = [op for op in s.of("text") if op.text.startswith("A Song")]
        chip = self.chip(s)
        assert title.text.endswith("...")
        assert right_edge(title, bold=True) <= chip.shape.args[0] - 6 + 1e-9

    def test_a_long_artist_is_cut_to_the_line(self, rig):
        rig.console.model.track.artist = "Somebody, Somebody Else, And A Whole Orchestra Of Featured Artists"
        s = rig.frame()
        (artist,) = [op for op in s.of("text") if op.text.startswith("Somebody")]
        assert artist.text.endswith("...")
        assert right_edge(artist) <= L.TEXT_X + L.TEXT_W

    def test_without_a_chip_the_title_takes_the_whole_line(self, rig):
        rig.frame()
        nv = view.NowView()
        nv.title = "x" * 80
        rig.screen.ops = []
        rig.renderer.paint_meta(nv)
        (title, _) = rig.screen.of("text")
        assert rrects(rig.screen) == []
        assert L.TEXT_W - 10 < right_edge(title, bold=True) - L.TEXT_X <= L.TEXT_W


class TestProgress:
    def test_fill_and_times(self, rig):
        s = rig.frame()
        nv = view.now_view(rig.console, rig.now)
        expected = L.progress_width(nv.progress_ms, nv.duration_ms)
        (fill,) = [op for op in rrects(s, h=4, y=L.PROGRESS_Y) if isinstance(op.pen, pv.Gradient)]
        assert fill.shape.args[2] == pytest.approx(expected)
        assert fill.pen.points == pytest.approx((L.TEXT_X, 0, L.TEXT_X + expected, 0))
        left = text_op(s, view.mmss(nv.progress_ms))
        right = text_op(s, view.mmss(nv.duration_ms))
        assert left.x == L.TEXT_X
        assert right_edge(right, bold=True) == pytest.approx(L.TEXT_X + L.TEXT_W)

    def test_no_fill_without_a_track(self, rig):
        rig.console.model.track = None
        s = rig.frame()
        assert [op for op in rrects(s, h=4, y=L.PROGRESS_Y) if isinstance(op.pen, pv.Gradient)] == []
        assert len(s.text_ops("00:00")) == 4

    @pytest.mark.parametrize(
        "note",
        ["Couldn't skip", "Couldn't reach the speaker - check that it is switched on, then try again in a while"],
    )
    def test_fail_note_sits_in_red_between_the_times(self, rig, note):
        rig.console.fail_note = note
        s = rig.frame()
        nv = view.now_view(rig.console, rig.now)
        left = text_op(s, view.mmss(nv.progress_ms))
        right = text_op(s, view.mmss(nv.duration_ms))
        (op,) = [op for op in s.of("text") if op.text.startswith("Couldn't")]
        assert op.pen == ui_pen(MACCHIATO, "red")
        assert op.x >= right_edge(left, bold=True) + 6 - 1e-9
        assert right_edge(op) <= right.x - 6 + 1e-9
        if len(note) > 20:
            assert op.text.endswith("...")


# -- the keys


class TestKeys:
    @pytest.mark.parametrize(
        ("screen_id", "labels", "letters"),
        [
            (c.NOW, ["Prev", "Pause", "Next"], ["A", "B", "C"]),
            (c.DEVICES, ["Back", "Select"], ["A", "B"]),
            (c.MENU, ["Back", "Select"], ["A", "B"]),
            (c.DIAG, ["Back", "Sync", "Live"], ["A", "B", "C"]),
            (c.COFFEE, ["Back"], ["A"]),
        ],
    )
    def test_labels_per_screen(self, rig, screen_id, labels, letters):
        rig.console.open(screen_id)
        s = rig.frame()
        assert key_texts(s) == labels
        assert key_letters(s) == letters

    def test_play_key_when_paused(self, rig):
        pause(rig)
        assert key_texts(rig.frame()) == ["Prev", "Play", "Next"]

    def test_live_diagnostics_offer_the_simulator(self, live):
        live.console.open(c.DIAG)
        assert key_texts(live.frame()) == ["Back", "Sync", "Sim"]

    @pytest.mark.parametrize("i", range(3))
    def test_content_is_centred_in_its_key(self, rig, i):
        s = rig.frame()
        label = ["Prev", "Pause", "Next"][i]
        letter_top = L.text_top(L.KEY_MIDDLE, L.KEY_LETTER_SIZE)
        letter = [op for op in s.text_ops("ABC"[i]) if op.y == pytest.approx(letter_top)][0]
        text = text_op(s, label)
        left = letter.x - L.KEY_XS[i]
        right = L.KEY_XS[i] + L.KEY_W - right_edge(text, bold=True)
        assert left == pytest.approx(right)
        assert letter.pen == ui_pen(MACCHIATO, "on_accent" if i == 1 else "text", render.KEY_LETTER)

    def test_primary_key_is_filled_and_the_others_are_glass(self, rig):
        s = rig.frame()
        assert key_fill(s, 1).pen == ui_pen(MACCHIATO, "primary")
        assert key_fill(s, 0).pen == ui_pen(MACCHIATO, "glass")
        assert text_op(s, "Pause").pen == ui_pen(MACCHIATO, "on_accent")
        assert text_op(s, "Prev").pen == ui_pen(MACCHIATO, "text")

    def test_a_held_key_sinks_and_shrinks(self, rig):
        s = rig.frame(held={b.B})
        fill = key_fill(s, 1)
        cx = L.KEY_XS[1] + L.KEY_W / 2
        assert fill.transform.apply(cx, L.KEY_MIDDLE) == pytest.approx((cx, L.KEY_MIDDLE + 1))
        assert fill.transform.apply(cx + 10, L.KEY_MIDDLE) == pytest.approx((cx + 9.6, L.KEY_MIDDLE + 1))
        assert all(op.transform is fill.transform for op in s.text_ops("Pause"))
        assert key_fill(s, 0).transform.apply(5, 5) == (5, 5)
        assert all(op.transform is None for op in s.text_ops("Prev"))

    def test_a_held_key_springs_back(self, rig):
        rig.frame(held={b.B})
        s = rig.frame()
        assert key_fill(s, 1).transform.apply(5, 5) == (5, 5)

    def test_a_pending_key_pulses_with_a_peach_ring(self, rig):
        rig.press(b.C)
        assert rig.console.transport is not None
        s = rig.frame()
        peach = ui_pen(MACCHIATO, "peach")
        boxes = [op for op in rrects(s, L.KEY_W, L.KEY_H, L.KEY_Y) if op.shape.args[0] == L.KEY_XS[2]]
        flags = [op.shape.stroke_args[1] if op.shape.stroke_args else None for op in boxes]
        assert flags == [None, render.INNER, render.OUTER]
        assert [op.pen for op in boxes[1:]] == [peach, peach]
        assert boxes[0].alpha == round(255 * motion.pulse(rig.now, motion.BUSY_MS, motion.BUSY_LOW))
        assert len(rrects(s, L.KEY_W, L.KEY_H, L.KEY_Y)) == 7

    def test_a_pending_primary_key_turns_peach(self, rig):
        rig.press(b.B)
        s = rig.frame()
        assert key_fill(s, 1).pen == ui_pen(MACCHIATO, "peach")

    def test_blocked_keys_are_faded(self, rig):
        rig.console.conn = c.WIFI
        s = rig.frame()
        for i in range(3):
            assert key_fill(s, i).alpha == round(255 * render.KEY_OFF)
        assert text_op(s, "Prev").alpha == round(255 * render.KEY_OFF)

    def test_transport_glyphs_are_filled(self, rig):
        glyphs = glyph_ops(rig.frame())
        prev, nxt = len(icons.GLYPHS["prev"]), len(icons.GLYPHS["next"])
        assert len(glyphs) == prev + len(icons.GLYPHS["pause"]) + nxt
        assert all(op.shape.kind == "custom" and op.shape.stroke_args is None for op in glyphs)

    def test_back_and_arrow_glyphs_are_stroked(self, rig):
        rig.console.open(c.DIAG)
        glyphs = glyph_ops(rig.frame())
        assert len(glyphs) == len(icons.LINE_GLYPHS["back"]) + len(icons.LINE_GLYPHS["arrow"])
        stroke = icons.GLYPH_STROKE * render.GLYPH_SCALE
        assert all(op.shape.stroke_args[0] == pytest.approx(stroke) for op in glyphs)

    def test_glyph_sits_between_letter_and_label(self, rig):
        s = rig.frame()
        letter = s.text_ops("A")[-1]
        text = text_op(s, "Prev")
        first = glyph_ops(s)[0]
        x = first.transform.apply(0, 0)[0]
        assert letter.x < x < text.x


# -- the lists


def row_tops(screen):
    """The y of every row drawn, from the rows' fills."""
    return [op.shape.args[1] for op in rrects(screen, L.LIST_W, L.ROW_H) if op.shape.stroke_args is None]


def row_box(screen, y, flags):
    return [
        op
        for op in rrects(screen, L.LIST_W, L.ROW_H, y)
        if op.shape.stroke_args is not None and op.shape.stroke_args[1] == flags
    ]


class TestMenu:
    def test_lists_its_items_with_the_first_selected(self, rig):
        rig.console.open(c.MENU)
        s = rig.frame()
        title = text_op(s, "Menu")
        assert title.x == L.LIST_X + 2
        for label in ("Devices", "LEDs", "Theme", "Diagnostics", "Buy me a coffee"):
            assert text_op(s, label).pen == ui_pen(MACCHIATO, "text")
        for sub in ("6 available", "On", "Macchiato", "Simulator"):
            assert text_op(s, sub)
        # All five rows fit the list without scrolling.
        assert row_tops(s) == [L.LIST_Y + i * L.ROW_PITCH for i in range(5)]
        assert row_tops(s)[-1] + L.ROW_H <= L.LIST_Y + L.LIST_H
        (ring,) = rrects(s, L.LIST_W, L.ROW_H)[2:3]
        assert ring.shape.stroke_args[1] == render.OUTER
        assert ring.pen == ui_pen(MACCHIATO, "lavender")
        assert ring.shape.args[1] == L.LIST_Y

    def test_selection_follows_the_down_button(self, rig):
        rig.console.open(c.MENU)
        rig.press(b.DOWN)
        s = rig.frame()
        assert row_box(s, L.LIST_Y + L.ROW_PITCH, render.OUTER)
        assert row_box(s, L.LIST_Y, render.OUTER) == []

    def test_rows_are_clipped_to_the_list(self, rig):
        rig.console.open(c.MENU)
        s = rig.frame()
        rows = rrects(s, L.LIST_W, L.ROW_H)
        assert all(op.clip == LIST_WINDOW for op in rows)
        assert text_op(s, "Back").clip == FULL_SCREEN

    def test_shows_the_scroll_hint(self, rig):
        rig.console.open(c.MENU)
        s = rig.frame()
        hint = [op for op in s.shapes("custom") if op.shape.args[0][0] == pytest.approx(312.4)]
        assert len(hint) == 2
        assert all(op.pen == ui_pen(MACCHIATO, "overlay0") for op in hint)


class TestDevices:
    def test_badge_counts_the_devices_at_the_right(self, rig):
        rig.console.open(c.DEVICES)
        s = rig.frame()
        badge = text_op(s, "6 available")
        (pill,) = rrects(s, h=L.BADGE_H, y=L.LIST_HEAD_MIDDLE - L.BADGE_H / 2)
        assert pill.shape.args[0] + pill.shape.args[2] == pytest.approx(L.LIST_X + L.LIST_W - 2)
        assert badge.x == pytest.approx(pill.shape.args[0] + 5)

    def test_active_row_is_tinted_and_restricted_rows_fade(self, rig):
        rig.console.open(c.DEVICES)
        s = rig.frame()
        fills = [op for op in rrects(s, L.LIST_W, L.ROW_H) if op.shape.stroke_args is None]
        assert fills[0].pen == ui_pen(MACCHIATO, "mauve", render.ACTIVE_ROW)
        assert all(op.pen == ui_pen(MACCHIATO, "glass") for op in fills[1:])
        assert text_op(s, "Active").pen == ui_pen(MACCHIATO, "mauve")
        restricted = s.text_ops("Kitchen Speaker")[0]
        assert restricted.alpha == render.DIM_ROW
        assert fills[-1].alpha == render.DIM_ROW
        assert text_op(s, "MacBook Pro M4").alpha == 255

    def test_a_switch_in_progress_is_peach(self, rig):
        rig.console.open(c.DEVICES)
        rig.press(b.DOWN)
        rig.press(b.B)
        s = rig.frame()
        connecting = text_op(s, "Connecting...")
        assert connecting.pen == ui_pen(MACCHIATO, "peach")
        y = L.LIST_Y + L.ROW_PITCH
        (border,) = row_box(s, y, render.INNER)
        assert border.pen == ui_pen(MACCHIATO, "peach")

    def test_long_names_stop_before_the_detail(self, rig):
        rig.console.devices()[1].name = "A Computer Named After Every Planet In The Solar System"
        rig.console.open(c.DEVICES)
        s = rig.frame()
        (name, _) = [op for op in s.of("text") if op.text.startswith("A Computer")]
        sub = text_op(s, "Computer")
        assert name.text.endswith("...")
        assert right_edge(name, bold=True) <= sub.x - 7 + 1e-9

    def test_a_long_list_scrolls_to_the_selection_and_skips_hidden_rows(self, rig):
        devices = rig.console.devices()
        for i in range(10):
            devices.append(Device("x%d" % i, "Extra %d" % i, "Speaker", supports_volume=True))
        rig.console.open(c.DEVICES)
        for _ in range(len(devices) - 1):
            rig.press(b.DOWN)
        s = rig.frame()
        tops = row_tops(s)
        assert tops
        assert all(y + L.ROW_H > L.LIST_Y and y < L.LIST_Y + L.LIST_H for y in tops)
        assert tops[-1] + L.ROW_H == pytest.approx(L.LIST_Y + L.LIST_H)
        assert row_box(s, tops[-1], render.OUTER)
        labels = [op.text for op in s.of("text") if op.size == L.ROW_SIZE]
        assert "Extra 9" in labels
        assert not [label for label in labels if label.startswith("Bang")]

    def test_scroll_starts_over_on_another_screen(self, rig):
        devices = rig.console.devices()
        for i in range(10):
            devices.append(Device("x%d" % i, "Extra %d" % i, "Speaker", supports_volume=True))
        rig.console.open(c.DEVICES)
        for _ in range(8):
            rig.press(b.DOWN)
        rig.frame()
        rig.console.back()
        rig.frame()
        rig.console.open(c.DEVICES)
        rig.console.selection[c.DEVICES] = 6
        s = rig.frame()
        assert row_box(s, L.LIST_Y + L.LIST_H - L.ROW_H, render.OUTER)

    @pytest.mark.parametrize(
        ("known", "text"), [(True, view.NO_DEVICES_TEXT), (False, view.LOOKING_TEXT)], ids=["none", "looking"]
    )
    def test_no_devices_shows_a_dashed_card(self, rig, known, text):
        rig.console.model.devices = []
        rig.console.engine.devices_known = lambda: known
        rig.console.open(c.DEVICES)
        s = rig.frame()
        dashes = [op for op in s.shapes("custom") if op.shape.stroke_args == (1.3, render.BUTT_OPEN)]
        assert len(dashes) > 20
        assert all(op.pen == ui_pen(MACCHIATO, "overlay0") for op in dashes)
        for op in dashes:
            for x, y in op.shape.args:
                assert L.LIST_X <= x <= L.LIST_X + L.LIST_W
                assert y >= L.LIST_Y
        lines = [op for op in s.of("text") if op.size == L.EMPTY_SIZE and L.LIST_Y < op.y < L.KEY_Y]
        assert all(op.pen == ui_pen(MACCHIATO, "subtext0") for op in lines)
        assert " ".join(op.text for op in lines) == text
        for op in lines:
            assert (op.x + right_edge(op)) / 2 == pytest.approx(L.LIST_X + L.LIST_W / 2)
        assert row_tops(s) == []

    def test_setup_explains_itself_instead_of_listing(self, live):
        live.console.open(c.DEVICES)
        s = live.frame()
        words = " ".join(op.text for op in s.of("text") if op.size == L.EMPTY_SIZE and L.LIST_Y < op.y < L.KEY_Y)
        assert words == c.CONN_TEXT[c.SETUP]

    def test_empty_card_lines_are_balanced(self, rig):
        rig.console.model.devices = []
        rig.console.engine.devices_known = lambda: True
        rig.console.open(c.DEVICES)
        s = rig.frame()
        lines = [op.text for op in s.of("text") if op.size == L.EMPTY_SIZE and L.LIST_Y < op.y < L.KEY_Y]
        assert lines == ["No devices found - open Spotify on", "your phone, computer, or speaker."]


class TestDiagnostics:
    def test_readings_without_a_banner_when_connected(self, rig):
        rig.console.open(c.DIAG)
        s = rig.frame()
        labels = [label for label, _ in view.diag_rows(rig.console, rig.now)]
        for label in labels:
            assert text_op(s, label).x == L.LIST_X
        assert text_op(s, "Simulator")
        assert [op for op in s.shapes("rrect") if op.pen == ui_pen(MACCHIATO, "red", render.BANNER)] == []

    def test_setup_shows_a_red_banner_first(self, live):
        live.console.open(c.DIAG)
        s = live.frame()
        (banner,) = [op for op in s.shapes("rrect") if op.pen == ui_pen(MACCHIATO, "red", render.BANNER)]
        assert banner.shape.args[1] == L.LIST_Y
        lines = [op for op in s.of("text") if op.size == L.DIAG_SIZE and op.pen == ui_pen(MACCHIATO, "red")]
        assert " ".join(op.text for op in lines[::2]) == view.SETUP_BANNER
        assert all(right_edge(op, bold=True) <= L.LIST_X + L.BLOCK_PAD_X + L.BLOCK_TEXT_W for op in lines)
        assert banner.shape.args[3] == pytest.approx(L.banner_height(len(lines) // 2))

    def test_an_empty_log_shows_a_dash(self, rig):
        rig.log.entries.clear()
        rig.console.open(c.DIAG)
        s = rig.frame()
        (dash,) = [op for op in s.text_ops("-") if op.size == L.LOG_SIZE]
        assert dash.x == L.LIST_X + L.BLOCK_PAD_X

    def test_long_log_lines_wrap_within_the_block(self, rig):
        rig.log.write("info", "x" * 200)
        rig.console.open(c.DIAG)
        rig.console.diag_scroll = 100_000
        s = rig.frame()
        pieces = [op for op in s.of("text") if op.size == L.LOG_SIZE and "xxx" in op.text]
        assert len(pieces) > 1
        assert "".join(op.text for op in pieces).count("x") == 200
        assert all(right_edge(op) <= L.LIST_X + L.BLOCK_PAD_X + L.BLOCK_TEXT_W for op in pieces)

    def test_scrolling_is_bounded_by_the_content(self, rig):
        for i in range(30):
            rig.log.write("info", "event %d" % i)
        rig.console.open(c.DIAG)
        rig.console.diag_scroll = 100_000
        s = rig.frame()
        lines = len(rig.log.entries)
        height = L.diag_height(0, lines)
        assert rig.console.diag_max == math.ceil(height - L.LIST_H)
        assert rig.console.diag_scroll == rig.console.diag_max
        assert s.text_ops("Wi-Fi") == []
        assert any(op.text.endswith("event 0") for op in s.of("text"))

    def test_short_content_does_not_scroll(self, rig):
        rig.log.entries.clear()
        rig.console.open(c.DIAG)
        rig.console.diag_scroll = 50
        rig.frame()
        assert rig.console.diag_max == max(0, math.ceil(L.diag_height(0, 1) - L.LIST_H))
        assert rig.console.diag_scroll == rig.console.diag_max


BMC_YELLOW = render.rgb(theme.BMC_YELLOW)
BUTTON_WINDOW = pv.rect(L.COFFEE_LEFT, L.COFFEE_BUTTON_Y + L.COFFEE_BUTTON_R, L.COFFEE_BUTTON_W, 16)
BUTTON_TEXT = "buymeacoffee.com/georgiosnikitas"
# How the fake wraps the note: one balanced paragraph per sentence.
BODY_LINES = ["Every coffee keeps", "the music playing.", "Scan to queue one up."]


def coffee(rig, name=MACCHIATO):
    rig.console.theme = name
    rig.console.open(c.COFFEE)
    return rig.frame()


def blit_of(screen, img):
    (op,) = [op for op in screen.of("blit") if op.img is img]
    return op


def logo_ops(rig, screen, box):
    """The ``(coffee, cup)`` ops of the logo fitted to ``box``."""
    scale = L.fit_box(bmc.VIEW, box)[0]
    coffee_shape, cup_shape = rig.renderer.icons[("bmc", scale)]
    (coffee_op,) = [op for op in screen.of("shape") if op.shape is coffee_shape]
    (cup_op,) = [op for op in screen.of("shape") if op.shape is cup_shape]
    return coffee_op, cup_op


def inside(point, path):
    """Whether ``point`` is inside the closed polygon ``path`` (even-odd)."""
    x, y = point
    hit = False
    for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1], strict=True):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def signed_area(path):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1], strict=True)) / 2


class TestCoffee:
    def test_card_sits_in_a_yellow_ring_over_a_yellow_glow(self, rig):
        s = coffee(rig)
        card = blit_of(s, rig.renderer.qr)
        assert (card.x, card.y) == (L.QR_CARD_X, L.QR_CARD_Y) == (15, 55)
        (ring,) = rrects(s, L.QR_CARD + 4, L.QR_CARD + 4)
        assert ring.shape.args == (13, 53, 111, 111, 12)
        assert ring.pen == BMC_YELLOW
        img, pad = rig.renderer.shadows["qr-glow"]
        glow = blit_of(s, img)
        assert (glow.x, glow.y) == (15 - pad, 55 + L.QR_GLOW_Y - pad)
        (op,) = img.of("shape")
        assert op.pen == render.with_alpha(theme.BMC_YELLOW, render.QR_GLOW)
        assert op.shape.args == (pad, pad, L.QR_CARD, L.QR_CARD, L.QR_RADIUS)
        assert [op.radius for op in img.of("blur")] == [L.shadow_blur(L.QR_GLOW_BLUR)]
        # CSS paints the glow under the ring, and the ring under the card.
        assert index(s, glow) < index(s, ring) < index(s, card)

    @pytest.mark.parametrize("name", [MACCHIATO, LATTE])
    def test_logo_is_the_themes_text_colour_filled_with_yellow_coffee(self, rig, name):
        s = coffee(rig, name)
        coffee_op, cup_op = logo_ops(rig, s, L.BMC_LOGO)
        assert cup_op.pen == ui_pen(name, "text")
        assert coffee_op.pen == BMC_YELLOW
        assert index(s, coffee_op) < index(s, cup_op)
        # The cup's hole is a second contour of the same shape, so it stays open.
        assert len(cup_op.shape.paths) == len(bmc.CUP) == 2
        assert len(coffee_op.shape.paths) == len(bmc.COFFEE) == 1

    def test_logo_fits_its_box_centred_above_the_note(self, rig):
        s = coffee(rig)
        coffee_op, cup_op = logo_ops(rig, s, L.BMC_LOGO)
        logo_top = L.coffee_tops(len(BODY_LINES))[0]
        left = L.COFFEE_CENTRE - L.BMC_LOGO[0] / 2
        for op in (coffee_op, cup_op):
            x, y = op.transform.apply(0, 0)
            assert (x, y) == pytest.approx((left + 0.1, logo_top))
            for path in op.shape.paths:
                for px, py in path:
                    assert left <= x + px <= left + L.BMC_LOGO[0]
                    assert logo_top <= y + py <= logo_top + L.BMC_LOGO[1]
        scale = L.fit_box(bmc.VIEW, L.BMC_LOGO)[0]
        assert cup_op.transform.apply(bmc.VIEW[0] * scale / 2, 0)[0] == pytest.approx(L.COFFEE_CENTRE)

    def test_logo_glows_yellow_two_pixels_down(self, rig):
        s = coffee(rig)
        scale, dx, dy = L.fit_box(bmc.VIEW, L.BMC_LOGO)
        img, pad = rig.renderer.shadows[("bmc-glow", scale)]
        glow = blit_of(s, img)
        x = L.COFFEE_CENTRE - L.BMC_LOGO[0] / 2 + dx
        y = L.coffee_tops(len(BODY_LINES))[0] + dy + L.BMC_GLOW_Y
        assert (glow.x, glow.y) == (int(x) - pad, int(y) - pad)
        assert index(s, glow) < index(s, logo_ops(rig, s, L.BMC_LOGO)[0])
        shapes = img.of("shape")
        assert [op.shape for op in shapes] == list(rig.renderer.icons[("bmc", scale)])
        assert {op.pen for op in shapes} == {render.with_alpha(theme.BMC_YELLOW, render.BMC_GLOW)}
        assert all(op.transform.apply(0, 0) == (pad, pad) for op in shapes)
        assert [op.radius for op in img.of("blur")] == [L.shadow_blur(L.BMC_GLOW_BLUR)]
        assert (img.width, img.height) == (int(35 * scale) + 2 * pad, int(50 * scale) + 2 * pad)

    @pytest.mark.parametrize("name", [MACCHIATO, LATTE])
    def test_lead_and_body_are_centred_in_the_column_under_the_logo(self, rig, name):
        s = coffee(rig, name)
        _, lead_top, body_top = L.coffee_tops(len(BODY_LINES))
        lead = s.text_ops(render.COFFEE_LEAD_TEXT)
        assert [op.x for op in lead] == [
            L.COFFEE_CENTRE - width(render.COFFEE_LEAD_TEXT, L.COFFEE_LEAD, True) / 2 + shift
            for shift in (0, L.BOLD_SHIFT)
        ]
        assert lead[0].y == pytest.approx(L.text_top(L.line_middle(lead_top, L.COFFEE_LEAD, L.COFFEE_LINE), 13))
        assert {op.pen for op in lead} == {ui_pen(name, "text")}
        body = [op for op in s.of("text") if op.size == L.COFFEE_BODY and L.LIST_Y < op.y < L.COFFEE_BUTTON_Y]
        assert [op.text for op in body] == BODY_LINES
        for i, op in enumerate(body):
            assert op.pen == ui_pen(name, "subtext0")
            assert op.x + width(op.text, op.size) / 2 == pytest.approx(L.COFFEE_CENTRE)
            assert op.x >= L.COFFEE_X
            assert right_edge(op) <= L.COFFEE_RIGHT
            middle = L.line_middle(body_top + i * L.COFFEE_BODY * L.COFFEE_LINE, L.COFFEE_BODY, L.COFFEE_LINE)
            assert op.y == pytest.approx(L.text_top(middle, L.COFFEE_BODY))

    def test_each_sentence_starts_a_line_and_is_balanced(self, rig):
        s = coffee(rig)
        body = [op.text for op in s.of("text") if op.size == L.COFFEE_BODY and op.pen == ui_pen(MACCHIATO, "subtext0")]
        assert body == BODY_LINES

    def test_button_is_yellow_with_a_glow(self, rig):
        s = coffee(rig)
        (fill,) = rrects(s, L.COFFEE_BUTTON_W, L.COFFEE_BUTTON_H, L.COFFEE_BUTTON_Y)
        assert fill.shape.args == (14, 172, 292, 25, 9)
        assert fill.pen == BMC_YELLOW
        assert fill.shape.stroke_args is None
        img, pad = rig.renderer.shadows["button-glow"]
        glow = blit_of(s, img)
        assert (glow.x, glow.y) == (14 - pad, 172 + L.BUTTON_GLOW_Y - pad)
        (op,) = img.of("shape")
        assert op.pen == render.with_alpha(theme.BMC_YELLOW, render.BUTTON_GLOW)
        assert op.shape.args == (pad, pad, 292, 25, 9)
        assert index(s, glow) < index(s, fill)

    def test_button_band_is_its_bottom_edge_and_nothing_else(self, rig):
        s = coffee(rig)
        (band,) = [op for op in s.of("shape") if op.pen == render.BMC_BAND]
        assert band.pen == render.with_alpha(theme.BMC_INK, render.BUTTON_BAND)
        assert band.clip == BUTTON_WINDOW
        outline, lifted = (list(path) for path in band.shape.paths)
        assert lifted == [(x, y - L.COFFEE_BUTTON_BAND) for x, y in reversed(outline)]
        # Wound against each other, so non-zero fills it as even-odd does.
        assert signed_area(outline) * signed_area(lifted) < 0
        filled = set()
        for py in range(168, 198):
            for px in range(14, 306):
                point = (px + 0.5, py + 0.5)
                in_button, in_lifted = inside(point, outline), inside(point, lifted)
                in_window = 181 <= py < 197
                if in_button != in_lifted:
                    # The band, all in the window; the copy's spill, all out of it.
                    assert in_window == in_button, point
                if in_window and in_button != in_lifted:
                    filled.add((px, py))
        assert min(py for _, py in filled) >= L.COFFEE_BUTTON_Y + L.COFFEE_BUTTON_H - L.COFFEE_BUTTON_R
        assert {(px, 196) for px in range(23, 297)} <= filled
        assert {(px, 194) for px in range(23, 297)}.isdisjoint(filled)
        assert s.clip == FULL_SCREEN
        later = s.ops[index(s, band) + 1 :]
        assert later
        assert all(op.clip == FULL_SCREEN for op in later)

    def test_button_has_the_ink_cup_and_the_link_centred_together(self, rig):
        s = coffee(rig)
        text = s.text_ops(BUTTON_TEXT)
        assert [op.x - text[0].x for op in text] == pytest.approx([0, L.BOLD_SHIFT])
        assert {op.pen for op in text} == {render.BMC_INK}
        assert text[0].size == L.COFFEE_BUTTON_SIZE
        assert text[0].y == L.text_top(172 + 25 / 2, 11)
        text_w = width(BUTTON_TEXT, 11, True)
        logo_x, text_x = L.coffee_button(text_w)
        assert text[0].x == text_x
        assert (logo_x + text_x + text_w) / 2 == pytest.approx(160)
        coffee_op, cup_op = logo_ops(rig, s, L.BUTTON_LOGO)
        assert (cup_op.pen, coffee_op.pen) == (render.BMC_INK, render.BMC_WHITE)
        scale, dx, dy = L.fit_box(bmc.VIEW, L.BUTTON_LOGO)
        for op in (coffee_op, cup_op):
            assert op.transform.apply(0, 0) == pytest.approx((logo_x + dx, 172 + (25 - 15.5) / 2 + dy))
        (band,) = [op for op in s.of("shape") if op.pen == render.BMC_BAND]
        assert index(s, band) < index(s, coffee_op) < index(s, cup_op) < index(s, text[0])

    def test_long_link_is_cut_to_the_buttons_room(self, rig, monkeypatch):
        monkeypatch.setattr(render, "COFFEE_URL_TEXT", "x" * 60)
        s = coffee(rig)
        (op, _) = [op for op in s.of("text") if op.pen == render.BMC_INK]
        assert op.text.endswith("...")
        assert width(op.text, 11, True) <= L.COFFEE_BUTTON_ROOM
        assert op.x >= L.COFFEE_LEFT + L.COFFEE_BUTTON_R + L.BUTTON_LOGO[0] + L.BUTTON_GAP

    def test_no_scroll_hint_or_list_clip(self, rig):
        s = coffee(rig)
        assert [op for op in s.shapes("custom") if op.shape.args[0][0] == pytest.approx(312.4)] == []
        assert all(op.clip != LIST_WINDOW for op in s.ops)

    def test_glows_and_logos_are_made_once_and_again_after_memory_runs_out(self, rig):
        coffee(rig)
        renderer = rig.renderer
        made = list(pv.image.created)
        shapes = dict(renderer.icons)
        for _ in range(2):
            rig.frame()
        assert pv.image.created == made
        assert all(renderer.icons[key] is value for key, value in shapes.items())
        renderer.drop_caches()
        s = rig.frame()
        assert len(pv.image.created) > len(made)
        assert renderer.shadows["qr-glow"] is not None
        assert logo_ops(rig, s, L.BMC_LOGO)[1].shape is not shapes[("bmc", 0.68)][1]

    def test_qr_card_is_drawn_once(self, rig):
        rig.console.open(c.COFFEE)
        for _ in range(3):
            rig.frame()
        (card,) = created(L.QR_CARD, L.QR_CARD)
        modules = [op for op in card.of("rect") if op.pen == render.rgb(render.BLACK)]
        assert len(modules) == len(qr.runs(qr.modules()))
        at = L.qr_offset(qr.SIZE)
        for op in modules:
            x, y, w, h = op.box
            assert at <= x
            assert x + w <= at + qr.SIZE * L.QR_MODULE
            assert at <= y
            assert y + h <= at + qr.SIZE * L.QR_MODULE
        (corners,) = card.of("shape")
        assert corners.pen == render.rgb(render.WHITE)
        assert corners.shape.args == (0, 0, L.QR_CARD, L.QR_CARD, L.QR_RADIUS)


# -- the toast


def toast_box(screen):
    return [op for op in rrects(screen, y=None) if op.shape.args[4:] == (10,) and op.shape.args[1] < 50]


class TestToast:
    def test_fades_in(self, rig):
        rig.console.show("Hello")
        assert toast_box(rig.frame()) == []
        rig.clock.t += motion.FADE_MS // 2
        (box,) = toast_box(rig.frame())
        assert 0 < box.alpha < 255
        assert box.shape.args[1] < 30
        rig.clock.t += motion.FADE_MS
        (box,) = toast_box(rig.frame())
        assert box.alpha == 255
        assert box.shape.args[1] == 30

    @pytest.mark.parametrize(
        ("tone", "colour"), [(c.NEUTRAL, "mauve"), (c.SUCCESS, "green"), (c.PENDING, "peach"), (c.ERROR, "red")]
    )
    def test_colour_follows_the_tone(self, rig, tone, colour):
        rig.console.show("Hello", tone)
        s = rig.frame_after(motion.FADE_MS)
        (box,) = toast_box(s)
        assert box.pen == ui_pen(MACCHIATO, colour)
        assert text_op(s, "Hello").pen == ui_pen(MACCHIATO, "on_accent")

    def test_centred_with_its_text_inside(self, rig):
        rig.console.show("Theme: Latte")
        s = rig.frame_after(motion.FADE_MS)
        (box,) = toast_box(s)
        x, _, w = box.shape.args[:3]
        assert x + w / 2 == pytest.approx(L.W / 2)
        text = text_op(s, "Theme: Latte")
        assert text.x == pytest.approx(x + 9)
        assert right_edge(text, bold=True) == pytest.approx(x + w - 9)

    def test_two_lines_are_balanced_centred_and_fill_the_toast(self, rig):
        rig.console.show("Previous didn't go through - that speaker can't be controlled from here.", c.ERROR)
        s = rig.frame_after(motion.FADE_MS)
        (box,) = toast_box(s)
        x, y, w, h = box.shape.args[:4]
        line_h = L.TOAST_SIZE * L.NORMAL_LINE
        assert (x, w) == (10, 300)
        assert h == pytest.approx(2 * line_h + 8)
        lines = [op for op in s.of("text") if op.size == L.TOAST_SIZE and 30 < op.y < 70][::2]
        assert [op.text for op in lines] == [
            "Previous didn't go through - that",
            "speaker can't be controlled from here.",
        ]
        for i, op in enumerate(lines):
            assert (op.x + right_edge(op, bold=True)) / 2 == pytest.approx(L.W / 2)
            assert op.y == pytest.approx(L.text_top(L.line_middle(y + 4 + i * line_h, L.TOAST_SIZE), L.TOAST_SIZE))

    def test_more_than_two_lines_keep_two_and_cut_the_rest(self, rig):
        text = "Couldn't reach Spotify. " * 5
        rig.console.show(text)
        s = rig.frame_after(motion.FADE_MS)
        (box,) = toast_box(s)
        assert box.shape.args[3] == pytest.approx(2 * L.TOAST_SIZE * L.NORMAL_LINE + 8)
        first, second = [op.text for op in s.of("text") if op.size == L.TOAST_SIZE and 30 < op.y < 70][::2]
        assert first == L.wrap(text, render.TOAST_ROOM, lambda t: width(t, L.TOAST_SIZE, True))[0]
        assert second.endswith("...")
        assert all(width(line, L.TOAST_SIZE, True) <= render.TOAST_ROOM for line in (first, second))

    def test_drawn_over_the_keys_last(self, rig):
        rig.console.show("Hello")
        s = rig.frame_after(motion.FADE_MS)
        assert s.texts()[-2:] == ["Hello", "Hello"]

    def test_shadow_is_made_once_per_width(self, rig):
        rig.console.show("Hello")
        rig.frame_after(motion.FADE_MS)
        made = len(pv.image.created)
        rig.frame()
        assert len(pv.image.created) == made
        rig.console.show("Hello there")
        rig.frame()
        assert len(pv.image.created) == made + 1
        rig.console.show("Couldn't reach Spotify. " * 3)
        rig.frame()
        assert len(pv.image.created) == made + 2

    def test_a_replacement_shows_at_once(self, rig):
        rig.console.show("Hello")
        rig.frame_after(motion.FADE_MS)
        rig.console.show("Bye", c.SUCCESS)
        s = rig.frame()
        (box,) = toast_box(s)
        assert box.alpha == 255
        assert box.shape.args[1] == 30
        assert text_op(s, "Bye")

    def test_fades_out_over_its_last_moments(self, rig):
        rig.console.show("Hello")
        rig.frame()
        rig.clock.t = rig.console.toast.until_ms - motion.FADE_MS // 2
        (box,) = toast_box(rig.frame())
        assert 0 < box.alpha < 255

    def test_gone_after_its_time(self, rig):
        rig.console.show("Hello")
        rig.frame()
        rig.run(c.TOAST_MS + 100)
        assert toast_box(rig.frame()) == []


# -- themes and caches


class TestTheme:
    def test_palettes_differ_between_themes(self, rig):
        dark = text_op(rig.frame(), CLOCK_TEXT).pen
        rig.console.toggle_theme()
        rig.quiet()
        light = text_op(rig.frame(), CLOCK_TEXT).pen
        assert dark == ui_pen(MACCHIATO, "text")
        assert light == ui_pen(LATTE, "text")
        assert dark != light

    def test_backdrop_is_painted_once_and_blitted_every_frame(self, rig):
        for _ in range(3):
            s = rig.frame()
        (backdrop,) = created(L.W, L.H)[1:]
        assert s.ops[0].kind == "blit"
        assert s.ops[0].img is backdrop
        assert (s.ops[0].x, s.ops[0].y) == (0, 0)
        assert backdrop.font == "mona-sans"
        assert "".join(op.text for op in backdrop.of("text"))[::2] == "TuftLoco"

    def test_backdrop_glows_with_the_cover_accent(self, rig):
        rig.frame()
        design = covers.design_for(rig.console.model.track)
        accent = covers.accent_of(design, theme.COVER[MACCHIATO])
        ambient = rig.screen.ops[0].img.of("rect")[1].pen
        assert ambient.stops[0][1] == render.with_alpha(accent, 51)

    def test_a_theme_change_repaints_backdrop_and_covers(self, rig):
        rig.frame()
        rig.frame()
        assert len(created(L.W, L.H)) == 2
        assert len(created(L.ART, L.ART)) == 1
        rig.console.toggle_theme()
        rig.frame()
        assert len(created(L.W, L.H)) == 3
        assert len(created(L.ART, L.ART)) == 2
        backdrop = rig.screen.ops[0].img
        assert backdrop.of("rect")[0].pen.stops[1][1] == ui_pen(LATTE, "base")

    def test_a_new_cover_accent_repaints_the_backdrop(self, rig):
        first = rig.frame().ops[0].img
        rig.console.model.track = None
        second = rig.frame().ops[0].img
        assert len(created(L.W, L.H)) == 3
        accent = covers.accent_of(covers.design_for(None), theme.COVER[MACCHIATO])
        assert second is not first
        assert second.of("rect")[1].pen.stops[0][1] == render.with_alpha(accent, 51)

    def test_without_memory_for_a_backdrop_it_paints_straight_on_the_screen(self, rig):
        pv.image.fail_sizes.add((L.W, L.H))
        s = rig.frame()
        assert s.ops[0].kind == "rect"
        assert s.ops[0].box == (0, 0, L.W, L.H)
        top = L.text_top(L.HEADER_MIDDLE, L.BRAND_SIZE)
        brand = [op.text for op in s.of("text") if op.size == L.BRAND_SIZE and op.y == pytest.approx(top)]
        assert "".join(brand[::2]) == "TuftLoco"
        assert text_op(s, CLOCK_TEXT)
        pv.image.fail_sizes.clear()
        assert rig.frame().ops[0].kind == "rect"


class TestOutOfMemory:
    def test_a_frame_that_runs_out_of_memory_drops_the_caches_and_the_next_one_recovers(self, rig, monkeypatch):
        rig.frame()
        assert rig.renderer.covers and rig.renderer.backdrop is not None
        calls = []

        def fail_once(*args):
            calls.append(args)
            raise MemoryError

        monkeypatch.setattr(rig.renderer, "paint_keys", fail_once)
        rig.frame()
        assert calls
        assert rig.renderer.covers == {}
        assert rig.renderer.backdrop is None
        monkeypatch.undo()
        s = rig.frame()
        assert rig.renderer.backdrop is not None
        assert s.ops[0].img is rig.renderer.backdrop
        assert key_letters(s)

    def test_running_out_of_memory_while_switching_theme_finishes_the_switch_next_frame(self, rig, monkeypatch):
        rig.frame()
        rig.console.toggle_theme()
        real = render.brush.gradient

        def fail(*args, **kwargs):
            raise MemoryError

        monkeypatch.setattr(render.brush, "gradient", fail)
        rig.frame()
        assert rig.renderer.ui is theme.UI[LATTE]
        monkeypatch.setattr(render.brush, "gradient", real)
        rig.quiet()
        s = rig.frame()
        assert text_op(s, CLOCK_TEXT).pen == ui_pen(LATTE, "text")
        assert rig.renderer.eq_brushes[0].stops[0][1] == ui_pen(LATTE, "pink")


class TestTextCaches:
    def test_width_cache_stays_bounded(self, rig):
        r = rig.renderer
        for i in range(3 * render.CACHE_LIMIT):
            assert r.width("w%d" % i, 9) == width("w%d" % i, 9)
        assert len(r.widths) <= render.CACHE_LIMIT + 1

    def test_fit_cache_stays_bounded(self, rig):
        r = rig.renderer
        for i in range(3 * render.CACHE_LIMIT):
            r.fit("text %d" % i, 9, 100)
        assert len(r.fits) <= render.CACHE_LIMIT + 1

    def test_wrap_cache_stays_bounded(self, rig):
        r = rig.renderer
        for i in range(3 * render.CACHE_LIMIT):
            r.wrap("some words %d" % i, 9, 40)
        assert len(r.wraps) <= render.CACHE_LIMIT + 1

    def test_empty_text_has_no_width_even_bold(self, rig):
        assert rig.renderer.width("", 9, True) == 0

    @pytest.mark.parametrize("room", [100.9, 100.3, 99.5])
    def test_fit_cuts_to_the_room(self, rig, room):
        line = rig.renderer.fit("x" * 30, 10, room, True)
        assert line.endswith("...")
        assert rig.renderer.width(line, 10, True) <= room

    def test_fit_cuts_to_the_room_after_fitting_a_slightly_wider_room(self, rig):
        rig.renderer.fit("x" * 30, 10, 100.9, True)
        line = rig.renderer.fit("x" * 30, 10, 100.3, True)
        assert rig.renderer.width(line, 10, True) <= 100.3


# -- the module's helpers


class TestHelpers:
    def test_rgb_is_opaque_unless_told_otherwise(self):
        assert render.rgb((1, 2, 3)) == pv.Colour(1, 2, 3, 255)
        assert render.rgb((1, 2, 3, 4)) == pv.Colour(1, 2, 3, 4)

    def test_sample_accent_averages_a_grid(self):
        img = painted(100, 100, (0, 50, (255, 0, 0)), (50, 50, (0, 0, 255)))
        assert render.sample_accent(img) == (102, 0, 153)

    def test_sample_accent_of_a_plain_image_is_its_colour(self):
        assert render.sample_accent(painted(64, 48, (0, 64, (12, 34, 56)))) == (12, 34, 56)

    def test_shrink_scales_in_two_bilinear_steps(self):
        art = pv.image(300, 300)
        small = render.shrink(art, 32)
        assert (small.width, small.height) == (32, 32)
        middle = small.of("rect")[0].pen.img
        assert (middle.width, middle.height) == (64, 64)
        first = middle.of("rect")[0].pen
        assert first.img is art
        assert first.filter == pv.image.BILINEAR
        assert first.transform.apply(300, 300) == pytest.approx((64, 64))
        assert small.of("rect")[0].pen.transform.apply(64, 64) == pytest.approx((32, 32))

    @pytest.mark.parametrize(("css_blur", "radius"), [(0, None), (1, None), (5, 2), (10, 4)])
    def test_blurred_pads_and_blurs_as_css_does(self, css_blur, radius):
        calls = []
        img, pad = render.blurred(20.7, 10, lambda img, pad: calls.append(pad), css_blur)
        assert calls == [pad]
        assert pad == L.shadow_pad(css_blur)
        assert (img.width, img.height) == (20 + 2 * pad, 10 + 2 * pad)
        blurs = [op.radius for op in img.of("blur")]
        assert blurs == ([] if radius is None else [radius])

    @pytest.mark.parametrize("circle", [False, True])
    def test_shadow_is_a_black_shape_in_the_padding(self, circle):
        img, pad = render.shadow(40, 40, 6, 10, 128, circle)
        (op,) = img.of("shape")
        assert op.pen == pv.Colour(0, 0, 0, 128)
        if circle:
            assert op.shape.kind == "circle"
            assert op.shape.args == (pad + 20, pad + 20, 20)
        else:
            assert op.shape.args == (pad, pad, 40, 40, 6)

    def test_shadow_takes_a_tone(self):
        img, _ = render.shadow(40, 20, 6, 10, 56, tone=theme.BMC_YELLOW)
        (op,) = img.of("shape")
        assert op.pen == render.with_alpha(theme.BMC_YELLOW, 56)

    @pytest.mark.parametrize(
        ("part", "kind", "flags"),
        [
            (("rrect", 1, 2, 3, 4, 0.5), "rrect", render.ROUND_CLOSED),
            (("circle", 8, 8, 2), "circle", render.ROUND_CLOSED),
            (("path", [(0, 0), (4, 4)], False), "custom", render.ROUND_OPEN),
            (("path", [(0, 0), (4, 4), (0, 4)], True), "custom", render.ROUND_CLOSED),
        ],
    )
    def test_icon_parts_become_scaled_strokes(self, part, kind, flags):
        s = render.part_shape(part, 2, 1.5)
        assert s.kind == kind
        assert s.stroke_args == (3, flags)
        if kind == "custom":
            assert s.args == tuple((2 * x, 2 * y) for x, y in part[1])
        else:
            assert s.args == tuple(2 * v for v in part[1:])

    @pytest.mark.parametrize("name", [MACCHIATO, LATTE])
    @pytest.mark.parametrize("design", range(4))
    def test_paint_cover_draws_every_op(self, design, name):
        palette = theme.COVER[name]
        target = pv.image(50, 50)
        render.paint_cover(target, design, palette, 50)
        ops = covers.ops(design, palette, 50)
        assert len(target.ops) == len(ops)
        background = target.ops[0]
        assert background.kind == "rect"
        assert background.box == (0, 0, 50, 50)
        assert background.pen.kind == pv.brush.RADIAL
        for op, drawn in zip(ops[1:], target.ops[1:], strict=True):
            assert drawn.pen == render.rgb(op[-1] if op[0] != "stroke" else op[3])
            if op[0] == "arc":
                assert drawn.shape.args[4:] == (op[5] + 90, op[6] + 90)
                assert drawn.shape.args[2] < op[3] < drawn.shape.args[3]
            elif op[0] in ("disc", "fill"):
                assert drawn.shape.stroke_args is None
            else:
                assert drawn.shape.stroke_args is not None

    @pytest.mark.parametrize(
        ("closed", "round_caps", "flags"),
        [
            (True, True, render.ROUND_CLOSED),
            (False, True, render.ROUND_OPEN),
            (True, False, render.CENTRED),
            (False, False, render.BUTT_OPEN),
        ],
    )
    def test_cover_strokes_keep_their_caps_and_closure(self, monkeypatch, closed, round_caps, flags):
        op = ("stroke", [(0, 0), (5, 5)], 2, (1, 2, 3, 255), closed, round_caps)
        monkeypatch.setattr(covers, "ops", lambda design, palette, size: [op])
        target = pv.image(10, 10)
        render.paint_cover(target, 0, {}, 10)
        assert target.ops[0].shape.stroke_args == (2, flags)

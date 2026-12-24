"""Draws the console with picovector, as the demo looks (demo/styles.css).

``view`` decides what every part says and ``layout`` where it goes; this
module only paints. Whatever never changes between frames (the backdrop,
the vinyl's grooves, shadows, covers, icon shapes) is drawn once and
cached; a theme change rebuilds the colours and drops the caches.

The font has one weight, so bold text is drawn twice, a little apart.
"""

import gc
import math

from picovector import brush, color, image, mat3, rect, shape, vec2

from loco import bmc, covers, icons, motion, qr, theme, typeset, view
from loco import buttons as b
from loco import console as c
from loco import layout as L

CACHE_LIMIT = 400

INNER = shape.ALIGN_INNER | shape.PATH_CLOSED | shape.JOIN_MITER | shape.CAP_BUTT
OUTER = shape.ALIGN_OUTER | shape.PATH_CLOSED | shape.JOIN_MITER | shape.CAP_BUTT
CENTRED = shape.ALIGN_CENTER | shape.PATH_CLOSED | shape.JOIN_MITER | shape.CAP_BUTT
ROUND_CLOSED = shape.ALIGN_CENTER | shape.PATH_CLOSED | shape.JOIN_ROUND | shape.CAP_ROUND
ROUND_OPEN = shape.ALIGN_CENTER | shape.PATH_OPEN | shape.JOIN_ROUND | shape.CAP_ROUND
BUTT_OPEN = shape.ALIGN_CENTER | shape.PATH_OPEN | shape.JOIN_MITER | shape.CAP_BUTT

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

# Opacities, out of 255.
DIM_WIFI = 71
DIM_EQ = 140
DIM_VOLUME = 102
DIM_ROW = 140
KEY_LETTER = 217
KEY_OFF = 0.38
ART_DIM = 0.45
LABEL_RING = 128
ACTIVE_ROW = 56
BANNER = 46
# The coffee screen's glows, in Buy Me a Coffee's yellow, and the button's
# inset band in its ink.
QR_GLOW = 56
BMC_GLOW = 77
BUTTON_GLOW = 51
BUTTON_BAND = 36

ART_DIM_MS = 300
VOLUME_MS = 120

LOGO_SCALE = 0.75
HEADER_ICON_SCALE = L.OUT_ICON / icons.ICON_VIEW
ROW_ICON = 14
ROW_ICON_SCALE = ROW_ICON / icons.ICON_VIEW
WIFI_SCALE = L.WIFI_W / icons.WIFI_VIEW[0]
GLYPH_SCALE = L.KEY_GLYPH / icons.GLYPH_VIEW
BOLT_SCALE = L.BOLT_W / icons.BOLT_VIEW[0]

KEY_NAMES = (b.A, b.B, b.C)
KEY_LETTERS = ("A", "B", "C")

# Spotify's covers are the only real artwork; this many samples a side
# give its ambient colour.
ACCENT_SAMPLES = 5

TOAST_ROOM = 300 - 18
COFFEE_LEAD_TEXT = "Enjoying TuftLoco?"
# Each sentence starts a line of its own.
COFFEE_BODY_TEXT = ("Every coffee keeps the music playing.", "Scan to queue one up.")
COFFEE_URL_TEXT = qr.URL[len("https://") :]

# The disc's sheen: white highlights at a quarter and three quarters round.
SHEEN = [
    (0, color.rgb(255, 255, 255, 0)),
    (0.2, color.rgb(255, 255, 255, 0)),
    (0.25, color.rgb(255, 255, 255, 31)),
    (0.3, color.rgb(255, 255, 255, 0)),
    (0.7, color.rgb(255, 255, 255, 0)),
    (0.75, color.rgb(255, 255, 255, 20)),
    (0.8, color.rgb(255, 255, 255, 0)),
    (1, color.rgb(255, 255, 255, 0)),
]


def rgb(values):
    """A picovector colour from an ``(r, g, b)`` or ``(r, g, b, a)`` tuple."""
    return color.rgb(values[0], values[1], values[2], values[3] if len(values) > 3 else 255)


def with_alpha(values, alpha):
    return color.rgb(values[0], values[1], values[2], alpha)


# Buy Me a Coffee's pens, the same in either theme.
BMC_YELLOW = rgb(theme.BMC_YELLOW)
BMC_INK = rgb(theme.BMC_INK)
BMC_BAND = with_alpha(theme.BMC_INK, BUTTON_BAND)
BMC_WHITE = rgb(WHITE)


def points(pairs, scale=1, dx=0, dy=0):
    return [vec2(x * scale + dx, y * scale + dy) for x, y in pairs]


def part_shape(part, scale, stroke):
    """One stroked part of an icon (see ``icons.ICONS``) at ``scale``."""
    kind = part[0]
    if kind == "rrect":
        _, x, y, w, h, r = part
        return shape.rounded_rectangle(x * scale, y * scale, w * scale, h * scale, r * scale).stroke(
            stroke * scale, ROUND_CLOSED
        )
    if kind == "circle":
        _, x, y, r = part
        return shape.circle(vec2(x * scale, y * scale), r * scale).stroke(stroke * scale, ROUND_CLOSED)
    return shape.custom(points(part[1], scale)).stroke(stroke * scale, ROUND_CLOSED if part[2] else ROUND_OPEN)


def icon_shapes(parts, scale, stroke):
    return [part_shape(part, scale, stroke) for part in parts]


def bmc_shape(polygons, scale):
    """One drawing of ``bmc``'s at ``scale``: its outline and its holes in
    a single shape, so the holes stay open."""
    k = scale / bmc.UNIT
    paths = []
    for text in polygons:
        values = text.split()
        paths.append([vec2(int(values[i]) * k, int(values[i + 1]) * k) for i in range(0, len(values), 2)])
    return shape.custom(*paths)


def paint_cover(target, design, palette, size):
    """Draws a generated cover (``covers.ops``) into ``target``."""
    for op in covers.ops(design, palette, size):
        kind = op[0]
        if kind == "gradient":
            _, cx, cy, r, stops = op
            target.pen = brush.gradient(brush.RADIAL, cx, cy, cx + r, cy, [(at, rgb(value)) for at, value in stops])
            target.rectangle(0, 0, size, size)
        elif kind == "disc":
            _, cx, cy, r, value = op
            target.pen = rgb(value)
            target.shape(shape.circle(vec2(cx, cy), r))
        elif kind == "ring":
            _, cx, cy, r, width, value = op
            target.pen = rgb(value)
            target.shape(shape.circle(vec2(cx, cy), r).stroke(width, CENTRED))
        elif kind == "arc":
            _, cx, cy, r, width, start, end, value = op
            target.pen = rgb(value)
            # SVG measures from 3 o'clock, picovector from 12.
            target.shape(shape.arc(vec2(cx, cy), r - width / 2, r + width / 2, start + 90, end + 90))
        elif kind == "fill":
            target.pen = rgb(op[2])
            target.shape(shape.custom(points(op[1])))
        else:
            _, pairs, width, value, closed, round_caps = op
            if round_caps:
                flags = ROUND_CLOSED if closed else ROUND_OPEN
            else:
                flags = CENTRED if closed else BUTT_OPEN
            target.pen = rgb(value)
            target.shape(shape.custom(points(pairs)).stroke(width, flags))


def sample_accent(img):
    """The average colour of a grid of samples across ``img``."""
    total = [0, 0, 0]
    w = img.width
    h = img.height
    for i in range(ACCENT_SAMPLES):
        for j in range(ACCENT_SAMPLES):
            pixel = img.get(vec2((2 * i + 1) * w // (2 * ACCENT_SAMPLES), (2 * j + 1) * h // (2 * ACCENT_SAMPLES)))
            total[0] += pixel.r
            total[1] += pixel.g
            total[2] += pixel.b
    n = ACCENT_SAMPLES * ACCENT_SAMPLES
    return (total[0] // n, total[1] // n, total[2] // n)


def shrink(img, size):
    """A ``size`` px square copy of ``img`` (the disc's label), scaled in two
    bilinear steps: one step down to a third would skip thin lines."""
    for step in (2 * size, size):
        out = image(step, step)
        out.pen = brush.image(img, mat3().scale(step / img.width, step / img.height), image.BILINEAR)
        out.rectangle(0, 0, step, step)
        img = out
    return img


def blurred(w, h, paint, css_blur):
    """A transparent image ``w`` x ``h`` plus the shadow margin, painted by
    ``paint(img, pad)`` and blurred as CSS would. Returns ``(img, pad)``."""
    pad = L.shadow_pad(css_blur)
    img = image(int(w) + 2 * pad, int(h) + 2 * pad)
    img.antialias = image.X4
    paint(img, pad)
    radius = L.shadow_blur(css_blur)
    if radius:
        img.blur(radius)
    return img, pad


def shadow(w, h, radius, css_blur, alpha, circle=False, tone=BLACK):
    """A CSS box-shadow of a ``w`` x ``h`` rounded rectangle (or a circle),
    ``tone`` (black unless given) at ``alpha``; returns ``(img, pad)``."""

    def paint(img, pad):
        img.pen = with_alpha(tone, alpha)
        if circle:
            img.shape(shape.circle(vec2(pad + w / 2, pad + h / 2), w / 2))
        else:
            img.shape(shape.rounded_rectangle(pad, pad, w, h, radius))

    return blurred(w, h, paint, css_blur)


class Renderer:
    def __init__(self, screen):
        self.screen = screen
        self.theme = None
        self.screen_id = None
        self.widths = {}
        self.fits = {}
        self.wraps = {}
        self.shadows = {}
        self.icons = {}
        self.covers = {}
        self.glows = {}
        self.backdrop = None
        self.backdrop_key = None
        self.art_url = None
        self.accent = None
        self.art_label = None
        self.brand_right = None
        self.toast_shadow = None
        self.scroll = {c.DEVICES: 0, c.MENU: 0}
        self.slide = motion.Tween(motion.VINYL_IN, motion.SLIDE_MS, motion.SLIDE_EASE)
        self.dim = motion.Tween(ART_DIM, ART_DIM_MS, motion.EASE)
        self.volume = motion.Tween(0, VOLUME_MS, motion.EASE)
        self.play = motion.PlayClock()
        self.toast = motion.ToastFade()
        self.grooves = self._grooves()
        self.qr = None
        self.key_boxes = [
            (
                shape.rounded_rectangle(x, L.KEY_Y, L.KEY_W, L.KEY_H, 7),
                shape.rounded_rectangle(x, L.KEY_Y, L.KEY_W, L.KEY_H, 7).stroke(1.3, INNER),
                shape.rounded_rectangle(x, L.KEY_Y, L.KEY_W, L.KEY_H, 7).stroke(1, OUTER),
            )
            for x in L.KEY_XS
        ]

    # -- colours

    def _set_theme(self, name):
        self.theme = name
        self.ui = theme.UI[name]
        self.pens = {key: rgb(value) for key, value in self.ui.items()}
        self.tints = {}
        self.cover_palette = theme.COVER[name]
        self.covers = {}
        self.glows = {}
        self.backdrop = None
        self.backdrop_key = None
        self.brand_right = None
        ui = self.ui

        def vertical(top, bottom):
            return brush.gradient(brush.LINEAR, 0, 0, 0, 1, [(0, rgb(ui[top])), (1, rgb(ui[bottom]))])

        pink_mauve = vertical("pink", "mauve")
        teal_green = vertical("teal", "green")
        self.eq_brushes = (
            pink_mauve,
            pink_mauve,
            pink_mauve,
            vertical("lavender", "blue"),
            vertical("teal", "blue"),
            teal_green,
            teal_green,
        )
        # CSS's "to top": mauve at the bottom.
        self.volume_brush = vertical("pink", "mauve")
        self.progress_brush = brush.gradient(
            brush.LINEAR, 0, 0, 1, 0, [(0, rgb(ui["pink"])), (0.7, rgb(ui["mauve"])), (1, rgb(ui["lavender"]))]
        )

    def tint(self, name, alpha):
        """A palette colour at ``alpha`` (0 to 255)."""
        key = (name, alpha)
        pen = self.tints.get(key)
        if pen is None:
            pen = with_alpha(self.ui[name], alpha)
            self.tints[key] = pen
        return pen

    # -- text

    def width(self, text, size, bold=False):
        key = (text, size)
        w = self.widths.get(key)
        if w is None:
            if len(self.widths) > CACHE_LIMIT:
                self.widths = {}
            w = self.screen.measure_text(text, font_size=size)[0] if text else 0
            self.widths[key] = w
        return w + L.BOLD_SHIFT if bold and text else w

    def fit(self, text, size, room, bold=False):
        """``text`` made printable and cut to ``room`` with "..."."""
        key = (text, size, room, bold)
        line = self.fits.get(key)
        if line is None:
            if len(self.fits) > CACHE_LIMIT:
                self.fits = {}
            line = typeset.ellipsize(typeset.printable(text), room, lambda t: self.width(t, size, bold))
            self.fits[key] = line
        return line

    def wrap(self, text, size, width, bold=False, break_all=False, balanced=False):
        """``text`` made printable and wrapped to ``width``; ``balanced``
        evens the lines out, as CSS's ``text-wrap: balance`` does."""
        key = (text, size, width, bold, break_all, balanced)
        lines = self.wraps.get(key)
        if lines is None:
            if len(self.wraps) > CACHE_LIMIT:
                self.wraps = {}
            line = typeset.printable(text)

            def measure(t):
                return self.width(t, size, bold)

            lines = L.balance(line, width, measure) if balanced else L.wrap(line, width, measure, break_all)
            self.wraps[key] = lines
        return lines

    def text(self, text, x, middle, size, pen, bold=False, target=None, transform=None):
        """Draws one line with its caps centred on ``middle``."""
        if not text:
            return
        target = self.screen if target is None else target
        target.pen = pen
        top = L.text_top(middle, size)
        if transform is None:
            target.text(text, vec2(x, top), size)
            if bold:
                target.text(text, vec2(x + L.BOLD_SHIFT, top), size)
        else:
            target.text(text, vec2(x, top), size, transform=transform)
            if bold:
                target.text(text, vec2(x + L.BOLD_SHIFT, top), size, transform=transform)

    def spaced(self, text, x, middle, size, spacing, pen, bold=False, target=None):
        """Draws ``text`` with CSS letter-spacing; returns where it ends."""
        for char in text:
            self.text(char, x, middle, size, pen, bold, target)
            x += self.width(char, size, bold) + spacing
        return x

    def spaced_width(self, text, size, spacing, bold=False):
        return L.spaced_width([self.width(char, size, bold) for char in text], spacing)

    # -- cached pictures

    def icon(self, name, parts, scale, stroke):
        """The stroked shapes of an icon at ``scale``, made once."""
        key = (name, scale)
        shapes = self.icons.get(key)
        if shapes is None:
            shapes = icon_shapes(parts, scale, stroke)
            self.icons[key] = shapes
        return shapes

    def filled(self, name, polygons, scale):
        """The filled shapes of a glyph at ``scale``, made once."""
        key = (name, scale)
        shapes = self.icons.get(key)
        if shapes is None:
            shapes = [shape.custom(points(polygon, scale)) for polygon in polygons]
            self.icons[key] = shapes
        return shapes

    def draw_shapes(self, shapes, x, y, pen, transform=None):
        moved = mat3().translate(vec2(x, y))
        if transform is not None:
            moved = transform * moved
        for s in shapes:
            s.transform = moved
        self.screen.pen = pen
        self.screen.shape(shapes)

    def shadow(self, key, w, h, radius, css_blur, alpha, circle=False, tone=BLACK):
        """A cached ``shadow``."""
        cached = self.shadows.get(key)
        if cached is None:
            cached = shadow(w, h, radius, css_blur, alpha, circle, tone)
            self.shadows[key] = cached
        return cached

    def blit_shadow(self, cached, x, y):
        img, pad = cached
        self.screen.blit(img, vec2(int(x) - pad, int(y) - pad))

    def _grooves(self):
        """The vinyl's grooves: CSS's repeating-radial-gradient as rings."""
        size = 2 * L.DISC_R
        img = image(size, size)
        img.antialias = image.X4
        centre = vec2(L.DISC_R, L.DISC_R)
        dark = rgb(theme.GROOVE_DARK)
        light = rgb(theme.GROOVE_LIGHT)
        img.pen = light
        img.shape(shape.circle(centre, L.DISC_R))
        for k in range(17, -1, -1):
            img.pen = dark
            img.shape(shape.circle(centre, min(L.DISC_R, 2.6 * k + 1.5)))
            if k:
                img.pen = light
                img.shape(shape.circle(centre, 2.6 * k))
        return img

    def generated(self, design):
        """``(cover, label)``: a generated design drawn at both sizes."""
        cached = self.covers.get(design)
        if cached is None:
            cached = []
            for size in (L.ART, 2 * L.LABEL_R):
                img = image(size, size)
                img.antialias = image.X4
                paint_cover(img, design, self.cover_palette, size)
                cached.append(img)
            cached = tuple(cached)
            self.covers[design] = cached
        return cached

    def glow(self, tone):
        """The LED's coloured halo (CSS: box-shadow 0 0 5px), or None."""
        if tone == view.MAUVE:
            return None
        cached = self.glows.get(tone)
        if cached is None:
            d = 2 * L.LED_R
            pen = self.pens[tone]

            def paint(img, pad):
                img.pen = pen
                img.shape(shape.circle(vec2(pad + L.LED_R, pad + L.LED_R), L.LED_R))

            cached = blurred(d, d, paint, 4 if tone == view.PEACH else 5)
            self.glows[tone] = cached
        return cached

    def qr_card(self):
        if self.qr is None:
            img = image(L.QR_CARD, L.QR_CARD)
            img.antialias = image.X4
            img.pen = rgb(WHITE)
            img.shape(shape.rounded_rectangle(0, 0, L.QR_CARD, L.QR_CARD, L.QR_RADIUS))
            img.antialias = image.OFF
            img.pen = rgb(BLACK)
            at = L.qr_offset(qr.SIZE)
            for x, y, run in qr.runs(qr.modules()):
                img.rectangle(at + x * L.QR_MODULE, at + y * L.QR_MODULE, run * L.QR_MODULE, L.QR_MODULE)
            self.qr = img
        return self.qr

    def bmc_shapes(self, scale):
        """The Buy Me a Coffee logo's ``(coffee, cup)`` shapes at ``scale``,
        made once."""
        key = ("bmc", scale)
        shapes = self.icons.get(key)
        if shapes is None:
            shapes = (bmc_shape(bmc.COFFEE, scale), bmc_shape(bmc.CUP, scale))
            self.icons[key] = shapes
        return shapes

    def paint_bmc(self, x, y, scale, cup, coffee, target=None):
        """The logo at ``scale`` from ``(x, y)``, its cup in the ``cup`` pen
        and its coffee in ``coffee``. The two never overlap, so one
        translucent pen for both still gives an even silhouette."""
        target = self.screen if target is None else target
        moved = mat3().translate(vec2(x, y))
        coffee_shape, cup_shape = self.bmc_shapes(scale)
        for s, pen in ((coffee_shape, coffee), (cup_shape, cup)):
            s.transform = moved
            target.pen = pen
            target.shape(s)

    def bmc_glow(self, scale):
        """The big logo's glow (CSS: drop-shadow 0 2px 6px), cached."""
        key = ("bmc-glow", scale)
        cached = self.shadows.get(key)
        if cached is None:
            pen = with_alpha(theme.BMC_YELLOW, BMC_GLOW)

            def paint(img, pad):
                self.paint_bmc(pad, pad, scale, pen, pen, img)

            cached = blurred(bmc.VIEW[0] * scale, bmc.VIEW[1] * scale, paint, L.BMC_GLOW_BLUR)
            self.shadows[key] = cached
        return cached

    def button_band(self):
        """The button's inset band (CSS: inset 0 -2px 0), the button less
        itself moved up: its copy is wound the other way, so the shape is
        the same under either fill rule. What the copy adds above the
        button's top is for the caller to clip away."""
        cached = self.icons.get("bmc-band")
        if cached is None:
            box = (L.COFFEE_LEFT, L.COFFEE_BUTTON_Y, L.COFFEE_BUTTON_W, L.COFFEE_BUTTON_H, L.COFFEE_BUTTON_R)
            outline = icons.rounded_rect_outline(*box)
            lifted = [(x, y - L.COFFEE_BUTTON_BAND) for x, y in reversed(outline)]
            cached = shape.custom(points(outline), points(lifted))
            self.icons["bmc-band"] = cached
        return cached

    # -- the frame

    def render(self, console, now, held=()):
        """Paints one frame. Running out of memory part-way drops every
        cached image so the next frame, which repaints the whole screen,
        can rebuild them."""
        try:
            self._render(console, now, held)
        except MemoryError:
            self.drop_caches()

    def drop_caches(self):
        # A theme half set up is rebuilt in full on the next frame.
        self.theme = None
        self.shadows = {}
        self.icons = {}
        self.covers = {}
        self.glows = {}
        self.backdrop = None
        self.backdrop_key = None
        self.art_url = None
        self.art_label = None
        self.brand_right = None
        self.toast_shadow = None
        self.qr = None
        gc.collect()

    def _render(self, console, now, held):
        if console.theme != self.theme:
            self._set_theme(console.theme)
        screen_id = console.screen_id()
        if screen_id != self.screen_id:
            self.screen_id = screen_id
            self.scroll[c.DEVICES] = 0
            self.scroll[c.MENU] = 0
        nv = view.now_view(console, now)
        self.play.update(nv.playing, now)
        self.slide.set(motion.VINYL_OUT if nv.playing else motion.VINYL_IN, now)
        self.dim.set(0 if nv.track is not None else ART_DIM, now)
        self.volume.set(L.volume_fill(nv.volume), now)
        cover, label, accent = self.cover_for(console, nv)
        self.paint_backdrop(accent)
        self.paint_header(view.header(console), now)
        if screen_id == c.NOW:
            self.paint_now(nv, cover, label, now)
        else:
            self.paint_list(console, screen_id, now)
        self.paint_keys(console, now, held)
        self.paint_toast(console.toast, now)
        self.screen.alpha = 255

    def cover_for(self, console, nv):
        """``(cover, label, accent)``: Spotify's artwork once it has arrived,
        else the generated cover; the disc's label; and the colour the
        backdrop glows with.

        Nothing here keeps hold of Spotify's image after the frame (the
        label and the accent are copies), so the old cover is freed before
        the next one is decoded."""
        if nv.track is not None:
            artwork = console.engine.artwork
            art = artwork.current() if artwork is not None else None
            if art is not None:
                if artwork.loaded_url != self.art_url:
                    self.art_url = artwork.loaded_url
                    self.art_label = None
                    self.accent = sample_accent(art)
                    try:
                        self.art_label = shrink(art, 2 * L.LABEL_R)
                    except MemoryError:
                        pass  # art_label stays None; the generated label stands in below.
                label = self.art_label
                if label is None:
                    # No room for a copy: the generated label stands in.
                    label = self.generated(covers.design_for(nv.track))[1]
                return art, label, self.accent
        design = covers.design_for(nv.track)
        cover, label = self.generated(design)
        return cover, label, covers.accent_of(design, self.cover_palette)

    # -- the backdrop: the page gradient, the ambient glow and the brand

    def paint_backdrop(self, accent):
        key = (self.theme, accent)
        if key != self.backdrop_key:
            self.backdrop = None
            self.backdrop_key = key
            try:
                img = image(L.W, L.H)
                img.antialias = image.X4
                img.font = self.screen.font
                self.paint_background(img, accent)
                self.backdrop = img
            except MemoryError:
                self.backdrop = None
        if self.backdrop is not None:
            self.screen.blit(self.backdrop, vec2(0, 0))
        else:
            self.paint_background(self.screen, accent)

    def paint_background(self, target, accent):
        ui = self.ui
        # radial-gradient(140% 110% at 20% 25%, glow, base 45%, crust)
        target.pen = brush.gradient(
            brush.RADIAL,
            0,
            0,
            1.4 * L.W,
            0,
            [(0, rgb(ui["glow"])), (0.45, rgb(ui["base"])), (1, rgb(ui["crust"]))],
            mat3().translate(vec2(0.2 * L.W, 0.25 * L.H)).scale(1, 1.1 * L.H / (1.4 * L.W)),
        )
        target.rectangle(0, 0, L.W, L.H)
        # The ambient: radial-gradient(70% 60% at 25% 35%, accent 20%, transparent 70%)
        target.pen = brush.gradient(
            brush.RADIAL,
            0,
            0,
            0.7 * L.W,
            0,
            [(0, with_alpha(accent, 51)), (0.7, with_alpha(accent, 0)), (1, with_alpha(accent, 0))],
            mat3().translate(vec2(0.25 * L.W, 0.35 * L.H)).scale(1, 0.6 * L.H / (0.7 * L.W)),
        )
        target.rectangle(0, 0, L.W, L.H)
        target.pen = rgb(ui["line"])
        target.rectangle(0, L.HEADER_H - 1, L.W, 1)
        logo = icon_shapes(icons.LOGO, LOGO_SCALE, icons.LOGO_STROKE)
        for s in logo:
            s.transform = mat3().translate(vec2(L.PAD, L.HEADER_MIDDLE - 6))
        target.pen = rgb(ui["mauve"])
        target.shape(logo)
        self.brand_right = self.spaced(
            "TuftLoco", 24, L.HEADER_MIDDLE, L.BRAND_SIZE, 0.02 * L.BRAND_SIZE, rgb(ui["text"]), True, target
        )

    # -- the header

    def paint_header(self, hdr, now):
        pens = self.pens
        left = self.brand_right
        if hdr.simulated:
            spacing = 0.08 * L.SIM_SIZE
            w = self.spaced_width("SIM", L.SIM_SIZE, spacing, True) + 6
            x = left + 4
            self.screen.pen = pens["green"]
            self.screen.shape(shape.rounded_rectangle(x, L.HEADER_MIDDLE - L.SIM_H / 2, w, L.SIM_H, 3))
            self.spaced("SIM", x + 3, L.HEADER_MIDDLE, L.SIM_SIZE, spacing, pens["on_accent"], True)
            left = x + w
        pct = view.battery_readout(hdr.battery)
        lay = L.header_layout(
            self.width(hdr.clock_text, L.CLOCK_SIZE, True), self.width(pct, L.PCT_SIZE, True), hdr.usb, left
        )
        # The output: LED, device icon and name.
        name = self.fit(hdr.out_name, L.OUT_SIZE, lay.name_room)
        name_x, icon_x, led_x = L.out_layout(lay.name_right, self.width(name, L.OUT_SIZE))
        self.text(name, name_x, L.HEADER_MIDDLE, L.OUT_SIZE, pens["subtext0"])
        parts = icons.ICONS[hdr.out_icon]
        self.draw_shapes(
            self.icon(hdr.out_icon, parts, HEADER_ICON_SCALE, icons.ICON_STROKE),
            icon_x,
            L.HEADER_MIDDLE - L.OUT_ICON / 2,
            pens["subtext0"],
        )
        self.paint_led(hdr.led, led_x, now)
        self.screen.pen = pens["line"]
        self.screen.rectangle(lay.border_x, L.HEADER_MIDDLE - 4.5, 1, 9)
        self.paint_wifi(hdr, lay.wifi_x)
        self.paint_battery(hdr, lay, pct)
        self.text(hdr.clock_text, lay.clock_x, L.HEADER_MIDDLE, L.CLOCK_SIZE, pens["text"], True)

    def paint_led(self, tone, x, now):
        alpha = motion.pulse(now, motion.LED_PULSE_MS, motion.LED_LOW) if tone == view.GREEN else 1
        self.screen.alpha = round(255 * alpha)
        halo = self.glow(tone)
        if halo is not None:
            self.blit_shadow(halo, x - L.LED_R, L.HEADER_MIDDLE - L.LED_R)
        self.screen.pen = self.pens[tone]
        self.screen.shape(shape.circle(vec2(x, L.HEADER_MIDDLE), L.LED_R))
        self.screen.alpha = 255

    def paint_wifi(self, hdr, x):
        if not hdr.wifi_up:
            tone = "red"
        elif hdr.wifi_level == 0:
            tone = "peach"
        else:
            tone = "subtext0"
        y = L.HEADER_MIDDLE - L.WIFI_H / 2
        for i, radius in enumerate(icons.WIFI_RADII):
            arc = self.icon("wifi%d" % i, (("path", icons.wifi_arc(radius), False),), WIFI_SCALE, icons.WIFI_STROKE)
            lit = hdr.wifi_up and i < hdr.wifi_level
            self.draw_shapes(arc, x, y, self.pens[tone] if lit else self.tint(tone, DIM_WIFI))
        cx, cy = icons.WIFI_CENTRE
        self.screen.pen = self.pens[tone] if hdr.wifi_up else self.tint(tone, DIM_WIFI)
        self.screen.shape(shape.circle(vec2(x + cx * WIFI_SCALE, y + cy * WIFI_SCALE), icons.WIFI_DOT * WIFI_SCALE))
        if not hdr.wifi_up:
            slash = self.icon("slash", (("path", icons.WIFI_SLASH, False),), WIFI_SCALE, icons.WIFI_STROKE)
            self.draw_shapes(slash, x, y, self.pens["red"])

    def paint_battery(self, hdr, lay, pct):
        tone = view.battery_tone(hdr.battery, hdr.usb)
        pen = self.pens[tone] if tone is not None else self.pens["subtext0"]
        s = self.screen
        x = lay.battery_x
        y = L.HEADER_MIDDLE - L.BATTERY_H / 2
        s.pen = pen
        s.shape(shape.rounded_rectangle(x, y, L.BATTERY_W, L.BATTERY_H, 2).stroke(1, INNER))
        level = hdr.battery if hdr.battery is not None else 0
        fill = (L.BATTERY_W - 4) * max(0, min(100, level)) / 100
        if fill > 0:
            s.shape(shape.rounded_rectangle(x + 2, y + 2, fill, L.BATTERY_H - 4, 0.5))
        s.shape(shape.rounded_rectangle(x + L.BATTERY_W + 0.5, y + 2.5, 1.5, 2, 0, 1, 1, 0))
        if lay.bolt_x is not None:
            top = L.HEADER_MIDDLE - icons.BOLT_VIEW[1] * BOLT_SCALE / 2
            self.draw_shapes(self.filled("bolt", icons.BOLT, BOLT_SCALE), lay.bolt_x, top, pen)
        self.text(pct, lay.pct_x, L.HEADER_MIDDLE, L.PCT_SIZE, pen, True)

    # -- Now Playing

    def paint_now(self, nv, cover, label, now):
        played = self.play.ms(now)
        self.paint_vinyl(L.disc_x(self.slide.value(now)), motion.spin_degrees(played), label)
        self.paint_art(cover, now)
        self.paint_eq(nv.playing, played)
        self.paint_volume(nv, now)
        self.paint_meta(nv)
        self.paint_progress(nv)

    def paint_vinyl(self, cx, spin, label):
        s = self.screen
        r = L.DISC_R
        top = L.DISC_Y - r
        self.blit_shadow(self.shadow("disc", 2 * r, 2 * r, r, 10, 128, True), cx - r, top + 4)
        s.blit(self.grooves, vec2(cx - r, top))
        centre = vec2(cx, L.DISC_Y)
        # conic-gradient(from 30deg, ...): the sheen turns with the disc.
        a = math.radians(30 + spin)
        s.pen = brush.gradient(
            brush.CONICAL,
            cx,
            L.DISC_Y,
            cx + r * math.sin(a),
            L.DISC_Y - r * math.cos(a),
            SHEEN,
        )
        s.shape(shape.circle(centre, r))
        s.pen = self.pens["mauve"]
        s.shape(shape.circle(centre, L.LABEL_R))
        s.pen = brush.image(
            label, mat3().translate(centre).rotate(spin).translate(vec2(-L.LABEL_R, -L.LABEL_R)), image.BILINEAR
        )
        s.shape(shape.circle(centre, L.LABEL_R))
        s.pen = color.rgb(0, 0, 0, LABEL_RING)
        s.shape(shape.circle(centre, L.LABEL_R).stroke(1, OUTER))
        s.pen = rgb(theme.SPINDLE)
        s.shape(shape.circle(centre, 2))

    def paint_art(self, cover, now):
        s = self.screen
        x, y, size = L.ART_X, L.ART_Y, L.ART
        self.blit_shadow(self.shadow("art", size, size, 6, 14, 115), x, y + 6)
        s.pen = self.pens["mantle"]
        s.shape(shape.rounded_rectangle(x, y, size, size, 6))
        k = size / cover.width
        s.pen = brush.image(cover, mat3().translate(vec2(x, y)).scale(k, k), image.BILINEAR)
        s.shape(shape.rounded_rectangle(x, y, size, size, 6))
        dim = self.dim.value(now)
        if dim > 0.004:
            s.pen = self.tint("base", round(255 * dim))
            s.shape(shape.rounded_rectangle(x, y, size, size, 6))
        s.pen = self.pens["line"]
        s.shape(shape.rounded_rectangle(x, y, size, size, 6).stroke(1, OUTER))

    def paint_eq(self, playing, played):
        s = self.screen
        if not playing:
            s.alpha = DIM_EQ
        for bar in range(len(motion.EQ_HEIGHTS)):
            x, y, h = L.eq_bar(bar, motion.eq_scale(bar, played))
            pen = self.eq_brushes[bar]
            pen.geometry(0, y, 0, y + h)
            s.pen = pen
            s.shape(shape.rounded_rectangle(x, y, L.EQ_W, h, min(2.5, h / 2)))
        s.alpha = 255

    def paint_volume(self, nv, now):
        s = self.screen
        if nv.volume_off:
            s.alpha = DIM_VOLUME
        s.pen = self.pens["surface1"]
        s.shape(shape.rounded_rectangle(L.VOL_X, L.VOL_Y, L.VOL_W, L.VOL_H, 2))
        fill = self.volume.value(now)
        if fill > 0.05:
            bottom = L.VOL_Y + L.VOL_H
            top_r, bottom_r = L.volume_radii(fill)
            if nv.volume_pending:
                s.pen = self.pens["peach"]
            else:
                self.volume_brush.geometry(0, bottom - fill, 0, bottom)
                s.pen = self.volume_brush
            s.shape(shape.rounded_rectangle(L.VOL_X, bottom - fill, L.VOL_W, fill, top_r, top_r, bottom_r, bottom_r))
        if nv.volume == 0:
            pen = self.pens["subtext0"]
        elif nv.volume_pending:
            pen = self.pens["peach"]
        else:
            pen = self.pens["text"]
        readout = view.volume_readout(nv.volume)
        middle_x = L.VOL_X + L.VOL_W / 2
        w = self.width(readout, L.VOL_SIZE, True)
        self.text(readout, middle_x - w / 2, L.VOL_MIDDLE, L.VOL_SIZE, pen, True)
        s.alpha = 255

    def paint_meta(self, nv):
        pens = self.pens
        room = L.TEXT_W
        if nv.chip:
            label = nv.chip.upper()
            spacing = 0.06 * L.CHIP_SIZE
            w = self.spaced_width(label, L.CHIP_SIZE, spacing, True) + 10
            x = L.TEXT_X + L.TEXT_W - w
            pen = pens[nv.chip_tone]
            self.screen.pen = pen
            self.screen.shape(shape.rounded_rectangle(x, L.CHIP_Y, w, L.CHIP_H, 3).stroke(1, INNER))
            self.spaced(label, x + 5, L.CHIP_MIDDLE, L.CHIP_SIZE, spacing, pen, True)
            room -= w + 6
        title = self.fit(nv.title, L.TITLE_SIZE, room, True)
        self.text(title, L.TEXT_X, L.TITLE_MIDDLE, L.TITLE_SIZE, pens["text"], True)
        artist = self.fit(nv.artist, L.ARTIST_SIZE, L.TEXT_W)
        self.text(artist, L.TEXT_X, L.ARTIST_MIDDLE, L.ARTIST_SIZE, pens["subtext0"])

    def paint_progress(self, nv):
        s = self.screen
        pens = self.pens
        s.pen = pens["surface1"]
        s.shape(shape.rounded_rectangle(L.TEXT_X, L.PROGRESS_Y, L.TEXT_W, L.PROGRESS_H, 2))
        fill = L.progress_width(nv.progress_ms, nv.duration_ms)
        if fill > 0.05:
            self.progress_brush.geometry(L.TEXT_X, 0, L.TEXT_X + fill, 0)
            s.pen = self.progress_brush
            s.shape(shape.rounded_rectangle(L.TEXT_X, L.PROGRESS_Y, fill, L.PROGRESS_H, min(2, fill / 2)))
        middle = L.TIME_MIDDLE
        left = view.mmss(nv.progress_ms)
        right = view.mmss(nv.duration_ms)
        left_w = self.width(left, L.TIME_SIZE, True)
        right_w = self.width(right, L.TIME_SIZE, True)
        self.text(left, L.TEXT_X, middle, L.TIME_SIZE, pens["subtext0"], True)
        self.text(right, L.TEXT_X + L.TEXT_W - right_w, middle, L.TIME_SIZE, pens["subtext0"], True)
        if nv.fail_note:
            room = L.TEXT_W - left_w - right_w - 12
            note = self.fit(nv.fail_note, L.FAIL_SIZE, room)
            x = L.TEXT_X + left_w + 6 + (room - self.width(note, L.FAIL_SIZE)) / 2
            self.text(note, x, middle, L.FAIL_SIZE, pens["red"])

    # -- the keys

    def paint_keys(self, console, now, held):
        s = self.screen
        pens = self.pens
        for i, key in enumerate(view.keys(console, now)):
            if not key.text:
                continue
            x = L.KEY_XS[i]
            alpha = KEY_OFF if key.off else 1
            if key.pending:
                alpha *= motion.pulse(now, motion.BUSY_MS, motion.BUSY_LOW)
            s.alpha = round(255 * alpha)
            transform = None
            if KEY_NAMES[i] in held:
                cx = x + L.KEY_W / 2
                transform = (
                    mat3().translate(vec2(cx, L.KEY_MIDDLE + 1)).scale(0.96, 0.96).translate(vec2(-cx, -L.KEY_MIDDLE))
                )
            fill, border, ring = self.key_boxes[i]
            moved = transform if transform is not None else mat3()
            if key.primary:
                fill_pen = pens["peach"] if key.pending else pens["primary"]
                ink = pens["on_accent"]
                ink_name = "on_accent"
            else:
                fill_pen = pens["glass"]
                ink = pens["text"]
                ink_name = "text"
            if key.pending:
                border_pen = pens["peach"]
            elif key.primary:
                border_pen = fill_pen
            else:
                border_pen = pens["lavender"]
            fill.transform = moved
            border.transform = moved
            s.pen = fill_pen
            s.shape(fill)
            s.pen = border_pen
            s.shape(border)
            if key.pending:
                ring.transform = moved
                s.pen = pens["peach"]
                s.shape(ring)
            letter = KEY_LETTERS[i]
            letter_x, glyph_x, text_x = L.key_content(
                self.width(letter, L.KEY_LETTER_SIZE, True),
                key.glyph is not None,
                self.width(key.text, L.KEY_TEXT_SIZE, True),
            )
            letter_ink = self.tint(ink_name, KEY_LETTER)
            self.text(letter, x + letter_x, L.KEY_MIDDLE, L.KEY_LETTER_SIZE, letter_ink, True, None, transform)
            if glyph_x is not None:
                self.paint_glyph(key.glyph, x + glyph_x, ink, transform)
            self.text(key.text, x + text_x, L.KEY_MIDDLE, L.KEY_TEXT_SIZE, ink, True, None, transform)
        s.alpha = 255

    def paint_glyph(self, name, x, pen, transform):
        if name in icons.GLYPHS:
            shapes = self.filled(name, icons.GLYPHS[name], GLYPH_SCALE)
        else:
            lines = tuple(("path", line, False) for line in icons.LINE_GLYPHS[name])
            shapes = self.icon(name, lines, GLYPH_SCALE, icons.GLYPH_STROKE)
        self.draw_shapes(shapes, x, L.KEY_MIDDLE - L.KEY_GLYPH / 2, pen, transform)

    # -- the lists

    def paint_list(self, console, screen_id, now):
        s = self.screen
        pens = self.pens
        title = view.LIST_TITLES[screen_id]
        self.text(title, L.LIST_X + 2, L.LIST_HEAD_MIDDLE, L.LIST_TITLE_SIZE, pens["text"], True)
        badge = view.list_badge(console)
        if badge:
            w = self.width(badge, L.BADGE_SIZE, True) + 10
            x = L.LIST_X + L.LIST_W - 2 - w
            s.pen = pens["surface0"]
            y = L.LIST_HEAD_MIDDLE - L.BADGE_H / 2
            s.shape(shape.rounded_rectangle(x, y, w, L.BADGE_H, L.BADGE_H / 2))
            self.text(badge, x + 5, L.LIST_HEAD_MIDDLE, L.BADGE_SIZE, pens["subtext0"], True)
        if screen_id == c.COFFEE:
            self.paint_coffee()
            return
        s.clip = rect(L.LIST_X, L.LIST_Y, L.LIST_W, L.LIST_H)
        if screen_id == c.DIAG:
            self.paint_diag(console, now)
        elif screen_id == c.MENU:
            self.paint_rows(c.MENU, view.menu_rows(console), console.selected_index(c.MENU))
        else:
            empty = view.devices_empty(console)
            if empty is not None:
                self.paint_empty(empty)
            else:
                self.paint_rows(c.DEVICES, view.device_rows(console), console.selected_index(c.DEVICES))
        s.clip = rect(0, 0, L.W, L.H)
        self.paint_scroll_hint()

    def paint_scroll_hint(self):
        s = self.screen
        s.pen = self.pens["overlay0"]
        s.shape(shape.custom([vec2(312.4, 121), vec2(316.8, 121), vec2(314.6, 117.2)]))
        s.shape(shape.custom([vec2(312.4, 122.6), vec2(316.8, 122.6), vec2(314.6, 126.4)]))

    def paint_rows(self, screen_id, rows, selected):
        s = self.screen
        pens = self.pens
        scroll = L.list_scroll(self.scroll[screen_id], selected, len(rows))
        self.scroll[screen_id] = scroll
        for i, row in enumerate(rows):
            y = L.LIST_Y + i * L.ROW_PITCH - scroll
            if y + L.ROW_H <= L.LIST_Y or y >= L.LIST_Y + L.LIST_H:
                continue
            if row.restricted:
                s.alpha = DIM_ROW
            box = (L.LIST_X, y, L.LIST_W, L.ROW_H, 7)
            s.pen = self.tint("mauve", ACTIVE_ROW) if row.active else pens["glass"]
            s.shape(shape.rounded_rectangle(*box))
            if row.connecting:
                border = pens["peach"]
            elif row.selected:
                border = pens["lavender"]
            else:
                border = pens["line"]
            s.pen = border
            s.shape(shape.rounded_rectangle(*box).stroke(1, INNER))
            if row.selected:
                s.pen = pens["lavender"]
                s.shape(shape.rounded_rectangle(*box).stroke(1, OUTER))
            if row.connecting:
                ink = pens["peach"]
            elif row.active:
                ink = pens["mauve"]
            else:
                ink = pens["subtext0"]
            middle = y + L.ROW_H / 2
            parts = icons.ICONS[row.icon]
            self.draw_shapes(
                self.icon(row.icon, parts, ROW_ICON_SCALE, icons.ROW_ICON_STROKE),
                L.LIST_X + 9,
                middle - ROW_ICON / 2,
                ink,
            )
            right = L.LIST_X + L.LIST_W - 9
            sub_x = right
            if row.sub:
                sub = self.fit(row.sub, L.SUB_SIZE, 120)
                sub_x = right - self.width(sub, L.SUB_SIZE)
                self.text(sub, sub_x, middle, L.SUB_SIZE, ink)
                sub_x -= 7
            label_x = L.LIST_X + 9 + ROW_ICON + 7
            label = self.fit(row.label, L.ROW_SIZE, sub_x - label_x, True)
            self.text(label, label_x, middle, L.ROW_SIZE, pens["text"], True)
            s.alpha = 255

    def paint_empty(self, text):
        s = self.screen
        lines = self.wrap(text, L.EMPTY_SIZE, 277.4, balanced=True)
        line_h = L.EMPTY_SIZE * L.NORMAL_LINE
        h = 28 + 2.6 + len(lines) * line_h
        y = L.LIST_Y + 8
        outline = icons.rounded_rect_outline(L.LIST_X + 0.65, y + 0.65, L.LIST_W - 1.3, h - 1.3, 7.35)
        s.pen = self.pens["overlay0"]
        for dash in icons.dash_polyline(outline, True, 4, 3):
            s.shape(shape.custom(points(dash)).stroke(1.3, BUTT_OPEN))
        top = y + 1.3 + 14
        for i, line in enumerate(lines):
            middle = L.line_middle(top + i * line_h, L.EMPTY_SIZE)
            x = L.LIST_X + (L.LIST_W - self.width(line, L.EMPTY_SIZE)) / 2
            self.text(line, x, middle, L.EMPTY_SIZE, self.pens["subtext0"])

    def paint_diag(self, console, now):
        s = self.screen
        pens = self.pens
        banner = view.diag_banner(console)
        banner_lines = self.wrap(banner, L.DIAG_SIZE, L.BLOCK_TEXT_W, True) if banner else []
        log = []
        for line in view.log_lines(console, now):
            log.extend(self.wrap(line, L.LOG_SIZE, L.BLOCK_TEXT_W, False, True))
        if not log:
            log = ["-"]
        height = L.diag_height(len(banner_lines), len(log))
        console.diag_max = max(0, math.ceil(height - L.LIST_H))
        console.diag_scroll = max(0, min(console.diag_scroll, console.diag_max))
        y = L.LIST_Y - console.diag_scroll
        text_x = L.LIST_X + L.BLOCK_PAD_X
        if banner_lines:
            h = L.banner_height(len(banner_lines))
            s.pen = self.tint("red", BANNER)
            s.shape(shape.rounded_rectangle(L.LIST_X, y, L.LIST_W, h, 5))
            for i, line in enumerate(banner_lines):
                middle = y + L.BLOCK_PAD_Y + i * L.DIAG_LINE + L.DIAG_LINE / 2
                self.text(line, text_x, middle, L.DIAG_SIZE, pens["red"], True)
            y += h + L.BLOCK_MARGIN
        room = L.LIST_X + L.LIST_W - L.DIAG_VALUE_X
        for label, value in view.diag_rows(console, now):
            middle = y + L.DIAG_LINE / 2
            if L.LIST_Y - L.DIAG_LINE < y < L.LIST_Y + L.LIST_H:
                shown = self.fit(value, L.DIAG_SIZE, room, True)
                self.text(label, L.LIST_X, middle, L.DIAG_SIZE, pens["subtext0"])
                self.text(shown, L.DIAG_VALUE_X, middle, L.DIAG_SIZE, pens["text"], True)
            y += L.DIAG_LINE + L.DIAG_GAP
        y += L.BLOCK_MARGIN - L.DIAG_GAP
        h = 2 * L.BLOCK_PAD_Y + len(log) * L.LOG_LINE
        s.pen = pens["crust"]
        s.shape(shape.rounded_rectangle(L.LIST_X, y, L.LIST_W, h, 5))
        y += L.BLOCK_PAD_Y
        for line in log:
            if L.LIST_Y - L.LOG_LINE < y < L.LIST_Y + L.LIST_H:
                self.text(line, text_x, y + L.LOG_LINE / 2, L.LOG_SIZE, pens["subtext0"])
            y += L.LOG_LINE

    def paint_coffee(self):
        s = self.screen
        x, y = L.QR_CARD_X, L.QR_CARD_Y
        # CSS paints the last box-shadow lowest: the glow, then the ring.
        glow = self.shadow("qr-glow", L.QR_CARD, L.QR_CARD, L.QR_RADIUS, L.QR_GLOW_BLUR, QR_GLOW, tone=theme.BMC_YELLOW)
        self.blit_shadow(glow, x, y + L.QR_GLOW_Y)
        ring = L.QR_RING
        s.pen = BMC_YELLOW
        s.shape(
            shape.rounded_rectangle(x - ring, y - ring, L.QR_CARD + 2 * ring, L.QR_CARD + 2 * ring, L.QR_RADIUS + ring)
        )
        s.blit(self.qr_card(), vec2(x, y))

        body = [
            line
            for sentence in COFFEE_BODY_TEXT
            for line in self.wrap(sentence, L.COFFEE_BODY, L.COFFEE_W, balanced=True)
        ]
        logo_top, lead_top, body_top = L.coffee_tops(len(body))
        scale, dx, dy = L.fit_box(bmc.VIEW, L.BMC_LOGO)
        logo_x = L.COFFEE_CENTRE - L.BMC_LOGO[0] / 2 + dx
        logo_y = logo_top + dy
        self.blit_shadow(self.bmc_glow(scale), logo_x, logo_y + L.BMC_GLOW_Y)
        self.paint_bmc(logo_x, logo_y, scale, self.pens["text"], BMC_YELLOW)
        lead_middle = L.line_middle(lead_top, L.COFFEE_LEAD, L.COFFEE_LINE)
        self.coffee_line(COFFEE_LEAD_TEXT, lead_middle, L.COFFEE_LEAD, "text", True)
        line_h = L.COFFEE_BODY * L.COFFEE_LINE
        for i, line in enumerate(body):
            middle = L.line_middle(body_top + i * line_h, L.COFFEE_BODY, L.COFFEE_LINE)
            self.coffee_line(line, middle, L.COFFEE_BODY, "subtext0")
        self.paint_coffee_button()

    def coffee_line(self, text, middle, size, colour, bold=False):
        """A line of the note beside the card, centred in its column."""
        x = L.COFFEE_CENTRE - self.width(text, size, bold) / 2
        self.text(text, x, middle, size, self.pens[colour], bold)

    def paint_coffee_button(self):
        s = self.screen
        x, y = L.COFFEE_LEFT, L.COFFEE_BUTTON_Y
        w, h, r = L.COFFEE_BUTTON_W, L.COFFEE_BUTTON_H, L.COFFEE_BUTTON_R
        glow = self.shadow("button-glow", w, h, r, L.BUTTON_GLOW_BLUR, BUTTON_GLOW, tone=theme.BMC_YELLOW)
        self.blit_shadow(glow, x, y + L.BUTTON_GLOW_Y)
        s.pen = BMC_YELLOW
        s.shape(shape.rounded_rectangle(x, y, w, h, r))
        # Below the top corners the band is all there is of its shape.
        s.clip = rect(x, y + r, w, h - r)
        s.pen = BMC_BAND
        s.shape(self.button_band())
        s.clip = rect(0, 0, L.W, L.H)
        text = self.fit(COFFEE_URL_TEXT, L.COFFEE_BUTTON_SIZE, L.COFFEE_BUTTON_ROOM, True)
        logo_x, text_x = L.coffee_button(self.width(text, L.COFFEE_BUTTON_SIZE, True))
        scale, dx, dy = L.fit_box(bmc.VIEW, L.BUTTON_LOGO)
        self.paint_bmc(logo_x + dx, y + (h - L.BUTTON_LOGO[1]) / 2 + dy, scale, BMC_INK, BMC_WHITE)
        self.text(text, text_x, y + h / 2, L.COFFEE_BUTTON_SIZE, BMC_INK, True)

    # -- the toast

    def paint_toast(self, toast, now):
        opacity, dy = self.toast.update(toast, now)
        if opacity <= 0:
            return
        s = self.screen
        size = L.TOAST_SIZE
        lines = self.toast_lines(toast.text)
        # One line hugs its text; two fill the toast's whole 300 px.
        w = (TOAST_ROOM if len(lines) > 1 else self.width(lines[0], size, True)) + 18
        line_h = size * L.NORMAL_LINE
        h = len(lines) * line_h + 8
        x = (L.W - w) / 2
        y = 30 + dy
        s.alpha = round(255 * opacity)
        # Toasts come one at a time, so only the latest size's shadow is kept.
        key = (int(w), h)
        if self.toast_shadow is None or self.toast_shadow[0] != key:
            self.toast_shadow = None
            self.toast_shadow = (key, shadow(int(w), h, 10, 16, 115))
        self.blit_shadow(self.toast_shadow[1], x, y + 6)
        s.pen = self.pens[theme.TONES.get(toast.tone, "mauve")]
        s.shape(shape.rounded_rectangle(x, y, w, h, 10))
        for i, line in enumerate(lines):
            line_x = (L.W - self.width(line, size, True)) / 2
            self.text(line, line_x, L.line_middle(y + 4 + i * line_h, size), size, self.pens["on_accent"], True)
        s.alpha = 255

    def toast_lines(self, text):
        """The toast's text, centred: one line, or two balanced ones; text
        needing more keeps its first line and cuts the rest with "..."."""
        size = L.TOAST_SIZE
        lines = self.wrap(text, size, TOAST_ROOM, True)
        if len(lines) == 2:
            return self.wrap(text, size, TOAST_ROOM, True, balanced=True)
        if len(lines) > 2:
            return [lines[0], self.fit(" ".join(lines[1:]), size, TOAST_ROOM, True)]
        return lines

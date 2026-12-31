"""Screen geometry: where ``render`` puts things, as plain arithmetic so it
is unit tested without picovector.

Everything is in pixels on the 320x240 screen and mirrors the demo's CSS
(demo/styles.css), measured at 1:1 scale.
"""

import math

from loco.motion import EQ_HEIGHTS, follow

W = 320
H = 240

# Mona Sans: a line's cap-height middle sits this many font sizes below the
# top that picovector draws it from; CSS centres that middle in its line box.
CAP_MIDDLE = 0.685
# CSS "line-height: normal" for Mona Sans.
NORMAL_LINE = 1.449
# A second pass this far right stands in for the bold weights.
BOLD_SHIFT = 0.4

# Type sizes, as the demo's CSS sets them.
BRAND_SIZE = 10.5
SIM_SIZE = 9
OUT_SIZE = 10
PCT_SIZE = 10
CLOCK_SIZE = 11
VOL_SIZE = 11
TITLE_SIZE = 14
CHIP_SIZE = 9
ARTIST_SIZE = 12
TIME_SIZE = 11
FAIL_SIZE = 8
KEY_LETTER_SIZE = 10.5
KEY_TEXT_SIZE = 12
LIST_TITLE_SIZE = 13
BADGE_SIZE = 10
ROW_SIZE = 12
SUB_SIZE = 10
EMPTY_SIZE = 11
TOAST_SIZE = 10.5

# The header.
HEADER_H = 24
HEADER_MIDDLE = 11.5
PAD = 8
CLOCK_RIGHT = W - PAD
STATUS_GAP = 5
BATTERY_GAP = 2
BATTERY_W = 14
BATTERY_H = 7
BOLT_W = 5
WIFI_W = 12
WIFI_H = 9
STATUS_PAD = 6
OUT_GAP = 6
OUT_NAME_MAX = 150
# The LED (5), the device icon (10) and the gaps (4 + 4) before the name.
OUT_LEAD = 23
OUT_ICON = 10
LED_R = 2.5
# The SIM tag: its text with 2 px above and below.
SIM_H = SIM_SIZE + 4

# Now Playing.
ART_X = 10
ART_Y = 30
ART = 100
DISC_R = 45
DISC_LEFT = 20
DISC_Y = 80
LABEL_R = 16
EQ_X = 191
EQ_PITCH = 9
EQ_W = 5
EQ_H = 48
EQ_MIDDLE = 80
VOL_X = 297
VOL_Y = 30
VOL_W = 4
VOL_H = 84
# The readout, 4 px under the bar.
VOL_MIDDLE = VOL_Y + VOL_H + 4 + VOL_SIZE / 2
TEXT_X = 10
TEXT_W = 300
# An 18 px title row (the title's 17 px line, the chip on its baseline),
# the artist 1 px under it, then the progress bar 7 px under the artist.
META_Y = 138
TITLE_ROW_H = 18
TITLE_MIDDLE = META_Y + 17 / 2
# The chip's text with 2 px of padding and a 1 px border above and below,
# on whole pixels so the border stays crisp.
CHIP_H = CHIP_SIZE + 6
CHIP_Y = 141
CHIP_MIDDLE = CHIP_Y + CHIP_H / 2
ARTIST_TOP = META_Y + TITLE_ROW_H + 1
ARTIST_MIDDLE = ARTIST_TOP + ARTIST_SIZE * NORMAL_LINE / 2
# On a whole pixel, so the 4 px bar stays crisp.
PROGRESS_Y = round(ARTIST_TOP + ARTIST_SIZE * NORMAL_LINE + 7)
PROGRESS_H = 4
# The times, 3 px under the bar.
TIME_MIDDLE = PROGRESS_Y + PROGRESS_H + 3 + TIME_SIZE / 2

# The keys.
KEY_XS = (8, 112, 216)
KEY_Y = 210
KEY_W = 96
KEY_H = 24
KEY_MIDDLE = KEY_Y + KEY_H / 2
KEY_GAP = 4
KEY_GLYPH = 8

# The lists.
LIST_X = 8
LIST_Y = 50
LIST_W = 304
LIST_H = 156
ROW_H = 27
ROW_PITCH = 30
# The title and its badge, centred in the 16 px head above the list.
LIST_HEAD_MIDDLE = 38
# The badge's text with 2 px above and below, its ends fully round.
BADGE_H = BADGE_SIZE + 4


def text_top(middle, size):
    """The y to draw text of ``size`` from so its caps centre on ``middle``."""
    return middle - CAP_MIDDLE * size


def line_middle(box_top, size, line_height=NORMAL_LINE):
    """The cap middle of a line in a CSS line box starting at ``box_top``."""
    return box_top + size * line_height / 2


def shadow_blur(css_blur):
    """picovector's blur radius for a CSS shadow's blur: CSS blurs with a
    sigma of half its blur, picovector with about 1.25 * radius + 0.5."""
    return max(0, round((css_blur / 2 - 0.5) / 1.25))


def shadow_pad(css_blur):
    """The margin a blurred shadow needs around its shape: three sigmas."""
    return math.ceil(3 * css_blur / 2) + 1


def spaced_width(widths, spacing):
    """The width of characters set ``spacing`` apart, as CSS letter-spacing
    adds it after every character, the last included."""
    return sum(widths) + spacing * len(widths)


class HeaderLayout:
    def __init__(self, clock_x, pct_x, bolt_x, battery_x, wifi_x, border_x, name_right, name_room):
        self.clock_x = clock_x
        self.pct_x = pct_x
        # None without USB power.
        self.bolt_x = bolt_x
        self.battery_x = battery_x
        self.wifi_x = wifi_x
        self.border_x = border_x
        self.name_right = name_right
        self.name_room = name_room


def header_layout(clock_w, pct_w, usb, left_edge):
    """The status group (Wi-Fi, battery, clock) laid out from the right, and
    the room left for the output's name after whatever ends at ``left_edge``
    on the left (the brand, or the SIM tag)."""
    clock_x = CLOCK_RIGHT - clock_w
    pct_x = clock_x - STATUS_GAP - pct_w
    x = pct_x
    bolt_x = None
    if usb:
        bolt_x = x - BATTERY_GAP - BOLT_W
        x = bolt_x
    battery_x = x - BATTERY_GAP - BATTERY_W
    wifi_x = battery_x - STATUS_GAP - WIFI_W
    border_x = wifi_x - STATUS_PAD - 1
    name_right = border_x - OUT_GAP
    room = min(OUT_NAME_MAX, name_right - OUT_LEAD - (left_edge + OUT_GAP))
    return HeaderLayout(clock_x, pct_x, bolt_x, battery_x, wifi_x, border_x, name_right, max(0, room))


def out_layout(name_right, name_w):
    """``(name_x, icon_x, led_x)``: the output's name, its device icon and
    the status LED's centre, right to left."""
    name_x = name_right - name_w
    icon_x = name_x - 4 - OUT_ICON
    return name_x, icon_x, icon_x - 4 - LED_R


def key_content(letter_w, has_glyph, text_w):
    """``(letter_x, glyph_x, text_x)`` offsets in a key, the parts centred
    as one row; ``glyph_x`` is None without a glyph."""
    total = letter_w + KEY_GAP + text_w
    if has_glyph:
        total += KEY_GLYPH + KEY_GAP
    x = (KEY_W - total) / 2
    letter_x = x
    x += letter_w + KEY_GAP
    glyph_x = None
    if has_glyph:
        glyph_x = x
        x += KEY_GLYPH + KEY_GAP
    return letter_x, glyph_x, x


def disc_x(slide):
    """The disc's centre for a slide offset (``motion.VINYL_IN`` to ``OUT``)."""
    return DISC_LEFT + DISC_R + round(slide)


def eq_bar(bar, scale):
    """``(x, y, h)`` of an equaliser bar at ``scale`` of its height."""
    h = EQ_H * EQ_HEIGHTS[bar] / 100 * scale
    return EQ_X + EQ_PITCH * bar, EQ_MIDDLE - h / 2, h


def volume_fill(percent):
    """The volume bar's filled height."""
    if percent is None:
        return 0
    return VOL_H * max(0, min(100, percent)) / 100


def volume_radii(fill_h):
    """``(top, bottom)`` corner radii of the volume fill: its top rounds
    off only as it reaches the track's rounded top."""
    return max(0.0, min(2.0, fill_h - (VOL_H - 2))), min(2.0, fill_h / 2)


def progress_width(progress_ms, duration_ms):
    if duration_ms <= 0:
        return 0
    return TEXT_W * max(0, min(progress_ms, duration_ms)) / duration_ms


def list_scroll(scroll, selected, count):
    """The list's scroll keeping row ``selected`` of ``count`` in view."""
    if count == 0:
        return 0
    scroll = follow(scroll, selected * ROW_PITCH, ROW_H, LIST_H)
    return min(scroll, max(0, count * ROW_PITCH - (ROW_PITCH - ROW_H) - LIST_H))


def _break(word, width, measure):
    """``word`` cut into pieces no wider than ``width`` (at least one
    character each), as CSS's ``word-break: break-all`` does."""
    pieces = []
    while word:
        low, high = 1, len(word)
        while low < high:
            middle = (low + high + 1) // 2
            if measure(word[:middle]) <= width:
                low = middle
            else:
                high = middle - 1
        pieces.append(word[:low])
        word = word[low:]
    return pieces


def wrap(text, width, measure, break_all=False):
    """``text`` as lines no wider than ``width``: at spaces, or anywhere
    with ``break_all``; a word too long for a line is broken anyway.
    ``measure(text)`` returns a width."""
    lines = []
    for paragraph in text.split("\n"):
        if break_all:
            lines.extend(_break(paragraph, width, measure) or [""])
            continue
        line = ""
        for word in paragraph.split():
            candidate = line + " " + word if line else word
            if measure(candidate) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            if measure(word) <= width:
                line = word
            else:
                pieces = _break(word, width, measure)
                lines.extend(pieces[:-1])
                line = pieces[-1]
        lines.append(line)
    return lines


def balance(text, width, measure):
    """``text`` wrapped like :func:`wrap`, in as few lines but as even as
    they can be, as CSS's ``text-wrap: balance`` does: no word left alone
    on the last line when moving words up evens the lines out."""
    lines = wrap(text, width, measure)
    if len(lines) < 2:
        return lines
    # The narrowest width still taking no more lines, to a tenth of a pixel,
    # but never narrower than the widest word: no word is broken to even out.
    low = 0
    for word in text.split():
        low = max(low, measure(word))
    low = min(low, width)
    if len(wrap(text, low, measure)) == len(lines):
        return wrap(text, low, measure)
    high = width
    while high - low > 0.1:
        middle = (low + high) / 2
        if len(wrap(text, middle, measure)) > len(lines):
            low = middle
        else:
            high = middle
    return wrap(text, high, measure)


# The diagnostics: a banner, the readings, then the event log.
DIAG_SIZE = 10
DIAG_LINE = DIAG_SIZE * NORMAL_LINE
DIAG_GAP = 2
DIAG_VALUE_X = LIST_X + 62 + 6
DIAG_ROWS = 9
BLOCK_PAD_Y = 4
BLOCK_PAD_X = 6
BLOCK_MARGIN = 4
BLOCK_TEXT_W = LIST_W - 2 * BLOCK_PAD_X
LOG_SIZE = 9
LOG_LINE = LOG_SIZE * 1.4


def readings_height(rows=DIAG_ROWS):
    return rows * DIAG_LINE + (rows - 1) * DIAG_GAP


def banner_height(lines):
    """The red banner's height (its margin not included); 0 for none."""
    return 2 * BLOCK_PAD_Y + lines * DIAG_LINE if lines else 0


def diag_height(banner_lines, log_lines):
    """The diagnostics' whole height, for scrolling."""
    banner = banner_height(banner_lines)
    if banner:
        banner += BLOCK_MARGIN
    return banner + readings_height() + BLOCK_MARGIN + 2 * BLOCK_PAD_Y + log_lines * LOG_LINE


# The coffee screen, inside the list's padding (4 6 9): the QR card beside
# the cup and a note, centred together above a button in Buy Me a Coffee's
# own colours.
COFFEE_LEFT = LIST_X + 6
COFFEE_RIGHT = LIST_X + LIST_W - 6
COFFEE_BUTTON_W = COFFEE_RIGHT - COFFEE_LEFT
COFFEE_BUTTON_H = 25
COFFEE_BUTTON_Y = LIST_Y + LIST_H - 9 - COFFEE_BUTTON_H
COFFEE_BUTTON_R = 9
COFFEE_BUTTON_SIZE = 11
# CSS's inset 0 -2px 0: a band this tall along the button's bottom.
COFFEE_BUTTON_BAND = 2
COFFEE_MIDDLE = (LIST_Y + 4 + COFFEE_BUTTON_Y - 9) / 2
# The card is a pixel wider than the demo's 106 px, and starts a pixel
# inside its 2 px inset, so the code has 10 px of white on every side and
# its modules stay on whole pixels.
QR_CARD = 107
QR_CARD_X = COFFEE_LEFT + 1
QR_CARD_Y = COFFEE_MIDDLE - QR_CARD / 2
QR_RADIUS = 10
QR_RING = 2
QR_MODULE = 3
COFFEE_X = QR_CARD_X + QR_CARD + 14
COFFEE_W = COFFEE_RIGHT - COFFEE_X
COFFEE_CENTRE = COFFEE_X + COFFEE_W / 2
COFFEE_LEAD = 13
COFFEE_BODY = 11
COFFEE_LINE = 1.35
COFFEE_LEAD_GAP = 3
# The logos' boxes, width by height; the cup keeps its proportions inside.
BMC_LOGO = (24, 34)
BMC_LOGO_GAP = 7
BUTTON_LOGO = (11, 15.5)
BUTTON_GAP = 6
# Room for the button's text: its width less the corners and the logo.
COFFEE_BUTTON_ROOM = COFFEE_BUTTON_W - 2 * COFFEE_BUTTON_R - BUTTON_LOGO[0] - BUTTON_GAP
# The shadows' CSS blurs. CSS's drop-shadow() takes its blur as a sigma,
# twice a box-shadow's, so the logo's 6 px is a box-shadow's 12.
QR_GLOW_BLUR = 18
QR_GLOW_Y = 6
BMC_GLOW_BLUR = 12
BMC_GLOW_Y = 2
BUTTON_GLOW_BLUR = 10
BUTTON_GLOW_Y = 3


def coffee_tops(body_lines):
    """The tops of the logo, the lead and the body's first line box: the
    three stacked with their margins and centred, together, on the card."""
    lead_h = COFFEE_LEAD * COFFEE_LINE
    body_h = body_lines * COFFEE_BODY * COFFEE_LINE
    total = BMC_LOGO[1] + BMC_LOGO_GAP + lead_h + COFFEE_LEAD_GAP + body_h
    logo = COFFEE_MIDDLE - total / 2
    lead = logo + BMC_LOGO[1] + BMC_LOGO_GAP
    return logo, lead, lead + lead_h + COFFEE_LEAD_GAP


def coffee_button(text_w):
    """Where the button's logo box and its text start: centred together,
    a gap apart."""
    x = COFFEE_LEFT + (COFFEE_BUTTON_W - (BUTTON_LOGO[0] + BUTTON_GAP + text_w)) / 2
    return x, x + BUTTON_LOGO[0] + BUTTON_GAP


def fit_box(view, box):
    """How a ``view`` (width, height) picture fits a ``box``, as SVG's
    default ``xMidYMid meet`` fits it: whole and centred. Returns
    ``(scale, dx, dy)``, the offsets from the box's corner."""
    scale = min(box[0] / view[0], box[1] / view[1])
    return scale, (box[0] - view[0] * scale) / 2, (box[1] - view[1] * scale) / 2


def qr_offset(size, module=QR_MODULE, card=QR_CARD):
    """Where the code starts in its card: centred, on a whole pixel so every
    module stays sharp."""
    return (card - size * module) // 2

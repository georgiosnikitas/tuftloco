"""Colours: Catppuccin Macchiato (dark) and Latte (light), as in the demo.

Each palette maps a name to an ``(r, g, b)`` or ``(r, g, b, a)`` tuple; the
renderer turns them into picovector colours once per theme.
"""

from loco.store import LATTE, MACCHIATO


def hex_rgb(text, alpha=255):
    """``"#rrggbb"`` as ``(r, g, b)``, or ``(r, g, b, a)`` when ``alpha`` is
    not opaque."""
    value = int(text[1:], 16)
    rgb = ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)
    return rgb if alpha == 255 else rgb + (alpha,)


def _palette(colours, extra):
    palette = {name: hex_rgb(value) for name, value in colours.items()}
    palette.update(extra)
    return palette


UI = {
    MACCHIATO: _palette(
        {
            "crust": "#181926",
            "mantle": "#1e2030",
            "base": "#24273a",
            "surface0": "#363a4f",
            "surface1": "#494d64",
            "overlay0": "#6e738d",
            "subtext0": "#a5adcb",
            "text": "#cad3f5",
            "lavender": "#b7bdf8",
            "teal": "#8bd5ca",
            "green": "#a6da95",
            "peach": "#f5a97f",
            "red": "#ed8796",
            "mauve": "#c6a0f6",
            "pink": "#f5bde6",
            "blue": "#8aadf4",
            "on_accent": "#24273a",
            "glow": "#2b2e4a",
        },
        {
            "glass": (30, 32, 48, 140),
            "line": (183, 189, 248, 41),
            # The primary key (B on Now Playing).
            "primary": hex_rgb("#f5bde6"),
        },
    ),
    LATTE: _palette(
        {
            "crust": "#dce0e8",
            "mantle": "#e6e9ef",
            "base": "#eff1f5",
            "surface0": "#ccd0da",
            "surface1": "#bcc0cc",
            "overlay0": "#9ca0b0",
            "subtext0": "#6c6f85",
            "text": "#4c4f69",
            "lavender": "#7287fd",
            "teal": "#179299",
            "green": "#2d711e",
            "peach": "#aa4207",
            "red": "#c50e35",
            "mauve": "#7f35e0",
            "pink": "#ea76cb",
            "blue": "#1e66f5",
            "on_accent": "#eff1f5",
            "glow": "#ffffff",
        },
        {
            "glass": (230, 233, 239, 179),
            "line": (114, 135, 253, 56),
            "primary": hex_rgb("#7f35e0"),
        },
    ),
}

# The generated covers' palettes (PicoLoco's web/cover.mjs).
COVER = {
    MACCHIATO: _palette(
        {
            "crust": "#181926",
            "base": "#24273a",
            "mauve": "#c6a0f6",
            "pink": "#f5bde6",
            "lavender": "#b7bdf8",
            "peach": "#f5a97f",
            "red": "#ed8796",
            "teal": "#8bd5ca",
            "sky": "#91d7e3",
            "blue": "#8aadf4",
            "gold": "#eed49f",
        },
        {},
    ),
    LATTE: _palette(
        {
            "crust": "#dce0e8",
            "base": "#eff1f5",
            "mauve": "#8839ef",
            "pink": "#ea76cb",
            "lavender": "#7287fd",
            "peach": "#fe640b",
            "red": "#d20f39",
            "teal": "#179299",
            "sky": "#04a5e5",
            "blue": "#1e66f5",
            "gold": "#4c4f69",
        },
        {},
    ),
}

# The vinyl, the same in both themes.
GROOVE_DARK = hex_rgb("#121218")
GROOVE_LIGHT = hex_rgb("#1f1f27")
SPINDLE = hex_rgb("#0c0c10")

# Buy Me a Coffee's own colours, also the same in both themes.
BMC_YELLOW = hex_rgb("#ffdd00")
BMC_INK = hex_rgb("#0d0c22")

# Toast backgrounds by tone.
TONES = {"neutral": "mauve", "success": "green", "pending": "peach", "error": "red"}


def mix(a, b, t):
    """The colour ``t`` of the way from ``a`` to ``b`` (both opaque)."""
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def with_alpha(rgb, alpha):
    return (rgb[0], rgb[1], rgb[2], alpha)

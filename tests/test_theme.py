import pytest

from loco import theme
from loco.store import THEMES


def luminance(rgb):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize(
    ("text", "alpha", "colour"),
    [
        ("#000000", 255, (0, 0, 0)),
        ("#ffffff", 255, (255, 255, 255)),
        ("#ff8000", 255, (255, 128, 0)),
        ("#1E66F5", 255, (30, 102, 245)),
        ("#123456", 128, (0x12, 0x34, 0x56, 128)),
        ("#123456", 0, (0x12, 0x34, 0x56, 0)),
    ],
)
def test_hex_rgb_reads_the_colour_and_adds_alpha_only_when_not_opaque(text, alpha, colour):
    assert theme.hex_rgb(text, alpha) == colour


@pytest.mark.parametrize(
    ("t", "expected"),
    [(0, (10, 20, 30)), (1, (110, 220, 130)), (0.5, (60, 120, 80)), (0.25, (35, 70, 55)), (0.333, (43, 87, 63))],
)
def test_mix_blends_two_opaque_colours(t, expected):
    assert theme.mix((10, 20, 30), (110, 220, 130), t) == expected


def test_mix_ignores_alpha_and_returns_an_opaque_colour():
    assert theme.mix((0, 0, 0, 10), (200, 100, 50, 250), 0.5) == (100, 50, 25)


def test_with_alpha_replaces_any_alpha():
    assert theme.with_alpha((1, 2, 3), 99) == (1, 2, 3, 99)
    assert theme.with_alpha((1, 2, 3, 4), 99) == (1, 2, 3, 99)


@pytest.mark.parametrize("palettes", [theme.UI, theme.COVER], ids=["ui", "cover"])
def test_every_theme_names_the_same_colours(palettes):
    assert set(palettes) == set(THEMES)
    first, *others = (palettes[name] for name in THEMES)
    for other in others:
        assert set(other) == set(first)


@pytest.mark.parametrize("palettes", [theme.UI, theme.COVER], ids=["ui", "cover"])
def test_every_colour_is_rgb_or_rgba_bytes(palettes):
    for palette in palettes.values():
        for colour in palette.values():
            assert len(colour) in (3, 4)
            assert all(isinstance(v, int) and 0 <= v <= 255 for v in colour)


@pytest.mark.parametrize("name", THEMES)
def test_toast_tones_name_colours_the_theme_has(name):
    assert set(theme.TONES.values()) <= set(theme.UI[name])


@pytest.mark.parametrize("name", THEMES)
def test_ink_on_accents_and_text_on_the_base_meet_wcag_aa(name):
    palette = theme.UI[name]
    assert contrast(palette["text"], palette["base"]) >= 4.5
    for fill in [*theme.TONES.values(), "primary"]:
        assert contrast(palette["on_accent"], palette[fill]) >= 4.5, fill

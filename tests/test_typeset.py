import pytest

from loco import typeset as ts


def by_length(text):
    return len(text)


# -- covered


@pytest.mark.parametrize("code", [0x20, 0x41, 0x7E, 0xA1, 0xE9, 0xFE, 0x100, 0x141, 0x17E])
def test_the_font_covers_ascii_latin1_and_latin_extended_a(code):
    assert ts.covered(code)


@pytest.mark.parametrize(
    "code",
    [0x00, 0x09, 0x1F, 0x7F, 0x9F, 0xA0, 0xAD, 0xB5, 0xFF, 0x138, 0x149, 0x14E, 0x14F, 0x17F, 0x391, 0x1F600],
)
def test_control_codes_gaps_and_other_scripts_are_not_covered(code):
    assert not ts.covered(code)


# -- printable


@pytest.mark.parametrize("text", ["Daft Punk", "Beyonc\u00e9", "\u00c5ngstr\u00f6m", "\u0141\u00f3d\u017a", "a"])
def test_drawable_text_is_unchanged(text):
    assert ts.printable(text) == text


@pytest.mark.parametrize("text", ["", None])
def test_nothing_prints_as_nothing(text):
    assert ts.printable(text) == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  Intro ", "Intro"),
        ("Side  A", "Side A"),
        ("Line\none", "Line one"),
        ("Tab\tbed\r\n", "Tab bed"),
        ("No\u00a0break", "No break"),
        ("\u3000wide\u3000space", "wide space"),
        ("   ", ""),
        ("\u3000", ""),
    ],
)
def test_whitespace_becomes_single_spaces_on_one_line(text, expected):
    assert ts.printable(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\u201cHello\u201d", '"Hello"'),
        ("It\u2019s \u2018fine\u2019", "It's 'fine'"),
        ("Rock \u2013 Roll \u2014 Live", "Rock - Roll - Live"),
        ("Wait\u2026", "Wait..."),
        ("\u2039a\u203a", "<a>"),
        ("5 \u2212 3", "5 - 3"),
        ("\u20ac5", "EUR5"),
        ("Brand\u2122", "BrandTM"),
        ("\u2116 1", "No 1"),
        ("a\u2022b", "a\u00b7b"),
        ("rock\u02bcn\u02bcroll", "rock'n'roll"),
        ("\u0149", "'n"),
        ("\u00b5-Ziq", "u-Ziq"),
        ("na\u00efve \u00ff", "na\u00efve y"),
        ("\u0152uvre \u014e\u014f", "\u0152uvre Oo"),
        ("Stra\u017fe", "Strase"),
    ],
)
def test_typographic_marks_and_font_gaps_become_ascii(text, expected):
    assert ts.printable(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\u0395\u03bb\u03bb\u03ac\u03b4\u03b1", "Ellada"),
        ("\u03a3\u03c9\u03ba\u03c1\u03ac\u03c4\u03b7\u03c2", "Sokratis"),
        ("\u0398\u03b5\u03cc\u03c2", "Theos"),
        ("\u03a7\u03a8", "ChPs"),
        ("\u0386\u038f\u03aa\u03ab", "AOIY"),
        ("\u0390\u03b0", "iy"),
    ],
)
def test_greek_is_transliterated(text, expected):
    assert ts.printable(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\u041c\u043e\u0441\u043a\u0432\u0430", "Moskva"),
        ("\u0429\u0443\u043a\u0430", "Shchuka"),
        ("\u041e\u0431\u044a\u0435\u043a\u0442", "Obekt"),
        ("\u042d\u0442\u043e \u042e\u043b\u044f", "Eto Yulya"),
        ("\u0407\u0436\u0430\u043a", "Yizhak"),
        ("\u0401\u0451\u0404\u0454\u0406\u0456\u0407\u0490\u0491", "YoyoYeyeIiYiGg"),
    ],
)
def test_cyrillic_is_transliterated(text, expected):
    assert ts.printable(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Song \U0001f3b5", "Song"),
        ("a\U0001f3b5b", "ab"),
        ("\U0001f468\u200d\U0001f469\u200d\U0001f467 Family", "Family"),
        ("Heart \u2764\ufe0f", "Heart"),
        ("e\u0301", "e"),
        ("a \u2192 b", "a b"),
        ("in\u200bvisible\u2060", "invisible"),
        ("co\u00adop", "coop"),
        ("\ufeffBOM", "BOM"),
        ("bell\x07\x7f", "bell"),
        ("flag \U000e0067\U000e0062", "flag"),
    ],
)
def test_invisible_marks_and_emoji_are_dropped(text, expected):
    assert ts.printable(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("\u6771\u4eac", "??"),
        ("BTS \ubc29\ud0c4", "BTS ??"),
        ("\u01c5", "?"),
        ("\u05e9\u05dc\u05d5\u05dd", "????"),
    ],
)
def test_other_characters_show_as_question_marks(text, expected):
    assert ts.printable(text) == expected


@pytest.mark.parametrize("text", ["\U0001f3b5", "\U0001f3b5 \U0001f3b6", "\u200b"])
def test_a_name_of_only_dropped_characters_shows_as_a_question_mark(text):
    assert ts.printable(text) == "?"


def test_printable_output_is_always_drawable_on_one_line():
    sample = "".join(chr(code) for code in range(0, 0x3000, 7)) + "\U0001f600\U000e0001\u4e00"
    line = ts.printable(sample)
    assert line
    assert all(ts.covered(ord(char)) for char in line)
    assert "  " not in line
    assert line == line.strip()


# -- ellipsize


def test_text_that_fits_is_returned_unchanged():
    assert ts.ellipsize("Hello", 5, by_length) == "Hello"
    assert ts.ellipsize("", 0, by_length) == ""


@pytest.mark.parametrize(
    ("text", "width", "expected"),
    [
        ("Hello world", 10, "Hello w..."),
        ("Hello world", 8, "Hello..."),
        ("Hello world", 9, "Hello..."),  # the trailing space is trimmed
        ("Hello world", 4, "H..."),
        ("Hello world", 3, "..."),
        ("Hello world", 2, ""),
        ("Hello world", -1, ""),
    ],
)
def test_text_too_wide_is_cut_and_ends_with_an_ellipsis(text, width, expected):
    assert ts.ellipsize(text, width, by_length) == expected


def test_ellipsize_keeps_the_longest_prefix_that_fits():
    widths = {"W": 9, "i": 2, ".": 2, " ": 3}

    def measure(text):
        return sum(widths.get(char, 5) for char in text)

    text = "Wii Wait iWi wow"
    for width in range(measure(text) + 1):
        result = ts.ellipsize(text, width, measure)
        if result in ("", text):
            continue
        assert result.endswith(ts.ELLIPSIS)
        assert measure(result) <= width
        prefix = result[: -len(ts.ELLIPSIS)]
        assert text.startswith(prefix)
        cut = len(prefix)
        while text[cut] == " ":
            cut += 1
        assert measure(text[: cut + 1] + ts.ELLIPSIS) > width


def test_a_single_wide_character_leaves_only_the_ellipsis():
    def measure(text):
        return sum(20 if char == "M" else 1 for char in text)

    assert ts.ellipsize("M", 10, measure) == "..."

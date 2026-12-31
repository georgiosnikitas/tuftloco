"""Text the badge's font can draw.

MonaSans, the badge's font, covers printable ASCII, Latin-1 and Latin
Extended-A; anything else draws as nothing. Spotify names can hold any
script, so before drawing, typographic punctuation becomes its ASCII
twin, Greek and Cyrillic are transliterated, invisible marks and emoji are
dropped and any other character shows as "?" rather than vanishing.
"""

ELLIPSIS = "..."

# Code points inside the covered ranges that the font still lacks.
_GAPS = (0xAD, 0xB5, 0xFF, 0x138, 0x149, 0x14E, 0x14F)

_MAP = {
    0x09: " ",
    0x0A: " ",
    0x0D: " ",
    0xA0: " ",
    0xB5: "u",
    0xFF: "y",
    0x138: "k",
    0x149: "'n",
    0x14E: "O",
    0x14F: "o",
    0x17F: "s",
    0x2010: "-",
    0x2011: "-",
    0x2012: "-",
    0x2013: "-",
    0x2014: "-",
    0x2015: "-",
    0x2018: "'",
    0x2019: "'",
    0x201A: "'",
    0x201B: "'",
    0x201C: '"',
    0x201D: '"',
    0x201E: '"',
    0x201F: '"',
    0x2022: "\u00b7",
    0x2026: ELLIPSIS,
    0x2027: "\u00b7",
    0x202F: " ",
    0x2032: "'",
    0x2033: '"',
    0x2039: "<",
    0x203A: ">",
    0x205F: " ",
    0x20AC: "EUR",
    0x2116: "No",
    0x2122: "TM",
    0x2212: "-",
    0x2219: "\u00b7",
    0x3000: " ",
    0x02BC: "'",
}

# U+0391..U+03A9 (U+03A2 is unassigned; its lowercase twin is the final sigma).
_GREEK = (
    "A", "V", "G", "D", "E", "Z", "I", "Th", "I", "K", "L", "M", "N",
    "X", "O", "P", "R", "S", "S", "T", "Y", "F", "Ch", "Ps", "O",
)  # fmt: skip

_GREEK_TONOS = {
    0x386: "A",
    0x388: "E",
    0x389: "I",
    0x38A: "I",
    0x38C: "O",
    0x38E: "Y",
    0x38F: "O",
    0x390: "i",
    0x3AA: "I",
    0x3AB: "Y",
    0x3AC: "a",
    0x3AD: "e",
    0x3AE: "i",
    0x3AF: "i",
    0x3B0: "y",
    0x3CA: "i",
    0x3CB: "y",
    0x3CC: "o",
    0x3CD: "y",
    0x3CE: "o",
}

# U+0410..U+042F.
_CYRILLIC = (
    "A", "B", "V", "G", "D", "E", "Zh", "Z", "I", "Y", "K", "L", "M", "N", "O", "P",
    "R", "S", "T", "U", "F", "Kh", "Ts", "Ch", "Sh", "Shch", "", "Y", "", "E", "Yu", "Ya",
)  # fmt: skip

_CYRILLIC_EXTRA = {
    0x401: "Yo",
    0x404: "Ye",
    0x406: "I",
    0x407: "Yi",
    0x451: "yo",
    0x454: "ye",
    0x456: "i",
    0x457: "yi",
    0x490: "G",
    0x491: "g",
}

# Invisible or decorative: combining marks, zero-width and direction marks,
# variation selectors, arrows and symbols, emoji and tag characters.
_DROPPED = (
    (0x00, 0x1F),
    (0x7F, 0x9F),
    (0xAD, 0xAD),
    (0x300, 0x36F),
    (0x200B, 0x200F),
    (0x2028, 0x202E),
    (0x2060, 0x206F),
    (0x20D0, 0x20FF),
    (0x2190, 0x2BFF),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0x1F000, 0x1FAFF),
    (0xE0000, 0xE007F),
)


def covered(code):
    """True when the font has a glyph for ``code``."""
    if 0x20 <= code <= 0x7E:
        return True
    return 0xA1 <= code <= 0x17E and code not in _GAPS


def _dropped(code):
    return any(low <= code <= high for low, high in _DROPPED)


def _replacement(code):
    """What stands in for an uncovered character: a string ("" drops it)."""
    if code in _MAP:
        return _MAP[code]
    if 0x391 <= code <= 0x3A9:
        return _GREEK[code - 0x391]
    if 0x3B1 <= code <= 0x3C9:
        return _GREEK[code - 0x3B1].lower()
    if code in _GREEK_TONOS:
        return _GREEK_TONOS[code]
    if 0x410 <= code <= 0x42F:
        return _CYRILLIC[code - 0x410]
    if 0x430 <= code <= 0x44F:
        return _CYRILLIC[code - 0x430].lower()
    if code in _CYRILLIC_EXTRA:
        return _CYRILLIC_EXTRA[code]
    if _dropped(code):
        return ""
    return "?"


def printable(text):
    """``text`` as the font can draw it, on one line with single spaces."""
    if not text:
        return ""
    out = []
    plain = True
    for char in text:
        code = ord(char)
        if covered(code):
            out.append(char)
        else:
            plain = False
            out.append(_replacement(code))
    line = text if plain else "".join(out)
    if plain and "  " not in line and line[0] != " " and line[-1] != " ":
        return line
    line = " ".join(line.split())
    return line if line or not text.strip() else "?"


def ellipsize(text, width, measure):
    """The longest prefix of ``text`` that fits ``width`` with "..." added,
    or ``text`` itself when it fits. ``measure(text)`` returns a width."""
    if measure(text) <= width:
        return text
    room = width - measure(ELLIPSIS)
    if room < 0:
        return ""
    low, high = 0, len(text) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if measure(text[:middle]) <= room:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + ELLIPSIS

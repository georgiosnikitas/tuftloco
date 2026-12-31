"""The "Buy me a coffee" QR code, precomputed so the badge only draws it.

Version 3, error correction M, made with node-qrcode (the same matrix the
demo draws). Regenerate ``ROWS`` if the URL changes: each hex word is one
row, the most significant of its 29 bits the leftmost module.
"""

URL = "https://buymeacoffee.com/georgiosnikitas"
SIZE = 29
QUIET = 2

ROWS = (
    "1fcd9f7f 104e3941 175d425d 175cc85d 17575f5d 105b7041 1fd5557f 001a2300 17c7ce7c 098f1ef1 "
    "0ce02930 1618512a 12c6c80c 13af57f1 1ed2b9bc 1ca84102 0c59382c 123497f5 17d2f0b4 16179372 "
    "174849f7 00141d1f 1fc03b5c 105c6312 175109f7 1753512f 17537efe 1048954a 1fdf2a54"
)


def modules(rows=ROWS, size=SIZE):
    """The matrix as rows of booleans, True for a dark module."""
    words = rows.split()
    if len(words) != size:
        raise ValueError("expected %d rows" % size)
    matrix = []
    for word in words:
        bits = int(word, 16)
        if bits >> size:
            raise ValueError("row wider than %d modules" % size)
        matrix.append([bool((bits >> (size - 1 - x)) & 1) for x in range(size)])
    return matrix


def runs(matrix):
    """The dark modules as ``(x, y, width)`` horizontal runs, so drawing
    takes one rectangle per run instead of one per module."""
    out = []
    for y, row in enumerate(matrix):
        x = 0
        size = len(row)
        while x < size:
            if not row[x]:
                x += 1
                continue
            start = x
            while x < size and row[x]:
                x += 1
            out.append((start, y, x - start))
    return out

import pytest

from loco import qr

VERSION = 3
FORMAT_MASK = 0x5412
FORMAT_GENERATOR = 0x537
EC_LEVEL_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}


@pytest.fixture(scope="module")
def matrix():
    return qr.modules()


def finder_expected(dx, dy):
    ring = max(abs(dx - 3), abs(dy - 3))
    return ring != 2


def test_matrix_is_square_and_sized_for_version_3(matrix):
    assert len(matrix) == qr.SIZE == 17 + 4 * VERSION
    assert all(len(row) == qr.SIZE for row in matrix)
    assert all(isinstance(cell, bool) for row in matrix for cell in row)


@pytest.mark.parametrize(("left", "top"), [(0, 0), (qr.SIZE - 7, 0), (0, qr.SIZE - 7)])
def test_finder_patterns_and_their_separators_sit_in_three_corners(matrix, left, top):
    for dy in range(7):
        for dx in range(7):
            assert matrix[top + dy][left + dx] is finder_expected(dx, dy), (dx, dy)
    # The light separator round the finder, inside the symbol.
    for i in range(-1, 8):
        for x, y in ((left + i, top - 1), (left + i, top + 7), (left - 1, top + i), (left + 7, top + i)):
            if 0 <= x < qr.SIZE and 0 <= y < qr.SIZE:
                assert not matrix[y][x], (x, y)


def test_timing_patterns_alternate_between_the_finders(matrix):
    for i in range(8, qr.SIZE - 8):
        assert matrix[6][i] is (i % 2 == 0)
        assert matrix[i][6] is (i % 2 == 0)


def test_alignment_pattern_is_centred_at_22_22(matrix):
    centre = 4 * VERSION + 10
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            assert matrix[centre + dy][centre + dx] is (max(abs(dx), abs(dy)) != 1), (dx, dy)


def test_the_dark_module_is_set(matrix):
    assert matrix[4 * VERSION + 9][8]


def read_format(matrix):
    """Both 15-bit copies of the format information (bit 0 first)."""
    size = len(matrix)

    def bit(x, y):
        return int(matrix[y][x])

    first = [bit(8, i) for i in range(6)] + [bit(8, 7), bit(8, 8), bit(7, 8)]
    first += [bit(14 - i, 8) for i in range(9, 15)]
    second = [bit(size - 1 - i, 8) for i in range(8)] + [bit(8, size - 15 + i) for i in range(8, 15)]
    return [sum(b << i for i, b in enumerate(bits)) for bits in (first, second)]


def test_format_information_is_valid_error_correction_m_in_both_copies(matrix):
    first, second = read_format(matrix)
    assert first == second
    unmasked = first ^ FORMAT_MASK
    data = unmasked >> 10
    remainder = data << 10
    for shift in range(4, -1, -1):
        if remainder & (1 << (shift + 10)):
            remainder ^= FORMAT_GENERATOR << shift
    assert remainder == unmasked & 0x3FF  # a valid BCH(15, 5) codeword
    assert data >> 3 == EC_LEVEL_BITS["M"]


def test_qr_decodes_to_the_url_with_the_app_quiet_zone():
    zxingcpp = pytest.importorskip("zxingcpp")
    image_module = pytest.importorskip("PIL.Image")
    scale = 6
    side = (qr.SIZE + 2 * qr.QUIET) * scale
    image = image_module.new("L", (side, side), 255)
    for x, y, width in qr.runs(qr.modules()):
        left = (x + qr.QUIET) * scale
        top = (y + qr.QUIET) * scale
        image.paste(0, (left, top, left + width * scale, top + scale))
    results = zxingcpp.read_barcodes(image)
    assert [r.text for r in results] == [qr.URL]
    assert results[0].ec_level == "M"


# -- modules


def test_modules_reads_each_word_most_significant_bit_leftmost():
    assert qr.modules("4 1 7", 3) == [[True, False, False], [False, False, True], [True, True, True]]


@pytest.mark.parametrize(
    ("rows", "size"),
    [("1 2", 3), ("1 2 3 4", 3), ("", 1), ("8 0 0", 3), ("ff 0 0", 3)],
)
def test_modules_rejects_the_wrong_row_count_or_width(rows, size):
    with pytest.raises(ValueError):
        qr.modules(rows, size)


# -- runs


@pytest.mark.parametrize(
    ("matrix", "expected"),
    [
        ([[False, False, False]], []),
        ([[True, True, True]], [(0, 0, 3)]),
        ([[True, True, False, True]], [(0, 0, 2), (3, 0, 1)]),
        ([[False, True, True], [True, False, True]], [(1, 0, 2), (0, 1, 1), (2, 1, 1)]),
        ([], []),
    ],
)
def test_runs_are_maximal_horizontal_spans_of_dark_modules(matrix, expected):
    assert qr.runs(matrix) == expected


def test_runs_redraw_the_qr_exactly(matrix):
    drawn = [[False] * qr.SIZE for _ in range(qr.SIZE)]
    previous = None
    for x, y, width in qr.runs(matrix):
        assert width > 0
        if previous is not None and previous[1] == y:
            assert x > previous[0] + previous[2]  # never two touching runs
        for i in range(width):
            assert not drawn[y][x + i]
            drawn[y][x + i] = True
        previous = (x, y, width)
    assert drawn == matrix

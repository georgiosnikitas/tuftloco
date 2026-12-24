import pytest

from loco.fnv import fnv1a32

# Landon Curt Noll's published FNV-1a 32-bit test vectors.
VECTORS = [
    (b"", 0x811C9DC5),
    (b"a", 0xE40C292C),
    (b"b", 0xE70C2DE5),
    (b"foo", 0xA9F37ED7),
    (b"foobar", 0xBF9CF968),
]


@pytest.mark.parametrize(("data", "expected"), VECTORS)
def test_matches_the_published_vectors(data, expected):
    assert fnv1a32(data) == expected


@pytest.mark.parametrize("wrap", [bytes, bytearray, memoryview])
def test_accepts_any_bytes_like_object(wrap):
    assert fnv1a32(wrap(b"foobar")) == 0xBF9CF968


def test_stays_within_32_bits_for_high_bytes_and_long_input():
    for data in (b"\xff" * 4, bytes(range(256)) * 64):
        assert 0 <= fnv1a32(data) <= 0xFFFFFFFF


def test_order_of_bytes_matters():
    assert fnv1a32(b"ab") != fnv1a32(b"ba")

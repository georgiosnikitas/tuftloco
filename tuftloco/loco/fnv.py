"""FNV-1a, the 32-bit hash the generated covers and the store share."""

OFFSET_BASIS = 0x811C9DC5
PRIME = 0x01000193


def fnv1a32(data):
    """The FNV-1a hash of ``data``, a bytes-like object."""
    value = OFFSET_BASIS
    for byte in data:
        value = ((value ^ byte) * PRIME) & 0xFFFFFFFF
    return value

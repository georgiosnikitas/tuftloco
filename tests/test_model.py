"""Tests for loco.model: text fitting and cleaning, the model and the
command checks."""

import pytest

from loco import model as m

NOT_READY = (
    (m.UNPROVISIONED, m.ERR_UNPROVISIONED),
    (m.AUTH_EXPIRED, m.ERR_AUTH_EXPIRED),
    (m.STARTING, m.ERR_STARTING),
    (m.OFFLINE, m.ERR_OFFLINE),
    (m.RATE_LIMITED, m.ERR_RATE_LIMITED),
)
READY = (m.SPOTIFY_UNAVAILABLE, m.IDLE, m.NO_ACTIVE_DEVICE, m.PAUSED, m.PLAYING)


def device(id="spk", active=True, restricted=False, supports_volume=True):
    return m.Device(id, "Speaker " + id, "Speaker", active, restricted, supports_volume)


@pytest.mark.parametrize(
    ("kind", "cls"),
    [
        (m.PLAY, m.CLASS_TRANSPORT),
        (m.PAUSE, m.CLASS_TRANSPORT),
        (m.NEXT, m.CLASS_TRANSPORT),
        (m.PREV, m.CLASS_TRANSPORT),
        (m.VOLUME, m.CLASS_VOLUME),
        (m.DEVICE, m.CLASS_DEVICE),
    ],
)
def test_class_of_groups_kinds_into_their_queue_class(kind, cls):
    assert m.class_of(kind) == cls


def test_utf8_len_counts_encoded_bytes_not_characters():
    assert m.utf8_len("aé€🎵") == 1 + 2 + 3 + 4


def test_utf8_len_counts_a_lone_surrogate_as_three_bytes_like_micropython():
    assert m.utf8_len("x\ud800y") == 5


# -- fit


@pytest.mark.parametrize(
    ("text", "capacity", "expected"),
    [
        ("hello", 10, "hello"),
        ("hello", 5, "hello"),
        ("hello", 3, "hel"),
        ("hello", 0, ""),
        ("", 4, ""),
        ("aé", 3, "aé"),
        ("aé", 2, "a"),
        ("a€", 3, "a"),
        ("a€", 2, "a"),
        ("🎵🎵", 7, "🎵"),
        ("🎵", 3, ""),
        ("ééé", 5, "éé"),
        ("hello", -1, ""),
        ("x\ud800y", 4, "x\ud800"),
        ("x\ud800y", 3, "x"),
    ],
)
def test_fit_keeps_longest_prefix_that_fits_without_splitting_a_character(text, capacity, expected):
    assert m.fit(text, capacity) == expected


def test_fit_result_is_always_a_decodable_prefix_within_capacity():
    text = "Björk – 🎵 Café 東京"
    for capacity in range(len(text.encode()) + 2):
        cut = m.fit(text, capacity)
        assert text.startswith(cut)
        assert m.utf8_len(cut) <= capacity
        # Nothing more would have fitted.
        if cut != text:
            assert m.utf8_len(text[: len(cut) + 1]) > capacity


# -- clean_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Teardrop", "Teardrop"),
        ("Björk – 🎵", "Björk – 🎵"),
        ("Line\nBreak", "Line Break"),
        ("Smart\tSpeaker", "Smart Speaker"),
        ("nul\x00end", "nul end"),
        ("\x1f\x7f", "  "),
        # MicroPython's json leaves a surrogate pair as two code points.
        ("\ud83c\udfb5 note", "🎵 note"),
        ("x\ud83c", "x\ufffd"),
        ("\udfb5x", "\ufffdx"),
        ("\ud83cx", "\ufffdx"),
        ("\ud83c\ud83c\udfb5", "\ufffd🎵"),
        ("\udfb5\ud83c", "\ufffd\ufffd"),
        ("a\n\ud83c\udfb5\x00", "a 🎵 "),
    ],
)
def test_clean_text_makes_text_display_safe(raw, expected):
    assert m.clean_text(raw) == expected


def test_clean_text_output_always_encodes_as_utf8():
    raw = "\ud800\udc00\ud800\ud800\udfff\x00"
    assert m.clean_text(raw).encode().decode() == "\U00010000\ufffd\U000103ff "


# -- value types


@pytest.mark.parametrize(
    "value",
    [
        m.Track("Pneuma", "Tool", "https://i.scdn.co/image/a", 713000),
        m.Device("bo", "B&O 'Speakers'", "Speaker", True, False, True),
        m.Volume(True, 42),
        m.Volume(),
    ],
)
def test_repr_round_trips_for_readable_test_failures(value):
    namespace = {"Track": m.Track, "Device": m.Device, "Volume": m.Volume}
    assert eval(repr(value), namespace).key() == value.key()


def test_device_copy_is_independent_of_the_original():
    original = device("a", active=True)
    twin = original.copy()
    twin.active = False
    twin.name = "renamed"
    assert original.active is True
    assert original.name == "Speaker a"
    assert twin.key() != original.key()


# -- retry_after_s


@pytest.mark.parametrize(
    ("status", "until_ms", "now_ms", "expected"),
    [
        (m.RATE_LIMITED, 10000, 9999, 1),
        (m.RATE_LIMITED, 10000, 9000, 1),
        (m.RATE_LIMITED, 10000, 8999, 2),
        (m.RATE_LIMITED, 40000, 10000, 30),
        (m.RATE_LIMITED, 10000, 10000, 0),
        (m.RATE_LIMITED, 10000, 12000, 0),
        (m.PLAYING, 10000, 5000, 0),
        (m.OFFLINE, 10000, 5000, 0),
    ],
)
def test_retry_after_s_rounds_the_remaining_wait_up_to_whole_seconds(status, until_ms, now_ms, expected):
    model = m.Model()
    model.status = status
    model.retry_until_ms = until_ms
    assert model.retry_after_s(now_ms) == expected


# -- device lookups


def test_active_device_is_the_first_active_one():
    model = m.Model()
    model.devices = [device("a", active=False), device("b", active=True), device("c", active=True)]
    assert m.active_device(model).id == "b"


def test_active_device_is_none_when_nothing_is_active():
    model = m.Model()
    assert m.active_device(model) is None
    model.devices = [device("a", active=False)]
    assert m.active_device(model) is None


def test_find_device_matches_by_id():
    model = m.Model()
    model.devices = [device("a"), device("b")]
    assert m.find_device(model, "b").id == "b"
    assert m.find_device(model, "zzz") is None


def test_find_device_never_matches_an_empty_id():
    model = m.Model()
    model.devices = [device("")]
    assert m.find_device(model, "") is None


# -- command checks


@pytest.mark.parametrize(("status", "error"), NOT_READY)
def test_check_ready_refuses_statuses_that_cannot_take_commands(status, error):
    assert m.check_ready(status) == error


@pytest.mark.parametrize("status", READY)
def test_check_ready_lets_through_statuses_that_can_take_commands(status):
    assert m.check_ready(status) is None


@pytest.mark.parametrize(
    ("target", "error"),
    [
        (None, m.ERR_NO_ACTIVE_DEVICE),
        (device(restricted=True), m.ERR_RESTRICTED_DEVICE),
        (device(), None),
    ],
)
def test_check_transport_target(target, error):
    assert m.check_transport_target(target) == error


def test_check_transport_refuses_no_active_device_status_even_with_a_device():
    assert m.check_transport(m.NO_ACTIVE_DEVICE, device()) == m.ERR_NO_ACTIVE_DEVICE


@pytest.mark.parametrize(("status", "error"), NOT_READY)
def test_check_transport_readiness_outranks_the_device(status, error):
    assert m.check_transport(status, device(restricted=True)) == error
    assert m.check_transport(status, None) == error


@pytest.mark.parametrize("status", [m.PLAYING, m.PAUSED, m.IDLE, m.SPOTIFY_UNAVAILABLE])
def test_check_transport_on_a_ready_status_checks_the_active_device(status):
    assert m.check_transport(status, device()) is None
    assert m.check_transport(status, None) == m.ERR_NO_ACTIVE_DEVICE
    assert m.check_transport(status, device(restricted=True)) == m.ERR_RESTRICTED_DEVICE


def test_check_device_allows_a_transfer_when_nothing_is_active():
    assert m.check_device(m.NO_ACTIVE_DEVICE, device(active=False)) is None


@pytest.mark.parametrize(
    ("status", "target", "error"),
    [
        (m.PLAYING, None, m.ERR_NO_ACTIVE_DEVICE),
        (m.PLAYING, device(restricted=True), m.ERR_RESTRICTED_DEVICE),
        (m.OFFLINE, device(), m.ERR_OFFLINE),
        (m.AUTH_EXPIRED, None, m.ERR_AUTH_EXPIRED),
    ],
)
def test_check_device_refusals(status, target, error):
    assert m.check_device(status, target) == error


@pytest.mark.parametrize(
    ("active", "volume", "error"),
    [
        (device(), m.Volume(True, 50), None),
        (device(), m.Volume(True, 0), None),
        (device(), m.Volume(False, 50), m.ERR_VOLUME_UNSUPPORTED),
        (device(), m.Volume(True, None), m.ERR_VOLUME_UNSUPPORTED),
        (None, m.Volume(True, 50), m.ERR_NO_ACTIVE_DEVICE),
        (device(restricted=True), m.Volume(False, None), m.ERR_RESTRICTED_DEVICE),
    ],
)
def test_check_volume_target(active, volume, error):
    assert m.check_volume_target(active, volume) == error


@pytest.mark.parametrize(
    ("status", "active", "volume", "error"),
    [
        (m.PLAYING, device(), m.Volume(True, 50), None),
        (m.PAUSED, device(), m.Volume(False, None), m.ERR_VOLUME_UNSUPPORTED),
        (m.NO_ACTIVE_DEVICE, device(), m.Volume(True, 50), m.ERR_NO_ACTIVE_DEVICE),
        (m.RATE_LIMITED, device(), m.Volume(True, 50), m.ERR_RATE_LIMITED),
        (m.STARTING, None, m.Volume(), m.ERR_STARTING),
    ],
)
def test_check_volume_checks_status_then_device_then_volume(status, active, volume, error):
    assert m.check_volume(status, active, volume) == error

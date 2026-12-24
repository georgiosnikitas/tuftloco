"""Tests for loco.poller: poll scheduling, backoff, rate limits and folding
replies into the model."""

import pytest

from loco import model as m
from loco import poller as p

T0 = 100000
TEARDROP = m.Track("Teardrop", "Massive Attack", "https://i.scdn.co/image/a", 329000)
PNEUMA = m.Track("Pneuma", "Tool", "https://i.scdn.co/image/b", 713000)


def device(id="spk", active=True, restricted=False, supports_volume=True, name=None):
    return m.Device(id, name or "Speaker " + id, "Speaker", active, restricted, supports_volume)


def playback(is_playing=True, track=TEARDROP, progress_ms=1000, dev="default", volume=50):
    reply = p.PlayerReply(p.PLAYBACK)
    reply.is_playing = is_playing
    reply.track = track
    reply.progress_ms = progress_ms
    reply.device = device() if dev == "default" else dev
    reply.volume_percent = volume
    return reply


def rate_limited(retry_after_s=None, reply_class=p.PlayerReply):
    reply = reply_class(p.RATE_LIMITED)
    reply.retry_after_s = retry_after_s
    return reply


def devices_reply(*listed):
    reply = p.DevicesReply(p.DEVICES)
    reply.devices = list(listed)
    return reply


def make(status=m.STARTING, read_at=T0):
    model = m.Model()
    poller = p.Poller(model, status)
    if read_at is not None:
        poller.state_read(read_at)
    return model, poller


def poll(poller, reply, at, random=0):
    poller.poll_sent(at)
    poller.poll_finished(reply, at, random)


def poll_devices(poller, reply, at, random=0):
    poller.devices_sent(at)
    poller.devices_finished(reply, at, random)


def keys(devices):
    return [d.key() for d in devices]


# -- scheduling


def test_the_boot_status_is_published():
    model, _ = make(m.UNPROVISIONED)
    assert model.status == m.UNPROVISIONED


def test_nothing_is_polled_until_someone_reads_the_state():
    _, poller = make(read_at=None)
    assert poller.next_due(T0) == p.DUE_NONE


def test_the_device_list_is_polled_before_the_playback_state():
    _, poller = make()
    assert poller.next_due(T0) == p.DUE_DEVICES
    poller.devices_sent(T0)
    assert poller.next_due(T0) == p.DUE_PLAYBACK
    poller.poll_sent(T0)
    assert poller.next_due(T0) == p.DUE_NONE


@pytest.mark.parametrize(("elapsed_ms", "due"), [(59999, p.DUE_DEVICES), (60000, p.DUE_NONE)])
def test_polling_stops_a_minute_after_the_last_read(elapsed_ms, due):
    _, poller = make()
    assert poller.next_due(T0 + elapsed_ms) == due


def test_a_new_read_resumes_polling():
    _, poller = make()
    poller.state_read(T0 + 90000)
    assert poller.next_due(T0 + 90000) == p.DUE_DEVICES


@pytest.mark.parametrize("status", [m.UNPROVISIONED, m.AUTH_EXPIRED])
def test_nothing_is_polled_without_usable_credentials(status):
    _, poller = make(status)
    assert poller.next_due(T0) == p.DUE_NONE


@pytest.mark.parametrize(
    "reply",
    [
        playback(is_playing=True),
        playback(is_playing=False),
        playback(is_playing=False, track=None),
        playback(dev=None),
        p.PlayerReply(p.NO_PLAYBACK),
    ],
    ids=["playing", "paused", "idle", "no-device", "no-playback"],
)
def test_playback_is_polled_every_2500_ms_whatever_is_playing(reply):
    _, poller = make()
    poll_devices(poller, devices_reply(), T0)
    poll(poller, reply, T0)
    assert poller.next_due(T0 + 2499) == p.DUE_NONE
    assert poller.next_due(T0 + 2500) == p.DUE_PLAYBACK


def test_devices_are_polled_every_10_s():
    _, poller = make()
    poll_devices(poller, devices_reply(device("a")), T0)
    poll(poller, playback(), T0)
    poller.state_read(T0 + 9999)
    assert poller.devices_due(T0 + 9999) is False
    assert poller.next_due(T0 + 10000) == p.DUE_DEVICES


def test_a_poll_in_flight_is_not_sent_again():
    _, poller = make()
    poller.poll_sent(T0)
    assert poller.poll_due(T0 + 60000 - 1) is False
    poller.poll_failed(T0 + 30000, 0)
    assert poller.poll_due(T0 + 30000 + 2500) is True


# -- failures


def test_failed_polls_back_off_but_never_poll_faster_than_the_cadence():
    _, poller = make()
    waits = []
    now = T0
    for _ in range(7):
        poller.poll_sent(now)
        poller.poll_finished(p.PlayerReply(p.FAILED), now, 0)
        waits.append(poller.next_poll_ms - now)
        now = poller.next_poll_ms
    assert waits == [2500, 2500, 2500, 4000, 8000, 16000, 30000]


def test_backoff_jitter_comes_from_the_random_value():
    _, poller = make()
    for _ in range(3):
        poller.poll_failed(T0, 0)
    poller.poll_failed(T0, 3999)
    assert poller.next_poll_ms == T0 + 4000 + 3999


def test_a_successful_poll_resets_the_backoff():
    _, poller = make()
    for _ in range(5):
        poller.poll_failed(T0, 0)
    poll(poller, playback(), T0)
    poller.poll_failed(T0, 0)
    poller.poll_failed(T0, 0)
    poller.poll_failed(T0, 0)
    poller.poll_failed(T0, 0)
    assert poller.next_poll_ms == T0 + 4000


def test_failed_device_polls_back_off_from_the_device_cadence():
    _, poller = make()
    waits = []
    for _ in range(6):
        poll_devices(poller, p.DevicesReply(), T0)
        waits.append(poller.next_devices_ms - T0)
    assert waits == [10000, 10000, 10000, 10000, 10000, 16000]


def test_a_device_list_resets_the_device_backoff():
    _, poller = make()
    for _ in range(6):
        poller.devices_failed(T0, 0)
    poll_devices(poller, devices_reply(), T0)
    for _ in range(6):
        poller.devices_failed(T0, 0)
    assert poller.next_devices_ms == T0 + 16000


def test_a_failed_poll_does_not_change_what_is_shown():
    model, poller = make()
    poll(poller, playback(), T0)
    seq = model.seq
    poll(poller, p.PlayerReply(p.FAILED), T0 + 2500)
    assert (model.status, model.track, model.seq) == (m.PLAYING, TEARDROP, seq)


# -- rate limits


def test_a_rate_limited_poll_waits_for_retry_after():
    model, poller = make()
    poll(poller, rate_limited(30), T0)
    assert model.status == m.RATE_LIMITED
    assert model.retry_until_ms == T0 + 30000
    assert model.retry_after_s(T0) == 30
    assert poller.retry_after_s == 30
    poller.state_read(T0 + 29999)
    assert poller.next_due(T0 + 29999) == p.DUE_NONE
    assert poller.next_due(T0 + 30000) == p.DUE_DEVICES


@pytest.mark.parametrize(
    ("retry_after_s", "window_ms", "next_poll_ms"),
    [
        (0, 1000, 2500),
        (1, 1000, 2500),
        (2, 2000, 2500),
        (3, 3000, 3000),
        (86400, 86400000, 86400000),
        (999999999, 86400000, 86400000),
    ],
)
def test_retry_after_is_clamped_and_never_shortens_the_poll_cadence(retry_after_s, window_ms, next_poll_ms):
    model, poller = make()
    poll(poller, rate_limited(retry_after_s), T0)
    assert model.retry_until_ms == T0 + window_ms
    assert poller.next_poll_ms == T0 + next_poll_ms


def test_without_retry_after_rate_limits_back_off_exponentially():
    _, poller = make()
    seen = []
    for _ in range(5):
        poll(poller, rate_limited(None), T0)
        seen.append(poller.retry_after_s)
    assert seen == [1, 1, 2, 4, 8]


def test_a_successful_poll_resets_the_rate_limit_backoff():
    _, poller = make()
    for _ in range(4):
        poller.rate_limited(None, T0, 0)
    poll(poller, playback(), T0 + 10000)
    poller.rate_limited(None, T0 + 20000, 0)
    assert poller.retry_after_s == 1


def test_a_shorter_rate_limit_never_shortens_the_window():
    model, poller = make()
    poller.rate_limited(60, T0, 0)
    poller.rate_limited(5, T0 + 1000, 0)
    assert model.retry_until_ms == T0 + 60000
    poller.rate_limited(120, T0 + 2000, 0)
    assert model.retry_until_ms == T0 + 122000


def test_the_status_recovers_when_the_rate_limit_window_ends():
    model, poller = make()
    poll(poller, playback(), T0)
    poller.rate_limited(10, T0, 0)
    assert model.status == m.RATE_LIMITED
    poller.tick(T0 + 9999)
    assert model.status == m.RATE_LIMITED
    seq = model.seq
    poller.tick(T0 + 10000)
    assert model.status == m.PLAYING
    assert model.seq == seq + 1
    poller.tick(T0 + 10001)
    assert model.seq == seq + 1


def test_a_rate_limited_device_poll_holds_back_every_poll():
    model, poller = make()
    poll_devices(poller, rate_limited(20, p.DevicesReply), T0)
    assert model.status == m.RATE_LIMITED
    assert poller.next_devices_ms == T0 + 20000
    assert poller.poll_due(T0 + 19999) is False
    assert poller.poll_due(T0 + 20000) is True


def test_a_short_rate_limit_on_devices_keeps_the_device_cadence():
    _, poller = make()
    poll_devices(poller, rate_limited(2, p.DevicesReply), T0)
    assert poller.next_devices_ms == T0 + 10000


# -- poll_now


def test_poll_now_brings_a_waiting_device_poll_forward():
    _, poller = make()
    poll_devices(poller, devices_reply(), T0)
    poller.poll_now(T0 + 4000)
    assert poller.next_due(T0 + 4000) == p.DUE_DEVICES


def test_poll_now_keeps_2500_ms_after_the_last_poll_sent():
    _, poller = make()
    poll_devices(poller, devices_reply(), T0)
    poll(poller, playback(), T0)
    poller.poll_failed(T0 + 100, 0)
    poller.poll_now(T0 + 1000)
    assert poller.next_poll_ms == T0 + 2500
    assert poller.next_devices_ms == T0 + 2500


def test_poll_now_never_moves_a_poll_later():
    _, poller = make()
    poll(poller, playback(), T0)
    poller.poll_now(T0 + 1000)
    assert poller.next_poll_ms == T0 + 2500
    assert poller.next_devices_ms == 0


def test_poll_now_never_polls_inside_a_rate_limit_window():
    model, poller = make()
    poll_devices(poller, devices_reply(), T0)
    poller.rate_limited(30, T0 + 1000, 0)
    poller.poll_now(T0 + 5000)
    assert poller.next_devices_ms == T0 + 10000
    assert poller.next_poll_ms == 0
    assert poller.next_due(T0 + 29999) == p.DUE_NONE
    assert poller.next_due(model.retry_until_ms) == p.DUE_DEVICES


def test_poll_now_leaves_polls_in_flight_alone():
    _, poller = make()
    poller.devices_sent(T0)
    poller.poll_sent(T0)
    poller.poll_now(T0 + 5000)
    assert poller.next_due(T0 + 5000) == p.DUE_NONE
    poller.poll_finished(playback(), T0 + 5100, 0)
    poller.devices_finished(devices_reply(), T0 + 5100, 0)
    assert poller.next_poll_ms == T0 + 7600
    assert poller.next_devices_ms == T0 + 15100


# -- outages


@pytest.mark.parametrize(
    ("outage", "status"), [(m.OUTAGE_OFFLINE, m.OFFLINE), (m.OUTAGE_SPOTIFY, m.SPOTIFY_UNAVAILABLE)]
)
def test_an_outage_is_shown_until_a_poll_succeeds(outage, status):
    model, poller = make()
    poll(poller, playback(), T0)
    poller.upstream_failed(outage, T0 + 100)
    assert model.status == status
    poll(poller, p.PlayerReply(p.FAILED), T0 + 2500)
    assert model.status == status
    poll(poller, playback(is_playing=False), T0 + 5000)
    assert model.status == m.PAUSED


def test_a_successful_device_poll_does_not_end_an_outage():
    model, poller = make()
    poller.upstream_failed(m.OUTAGE_SPOTIFY, T0)
    poll_devices(poller, devices_reply(device("a")), T0)
    assert model.status == m.SPOTIFY_UNAVAILABLE


def test_a_rate_limit_outranks_an_outage():
    model, poller = make()
    poller.upstream_failed(m.OUTAGE_OFFLINE, T0)
    poller.rate_limited(5, T0, 0)
    assert model.status == m.RATE_LIMITED
    poller.tick(T0 + 5000)
    assert model.status == m.OFFLINE


@pytest.mark.parametrize("status", [m.UNPROVISIONED, m.AUTH_EXPIRED])
def test_missing_credentials_outrank_outages_and_rate_limits(status):
    model, poller = make(status)
    poller.upstream_failed(m.OUTAGE_OFFLINE, T0)
    poller.rate_limited(5, T0, 0)
    assert model.status == status


def test_repeating_the_same_outage_changes_nothing():
    model, poller = make()
    poller.upstream_failed(m.OUTAGE_OFFLINE, T0)
    seq = model.seq
    poller.upstream_failed(m.OUTAGE_OFFLINE, T0 + 10)
    assert model.seq == seq


# -- folding playback into the model


@pytest.mark.parametrize(
    ("reply", "status", "track"),
    [
        (playback(is_playing=True), m.PLAYING, TEARDROP),
        (playback(is_playing=False), m.PAUSED, TEARDROP),
        (playback(is_playing=False, track=None), m.IDLE, None),
        (playback(is_playing=True, track=None), m.PLAYING, None),
        (playback(dev=None), m.NO_ACTIVE_DEVICE, None),
        (playback(dev=device(active=False)), m.NO_ACTIVE_DEVICE, None),
        (p.PlayerReply(p.NO_PLAYBACK), m.IDLE, None),
    ],
    ids=["playing", "paused", "idle", "episode", "no-device", "inactive-device", "no-playback"],
)
def test_the_status_follows_the_playback_reply(reply, status, track):
    model, poller = make()
    poll(poller, reply, T0)
    assert model.status == status
    assert model.track is track
    assert model.last_success_ms == T0


def test_playback_on_the_active_device_is_shown_in_full():
    model, poller = make()
    poll(poller, playback(progress_ms=168000, dev=device("bo", supports_volume=True), volume=74), T0)
    assert model.progress_ms == 168000
    assert model.active_device_id == "bo"
    assert keys(model.devices) == [device("bo").key()]
    assert model.volume.key() == (True, 74)


def test_progress_is_clamped_to_the_track_length():
    model, poller = make()
    poll(poller, playback(progress_ms=400000), T0)
    assert model.progress_ms == TEARDROP.duration_ms


def test_progress_without_a_track_is_zero():
    model, poller = make()
    poll(poller, playback(track=None, progress_ms=120000), T0)
    assert model.progress_ms == 0


def test_a_device_without_volume_control_shows_unsupported_volume():
    model, poller = make()
    poll(poller, playback(dev=device(supports_volume=False), volume=100), T0)
    assert model.volume.key() == (False, 100)
    assert m.check_volume(model.status, m.active_device(model), model.volume) == m.ERR_VOLUME_UNSUPPORTED


def test_an_inactive_device_is_listed_but_nothing_else_is_shown():
    model, poller = make()
    poll(poller, playback(), T0)
    poll(poller, playback(dev=device("spk", active=False), volume=30), T0 + 2500)
    assert model.status == m.NO_ACTIVE_DEVICE
    assert (model.track, model.progress_ms, model.active_device_id) == (None, 0, "")
    assert keys(model.devices) == [device("spk", active=False).key()]
    assert model.volume.key() == (False, None)


def test_nothing_playing_clears_the_previous_playback():
    model, poller = make()
    poll(poller, playback(), T0)
    poll(poller, p.PlayerReply(p.NO_PLAYBACK), T0 + 2500)
    assert (model.status, model.track, model.progress_ms) == (m.IDLE, None, 0)
    assert (model.devices, model.active_device_id) == ([], "")
    assert model.volume.key() == (False, None)


def test_seq_grows_only_when_something_visible_changes():
    model, poller = make()
    poll(poller, playback(), T0)
    seq = model.seq
    poll(poller, playback(), T0 + 2500)
    assert model.seq == seq
    poll(poller, playback(progress_ms=3500), T0 + 5000)
    assert model.seq == seq + 1
    poll(poller, playback(track=PNEUMA, progress_ms=3500), T0 + 7500)
    assert model.seq == seq + 2
    poll(poller, playback(track=PNEUMA, progress_ms=3500, volume=51), T0 + 10000)
    assert model.seq == seq + 3
    poll(poller, playback(track=PNEUMA, progress_ms=3500, volume=51, dev=device(name="Renamed")), T0 + 12500)
    assert model.seq == seq + 4
    poll(
        poller,
        playback(is_playing=False, track=PNEUMA, progress_ms=3500, volume=51, dev=device(name="Renamed")),
        T0 + 15000,
    )
    assert model.seq == seq + 5


def test_an_equal_track_in_a_new_object_is_not_a_change():
    model, poller = make()
    poll(poller, playback(), T0)
    seq = model.seq
    poll(poller, playback(track=m.Track(*TEARDROP.key())), T0 + 2500)
    assert model.seq == seq


def test_seq_stays_put_for_repeated_empty_replies():
    model, poller = make()
    poll(poller, p.PlayerReply(p.NO_PLAYBACK), T0)
    seq = model.seq
    poll(poller, p.PlayerReply(p.NO_PLAYBACK), T0 + 2500)
    assert model.seq == seq


@pytest.mark.parametrize("status", [m.UNPROVISIONED, m.AUTH_EXPIRED])
def test_replies_that_land_without_credentials_are_dropped(status):
    model, poller = make(status)
    poller.upstream_failed(m.OUTAGE_SPOTIFY, T0)
    poll(poller, playback(), T0)
    poll_devices(poller, devices_reply(device("a")), T0)
    assert (model.status, model.track, model.devices, model.last_success_ms) == (status, None, [], None)
    assert poller.devices_known is False
    assert poller.outage == m.OUTAGE_SPOTIFY


# -- device list


def test_a_device_list_is_shown_with_nothing_active():
    model, poller = make()
    seq = model.seq
    poll_devices(poller, devices_reply(device("a", active=True), device("b", active=False)), T0)
    assert poller.devices_known is True
    assert keys(model.devices) == [device("a", active=False).key(), device("b", active=False).key()]
    assert model.seq == seq + 1
    assert model.active_device_id == ""


def test_the_same_device_list_again_is_not_a_change():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a"), device("b")), T0)
    seq = model.seq
    poll_devices(poller, devices_reply(device("a"), device("b")), T0 + 10000)
    assert model.seq == seq


def test_a_renamed_device_is_a_change():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a"), device("b")), T0)
    seq = model.seq
    poll_devices(poller, devices_reply(device("a"), device("b", name="Den")), T0 + 10000)
    assert model.seq == seq + 1
    assert model.devices[1].name == "Den"


def test_the_playing_device_stands_in_for_its_listed_entry():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a"), device("b"), device("c")), T0)
    poll(poller, playback(dev=device("b", supports_volume=False, name="Fresh")), T0)
    assert [(d.id, d.active, d.name) for d in model.devices] == [
        ("a", False, "Speaker a"),
        ("b", True, "Fresh"),
        ("c", False, "Speaker c"),
    ]
    assert m.active_device(model).id == "b"


def test_the_playing_device_comes_first_when_discovery_has_not_seen_it():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a"), device("b")), T0)
    poll(poller, playback(dev=device("new")), T0)
    assert [(d.id, d.active) for d in model.devices] == [("new", True), ("a", False), ("b", False)]


def test_a_playing_device_without_an_id_is_listed_first():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a")), T0)
    poll(poller, playback(dev=device("")), T0)
    assert [d.id for d in model.devices] == ["", "a"]
    assert model.active_device_id == ""


def test_the_merged_list_holds_at_most_16_devices():
    model, poller = make()
    listed = [device("d%02d" % i) for i in range(m.MAX_DEVICES)]
    poll_devices(poller, devices_reply(*listed), T0)
    poll(poller, playback(dev=device("extra")), T0)
    assert len(model.devices) == m.MAX_DEVICES
    assert [d.id for d in model.devices] == ["extra"] + ["d%02d" % i for i in range(m.MAX_DEVICES - 1)]


def test_a_device_list_beyond_16_is_cut():
    model, poller = make()
    poll_devices(poller, devices_reply(*[device("d%02d" % i) for i in range(20)]), T0)
    assert len(model.devices) == m.MAX_DEVICES


def test_a_new_device_list_keeps_the_playing_device_merged():
    model, poller = make()
    poll(poller, playback(dev=device("b")), T0)
    poll_devices(poller, devices_reply(device("a"), device("b")), T0)
    assert [(d.id, d.active) for d in model.devices] == [("a", False), ("b", True)]


def test_a_failed_device_poll_keeps_the_last_list():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a")), T0)
    poll_devices(poller, p.DevicesReply(p.FAILED), T0 + 10000)
    assert [d.id for d in model.devices] == ["a"]
    assert poller.devices_known is True


def test_the_poller_keeps_its_own_copies_of_devices():
    model, poller = make()
    playing = device("b")
    listed = device("a")
    poll_devices(poller, devices_reply(listed), T0)
    poll(poller, playback(dev=playing), T0)
    playing.name = "mutated"
    listed.name = "mutated"
    assert [d.name for d in model.devices] == ["Speaker b", "Speaker a"]


# -- authorization


def test_an_expired_authorization_clears_everything_and_stops_polling():
    model, poller = make()
    poll_devices(poller, devices_reply(device("a"), device("b")), T0)
    poll(poller, playback(dev=device("a")), T0)
    seq = model.seq
    poller.authorization_expired()
    assert model.status == m.AUTH_EXPIRED
    assert (model.track, model.devices, model.active_device_id, model.progress_ms) == (None, [], "", 0)
    assert model.volume.key() == (False, None)
    assert poller.devices_known is False
    assert model.seq == seq + 1
    assert poller.next_due(T0 + 60000 - 1) == p.DUE_NONE

"""Tests for loco.commands: the latest-wins command queue."""

import pytest

from loco import commands as c
from loco import model as m


@pytest.fixture
def queue():
    return c.CommandQueue()


def test_ids_grow_across_every_class(queue):
    assert queue.enqueue(m.PLAY, 0) == (1, 0)
    assert queue.enqueue_volume(40, 0) == (2, 0)
    assert queue.enqueue_device("spk", 0) == (3, 0)
    assert queue.enqueue(m.NEXT, 0)[0] == 4


def test_a_new_command_replaces_the_queued_one_of_its_class(queue):
    first, _ = queue.enqueue(m.PLAY, 0)
    second, superseded = queue.enqueue(m.PAUSE, 10)
    assert superseded == first
    assert queue.state_of(first, m.CLASS_TRANSPORT) == (m.SUPERSEDED, None)
    assert queue.state_of(second, m.CLASS_TRANSPORT) == (m.QUEUED, None)
    assert queue.next().kind == m.PAUSE


def test_holding_a_volume_key_never_builds_a_backlog(queue):
    for percent in range(0, 55, 5):
        queue.enqueue_volume(percent, percent)
    queue.sent()
    assert queue.in_flight().volume_percent == 50
    assert not queue.waiting()


def test_commands_of_other_classes_do_not_replace_each_other(queue):
    play, _ = queue.enqueue(m.PLAY, 0)
    _, superseded_by_volume = queue.enqueue_volume(30, 0)
    _, superseded_by_device = queue.enqueue_device("spk", 0)
    assert superseded_by_volume == 0
    assert superseded_by_device == 0
    assert queue.state_of(play, m.CLASS_TRANSPORT) == (m.QUEUED, None)


def test_a_command_on_the_wire_is_not_superseded_and_still_finishes(queue):
    pause, _ = queue.enqueue(m.PAUSE, 0)
    queue.sent()
    nxt, superseded = queue.enqueue(m.NEXT, 10)
    assert superseded == 0
    queue.finished(None)
    # The reader of the older command sees a newer one in its class.
    assert queue.state_of(pause, m.CLASS_TRANSPORT) == (m.SUPERSEDED, None)
    # The newer one is untouched by the older one finishing, and goes next.
    assert queue.state_of(nxt, m.CLASS_TRANSPORT) == (m.QUEUED, None)
    assert queue.next().id == nxt


@pytest.mark.parametrize("error", [None, m.ERR_RATE_LIMITED])
def test_a_finished_command_does_not_count_as_superseded_by_its_successor(queue, error):
    queue.enqueue(m.PAUSE, 0)
    queue.sent()
    queue.finished(error)
    _, superseded = queue.enqueue(m.PLAY, 10)
    assert superseded == 0


def test_enqueue_volume_keeps_the_level(queue):
    command_id, _ = queue.enqueue_volume(65, 0)
    command = queue.latest(m.CLASS_VOLUME)
    assert (command.id, command.kind, command.volume_percent) == (command_id, m.VOLUME, 65)


def test_enqueue_device_keeps_the_target_id(queue):
    queue.enqueue_device("0000000000000000000000000000000000000001", 0)
    assert queue.latest(m.CLASS_DEVICE).device_id == "0000000000000000000000000000000000000001"


def test_enqueue_device_cuts_an_oversized_id_on_a_character_boundary(queue):
    queue.enqueue_device("é" * 40, 0)
    device_id = queue.latest(m.CLASS_DEVICE).device_id
    assert device_id == "é" * 32
    assert m.utf8_len(device_id) <= m.DEVICE_ID_CAPACITY


def test_next_is_the_oldest_queued_command_across_classes(queue):
    volume, _ = queue.enqueue_volume(10, 0)
    queue.enqueue(m.PLAY, 0)
    queue.enqueue_device("spk", 0)
    assert queue.next().id == volume
    # Replacing the volume makes it the newest; the transport is now oldest.
    queue.enqueue_volume(20, 0)
    assert queue.next().kind == m.PLAY


def test_next_skips_commands_that_are_no_longer_queued(queue):
    queue.enqueue(m.PLAY, 0)
    device, _ = queue.enqueue_device("spk", 0)
    queue.sent()
    assert queue.next().id == device
    queue.fail_next(m.ERR_RESTRICTED_DEVICE)
    assert queue.next() is None
    assert not queue.waiting()


def test_waiting_reports_whether_anything_is_queued(queue):
    assert not queue.waiting()
    queue.enqueue(m.NEXT, 0)
    assert queue.waiting()


def test_sent_puts_the_oldest_queued_command_on_the_wire(queue):
    play, _ = queue.enqueue(m.PLAY, 0)
    queue.enqueue_volume(30, 0)
    queue.sent()
    assert queue.in_flight().id == play
    assert queue.in_flight().state == m.SENT
    assert queue.state_of(play, m.CLASS_TRANSPORT) == (m.SENT, None)
    assert queue.next().kind == m.VOLUME


def test_only_one_command_is_on_the_wire_at_a_time(queue):
    play, _ = queue.enqueue(m.PLAY, 0)
    volume, _ = queue.enqueue_volume(30, 0)
    queue.sent()
    queue.sent()
    assert queue.in_flight().id == play
    assert queue.state_of(volume, m.CLASS_VOLUME) == (m.QUEUED, None)


def test_sent_with_nothing_queued_changes_nothing(queue):
    revision = queue.revision
    queue.sent()
    assert queue.in_flight() is None
    assert queue.revision == revision


def test_the_command_on_the_wire_keeps_its_own_arguments_when_replaced(queue):
    queue.enqueue_volume(30, 0)
    queue.sent()
    queue.enqueue_volume(80, 10)
    assert queue.in_flight().volume_percent == 30
    assert queue.in_flight().state == m.SENT
    assert queue.latest(m.CLASS_VOLUME).volume_percent == 80


def test_finished_without_error_marks_the_command_done(queue):
    play, _ = queue.enqueue(m.PLAY, 0)
    queue.sent()
    queue.finished(None)
    assert queue.in_flight() is None
    assert queue.state_of(play, m.CLASS_TRANSPORT) == (m.DONE, None)


def test_finished_with_an_error_marks_the_command_failed(queue):
    volume, _ = queue.enqueue_volume(30, 0)
    queue.sent()
    queue.finished(m.ERR_UPSTREAM_REJECTED)
    assert queue.state_of(volume, m.CLASS_VOLUME) == (m.FAILED, m.ERR_UPSTREAM_REJECTED)
    assert not queue.waiting()


def test_finished_with_nothing_on_the_wire_changes_nothing(queue):
    play, _ = queue.enqueue(m.PLAY, 0)
    revision = queue.revision
    queue.finished(None)
    assert queue.revision == revision
    assert queue.state_of(play, m.CLASS_TRANSPORT) == (m.QUEUED, None)


def test_the_next_command_can_go_once_the_previous_finished(queue):
    queue.enqueue(m.PLAY, 0)
    volume, _ = queue.enqueue_volume(30, 0)
    queue.sent()
    queue.finished(None)
    queue.sent()
    assert queue.in_flight().id == volume


def test_fail_next_fails_the_oldest_queued_command_unsent(queue):
    device, _ = queue.enqueue_device("gone", 0)
    volume, _ = queue.enqueue_volume(30, 0)
    queue.fail_next(m.ERR_NO_ACTIVE_DEVICE)
    assert queue.state_of(device, m.CLASS_DEVICE) == (m.FAILED, m.ERR_NO_ACTIVE_DEVICE)
    assert queue.state_of(volume, m.CLASS_VOLUME) == (m.QUEUED, None)
    assert queue.in_flight() is None


def test_fail_next_with_nothing_queued_changes_nothing(queue):
    revision = queue.revision
    queue.fail_next(m.ERR_UPSTREAM_TIMEOUT)
    assert queue.revision == revision


def test_revision_grows_with_every_visible_change(queue):
    seen = [queue.revision]
    queue.enqueue(m.PLAY, 0)
    seen.append(queue.revision)
    queue.enqueue_volume(10, 0)
    seen.append(queue.revision)
    queue.sent()
    seen.append(queue.revision)
    queue.finished(None)
    seen.append(queue.revision)
    queue.fail_next(m.ERR_UPSTREAM_TIMEOUT)
    seen.append(queue.revision)
    assert seen == sorted(set(seen))


def test_state_of_a_class_that_never_had_a_command_reads_superseded(queue):
    assert queue.state_of(1, m.CLASS_DEVICE) == (m.SUPERSEDED, None)


def test_state_of_an_id_newer_than_the_latest_of_its_class_reads_queued(queue):
    queue.enqueue(m.PLAY, 0)
    volume, _ = queue.enqueue_volume(30, 0)
    assert queue.state_of(volume, m.CLASS_TRANSPORT) == (m.QUEUED, None)


def test_command_repr_names_id_kind_state_and_error(queue):
    queue.enqueue_volume(30, 0)
    queue.sent()
    queue.finished(m.ERR_RATE_LIMITED)
    assert repr(queue.latest(m.CLASS_VOLUME)) == "Command(1, volume, failed, RATE_LIMITED)"


@pytest.mark.parametrize(
    ("elapsed_ms", "expected"),
    [(0, False), (c.SEND_DEADLINE_MS - 1, False), (c.SEND_DEADLINE_MS, True), (c.SEND_DEADLINE_MS + 1, True)],
)
def test_a_command_is_overdue_once_its_send_deadline_passes(elapsed_ms, expected):
    command = c.Command(1, m.PLAY, 7000)
    assert c.overdue(command, 7000 + elapsed_ms) is expected

"""Latest-wins command queue (PicoLoco core/command_queue).

The queue keeps one slot per command class. A new command replaces the
queued one of its class, so holding a volume key never builds a backlog,
and at most one command is on the wire at a time.
"""

from loco import model as m

SEND_DEADLINE_MS = 5000


class Command:
    def __init__(self, id, kind, accepted_ms):
        self.id = id
        self.kind = kind
        self.state = m.QUEUED
        self.error = None
        self.accepted_ms = accepted_ms
        self.device_id = ""
        self.volume_percent = 0

    def copy(self):
        twin = Command(self.id, self.kind, self.accepted_ms)
        twin.state = self.state
        twin.error = self.error
        twin.device_id = self.device_id
        twin.volume_percent = self.volume_percent
        return twin

    def __repr__(self):
        return "Command(%d, %s, %s, %s)" % (self.id, self.kind, self.state, self.error)


class CommandQueue:
    def __init__(self):
        self.slots = {}
        self.next_id = 1
        self.revision = 0
        self.flight = None

    def enqueue(self, kind, now_ms):
        """Accept ``kind`` and return ``(id, superseded_id)``; the second is 0
        unless a queued command of the same class was replaced."""
        cls = m.class_of(kind)
        latest = self.slots.get(cls)
        superseded = latest.id if latest is not None and latest.state == m.QUEUED else 0
        command = Command(self.next_id, kind, now_ms)
        self.next_id += 1
        self.slots[cls] = command
        self.revision += 1
        return command.id, superseded

    def enqueue_device(self, device_id, now_ms):
        accepted = self.enqueue(m.DEVICE, now_ms)
        self.slots[m.CLASS_DEVICE].device_id = m.fit(device_id, m.DEVICE_ID_CAPACITY)
        return accepted

    def enqueue_volume(self, percent, now_ms):
        accepted = self.enqueue(m.VOLUME, now_ms)
        self.slots[m.CLASS_VOLUME].volume_percent = percent
        return accepted

    def latest(self, cls):
        return self.slots.get(cls)

    def next(self):
        """The oldest queued command, or None."""
        oldest = None
        for cls in m.CLASSES:
            command = self.slots.get(cls)
            if command is not None and command.state == m.QUEUED and (oldest is None or command.id < oldest.id):
                oldest = command
        return oldest

    def waiting(self):
        return self.next() is not None

    def in_flight(self):
        return self.flight

    def sent(self):
        queued = self.next()
        if queued is None or self.flight is not None:
            return
        queued.state = m.SENT
        self.flight = queued.copy()
        self.revision += 1

    def finished(self, error):
        flight = self.flight
        if flight is None:
            return
        flight.state = m.FAILED if error else m.DONE
        flight.error = error
        cls = m.class_of(flight.kind)
        latest = self.slots.get(cls)
        if latest is not None and latest.id == flight.id:
            self.slots[cls] = flight
        self.flight = None
        self.revision += 1

    def fail_next(self, error):
        queued = self.next()
        if queued is None:
            return
        queued.state = m.FAILED
        queued.error = error
        self.revision += 1

    def state_of(self, command_id, cls):
        """``(state, error)`` of an accepted command, as a reader sees it."""
        latest = self.slots.get(cls)
        if latest is None:
            return m.SUPERSEDED, None
        if latest.id == command_id:
            return latest.state, latest.error
        if latest.id > command_id:
            return m.SUPERSEDED, None
        return m.QUEUED, None


def overdue(command, now_ms):
    return now_ms >= command.accepted_ms + SEND_DEADLINE_MS

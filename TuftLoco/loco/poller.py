"""Playback and device polling (PicoLoco core/poller).

Polls run every 2.5 s (devices every 10 s) while someone reads the state,
back off on failures, honour Retry-After, and fold the answers into the
model. The model's status is derived from the last answer plus any outage
or rate limit, and ``seq`` grows whenever something visible changes.
"""

from loco import model as m
from loco.backoff import Backoff

POLL_DELAY_MS = 2500
DEVICES_DELAY_MS = 10000
READER_WINDOW_MS = 60000
MIN_RETRY_AFTER_S = 1
MAX_RETRY_AFTER_S = 86400

# Reply kinds.
PLAYBACK = "playback"
NO_PLAYBACK = "no_playback"
DEVICES = "devices"
RATE_LIMITED = "rate_limited"
FAILED = "failed"

# What is due next.
DUE_NONE = "none"
DUE_PLAYBACK = "playback"
DUE_DEVICES = "devices"


class PlayerReply:
    def __init__(self, kind=FAILED):
        self.kind = kind
        self.retry_after_s = None
        self.is_playing = False
        self.progress_ms = 0
        self.track = None
        self.device = None
        self.volume_percent = None


class DevicesReply:
    def __init__(self, kind=FAILED):
        self.kind = kind
        self.retry_after_s = None
        self.devices = []


class Poller:
    def __init__(self, model, boot_status):
        self.model = model
        self.base = boot_status
        model.status = boot_status
        self.outage = None
        self.has_reader = False
        self.last_read_ms = 0
        self.in_flight = False
        self.devices_in_flight = False
        self.next_poll_ms = 0
        self.next_devices_ms = 0
        self.has_sent_poll = False
        self.has_sent_devices = False
        self.last_poll_sent_ms = 0
        self.last_devices_sent_ms = 0
        self.retry_after_s = 0
        self.backoff = Backoff()
        self.devices_backoff = Backoff()
        self.rate_limit_backoff = Backoff()
        self.discovered = []
        self.devices_known = False
        self.player_device = None

    # -- scheduling

    def state_read(self, now_ms):
        self.has_reader = True
        self.last_read_ms = now_ms

    def reading(self, now_ms):
        return self.has_reader and now_ms < self.last_read_ms + READER_WINDOW_MS

    def blocked(self):
        return self.base in (m.UNPROVISIONED, m.AUTH_EXPIRED)

    def poll_due(self, now_ms):
        return (
            not self.blocked()
            and not self.in_flight
            and self.reading(now_ms)
            and now_ms >= self.next_poll_ms
            and not self.rate_limit_pending(now_ms)
        )

    def devices_due(self, now_ms):
        return (
            not self.blocked()
            and not self.devices_in_flight
            and self.reading(now_ms)
            and now_ms >= self.next_devices_ms
            and not self.rate_limit_pending(now_ms)
        )

    def next_due(self, now_ms):
        if self.devices_due(now_ms):
            return DUE_DEVICES
        return DUE_PLAYBACK if self.poll_due(now_ms) else DUE_NONE

    def poll_now(self, now_ms):
        """Bring both polls forward, but never closer than 2.5 s to the last
        one sent and never inside a rate-limit window."""
        retry_due_ms = max(now_ms, self.model.retry_until_ms)
        if not self.in_flight:
            gap_ms = self.last_poll_sent_ms + POLL_DELAY_MS if self.has_sent_poll else now_ms
            self.next_poll_ms = min(self.next_poll_ms, max(retry_due_ms, gap_ms))
        if not self.devices_in_flight:
            gap_ms = self.last_devices_sent_ms + POLL_DELAY_MS if self.has_sent_devices else now_ms
            self.next_devices_ms = min(self.next_devices_ms, max(retry_due_ms, gap_ms))

    def rate_limit_pending(self, now_ms):
        return now_ms < self.model.retry_until_ms

    # -- playback polls

    def poll_sent(self, now_ms):
        self.in_flight = True
        self.has_sent_poll = True
        self.last_poll_sent_ms = now_ms

    def poll_finished(self, reply, now_ms, random):
        if reply.kind in (PLAYBACK, NO_PLAYBACK):
            self.backoff.reset()
            self._settle(now_ms, POLL_DELAY_MS)
            if not self.blocked():
                self.model.last_success_ms = now_ms
                self.outage = None
                self.rate_limit_backoff.reset()
                self._apply(reply, now_ms)
            return
        if reply.kind == RATE_LIMITED:
            self._settle(now_ms, max(POLL_DELAY_MS, self._rate_limit(reply.retry_after_s, now_ms, random)))
            return
        self.poll_failed(now_ms, random)

    def poll_failed(self, now_ms, random):
        self._settle(now_ms, max(POLL_DELAY_MS, self.backoff.next_delay_ms(random)))

    # -- device polls

    def devices_sent(self, now_ms):
        self.devices_in_flight = True
        self.has_sent_devices = True
        self.last_devices_sent_ms = now_ms

    def devices_finished(self, reply, now_ms, random):
        if reply.kind == DEVICES:
            self.devices_backoff.reset()
            self._settle_devices(now_ms, DEVICES_DELAY_MS)
            if not self.blocked():
                self._store_discovered(reply)
            return
        if reply.kind == RATE_LIMITED:
            wait_ms = self._rate_limit(reply.retry_after_s, now_ms, random)
            self._settle_devices(now_ms, max(DEVICES_DELAY_MS, wait_ms))
            return
        self.devices_failed(now_ms, random)

    def devices_failed(self, now_ms, random):
        self._settle_devices(now_ms, max(DEVICES_DELAY_MS, self.devices_backoff.next_delay_ms(random)))

    # -- outages

    def upstream_failed(self, outage, now_ms):
        self.outage = outage
        self._publish(now_ms)

    def rate_limited(self, retry_after_s, now_ms, random):
        self._rate_limit(retry_after_s, now_ms, random)

    def tick(self, now_ms):
        self._publish(now_ms)

    def authorization_expired(self):
        self.discovered = []
        self.devices_known = False
        self._store(m.AUTH_EXPIRED, None, 0, None, None, 0)

    # -- internals

    def _settle(self, now_ms, wait_ms):
        self.in_flight = False
        self.next_poll_ms = now_ms + wait_ms

    def _settle_devices(self, now_ms, wait_ms):
        self.devices_in_flight = False
        self.next_devices_ms = now_ms + wait_ms

    def _rate_limit(self, retry_after_s, now_ms, random):
        backoff_ms = self.rate_limit_backoff.next_delay_ms(random)
        if retry_after_s is not None:
            wait_ms = min(max(retry_after_s, MIN_RETRY_AFTER_S), MAX_RETRY_AFTER_S) * 1000
        else:
            wait_ms = backoff_ms
        self.retry_after_s = (wait_ms + 999) // 1000
        self.model.retry_until_ms = max(self.model.retry_until_ms, now_ms + wait_ms)
        self._publish(now_ms)
        return wait_ms

    def _status_at(self, now_ms):
        if self.blocked():
            return self.base
        if self.rate_limit_pending(now_ms):
            return m.RATE_LIMITED
        if self.outage is not None:
            return m.OFFLINE if self.outage == m.OUTAGE_OFFLINE else m.SPOTIFY_UNAVAILABLE
        return self.base

    def _publish(self, now_ms):
        status = self._status_at(now_ms)
        if status != self.model.status:
            self.model.status = status
            self.model.seq += 1

    def _apply(self, reply, now_ms):
        if reply.kind != PLAYBACK:
            self._store(m.IDLE, None, 0, None, None, now_ms)
            return
        device = reply.device
        if device is None or not device.active:
            self._store(m.NO_ACTIVE_DEVICE, None, 0, device, None, now_ms)
            return
        track = reply.track
        if reply.is_playing:
            status = m.PLAYING
        elif track is not None:
            status = m.PAUSED
        else:
            status = m.IDLE
        progress_ms = min(reply.progress_ms, track.duration_ms) if track is not None else 0
        self._store(status, track, progress_ms, device, reply.volume_percent, now_ms)

    def _store(self, status, track, progress_ms, device, volume_percent, now_ms):
        model = self.model
        self.base = status
        changed = False
        published = self._status_at(now_ms)
        if published != model.status:
            model.status = published
            changed = True
        if track is None:
            changed = changed or model.track is not None
            model.track = None
        elif model.track is None or model.track.key() != track.key():
            model.track = track
            changed = True
        if model.progress_ms != progress_ms:
            model.progress_ms = progress_ms
            changed = True
        self.player_device = device.copy() if device is not None else None
        if self._merge_devices():
            changed = True
        active = device is not None and device.active
        active_id = device.id if active else ""
        if model.active_device_id != active_id:
            model.active_device_id = active_id
            changed = True
        volume = m.Volume(device.supports_volume, volume_percent) if active else m.Volume()
        if model.volume.key() != volume.key():
            model.volume = volume
            changed = True
        if changed:
            model.seq += 1

    def _store_discovered(self, reply):
        discovered = []
        for device in reply.devices[: m.MAX_DEVICES]:
            entry = device.copy()
            entry.active = False
            discovered.append(entry)
        self.discovered = discovered
        self.devices_known = True
        if self._merge_devices():
            self.model.seq += 1

    def _discovered_lists(self, device_id):
        return any(entry.id == device_id for entry in self.discovered)

    def _merge_devices(self):
        """The model's device list: the discovered devices, with the
        playback reply's device standing in for its own entry (it is
        fresher), or listed first when discovery has not seen it."""
        player = self.player_device
        listed = player is not None and bool(player.id) and self._discovered_lists(player.id)
        merged = []
        if player is not None and not listed:
            merged.append(player)
        for entry in self.discovered:
            if len(merged) >= m.MAX_DEVICES:
                break
            merged.append(player if listed and entry.id == player.id else entry)
        old = self.model.devices
        changed = len(old) != len(merged)
        if not changed:
            for i in range(len(merged)):
                if old[i].key() != merged[i].key():
                    changed = True
                    break
        self.model.devices = merged
        return changed

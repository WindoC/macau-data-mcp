"""Bounded, process-local TTL cache for the Macau Data MCP server."""

import os
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from sys import getsizeof
from threading import Lock
from time import monotonic

from upstream import TOOL_DEADLINE, DeadlineExceeded, remaining


MIN_TTL = 600
BUS_LIVE_POLICY = "bus_live"
BUS_DIVERSION_POLICY = "bus_diversions"
POLICY_TTLS = {
    "search": 600,
    "dataset_info": 3600,
    "dataset_resource": 600,
    "parking_availability": 600,
    "parking_details": 86400,
    "bus_network": 21600,
    BUS_LIVE_POLICY: 30,
    BUS_DIVERSION_POLICY: 21600,
}


def retained_size(key, value, budget):
    """Estimate retained Python bytes, counting shared references once per entry."""
    seen = set()
    size = 0
    stack = [iter((key, value))]
    exhausted = object()
    while stack and size <= budget:
        item = next(stack[-1], exhausted)
        if item is exhausted:
            stack.pop()
            continue
        if id(item) in seen:
            continue
        seen.add(id(item))
        size += getsizeof(item)
        if isinstance(item, dict):
            stack.extend((iter(item), iter(item.values())))
        elif isinstance(item, (tuple, list, set, frozenset)):
            stack.append(iter(item))
        elif hasattr(item, "__dict__"):
            stack.append(iter((vars(item),)))
    return size


@dataclass(frozen=True, slots=True)
class CacheEntry:
    value: object
    loaded_at: float
    retention: int
    size: int


class TTLCache:
    def __init__(self, *, enabled=True, ttls=None, max_entries=128, max_bytes=64 * 1024 * 1024,
                 clock=monotonic):
        self.enabled = enabled
        self.ttls = {policy: max(1 if policy == BUS_LIVE_POLICY else MIN_TTL, ttl)
                     for policy, ttl in (ttls or POLICY_TTLS).items()}
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.clock = clock
        self._entries = OrderedDict()
        self._inflight = {}
        self._size = 0
        self._lock = Lock()

    @classmethod
    def from_environment(cls):
        enabled = os.environ.get("CACHE_ENABLED", "true").strip().lower()
        if enabled not in {"true", "false", "1", "0", "yes", "no", "on", "off"}:
            raise ValueError("CACHE_ENABLED must be a boolean")

        def number(name, default):
            try:
                value = int(os.environ.get(name, default))
            except ValueError:
                raise ValueError(f"{name} must be an integer") from None
            if value < 1:
                raise ValueError(f"{name} must be positive")
            return value

        ttls = {
            policy: number(f"CACHE_{policy.upper()}_TTL",
                           default if policy in (BUS_LIVE_POLICY, BUS_DIVERSION_POLICY)
                           else number("CACHE_DEFAULT_TTL", default))
            for policy, default in POLICY_TTLS.items()
        }
        return cls(enabled=enabled in {"true", "1", "yes", "on"}, ttls=ttls,
                   max_entries=number("CACHE_MAX_ENTRIES", 128),
                   max_bytes=number("CACHE_MAX_BYTES", 64 * 1024 * 1024))

    def _evict(self, key):
        self._size -= self._entries.pop(key).size

    def _purge_expired(self, now):
        for key, entry in list(self._entries.items()):
            if now - entry.loaded_at >= entry.retention:
                self._evict(key)

    def _result(self, entry, hit, ttl):
        return entry.value, {"hit": hit, "age_seconds": int(self.clock() - entry.loaded_at),
                             "ttl_seconds": ttl}

    def discard(self, policy, key, value):
        """Discard a rejected snapshot if it has not been replaced."""
        key = (policy, key)
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry.value is value:
                self._evict(key)

    def get(self, policy, key, loader, *, ttl=None, retain_for=None):
        """Return a fresh value, optionally retaining it for readers with a longer TTL."""
        deadline = TOOL_DEADLINE.get()
        if deadline is not None:
            remaining(deadline)
        if not self.enabled:
            return loader(), {"hit": False, "age_seconds": 0, "ttl_seconds": 0}
        ttl = self.ttls[policy] if ttl is None else ttl
        retain_for = ttl if retain_for is None else retain_for
        key = (policy, key)
        with self._lock:
            now = self.clock()
            self._purge_expired(now)
            entry = self._entries.get(key)
            if entry is not None and now - entry.loaded_at < ttl:
                self._entries.move_to_end(key)
                return self._result(entry, hit=True, ttl=ttl)
            flight = self._inflight.get(key)
            leader = flight is None
            if leader:
                flight = self._inflight[key] = Future()
        if not leader:
            if deadline is None:
                return self._result(flight.result(), hit=False, ttl=ttl)
            try:
                return self._result(flight.result(timeout=remaining(deadline)), hit=False, ttl=ttl)
            except TimeoutError:
                raise DeadlineExceeded() from None

        try:
            value = loader()
            # Include a per-entry allowance for cache bookkeeping.
            size = retained_size(key, value, self.max_bytes) + 256
            entry = CacheEntry(value, self.clock(), retain_for, size)
            if deadline is not None:
                remaining(deadline)
        except BaseException as error:
            with self._lock:
                flight.set_exception(error)
                del self._inflight[key]
            raise
        with self._lock:
            self._purge_expired(self.clock())
            if key in self._entries:
                self._evict(key)
            if size <= self.max_bytes:
                while len(self._entries) >= self.max_entries or self._size + size > self.max_bytes:
                    self._evict(next(iter(self._entries)))
                self._entries[key] = entry
                self._size += size
            flight.set_result(entry)
            del self._inflight[key]
        return self._result(entry, hit=False, ttl=ttl)

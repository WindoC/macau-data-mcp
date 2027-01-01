"""Shared upstream retry policy, deadlines, and protocol-safe diagnostics."""

import json
import logging
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import isfinite
from threading import BoundedSemaphore, Lock
from time import monotonic, sleep


TOOL_DEADLINE = ContextVar("tool_deadline", default=None)
CALL_ID = ContextVar("call_id", default=None)
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}

logger = logging.getLogger("macau_data.upstream")
logger.addHandler(logging.StreamHandler())  # stderr, including when hosted via FastMCP
logger.propagate = False
logger.setLevel(logging.INFO)

# Bound lingering urllib workers even when DNS, headers, or a body read outlast
# the caller's deadline. Slots are held until the underlying request has exited.
HTTP_WORKERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="macau-http")
HTTP_SLOTS = BoundedSemaphore(8)


def setting(name, default, minimum, maximum):
    try:
        value = type(default)(os.environ.get(name, default))
    except ValueError:
        raise ValueError(f"{name} must be a number between {minimum} and {maximum}") from None
    if not isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


@dataclass(frozen=True)
class RetryPolicy:
    retries: int = 3
    backoff: float = 3.0
    max_backoff: float = 60.0
    operation_timeout: float = 90.0
    tool_timeout: float = 120.0
    socket_timeout: float = 30.0
    low_speed_limit: int = 16 * 1024
    low_speed_time: float = 15.0

    @classmethod
    def from_environment(cls):
        return cls(
            retries=setting("HTTP_MAX_RETRIES", cls.retries, 0, 10),
            backoff=setting("HTTP_RETRY_BACKOFF", cls.backoff, 0, 60),
            max_backoff=setting("HTTP_RETRY_MAX_BACKOFF", cls.max_backoff, 0, 60),
            operation_timeout=setting("HTTP_OPERATION_TIMEOUT", cls.operation_timeout, 0.1, 300),
            tool_timeout=setting("MCP_TOOL_TIMEOUT", cls.tool_timeout, 0.1, 300),
            socket_timeout=setting("HTTP_SOCKET_TIMEOUT", cls.socket_timeout, 0.1, 300),
            low_speed_limit=setting("HTTP_LOW_SPEED_LIMIT", cls.low_speed_limit, 0, 2**31 - 1),
            low_speed_time=setting("HTTP_LOW_SPEED_TIME", cls.low_speed_time, 0.1, 300),
        )


POLICY = RetryPolicy.from_environment()


class UpstreamError(ValueError):
    """A safe message describing a failed upstream operation."""

    def __init__(self, message, *, http_status=None):
        super().__init__(message)
        self.http_status = http_status


class DeadlineExceeded(UpstreamError):
    def __init__(self):
        super().__init__("Upstream deadline exceeded")


class PayloadError(UpstreamError):
    def __init__(self, message, *, category, retryable=False, root=None):
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.root = root


class AttemptError(Exception):
    def __init__(self, reason, *, retryable=False, status=None, content_type=None, retry_after=None,
                 message=None, root=None):
        self.reason = reason
        self.retryable = retryable
        self.status = status
        self.content_type = content_type
        self.retry_after = retry_after
        self.message = message
        self.root = root


def remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise DeadlineExceeded()
    return seconds


def run_http(attempt, deadline, gate, timing):
    slots = (HTTP_SLOTS,) if gate is None else (gate, HTTP_SLOTS)
    acquired = []

    def release():
        for slot in reversed(acquired):
            slot.release()

    try:
        for slot in slots:
            if not slot.acquire(timeout=remaining(deadline)):
                raise DeadlineExceeded()
            acquired.append(slot)
        future = HTTP_WORKERS.submit(attempt, timing)
    except BaseException:
        release()
        raise
    future.add_done_callback(lambda _: release())
    # A read may block for longer than the speed window. Stop waiting for
    # that attempt without releasing its slot until the worker actually exits.
    while True:
        timeout = remaining(deadline)
        if timing.monitor:
            timeout = min(timeout, timing.monitor.interval)
        done, _ = wait((future,), timeout=timeout)
        if done:
            return future.result()
        remaining(deadline)
        if timing.monitor:
            timing.monitor.check(timing)


def retry_after_seconds(header):
    if not header:
        return 0
    header = header.strip()
    try:
        if header.isascii() and header.isdigit():
            return int(header)
        timestamp = parsedate_to_datetime(header)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return max(0, (timestamp - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


class DownloadMonitor:
    """Bounded sliding window shared by the response reader and its waiter."""

    def __init__(self, policy):
        self.window = policy.low_speed_time
        self.limit = policy.low_speed_limit
        self.interval = min(0.5, self.window / 20)
        self.samples = deque()
        self.lock = Lock()
        self.rejected = False

    def check(self, timing, *, total=None, complete=False):
        with self.lock:
            if self.rejected:
                raise AttemptError("low_speed", retryable=True)
            if timing.headers is None or timing.received is not None:
                return
            now = monotonic()
            if total is not None:
                timing.bytes_read = total
            if not self.samples:
                self.samples.append((timing.headers, 0))
            cutoff = now - self.window
            while len(self.samples) > 1 and self.samples[1][0] <= cutoff:
                self.samples.popleft()
            start, previous = self.samples[0]
            if start <= cutoff and timing.bytes_read - previous < self.limit * self.window:
                self.rejected = True
                raise AttemptError("low_speed", retryable=True)
            if now - self.samples[-1][0] >= self.interval:
                self.samples.append((now, timing.bytes_read))
            if complete:
                timing.received = now


@dataclass
class AttemptTiming:
    started: float
    opening: float | None = None
    headers: float | None = None
    received: float | None = None
    bytes_read: int = 0
    monitor: DownloadMonitor | None = field(default=None, repr=False)

    def fields(self, now):
        # A deadline can expire while the HTTP worker is still blocked.
        opening, headers, received = self.opening, self.headers, self.received

        def duration(start, end):
            if start is None:
                return None
            stop = now if end is None else min(now, end)
            return round(1000 * max(0, stop - start))

        return dict(attempt_ms=duration(self.started, now), queue_ms=duration(self.started, opening),
                    headers_ms=duration(opening, headers), body_ms=duration(headers, received),
                    validation_ms=duration(received, now), bytes_read=self.bytes_read)


def report(host, path, attempt, started, outcome, timing, *, status=None, content_type=None,
           reason=None, root=None, delay=0):
    # A media type is diagnostic metadata. Ignore parameters and unknown values.
    if content_type and content_type not in {
        "application/json", "application/xml", "text/xml", "text/html", "text/plain",
        "application/zip", "application/octet-stream", "text/csv",
    }:
        content_type = "other"
    now = monotonic()
    logger.log(logging.INFO if outcome == "success" else logging.WARNING, json.dumps({
        "call_id": CALL_ID.get(), **timing.fields(now), "retry_delay_ms": round(delay * 1000),
        "event": "upstream_http", "host": host, "path": path, "http_status": status,
        "content_type": content_type, "xml_root": root, "attempt": attempt,
        "elapsed_ms": round((now - started) * 1000), "reason": reason, "outcome": outcome,
    }))


def request_with_retry(host, path, request, *, retryable, validate=None, gate=None, refresh_auth=None):
    started = monotonic()
    deadline = started + POLICY.operation_timeout
    tool_deadline = TOOL_DEADLINE.get()
    if tool_deadline is not None:
        deadline = min(deadline, tool_deadline)

    def fetch_and_validate(timing):
        data, content_type, url, status = request(deadline, timing)
        if validate is not None:
            try:
                data = validate(data)
            except PayloadError as error:
                raise AttemptError(error.category, retryable=error.retryable, status=status,
                                   content_type=content_type, message=str(error), root=error.root) from None
            except UpstreamError as error:
                raise AttemptError("invalid_schema", status=status, content_type=content_type,
                                   message=str(error)) from None
        return data, content_type, url, status

    max_attempts = POLICY.retries + 1 if retryable else 1
    for attempt in range(1, max_attempts + 1):
        timing = AttemptTiming(monotonic())
        if retryable and POLICY.low_speed_limit:
            timing.monitor = DownloadMonitor(POLICY)
        try:
            data, content_type, url, status = run_http(fetch_and_validate, deadline, gate, timing)
            remaining(deadline)
        except DeadlineExceeded:
            report(host, path, attempt, started, "failed", timing, reason="deadline")
            raise
        except AttemptError as error:
            reason, status, content_type, root = error.reason, error.status, error.content_type, error.root
            transient, retry_after = error.retryable, error.retry_after
            message = error.message or (f"HTTP {status}" if reason == "http_status" else reason.replace("_", " "))
        else:
            report(host, path, attempt, started, "success", timing, status=status, content_type=content_type)
            return data, content_type, url, status

        denied = reason == "http_status" and status in {401, 403}
        if denied:
            transient = refresh_auth is not None or (status == 403 and host.endswith(".gov.mo"))
        if transient and attempt < max_attempts:
            delay = max(retry_after_seconds(retry_after), min(POLICY.max_backoff, POLICY.backoff * attempt))
            if delay < deadline - monotonic():
                report(host, path, attempt, started, "retry", timing, delay=delay, status=status, content_type=content_type,
                       reason=reason, root=root)
                sleep(delay)
                if denied and refresh_auth is not None:
                    # Run outside HTTP workers so the catalogue request can
                    # acquire a slot. Charge it to the original operation.
                    remaining(deadline)
                    token = TOOL_DEADLINE.set(deadline)
                    try:
                        refresh_auth(status)
                    finally:
                        TOOL_DEADLINE.reset(token)
                continue
            message += " (retry would exceed deadline)"
        report(host, path, attempt, started, "failed", timing, status=status, content_type=content_type,
               reason=reason, root=root)
        raise UpstreamError(f"Upstream error from {host}{path}: {message} "
                            f"({attempt} attempt{'s' if attempt != 1 else ''})",
                            http_status=status if reason == "http_status" else None) from None

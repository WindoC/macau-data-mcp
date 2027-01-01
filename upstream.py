"""Shared upstream retry policy, deadlines, and protocol-safe diagnostics."""

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import isfinite
from random import uniform
from threading import BoundedSemaphore
from time import monotonic, sleep


TOOL_DEADLINE = ContextVar("tool_deadline", default=None)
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
    retries: int = 2
    backoff: float = 0.5
    max_backoff: float = 5.0
    operation_timeout: float = 90.0
    tool_timeout: float = 120.0

    @classmethod
    def from_environment(cls):
        return cls(
            retries=setting("HTTP_MAX_RETRIES", 2, 0, 10),
            backoff=setting("HTTP_RETRY_BACKOFF", 0.5, 0, 60),
            max_backoff=setting("HTTP_RETRY_MAX_BACKOFF", 5.0, 0, 60),
            operation_timeout=setting("HTTP_OPERATION_TIMEOUT", cls.operation_timeout, 0.1, 300),
            tool_timeout=setting("MCP_TOOL_TIMEOUT", cls.tool_timeout, 0.1, 300),
        )


POLICY = RetryPolicy.from_environment()


class UpstreamError(ValueError):
    """A safe message describing a failed upstream operation."""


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


def run_http(attempt, deadline, gate):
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
        future = HTTP_WORKERS.submit(attempt)
    except BaseException:
        release()
        raise
    future.add_done_callback(lambda _: release())
    done, _ = wait((future,), timeout=remaining(deadline))
    if not done:
        raise DeadlineExceeded()
    return future.result()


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


def report(host, path, attempt, started, outcome, *, status=None, content_type=None,
           reason=None, root=None):
    # A media type is diagnostic metadata. Ignore parameters and unknown values.
    if content_type and content_type not in {
        "application/json", "application/xml", "text/xml", "text/html", "text/plain",
        "application/zip", "application/octet-stream", "text/csv",
    }:
        content_type = "other"
    logger.log(logging.INFO if outcome == "success" else logging.WARNING, json.dumps({
        "event": "upstream_http", "host": host, "path": path, "http_status": status,
        "content_type": content_type, "xml_root": root, "attempt": attempt,
        "elapsed_ms": round((monotonic() - started) * 1000), "reason": reason, "outcome": outcome,
    }))


def request_with_retry(host, path, request, *, retryable, validate=None, gate=None):
    started = monotonic()
    deadline = started + POLICY.operation_timeout
    tool_deadline = TOOL_DEADLINE.get()
    if tool_deadline is not None:
        deadline = min(deadline, tool_deadline)

    def fetch_and_validate():
        data, content_type, url, status = request(deadline)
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
        try:
            data, content_type, url, status = run_http(fetch_and_validate, deadline, gate)
            remaining(deadline)
        except DeadlineExceeded:
            report(host, path, attempt, started, "failed", reason="deadline")
            raise
        except AttemptError as error:
            reason, status, content_type, root = error.reason, error.status, error.content_type, error.root
            transient, retry_after = error.retryable, error.retry_after
            message = error.message or (f"HTTP {status}" if reason == "http_status" else reason.replace("_", " "))
        else:
            report(host, path, attempt, started, "success", status=status, content_type=content_type)
            return data, content_type, url, status

        if transient and attempt < max_attempts:
            ceiling = min(POLICY.max_backoff, POLICY.backoff * 2 ** (attempt - 1))
            delay = max(retry_after_seconds(retry_after), uniform(ceiling / 2, ceiling))
            if delay < deadline - monotonic():
                report(host, path, attempt, started, "retry", status=status, content_type=content_type,
                       reason=reason, root=root)
                sleep(delay)
                continue
            message += " (retry would exceed deadline)"
        report(host, path, attempt, started, "failed", status=status, content_type=content_type,
               reason=reason, root=root)
        raise UpstreamError(f"Upstream error from {host}{path}: {message} "
                            f"({attempt} attempt{'s' if attempt != 1 else ''})") from None

"""Fetch one public resource from the Macau government open data platform."""

import argparse
import errno
import io
import json
import re
import socket
import ssl
from datetime import datetime, timezone
from http.client import HTTPException, IncompleteRead, RemoteDisconnected
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from uuid import UUID
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import upstream
from upstream import (RETRYABLE_STATUSES, AttemptError, PayloadError, UpstreamError,
                      remaining, request_with_retry)


PORTAL_API = "https://api.data.gov.mo"
DSAT_BUS_DIVERSION_API = "https://bis.dsat.gov.mo:37011/its/RouteChangeMsg/getNewValid.html"
MAX_BYTES = 32 * 1024 * 1024
READ_ONLY_POSTS = frozenset({f"{PORTAL_API}/datadir/search", DSAT_BUS_DIVERSION_API})
DIAGNOSTIC_PATHS = {
    "/datadir/search", "/datadir/getdatadirurl", "/datadir/downloadSingleFile",
    "/macauweb/routestation/bus", "/its/RouteChangeMsg/getNewValid.html",
    "/car_park_detail", "/car_park_maintance",
}


def government_url(url):
    target = urlsplit(url)
    host = target.hostname or ""
    if (target.scheme != "https" or not host.endswith(".gov.mo")
            or target.username is not None or target.port not in (None, 443)):
        raise ValueError("MCP reads require an official Macau government HTTPS endpoint")


class GovernmentRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            government_url(newurl)
        except ValueError:
            fp.close()
            raise AttemptError("redirect_rejected", status=code) from None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def diagnostic_path(path):
    # Catalogue-provided URLs can contain opaque credentials in the path.
    if path in DIAGNOSTIC_PATHS or re.fullmatch(r"/(?:api/\d+|datadir/detail/[a-fA-F0-9-]{36})", path):
        return path
    return "/[redacted]"


def fetch(url, *, method="GET", body=None, form=None, app_code=None, government_only=False,
          timeout=None, validate=None, gate=None, refresh_code=None):
    target = urlsplit(url)
    if target.scheme != "https" or not target.hostname or target.username is not None:
        raise ValueError("Expected an HTTPS resource URL without embedded credentials")
    # The official DSAT notice endpoint is the only initial nonstandard port exception.
    if government_only and url != DSAT_BUS_DIVERSION_API:
        government_url(url)

    headers = {"User-Agent": "MacauOpenDataPoC/0.1"}
    if target.hostname == "api.data.gov.mo":
        headers["lang"] = "TC"
    if form is not None:
        if body is not None:
            raise ValueError("Choose either JSON or form request data")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form).encode("ascii")
    elif body is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if app_code or refresh_code is not None:
        if not target.hostname.endswith(".apigateway.data.gov.mo") or target.port not in (None, 443):
            raise ValueError("APPCODE requires a Macau government API gateway URL")

    open_request = build_opener(GovernmentRedirects()).open if government_only else urlopen
    method = method.upper()

    def refresh_auth(status):
        nonlocal app_code
        app_code = refresh_code(status)

    def attempt(deadline, timing):
        request = Request(url, data=body, headers=headers, method=method)
        if app_code:
            request.add_unredirected_header("Authorization", f"APPCODE {app_code}")
        return read_response(open_request, request, timeout, deadline, timing)

    return request_with_retry(
        target.hostname, diagnostic_path(target.path), attempt,
        retryable=method in {"GET", "HEAD"} or (method == "POST" and url in READ_ONLY_POSTS),
        validate=validate, gate=gate, refresh_auth=refresh_auth if refresh_code is not None else None,
    )


def read_response(open_request, request, timeout, deadline, timing):
    status = content_type = None
    try:
        socket_timeout = min(upstream.POLICY.socket_timeout if timeout is None else timeout, remaining(deadline))
        timing.opening = upstream.monotonic()
        with open_request(request, timeout=socket_timeout) as response:
            timing.headers = upstream.monotonic()
            status = response.status
            content_type = response.headers.get_content_type()
            data = bytearray()
            while len(data) <= MAX_BYTES:
                remaining(deadline)
                chunk = response.read1(min(64 * 1024, MAX_BYTES + 1 - len(data)))
                if timing.monitor:
                    timing.monitor.check(timing, total=len(data) + len(chunk), complete=not chunk)
                if not chunk:
                    if getattr(response, "length", None):
                        raise IncompleteRead(b"")
                    if not timing.monitor:
                        timing.received = upstream.monotonic()
                    return bytes(data), content_type, response.geturl(), status
                data.extend(chunk)
                if not timing.monitor:
                    timing.bytes_read = len(data)
            raise AttemptError("download_limit_exceeded", status=status, content_type=content_type)
    except HTTPError as error:
        with error:
            headers = error.headers
            raise AttemptError("http_status", status=error.code, retryable=error.code in RETRYABLE_STATUSES,
                               content_type=headers.get_content_type() if headers else None,
                               retry_after=headers.get("Retry-After") if headers else None) from None
    except (OSError, HTTPException) as error:
        cause = error.reason if isinstance(error, URLError) else error
        if isinstance(cause, ssl.SSLCertVerificationError):
            reason, transient = "certificate_verification_failed", False
        elif isinstance(cause, TimeoutError):
            reason, transient = "connection_or_read_timeout", True
        elif isinstance(cause, RemoteDisconnected):
            reason, transient = "connection_reset", True
        elif isinstance(cause, IncompleteRead):
            reason, transient = "truncated_response", True
        elif isinstance(cause, OSError) and (
            cause.errno in {errno.ECONNRESET, errno.ECONNABORTED, errno.EPIPE, errno.ETIMEDOUT}
            or getattr(cause, "winerror", None) in {10053, 10054, 10060}
            or isinstance(cause, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError))
        ):
            reason, transient = "connection_reset", True
        elif isinstance(cause, socket.gaierror) and cause.errno == socket.EAI_AGAIN:
            reason, transient = "temporary_dns_failure", True
        else:
            reason, transient = "network_failure", False
        raise AttemptError(reason, retryable=transient, status=status, content_type=content_type) from None


def decode_feed_json(data, feed):
    try:
        return json.loads(data)
    except (ValueError, UnicodeError):
        raise PayloadError(f"{feed} did not return valid JSON", category="invalid_json",
                           retryable=True) from None


def portal_data(path, *, method="GET", body=None):
    def validate(payload):
        document = decode_feed_json(payload, "Portal")
        if not isinstance(document, dict) or document.get("code") != 0 or document.get("data") is None:
            raise PayloadError("Portal returned no data", category="application_status")
        return document["data"]

    return fetch(f"{PORTAL_API}{path}", method=method, body=body, government_only=True, validate=validate)[0]


def dataset_detail(dataset_id):
    detail = portal_data(f"/datadir/detail/{dataset_id}")
    if not detail.get("title") or not detail.get("info"):
        raise UpstreamError("Dataset has no public detail record")
    return detail


class ResourceUnavailable(ValueError):
    """A cached catalogue selection may no longer be current."""


def resolve(dataset_id, kind, index, params, *, government_only=False, detail=None, validate=None,
            refresh_detail=None):
    if detail is None:
        detail = dataset_detail(dataset_id)
    if str(detail["info"].get("openType")) == "1":
        raise ValueError("This dataset requires platform registration")

    files = detail.get("file") or []
    apis = detail.get("apis") or []
    kind = kind or ("file" if files else "api" if apis else "url")
    if kind == "url":
        resources = portal_data(f"/datadir/getdatadirurl?{urlencode({'id': dataset_id})}")
    else:
        resources = {"file": files, "api": apis}[kind]
    if index >= len(resources):
        raise ResourceUnavailable(f"{kind} resource {index + 1} unavailable ({len(resources)} found)")
    resource = resources[index]

    if kind == "file":
        query = urlencode({"fileId": resource["fileId"], "dataDirId": dataset_id})
        result = fetch(f"{PORTAL_API}/datadir/downloadSingleFile?{query}", government_only=government_only)
    elif kind == "url":
        result = fetch(resource["url"], government_only=government_only)
    else:
        api = portal_data(f"/api/{resource['apiId']}")
        if api.get("apiStatus") != "RELEASED" or not api.get("apiPath"):
            raise ResourceUnavailable("API resource has no released invocation URL")
        method = api["httpMethod"].upper()
        url = api["apiPath"]
        if method == "GET":
            parts = urlsplit(url)
            query = parse_qsl(parts.query, keep_blank_values=True)
            url = urlunsplit(parts._replace(query=urlencode(query + list(params.items()), doseq=True)))
        elif method != "POST":
            raise ValueError(f"Unsupported API method: {method}")

        def refresh_code(status):
            nonlocal detail
            detail = refresh_detail(status) if refresh_detail else dataset_detail(dataset_id)
            candidates = detail.get("apis") or []
            if (str(detail["info"].get("openType")) == "1" or index >= len(candidates)
                    or candidates[index]["apiId"] != resource["apiId"]):
                raise UpstreamError("API selection changed during authorization refresh")
            return detail.get("appCode")

        gateway = (urlsplit(url).hostname or "").endswith(".apigateway.data.gov.mo")
        result = fetch(url, method=method, body=params if method == "POST" else None,
                       app_code=detail.get("appCode"), government_only=government_only, validate=validate,
                       refresh_code=refresh_code if gateway else None)
    return kind, detail["title"].split("☯", 1)[0], result


def describe(data, content_type):
    if data.startswith(b"PK\x03\x04"):
        with ZipFile(io.BytesIO(data)) as archive:
            if "xl/workbook.xml" in archive.namelist():
                workbook = archive.getinfo("xl/workbook.xml")
                if workbook.file_size > MAX_BYTES:
                    raise ValueError("Workbook metadata exceeds the PoC's 32 MiB limit")
                root = ElementTree.fromstring(archive.read(workbook))
                names = [sheet.attrib["name"] for sheet in root.findall("{*}sheets/{*}sheet")]
                return {"format": "xlsx", "sheets": names}
        return {"format": "zip"}

    prefix = data.removeprefix(b"\xef\xbb\xbf").lstrip()[:1]
    if "json" in content_type or prefix in (b"{", b"["):
        document = json.loads(data)
        payload = document
        if isinstance(document, dict):
            inner = document.get("data")
            if isinstance(inner, str) and inner.lstrip().startswith(("{", "[")):
                inner = json.loads(inner)
            if isinstance(inner, (dict, list)) and "success" not in document:
                payload = inner
        if isinstance(payload, list):
            return {"format": "json", "records": len(payload)}
        if isinstance(payload, dict):
            if payload.get("success") is False:
                raise ValueError("API reported an unsuccessful result")
            summary = {"format": "json", "keys": list(payload)}
            value = payload.get("value")
            if isinstance(value, dict) and isinstance(value.get("values"), list):
                summary.update(records=len(value["values"]), unit=value.get("unit"))
            return summary
        return {"format": "json"}

    if content_type == "text/html":
        raise ValueError("Resource returned an HTML page")
    if "xml" in content_type or prefix == b"<":
        root = ElementTree.fromstring(data)
        return {"format": "xml", "root": root.tag, "children": [node.tag for node in root]}
    return {"format": content_type}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_uuid", type=UUID)
    parser.add_argument("--kind", choices=("api", "file", "url"))
    parser.add_argument("--resource", type=int, default=1, help="1-based resource number")
    parser.add_argument("--params", type=json.loads, default={}, help="API parameters as a JSON object")
    parser.add_argument("--output", type=Path, help="Save original bytes to a new file")
    args = parser.parse_args()
    if args.resource < 1 or not isinstance(args.params, dict):
        parser.error("--resource must be positive and --params must be a JSON object")

    try:
        kind, title, result = resolve(str(args.dataset_uuid), args.kind, args.resource - 1, args.params)
        data, content_type, source, status = result
        summary = describe(data, content_type)
        if args.output:
            with args.output.open("xb") as output:
                output.write(data)
    except (OSError, URLError, ValueError, KeyError, TypeError, ElementTree.ParseError, BadZipFile) as error:
        parser.exit(1, f"{error}\n")

    print(json.dumps({
        "dataset_uuid": str(args.dataset_uuid),
        "title": title,
        "kind": kind,
        "resource": args.resource,
        "source": source,
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "http_status": status,
        "content_type": content_type,
        "bytes": len(data),
        **summary,
    }, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

import io
import json
import os
import ssl
import unittest
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from email.message import Message
from http.client import IncompleteRead
from threading import Event
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

import macau_data_mcp as server
import upstream
from bus_routes import BusNetwork
from fetch_dataset import PORTAL_API, fetch
from macau_cache import TTLCache
from upstream import DeadlineExceeded, RetryPolicy, UpstreamError


URL = f"{PORTAL_API}/datadir/search"
LIVE_3 = b'{"header":"000","data":{"routeInfo":[{"staCode":"M127/1","busInfo":[]}]}}'
LIVE_17 = b'{"header":"000","data":{"routeInfo":[{"staCode":"M124","busInfo":[]}]}}'


class Response(io.BytesIO):
    status = 200

    def __init__(self, data=b"{}", content_type="application/json"):
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def geturl(self):
        return URL


def http_error(status, after=None):
    headers = Message()
    headers["Content-Type"] = "text/html"
    if after is not None:
        headers["Retry-After"] = after
    return HTTPError(URL, status, "untrusted reason", headers, io.BytesIO(b"private payload"))


def routes_at_pole(*numbers):
    return BusNetwork(
        [{"ROUTE_NO": number, "ROUTE_ID": number, "DIRECTION": "A", "NAME": "海邊新街",
          "SEQ": 1, "POLE_ID": 127} for number in numbers],
        [{"POLE_ID": 127, "SID": 127, "P_NAME": "海邊新街", "P_ALIAS": "M127_1", "ALIAS": "M127"}], [],
    )


class RetryTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.sleeps = []
        self.open = Mock()
        self.enterContext(patch("fetch_dataset.build_opener", return_value=SimpleNamespace(open=self.open)))
        self.enterContext(patch.object(upstream, "monotonic", side_effect=lambda: self.now))
        self.enterContext(patch.object(upstream, "sleep", side_effect=self.sleep))

        self.enterContext(patch.object(upstream, "POLICY", RetryPolicy(operation_timeout=5)))

    def sleep(self, delay):
        self.sleeps.append(delay)
        self.now += delay

    def test_timeout_defaults_and_environment_overrides(self):
        with patch.dict(os.environ, {}, clear=True):
            policy = RetryPolicy.from_environment()
        self.assertEqual(policy, RetryPolicy())
        self.assertEqual(policy.socket_timeout, 30)
        self.assertEqual((policy.low_speed_limit, policy.low_speed_time), (16384, 15))
        self.assertEqual((policy.operation_timeout, policy.tool_timeout), (90, 120))
        self.assertEqual((policy.retries, policy.backoff, policy.max_backoff), (3, 3, 60))
        with patch.dict(os.environ, {"HTTP_OPERATION_TIMEOUT": "35", "MCP_TOOL_TIMEOUT": "50"}, clear=True):
            policy = RetryPolicy.from_environment()
        self.assertEqual((policy.operation_timeout, policy.tool_timeout), (35, 50))

    def test_low_speed_settings(self):
        with patch.dict(os.environ, {"HTTP_LOW_SPEED_LIMIT": "0", "HTTP_LOW_SPEED_TIME": "2.5"}, clear=True):
            policy = RetryPolicy.from_environment()
            self.assertEqual((policy.low_speed_limit, policy.low_speed_time), (0, 2.5))
            for key, value in (("HTTP_LOW_SPEED_LIMIT", "-1"), ("HTTP_LOW_SPEED_TIME", "0")):
                with patch.dict(os.environ, {key: value}), self.assertRaisesRegex(ValueError, key):
                    RetryPolicy.from_environment()

    def stream(self, parts):
        response = Response()
        chunks = iter(parts)

        def read(size):
            delay, length = next(chunks, (0, 0))
            self.now += delay
            return b"x" * length

        response.read1 = read
        return response

    def test_slow_download_restarts_without_partial_bytes(self):
        slow = self.stream([(1, 3045)] * 30)
        self.open.side_effect = [slow, Response(b"complete")]
        validate = Mock(side_effect=lambda data: data)
        with patch.object(upstream, "POLICY", RetryPolicy()), self.assertLogs(upstream.logger, "INFO") as logs:
            data = fetch(URL, government_only=True, validate=validate)[0]
        self.assertEqual(data, b"complete")
        self.assertTrue(slow.closed)
        validate.assert_called_once_with(data)
        self.assertEqual(self.sleeps, [3])
        first, second = [json.loads(row.message) for row in logs.records]
        self.assertEqual((first["reason"], first["body_ms"], first["bytes_read"]), ("low_speed", 15000, 45675))
        self.assertEqual((second["attempt"], second["elapsed_ms"]), (2, 18000))

    def test_speed_window_ignores_headers_recovers_and_accepts_exact_limit(self):
        def respond(*args, **kwargs):
            self.now += 22
            return self.stream([(1, 16384)] * 16 + [(1, 65536)] + [(1, 1024)] * 2 + [(1, 65536)])

        self.open.side_effect = respond
        with patch.object(upstream, "POLICY", RetryPolicy()):
            fetch(URL, government_only=True)
        self.assertEqual(self.sleeps, [])

    def test_slow_tail_exhausts_shared_budget(self):
        self.open.side_effect = [self.stream([(1, 65536)] * 5 + [(1, 1024)] * 18) for _ in range(4)]
        with patch.object(upstream, "POLICY", RetryPolicy(operation_timeout=35)):
            with self.assertRaisesRegex(UpstreamError, "deadline"):
                fetch(URL, government_only=True)
        self.assertEqual(self.sleeps, [3])
        self.assertEqual(self.open.call_count, 2)

    def test_speed_retry_limit_and_opt_out(self):
        self.open.side_effect = [self.stream([(1, 1024)] * 16) for _ in range(5)]
        with patch.object(upstream, "POLICY", RetryPolicy()):
            with self.assertRaisesRegex(UpstreamError, "low speed .*4 attempts"):
                fetch(URL, government_only=True)
        self.assertEqual(self.sleeps, [3, 6, 9])
        with patch.object(upstream, "POLICY", RetryPolicy(low_speed_limit=0)):
            self.assertEqual(len(fetch(URL, government_only=True)[0]), 16384)

    def test_socket_timeout_override_and_deadline(self):
        self.open.side_effect = [Response() for _ in range(4)]
        fetch(URL, government_only=True)
        self.assertEqual(self.open.call_args.kwargs["timeout"], 5)
        with patch.dict(os.environ, {"HTTP_SOCKET_TIMEOUT": "17.5"}, clear=True):
            with patch.object(upstream, "POLICY", RetryPolicy.from_environment()):
                fetch(URL, government_only=True)
                self.assertEqual(self.open.call_args.kwargs["timeout"], 17.5)
                fetch(URL, government_only=True, timeout=8)
                self.assertEqual(self.open.call_args.kwargs["timeout"], 8)
                token = upstream.TOOL_DEADLINE.set(self.now + 2)
                try:
                    fetch(URL, government_only=True)
                    self.assertEqual(self.open.call_args.kwargs["timeout"], 2)
                finally:
                    upstream.TOOL_DEADLINE.reset(token)
            for invalid in ("0", "nan", "301"):
                os.environ["HTTP_SOCKET_TIMEOUT"] = invalid
                with self.assertRaisesRegex(ValueError, "HTTP_SOCKET_TIMEOUT"):
                    RetryPolicy.from_environment()

    def test_attempt_timings_split_headers_body_validation_and_retry(self):
        def open_response(*args, **kwargs):
            self.now += 0.25
            if self.open.call_count == 1:
                raise TimeoutError()
            response = Response()
            def read(size):
                self.now += 0.125
                return response.read(size)
            response.read1 = read
            return response

        def validate(data):
            self.now += 0.125
            return data

        self.open.side_effect = open_response
        with self.assertLogs(upstream.logger, "INFO") as logs:
            fetch(URL, government_only=True, validate=validate)
        retry, success = [json.loads(row.message) for row in logs.records]
        self.assertEqual(retry["retry_delay_ms"], 3000)
        self.assertIsNone(retry["body_ms"])
        self.assertEqual(success["headers_ms"], 250)
        self.assertEqual(success["body_ms"], 250)
        self.assertEqual(success["bytes_read"], 2)
        self.assertEqual(success["validation_ms"], 125)
        self.assertEqual(success["attempt_ms"], 625)
        self.assertEqual(success["elapsed_ms"], 3875)

    def test_retry_past_old_budget_and_cap_at_remaining_tool_time(self):
        self.open.side_effect = [http_error(429, "57"), Response()]
        token = upstream.TOOL_DEADLINE.set(self.now + RetryPolicy().tool_timeout)
        try:
            with patch.object(upstream, "POLICY", RetryPolicy()):
                self.assertEqual(fetch(URL, government_only=True)[0], b"{}")
                self.assertEqual(self.sleeps, [57])
                with patch.object(upstream, "run_http", return_value=(b"{}", "application/json", URL, 200)) as request:
                    fetch(URL, government_only=True)
                    self.assertEqual(request.call_args.args[1], 220)
        finally:
            upstream.TOOL_DEADLINE.reset(token)

    def test_transient_connection_read_and_http_failures(self):
        for error in (URLError(TimeoutError()), ConnectionResetError(), IncompleteRead(b""),
                      http_error(408), http_error(500), http_error(502), http_error(503), http_error(504)):
            with self.subTest(error=error), self.assertLogs(upstream.logger, "INFO") as logs:
                self.sleeps.clear()
                self.open.reset_mock()
                self.open.side_effect = [error, Response()]
                self.assertEqual(fetch(URL, method="POST", body={}, government_only=True)[0], b"{}")
                self.assertEqual(self.open.call_count, 2)
                self.assertEqual(self.sleeps, [3])
                self.assertEqual([json.loads(row.message)["outcome"] for row in logs.records], ["retry", "success"])

    def test_retry_after_and_persistent_failure(self):
        self.enterContext(patch.object(upstream, "POLICY", RetryPolicy()))
        self.open.side_effect = [http_error(429, "4"), http_error(503), http_error(403), Response()]
        fetch(URL, government_only=True)
        self.assertEqual(self.sleeps, [4, 6, 9])

        self.open.reset_mock()
        self.open.side_effect = [http_error(429, "99")]
        with self.assertRaisesRegex(UpstreamError, "429.*retry would exceed deadline"):
            fetch(URL, government_only=True)
        self.open.assert_called_once()

        self.open.side_effect = [http_error(503) for _ in range(4)]
        with self.assertRaisesRegex(UpstreamError, "503.*4 attempts"):
            fetch(URL, government_only=True)
        self.assertEqual(self.sleeps[-3:], [3, 6, 9])

    def test_extended_linear_schedule_and_cap(self):
        self.open.side_effect = [http_error(403) for _ in range(4)] + [Response()]
        with patch.object(upstream, "POLICY", RetryPolicy(retries=4, max_backoff=11)):
            fetch(URL, government_only=True)
        self.assertEqual(self.sleeps, [3, 6, 9, 11])

    def test_403_cannot_retry_unknown_post_or_outlive_deadline(self):
        self.open.side_effect = [http_error(403), http_error(403)]
        callback = Mock()
        url = "https://dsat.apigateway.data.gov.mo/car_park_detail"
        with self.assertRaisesRegex(UpstreamError, "1 attempt"):
            fetch(url, method="POST", refresh_code=callback, government_only=True)
        with patch.object(upstream, "POLICY", RetryPolicy(operation_timeout=2)):
            with self.assertRaisesRegex(UpstreamError, "retry would exceed deadline"):
                fetch(url, refresh_code=callback, government_only=True)
        callback.assert_not_called()
        self.assertEqual(self.open.call_count, 2)
        self.assertFalse(self.sleeps)

    def test_permanent_errors_unknown_post_and_disabled_retries(self):
        for error in (http_error(400), http_error(401), http_error(404),
                      URLError(ssl.SSLCertVerificationError("certificate details"))):
            self.open.reset_mock()
            self.open.side_effect = error
            with self.assertRaises(UpstreamError):
                fetch(URL, government_only=True)
            self.open.assert_called_once()
        self.open.reset_mock()
        self.open.side_effect = http_error(503)
        with self.assertRaisesRegex(UpstreamError, "1 attempt"):
            fetch(f"{PORTAL_API}/other", method="POST", government_only=True)
        self.open.assert_called_once()
        with patch.object(upstream, "POLICY", replace(upstream.POLICY, retries=0)):
            self.open.reset_mock()
            self.open.side_effect = http_error(503)
            with self.assertRaisesRegex(UpstreamError, "1 attempt"):
                fetch(URL, government_only=True)
            self.open.assert_called_once()
        self.assertEqual(self.sleeps, [])

    def test_diagnostics_exclude_query_path_credentials_and_body(self):
        self.open.side_effect = [http_error(403), http_error(403)]
        with self.assertLogs(upstream.logger, "WARNING") as logs:
            with self.assertRaises(UpstreamError) as error:
                fetch("https://dsat.apigateway.data.gov.mo/path-secret?token=query-secret",
                      app_code="auth-secret", government_only=True)
        message = str(logs.output) + str(error.exception)
        for secret in ("path-secret", "query-secret", "auth-secret", "private payload", "untrusted reason"):
            self.assertNotIn(secret, message)


class SingleFlightRetryTest(unittest.TestCase):
    def test_blocked_body_is_abandoned_before_socket_timeout(self):
        unblock, closed = Event(), Event()

        class Blocked(Response):
            def read1(self, size):
                unblock.wait(3)
                return b"late"

            def close(self):
                super().close()
                closed.set()

        validator = Mock(side_effect=lambda data: data)
        opener = Mock(side_effect=[Blocked(), Response(b"fresh")])
        with (patch("fetch_dataset.build_opener", return_value=SimpleNamespace(open=opener)),
              patch.object(upstream, "POLICY", RetryPolicy(low_speed_time=0.1, backoff=0))):
            try:
                data = fetch(URL, government_only=True, validate=validator)[0]
                self.assertEqual(data, b"fresh")
                self.assertFalse(closed.is_set())
            finally:
                unblock.set()
            self.assertTrue(closed.wait(2))
            validator.assert_called_once_with(b"fresh")

    def test_waiters_share_retry_and_shorter_deadline_leaves_leader_running(self):
        sleeping, resume, follower_waiting = Event(), Event(), Event()

        class ObservedFlight(Future):
            def result(self, timeout=None):
                follower_waiting.set()
                return super().result(timeout)

        def backoff(_):
            sleeping.set()
            self.assertTrue(resume.wait(2))

        cache = TTLCache()
        open_request = Mock(side_effect=[http_error(503), Response()])

        def get():
            return cache.get("search", "key", lambda: fetch(URL, government_only=True)[0])

        with (
            patch("macau_cache.Future", ObservedFlight),
            patch("fetch_dataset.build_opener", return_value=SimpleNamespace(open=open_request)),
            patch.object(upstream, "sleep", side_effect=backoff),
            ThreadPoolExecutor(2) as pool,
        ):
            leader = pool.submit(get)
            try:
                self.assertTrue(sleeping.wait(2))
                token = upstream.TOOL_DEADLINE.set(monotonic() + 0.05)
                try:
                    with self.assertRaises(DeadlineExceeded):
                        get()
                finally:
                    upstream.TOOL_DEADLINE.reset(token)
                follower_waiting.clear()
                follower = pool.submit(get)
                self.assertTrue(follower_waiting.wait(2))
            finally:
                resume.set()
            self.assertEqual(leader.result(timeout=2), follower.result(timeout=2))
            self.assertTrue(get()[1]["hit"])
            self.assertEqual(open_request.call_count, 2)


class MCPUpstreamTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.counts = Counter()
        self.now = 0
        self.fail_parking = False
        self.fail_live = False
        self.open = Mock(side_effect=self.respond)
        self.enterContext(patch("fetch_dataset.build_opener", return_value=SimpleNamespace(open=self.open)))
        self.enterContext(patch.object(server, "CACHE", TTLCache(clock=lambda: self.now)))
        self.enterContext(patch.object(upstream, "sleep"))

    def respond(self, request, timeout):
        url = urlsplit(request.full_url)
        path = url.path
        key = (path, url.query)
        self.counts[key] += 1
        first = self.counts[key] == 1
        feeds = {server.PARKING_DETAILS: (6, "car_park_detail"),
                 server.PARKING_AVAILABILITY: (5, "car_park_maintance")}
        if path.startswith("/datadir/detail/"):
            api, _ = feeds[path.rsplit("/", 1)[1]]
            data = {"title": "Parking", "info": {"openType": 0}, "apis": [{"apiId": api}]}
        elif path.startswith("/api/"):
            endpoint, = (endpoint for api, endpoint in feeds.values() if path.endswith(f"/{api}"))
            data = {"apiStatus": "RELEASED", "httpMethod": "GET",
                    "apiPath": f"https://dsat.apigateway.data.gov.mo/{endpoint}"}
        elif path == "/car_park_detail":
            payload = b'<CarPark><Park CP_ID="1" X_coords="22.15355" Y_coords="113.55702" NameC="Example" CarParkEntryC="Street" Lcar_price_C="4"/></CarPark>'
            return Response(b"<CarPark>" if first or self.fail_parking else payload, "text/xml")
        elif path == "/car_park_maintance":
            payload = b'<CarPark><Park ID="1" Car_CNT="2" maintenance="0" Time="12/29/2026 8:00:00 AM"/></CarPark>'
            return Response(b"<html/>" if first else payload, "text/html" if first else "text/xml")
        else:
            query = parse_qs(url.query)
            if query["routeName"] == ["17"]:
                if first:
                    raise URLError(TimeoutError())
                return Response(LIVE_17)
            if query["dir"] == ["1"] and self.fail_live:
                raise http_error(503)
            return Response(b'{"header":' if first else LIVE_3, "text/html")
        return Response(json.dumps({"code": 0, "data": data}).encode())

    async def test_gateway_refresh_and_transient_failures_share_one_retry_budget(self):
        path = f"/datadir/detail/{server.PARKING_AVAILABILITY}"
        codes = iter(("fixture-one", "fixture-two", "fixture-three"))
        attempts = []

        def respond(request, timeout):
            endpoint = urlsplit(request.full_url).path
            if endpoint == path:
                detail = {"title": "Parking", "info": {"openType": 0},
                          "apis": [{"apiId": 5}], "appCode": next(codes)}
                return Response(json.dumps({"code": 0, "data": detail}).encode())
            if endpoint == "/car_park_maintance":
                attempts.append(request.get_header("Authorization"))
                if len(attempts) < 4:
                    raise http_error([403, 503, 401][len(attempts) - 1])
                return Response(b'<CarPark><Park ID="1" Car_CNT="2"/></CarPark>', "text/xml")
            return self.respond(request, timeout)

        self.open.side_effect = respond
        with self.assertLogs(upstream.logger, "INFO") as logs:
            server.parking_snapshot(server.PARKING_AVAILABILITY)
        self.assertEqual([x.args[0] for x in upstream.sleep.call_args_list], [3, 6, 9])
        self.assertEqual(attempts, ["APPCODE fixture-one", "APPCODE fixture-two",
                                    "APPCODE fixture-two", "APPCODE fixture-three"])
        self.assertNotIn("fixture-", str(logs.output))

    async def test_parking_403_is_a_tool_error_over_http_200(self):
        statuses = []

        async def capture(response):
            statuses.append(response.status_code)

        app = server.mcp.http_app(path="/mcp", stateless_http=True, json_response=True)

        def http_client(**kwargs):
            client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), **kwargs)
            client.event_hooks["response"].append(capture)
            return client

        def forbidden(request, timeout):
            if urlsplit(request.full_url).path == "/car_park_maintance":
                raise http_error(403)
            return self.respond(request, timeout)

        self.open.side_effect = forbidden
        transport = StreamableHttpTransport("http://localhost/mcp", httpx_client_factory=http_client)
        async with app.router.lifespan_context(app), Client(transport) as client:
            await client.list_tools()
            statuses.clear()
            args = {"place": "官也街", "space_type": "light_car"}
            with self.assertLogs(upstream.logger, "INFO") as logs:
                result = await client.call_tool("find_parking", args, raise_on_error=False)
            self.assertEqual(statuses, [200])
            self.assertTrue(result.is_error)
            self.assertIn("HTTP 403", result.content[0].text)
            events = [json.loads(row.message) for row in logs.records]
            denials = [e for e in events if e["event"] == "catalogue_auth_rejected"]
            self.assertEqual([e["refresh"] for e in denials], [True, True, True, False])
            self.assertTrue(all(e["http_status"] == 403 for e in denials))
            self.open.side_effect = self.respond
            recovered = (await client.call_tool("find_parking", args)).data
            self.assertEqual(recovered["parking"][0]["available_spaces"], 2)
            self.assertEqual(self.counts[(f"/datadir/detail/{server.PARKING_AVAILABILITY}", "")], 5)

    async def test_parking_recovery_and_persistent_parse_error_are_cached_correctly(self):
        arguments = {"place": "官也街", "space_type": "light_car", "limit": 3}
        async with Client(server.mcp) as client:
            with self.assertLogs(upstream.logger, "INFO") as logs:
                result = (await client.call_tool("find_parking", arguments)).data
            events = [json.loads(row.message) for row in logs.records]
            self.assertTrue(events[0]["call_id"])
            self.assertEqual({event["call_id"] for event in events}, {events[0]["call_id"]})
            self.assertEqual(sum(e["event"] == "catalogue_lookup" for e in events), 2)
            self.assertEqual(result["parking"][0]["available_spaces"], 2)
            retries = [json.loads(row.message) for row in logs.records if '"outcome": "retry"' in row.message]
            self.assertEqual({row["reason"] for row in retries}, {"invalid_xml", "unexpected_xml_root"})
            self.assertIn("html", {row["xml_root"] for row in retries})
            cached = (await client.call_tool("find_parking", arguments)).data
            self.assertTrue(all(item["cache"]["hit"] for item in cached["sources"].values()))
            self.assertEqual(self.counts[("/car_park_detail", "")], 2)
            self.assertEqual(self.counts[("/car_park_maintance", "")], 2)

            self.now = 86400
            self.fail_parking = True
            result = await client.call_tool("find_parking", arguments, raise_on_error=False)
            self.assertTrue(result.is_error)
            self.assertIn("Upstream error", str(result.content))
            self.assertIn("valid XML (4 attempts)", str(result.content))
            self.assertNotIn("INVALID_ARGUMENT", str(result.content))
            self.fail_parking = False
            recovered = (await client.call_tool("find_parking", arguments)).data
            self.assertFalse(recovered["sources"]["parking_details"]["cache"]["hit"])
            self.assertEqual(self.counts[("/car_park_detail", "")], 7)

    async def test_raw_parking_read_retries_and_refreshes_shared_snapshot_at_its_own_ttl(self):
        raw_arguments = {"dataset_uuid": server.PARKING_DETAILS, "kind": "api", "limit": 1}
        parking_arguments = {"place": "官也街"}
        async with Client(server.mcp) as client:
            with self.assertLogs(upstream.logger, "INFO") as logs:
                raw = (await client.call_tool("read_dataset", raw_arguments)).data
            parking = (await client.call_tool("find_parking", parking_arguments)).data
            source = parking["sources"]["parking_details"]
            self.assertEqual(source["retrieved_at"], raw["retrieved_at"])
            self.assertEqual(raw["cache"]["ttl_seconds"], 600)
            self.assertTrue(source["cache"]["hit"])
            self.assertEqual(source["cache"]["ttl_seconds"], 86400)
            self.assertEqual(self.counts[("/car_park_detail", "")], 2)

            self.now = 600
            self.fail_parking = True
            failed = await client.call_tool("read_dataset", raw_arguments, raise_on_error=False)
            self.assertTrue(failed.is_error)
            self.assertIn("valid XML (4 attempts)", str(failed.content))
            self.assertEqual(self.counts[("/car_park_detail", "")], 6)
            parking = (await client.call_tool("find_parking", parking_arguments)).data
            self.assertEqual(parking["sources"]["parking_details"]["cache"]["age_seconds"], 600)
            self.assertEqual(self.counts[("/car_park_detail", "")], 6)

            self.fail_parking = False
            refreshed = (await client.call_tool("read_dataset", raw_arguments)).data
            self.assertFalse(refreshed["cache"]["hit"])
            parking = (await client.call_tool("find_parking", parking_arguments)).data
            source = parking["sources"]["parking_details"]
            self.assertEqual(source["cache"]["age_seconds"], 0)
            self.assertEqual(source["retrieved_at"], refreshed["retrieved_at"])
            self.assertEqual(self.counts[("/car_park_detail", "")], 7)
        self.assertTrue(any('"reason": "invalid_xml"' in row.message for row in logs.records))

    async def test_live_routes_partial_failure_aliases_and_expiry(self):
        with (
            patch.object(server, "load_bus_network", return_value=(routes_at_pole(3), {})) as static,
            self.assertLogs(upstream.logger, "INFO"),
        ):
            async with Client(server.mcp) as client:
                result = (await client.call_tool("get_bus_live_positions", {"route_no": "17", "direction": 0})).data
                self.assertEqual(result["directions"][0]["status"], "ok")
                result = (await client.call_tool("get_bus_live_positions", {"route_no": "3"})).data
                self.assertEqual([row["status"] for row in result["directions"]], ["ok", "ok"])
                for code in ("M127_1", "M127/1"):
                    result = (await client.call_tool("get_bus_arrivals", {"stop_code": code, "route_no": "3"})).data
                    self.assertEqual(result["stop"]["code"], "M127_1")
                    self.assertTrue(all(row["source"]["cache"]["hit"] for row in result["directions"]))

                self.now = 30
                self.fail_live = True
                result = (await client.call_tool("get_bus_live_positions", {"route_no": "3"})).data
                self.assertEqual([row["status"] for row in result["directions"]], ["ok", "upstream_error"])
                self.assertIn("4 attempts", result["directions"][1]["error"])
                self.assertFalse(result["directions"][0]["source"]["cache"]["hit"])
                static.assert_called_once()
                self.assertEqual(self.counts[("/macauweb/routestation/bus", "routeName=3&dir=1")], 6)

    async def test_arrivals_fan_out_returns_partial_result_at_tool_deadline(self):
        unblock = Event()

        def block_other_directions(request, timeout):
            if urlsplit(request.full_url).query != "routeName=3&dir=0":
                unblock.wait(3)
            return Response(LIVE_3)

        self.open.side_effect = block_other_directions
        with (
            patch.object(upstream, "POLICY", RetryPolicy(tool_timeout=0.5)),
            patch.object(server, "load_bus_network", return_value=(routes_at_pole(3, 4, 5, 6, 7), {})),
        ):
            async with Client(server.mcp) as client:
                try:
                    start = monotonic()
                    result = (await client.call_tool("get_bus_arrivals", {"stop_code": "M127_1"})).data
                    self.assertLess(monotonic() - start, 2)
                    self.assertEqual(result["routes_checked"], ["3", "4", "5", "6", "7"])
                    self.assertEqual([row["status"] for row in result["directions"]], ["ok"] + ["upstream_error"] * 9)
                    self.assertTrue(all("deadline" in row["error"] for row in result["directions"][1:]))
                    self.assertLessEqual(self.open.call_count, 5)  # Four blocked directions and one success.
                finally:
                    unblock.set()

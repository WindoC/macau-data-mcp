import json
import sys
import unittest
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

import bus_live
import macau_data_mcp as server
from bus_routes import BusNetwork
from macau_cache import TTLCache
from upstream import UpstreamError


DATASET_ID = "3546225a-2a34-4645-b01e-6752aed03993"
SOURCE = "https://data.gov.mo/sample"
RETRIEVED_AT = "2026-12-27T01:02:03+00:00"


@contextmanager
def sample_upstream():
    detail = {"title": "Visitor arrivals", "info": {"openType": "0", "updateTime": "2026-12-01"},
              "file": [{"fileId": 722, "suffix": "zip"}],
              "apis": [{"apiId": 12, "apiName": "Arrivals"}], "appCode": "fixture-only"}
    archive = BytesIO()
    with ZipFile(archive, "w") as snapshot:
        snapshot.writestr("poles.csv", "pole_id,code\n1,M1_1\n")
    bus_zip = archive.getvalue()
    poles = [{"POLE_ID": pole, "SID": pole, "P_NAME": name, "P_ALIAS": f"M{pole}_1", "ALIAS": f"M{pole}"}
             for pole, name in enumerate(("起點", "終點", "其他站"), 1)]
    sequence = [{"ROUTE_NO": 1, "ROUTE_ID": 10, "DIRECTION": "A", "NAME": "起點 <==> 終點",
                 "SEQ": pole, "POLE_ID": pole} for pole in (1, 2)]
    network = BusNetwork(sequence, poles, [
        {"POLE_ID": 1, "POINT_X": 19995.7, "POINT_Y": 18682.4},
        {"POLE_ID": 2, "POINT_X": 19999.9, "POINT_Y": 18670.5},
    ])
    failed_once = False
    bus_failed_once = False
    live_failed_once = False
    diversion_failed_once = False
    now = [0]

    def resolve(dataset_id, kind, index, params, **kwargs):
        nonlocal failed_once, bus_failed_once
        if dataset_id == server.PARKING_DETAILS:
            return "api", "Details", (
                kwargs["validate"](b'<CarPark><Park CP_ID="1" X_coords="22.15" Y_coords="113.55" '
                                   b'NameC="Example" CarParkEntryC="Street"/></CarPark>'), "text/xml", SOURCE, 200,
            )
        if dataset_id == server.PARKING_AVAILABILITY:
            return "api", "Availability", (
                kwargs["validate"](
                    b'<CarPark><Park ID="1" Car_CNT="0" maintenance="0" Time="12/27/2026 9:00:00 AM"/></CarPark>'),
                "text/xml", SOURCE, 200,
            )
        if dataset_id == server.BUS_ROUTES:
            if not bus_failed_once:
                bus_failed_once = True
                raise UpstreamError("Bus dataset temporarily unavailable")
            return "file", "Routes", (bus_zip, "application/zip", SOURCE, 200)
        year = params["from_year"]
        if year == 2022 and not failed_once:
            failed_once = True
            return "api", "Arrivals", (b'{"success":false}', "application/json", SOURCE, 200)
        records = [{"year": year, "month": month} for month in range(1, 4)]
        return "api", "Arrivals", (json.dumps(records).encode(), "application/json", SOURCE, 200)

    def fetch_live(url, *, validate, **kwargs):
        nonlocal live_failed_once, diversion_failed_once
        if url == bus_live.DSAT_BUS_DIVERSION_API:
            number = kwargs["form"]["routeName"]
            if number == "2" and not diversion_failed_once:
                diversion_failed_once = True
                raise OSError("Diversion feed temporarily unavailable")
            notices = [] if number != "26A" else [
                {"time": "2026年12月27日<br>10:00開始 至<br>工程結束",
                 "suspendBusStop": [{"suspendStop": "T324/2 澳門運動場"}],
                 "temporaryBusStop": [{"temporaryStop": "T324/2 澳門運動場的附近臨時站"}]}
            ]
            data = validate(json.dumps({"status": "000", "data": {"msgList": notices}}).encode())
            return data, "text/html", url, 200
        args = parse_qs(urlsplit(url).query)
        if args["routeName"] != ["1"]:
            data = {}
        elif args["dir"] == ["1"]:
            if not live_failed_once:
                live_failed_once = True
                raise OSError("Live bus feed temporarily unavailable")
            data = {"routeInfo": []}
        else:
            data = {"routeInfo": [
                {"staCode": "M1", "busInfo": [{"busCode": "fixture-queued", "busPlate": "AA1000",
                                              "status": "1", "busType": "1"},
                                             {"busCode": "fixture-a", "busPlate": "AA1001",
                                              "status": "0", "busType": "1"}]},
                {"staCode": "M2/1", "busInfo": [{"busCode": "fixture-b", "busPlate": "AA1002",
                                                "status": "0", "busType": "2"},
                                               {"busCode": "fixture-c", "busPlate": "AA1003",
                                                "status": "1", "busType": "3"}]},
            ]}
        return validate(json.dumps({"header": "000", "data": data}).encode()), "text/html", url, 200

    detail_attempts = 0

    def load_detail(dataset_id):
        nonlocal detail_attempts
        # Make duplicate detail requests observable on both MCP transports.
        if dataset_id == DATASET_ID:
            detail_attempts += 1
            if detail_attempts == 1:
                raise UpstreamError("temporary catalogue failure")
            if detail_attempts > 2:
                raise AssertionError("catalogue should already be cached")
        return detail

    with (
        patch.object(server, "CACHE", TTLCache(clock=lambda: now[0])),
        patch.object(server, "dataset_detail", side_effect=load_detail),
        patch.object(server, "portal_data", side_effect=lambda path: {"httpMethod": "POST"}
                     if path == "/api/12" else []),
        patch.object(server, "resolve", side_effect=resolve) as requests,
        patch.object(bus_live, "fetch", side_effect=fetch_live),
        patch.object(server, "bus_tables", return_value=(network, {})) as builds,
        patch.object(server, "search_catalogue", return_value={"total": 0, "items": []}),
        patch.object(server, "retrieval_time", return_value=RETRIEVED_AT),
    ):
        yield requests, builds, now


def serve_stdio():
    with sample_upstream():
        server.main()


class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.enterContext(patch.object(server, "CACHE", TTLCache(clock=lambda: self.now)))
        self.detail = self.enterContext(patch.object(server, "dataset_detail"))
        self.detail.return_value = {"title": "First", "info": {"openType": 0},
                                    "file": [{"fileId": 1, "suffix": "zip"}]}
        self.enterContext(patch.object(server, "portal_data", return_value=[]))
        self.resolve = self.enterContext(patch.object(server, "resolve"))
        self.result = ("file", "Bus", (b"", "application/zip", SOURCE, 200))
        self.resolve.return_value = self.result

    def download(self):
        return server.download_records(DATASET_ID, "file", 1, {})

    def test_download_first_shared_ttl_and_generation(self):
        with patch.object(server, "retrieval_time", return_value=RETRIEVED_AT):
            self.download()
        self.now = 3500
        info = server.dataset_info_snapshot(DATASET_ID, 1)
        self.assertEqual(info["retrieved_at"], RETRIEVED_AT)
        self.assertEqual(info["cache"]["age_seconds"], 3500)
        self.assertFalse(info["cache"]["hit"])
        self.assertTrue(server.dataset_info_snapshot(DATASET_ID, 1)["cache"]["hit"])
        self.assertFalse(server.dataset_info_snapshot(DATASET_ID, 2)["cache"]["hit"])
        self.detail.assert_called_once_with(DATASET_ID)
        self.now = 3600
        self.detail.return_value = dict(self.detail.return_value, title="Updated")
        self.assertEqual(server.dataset_info_snapshot(DATASET_ID, 1)["title"], "Updated")
        server.catalogue_snapshot(server.PARKING_DETAILS)
        self.assertEqual(self.detail.call_count, 3)

    def test_rejected_cached_resource_refreshes_once(self):
        server.dataset_info_snapshot(DATASET_ID, 1)
        self.detail.return_value = dict(self.detail.return_value, file=[{"fileId": 2}], title="New")
        self.resolve.side_effect = [UpstreamError("missing", http_status=404), self.result]
        self.download()
        self.assertEqual([c.kwargs["detail"]["file"][0]["fileId"] for c in self.resolve.call_args_list], [1, 2])
        self.assertEqual(server.dataset_info_snapshot(DATASET_ID, 1)["title"], "New")
        self.assertEqual(self.detail.call_count, 2)

    def test_still_missing_after_refresh_and_cache_disabled(self):
        server.catalogue_snapshot(DATASET_ID)
        self.resolve.side_effect = server.ResourceUnavailable("missing")
        with self.assertRaises(server.ResourceUnavailable):
            self.download()
        self.assertEqual(self.detail.call_count, 2)
        self.assertEqual(self.resolve.call_count, 2)
        with patch.object(server, "CACHE", TTLCache(enabled=False)):
            for _ in range(2):
                self.assertEqual(server.dataset_info_snapshot(DATASET_ID, 1)["cache"]["ttl_seconds"], 0)
        self.assertEqual(self.detail.call_count, 4)

    def test_denied_fresh_or_refreshed_detail_is_not_reused(self):
        for status in (401, 403):
            for warm in (False, True):
                with self.subTest(status=status, warm=warm), patch.object(server, "CACHE", TTLCache()):
                    self.resolve.reset_mock()
                    if warm:
                        server.catalogue_snapshot(DATASET_ID)
                    self.resolve.side_effect = UpstreamError("denied", http_status=status)
                    with self.assertLogs(server.upstream.logger, "WARNING") as logs:
                        with self.assertRaises(UpstreamError):
                            self.download()
                    self.assertEqual(self.resolve.call_count, 1)  # No second retry loop around resolve.
                    events = [json.loads(row.message) for row in logs.records]
                    self.assertEqual([e["refresh"] for e in events], [False])
                    self.assertFalse(server.catalogue_snapshot(DATASET_ID)[1]["hit"])

    def test_rejected_code_replaced_once_without_logging_either_value(self):
        old, new = "old-fixture", "new-fixture"
        self.detail.side_effect = [dict(self.detail.return_value, appCode=code) for code in (old, new)]
        def refreshed(*args, **kwargs):
            self.assertEqual(kwargs["detail"]["appCode"], old)
            self.assertEqual(kwargs["refresh_detail"](403)["appCode"], new)
            return self.result

        self.resolve.side_effect = refreshed
        with self.assertLogs(server.upstream.logger, "INFO") as logs:
            server.catalogue_snapshot(DATASET_ID)
            self.download()
        self.assertEqual(self.detail.call_count, 2)
        self.assertTrue(server.catalogue_snapshot(DATASET_ID)[1]["hit"])
        for value in (old, new):
            self.assertNotIn(value, str(logs.output))

    def test_failed_detail_and_transient_errors_do_not_multiply_retries(self):
        self.detail.side_effect = [UpstreamError("offline"), self.detail.return_value]
        with self.assertRaises(UpstreamError):
            self.download()
        self.download()
        self.resolve.side_effect = UpstreamError("offline", http_status=503)
        with self.assertRaises(UpstreamError):
            self.download()
        self.assertEqual(self.detail.call_count, 2)
        self.assertEqual(self.resolve.call_count, 2)


class BusArchiveCacheTest(unittest.TestCase):
    def read_zip(self):
        return server.load_records(server.BUS_ROUTES, "file", 1, None, None, None, 0, 25)

    def test_raw_zip_can_warm_index_and_expires_independently(self):
        with sample_upstream() as (requests, builds, now):
            with self.assertRaisesRegex(UpstreamError, "temporarily unavailable"):
                self.read_zip()
            raw = self.read_zip()
            with patch.object(server, "retrieval_time", return_value="2026-12-27T01:03:03+00:00"):
                _, indexed = server.bus_snapshot()
                self.assertEqual(indexed["retrieved_at"], raw["retrieved_at"])
                self.assertEqual(requests.call_count, 2)
                now[0] += 600
                self.assertNotEqual(self.read_zip()["retrieved_at"], indexed["retrieved_at"])
                self.assertTrue(server.bus_snapshot()[1]["cache"]["hit"])
                self.assertEqual(requests.call_count, 3)
            builds.assert_called_once()

    def test_index_rejection_allows_raw_read_and_a_fresh_index_attempt(self):
        with sample_upstream() as (requests, builds, _):
            with self.assertRaises(UpstreamError):
                self.read_zip()
            self.assertEqual(self.read_zip()["members"][0]["name"], "poles.csv")
            builds.side_effect = ValueError("Unsupported bus archive")
            with self.assertRaisesRegex(ValueError, "Unsupported bus archive"):
                server.bus_snapshot()
            self.assertEqual(requests.call_count, 2)
            builds.side_effect = None
            server.bus_snapshot()
            self.assertEqual(requests.call_count, 3)


class MCPTransportCacheTest(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        transport = StdioTransport(
            sys.executable,
            ["-c", "import runpy; runpy.run_path('tests/test_mcp_cache.py')['serve_stdio']()"],
            cwd=str(Path(__file__).resolve().parents[1]), keep_alive=False,
        )
        async with Client(transport, timeout=10) as client:
            await self.check_tools(client)

    async def test_streamable_http(self):
        for mode, version in (("auto", "2026-07-28"), ("legacy", "2025-11-25")):
            with self.subTest(mode=mode):
                await self.check_streamable_http(mode, version)

    async def check_streamable_http(self, mode, version):
        app = server.mcp.http_app(path="/mcp", stateless_http=True, json_response=True)

        def http_client(**kwargs):
            return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), **kwargs)

        transport = StreamableHttpTransport("http://localhost/mcp", httpx_client_factory=http_client)
        with sample_upstream() as (requests, builds, now):
            async with app.router.lifespan_context(app), Client(transport, timeout=10, mode=mode) as client:
                self.assertEqual(client.protocol_version, version)
                if mode == "legacy":
                    self.assertEqual(client.initialize_result.protocol_version, version)
                else:
                    self.assertIsNone(client.initialize_result)
                    self.assertIn(version, client.session.discover_result.supported_versions)
                await self.check_tools(client)
                now[0] += 21600
                args = {"latitude": 22.200277, "longitude": 113.538819}
                with patch.object(server, "retrieval_time", return_value="2026-12-27T07:02:03+00:00"):
                    refreshed = (await client.call_tool("find_bus_stops", args)).structured_content
                self.assertFalse(refreshed["source"]["cache"]["hit"])
                self.assertNotEqual(refreshed["source"]["retrieved_at"], RETRIEVED_AT)
            self.assertEqual(requests.call_count, 9)
            self.assertEqual(builds.call_count, 2)

    async def check_tools(self, client):
        self.assertEqual(client.server_info.name, "Macau Data MCP")
        self.assertEqual({tool.name for tool in await client.list_tools()}, {
            "how_to", "search_datasets", "get_dataset_info", "read_dataset", "find_parking",
            "find_bus_stops", "find_bus_routes", "get_bus_route_stops",
            "get_bus_live_positions", "get_bus_arrivals", "get_bus_diversions",
        })

        async def call(tool, args):
            return (await client.call_tool(tool, args)).structured_content

        guide = await call("how_to", {"tool": "read_dataset"})
        self.assertNotIn("retrieved_at", guide)
        failed = await client.call_tool("get_dataset_info", {"dataset_uuid": DATASET_ID}, raise_on_error=False)
        self.assertTrue(failed.is_error)
        for tool, args, ttl in (
            ("search_datasets", {"keyword": "停車場"}, 600),
            ("get_dataset_info", {"dataset_uuid": DATASET_ID}, 3600),
        ):
            first = await call(tool, args)
            second = await call(tool, args)
            self.assertFalse(first["cache"]["hit"])
            self.assertTrue(second["cache"]["hit"])
            self.assertEqual(second["cache"]["ttl_seconds"], ttl)
            self.assertEqual(first["retrieved_at"], second["retrieved_at"])
            self.assertNotIn("fixture-only", json.dumps(second))

        args = {"dataset_uuid": DATASET_ID, "kind": "api", "limit": 1,
                "params": {"lang": "zh-MO", "from_year": 2024}}
        first = await call("read_dataset", args)
        second = await call("read_dataset", args | {
            "offset": first["next_offset"], "params": {"from_year": 2024, "lang": "zh-MO"},
        })
        filtered = await call("read_dataset", args | {"where": {"month": 3}})
        self.assertFalse(first["cache"]["hit"])
        self.assertTrue(second["cache"]["hit"])
        self.assertTrue(filtered["cache"]["hit"])
        self.assertEqual(second["retrieved_at"], first["retrieved_at"])
        self.assertEqual([page["records"][0]["month"] for page in (first, second, filtered)], [1, 2, 3])

        different = await call("read_dataset", args | {"params": {"from_year": 2023}})
        self.assertFalse(different["cache"]["hit"])
        self.assertEqual(different["records"][0]["year"], 2023)
        retry_args = args | {"params": {"from_year": 2022}}
        failure = await client.call_tool("read_dataset", retry_args, raise_on_error=False)
        self.assertTrue(failure.is_error)
        self.assertFalse((await call("read_dataset", retry_args))["cache"]["hit"])
        self.assertTrue((await call("read_dataset", retry_args))["cache"]["hit"])

        query = {"latitude": 22.15, "longitude": 113.55}
        first = await call("find_parking", query)
        second = await call("find_parking", query | {"limit": 1})
        self.assertEqual(second["parking"][0]["updated_at"], "2026-12-27T09:00:00+08:00")
        self.assertEqual(second["parking"][0]["available_spaces_by_type"]["car"], 0)
        for policy, ttl, dataset_id, id_column in (
            ("parking_details", 86400, server.PARKING_DETAILS, "CP_ID"),
            ("parking_availability", 600, server.PARKING_AVAILABILITY, "ID"),
        ):
            self.assertFalse(first["sources"][policy]["cache"]["hit"])
            self.assertTrue(second["sources"][policy]["cache"]["hit"])
            self.assertEqual(second["sources"][policy]["cache"]["ttl_seconds"], ttl)
            self.assertEqual(second["sources"][policy]["retrieved_at"], RETRIEVED_AT)
            raw = await call("read_dataset", {"dataset_uuid": dataset_id, "kind": "api", "where": {id_column: "1"}})
            self.assertTrue(raw["cache"]["hit"])
            self.assertEqual(raw["cache"]["ttl_seconds"], 600)
            self.assertEqual(raw["retrieved_at"], first["sources"][policy]["retrieved_at"])
            self.assertEqual(raw["resource_source"], first["sources"][policy]["resource_source"])
            self.assertEqual(raw["records"][0][id_column], first["parking"][0]["parking_id"])

        guide = await call("how_to", {"tool": "find_bus_stops"})
        self.assertEqual(guide["tool"], "find_bus_stops")
        route_guide = await call("how_to", {"tool": "find_bus_routes"})
        self.assertEqual(guide["workflow_example"], route_guide["workflow_example"])
        origin_step, destination_step, route_step = route_guide["workflow_example"]["steps"]
        self.assertEqual([origin_step["tool"], destination_step["tool"], route_step["tool"]],
                         ["find_bus_stops", "find_bus_stops", "find_bus_routes"])
        self.assertEqual(route_step["arguments"]["from_stop"], origin_step["example_codes"])
        self.assertEqual(route_step["arguments"]["to_stop"], destination_step["example_codes"])
        args = {"latitude": 22.200277, "longitude": 113.538819}
        for invalid in (
            {"latitude": 91}, {"longitude": -181}, {"radius_m": 0}, {"radius_m": 10001},
            {"limit": 0}, {"limit": 21}, {"limit": 1.5}, {"limit": True},
        ):
            result = await client.call_tool("find_bus_stops", args | invalid, raise_on_error=False)
            self.assertTrue(result.is_error, invalid)
            self.assertNotIn("Bus dataset temporarily unavailable", str(result.content))
        error = await client.call_tool("find_bus_stops", args, raise_on_error=False)
        self.assertTrue(error.is_error)
        self.assertIn("Bus dataset temporarily unavailable", str(error.content))
        nearby = await call("find_bus_stops", args | {"limit": 1})
        raw = await call("read_dataset", {"dataset_uuid": server.BUS_ROUTES, "kind": "file", "resource": 1})
        self.assertTrue(raw["cache"]["hit"])
        self.assertEqual(raw["retrieved_at"], nearby["source"]["retrieved_at"])
        self.assertEqual(raw["members"][0]["name"], "poles.csv")
        self.assertEqual(nearby["radius_m"], 500)
        self.assertEqual(nearby["distance_type"], "straight_line")
        self.assertEqual(nearby["stops_within_radius"], 2)
        first_pole, = nearby["stops"]
        self.assertEqual(first_pole["code"], "M1_1")
        self.assertEqual(first_pole["routes"], ["1"])
        self.assertEqual(first_pole["alias"], "M1")
        empty = await call("find_bus_stops", args | {"radius_m": 1})
        self.assertEqual(empty["stops"], [])
        self.assertTrue(empty["source"]["cache"]["hit"])
        stops = await call("get_bus_route_stops", {"route_no": "1"})
        journey = await call("find_bus_routes", {"from_stop": first_pole["code"], "to_stop": "M2_1"})
        self.assertEqual(journey["journeys"][0]["stop_count"], 1)
        for origins, destinations in (
            (["M3_1", "m1_1", "M1_1"], "M2_1"),
            ("M1_1", ["M3_1", "M2_1"]),
            (["M3_1", "M1_1"], ["M3_1", "M2_1"]),
        ):
            combined = await call("find_bus_routes", {"from_stop": origins, "to_stop": destinations})
            self.assertEqual(combined["journeys"], journey["journeys"])
            self.assertEqual([pole["code"] for pole in combined["from_matches"]],
                             ["M1_1", "M3_1"] if isinstance(origins, list) else ["M1_1"])
            self.assertEqual([pole["code"] for pole in combined["to_matches"]],
                             ["M2_1", "M3_1"] if isinstance(destinations, list) else ["M2_1"])
        for invalid in (
            {"from_stop": []}, {"to_stop": ["M2_1"] * 21}, {"from_stop": [123]},
            {"from_stop": ["M1_1", "M999_1"]}, {"to_stop": ["終點"]},
        ):
            result = await client.call_tool(
                "find_bus_routes", {"from_stop": "M1_1", "to_stop": "M2_1"} | invalid,
                raise_on_error=False,
            )
            self.assertTrue(result.is_error, invalid)
            if "M999_1" in invalid.get("from_stop", ()):
                self.assertIn("from_stop requires full pole codes", str(result.content))
        self.assertFalse(nearby["source"]["cache"]["hit"])
        self.assertTrue(stops["source"]["cache"]["hit"])
        self.assertTrue(journey["source"]["cache"]["hit"])
        self.assertEqual(journey["source"]["cache"]["ttl_seconds"], 21600)
        self.assertEqual(journey["source"]["retrieved_at"], stops["source"]["retrieved_at"])

        live_args = {"route_no": "1", "direction": 0}
        for invalid in (2, -1, True, 0.0, "0"):
            rejected = await client.call_tool("get_bus_live_positions", live_args | {"direction": invalid},
                                              raise_on_error=False)
            self.assertTrue(rejected.is_error, invalid)
        live, = (await call("get_bus_live_positions", live_args))["directions"]
        self.assertFalse(live["source"]["cache"]["hit"])
        self.assertEqual(live["source"]["cache"]["ttl_seconds"], 30)
        self.assertEqual([row["station_code"] for row in live["stations"]], ["M1", "M2/1"])
        self.assertEqual([row["pole"]["code"] for row in live["stations"]], ["M1_1", "M2_1"])
        stop = await call("get_bus_arrivals", {"stop_code": "M2/1", "route_no": "1", "limit": 1})
        self.assertEqual(stop["stop"]["code"], "M2_1")
        arrivals, failure = stop["directions"]
        self.assertTrue(arrivals["source"]["cache"]["hit"])
        self.assertEqual(arrivals["source"]["retrieved_at"], live["source"]["retrieved_at"])
        occurrence, = arrivals["occurrences"]
        approaching, = occurrence["vehicles"]
        stopped, = occurrence["at_station_vehicles"]
        departed, = occurrence["departed_vehicles"]
        self.assertEqual([item["stops_away"] for item in (stopped, approaching, departed)], [0, 1, 0])
        self.assertEqual([item["vehicle"]["busPlate"] for item in (stopped, approaching, departed)],
                         ["AA1003", "AA1001", "AA1002"])
        self.assertEqual([item["vehicle"]["bus_type_label"] for item in (stopped, approaching, departed)],
                         ["小巴", "大巴", "中巴"])
        self.assertEqual(stopped["vehicle"]["station_state"], "reported_at_station")
        self.assertEqual(departed["vehicle"]["station_state"], "reported_departed")
        self.assertEqual(failure["status"], "upstream_error")
        reverse_args = live_args | {"direction": 1}
        reverse, = (await call("get_bus_live_positions", reverse_args))["directions"]
        self.assertEqual(reverse["status"], "no_stations")
        self.assertFalse(reverse["source"]["cache"]["hit"])
        again, = (await call("get_bus_live_positions", reverse_args))["directions"]
        self.assertTrue(again["source"]["cache"]["hit"])
        self.assertEqual(again["source"]["retrieved_at"], reverse["source"]["retrieved_at"])
        other, = (await call("get_bus_live_positions", live_args | {"route_no": "9"}))["directions"]
        self.assertEqual(other["status"], "route_not_found")
        self.assertFalse(other["source"]["cache"]["hit"])

        for invalid in ({"stop_code": "M2"}, {"stop_code": "M999_1"}, {"limit": 0}, {"limit": 11}):
            rejected = await client.call_tool("get_bus_arrivals", {"stop_code": "M2_1"} | invalid,
                                              raise_on_error=False)
            self.assertTrue(rejected.is_error, invalid)
        no_service = await call("get_bus_arrivals", {"stop_code": "M2_1", "route_no": "9"})
        self.assertEqual((no_service["routes_checked"], no_service["directions"]), ([], []))

        guide = await call("how_to", {"tool": "get_bus_diversions"})
        self.assertEqual(guide["example"]["route_no"], "26A")
        notices = await call("get_bus_diversions", {"route_no": "26a"})
        cached = await call("get_bus_diversions", {"route_no": "26A"})
        self.assertFalse(notices["source"]["cache"]["hit"])
        self.assertTrue(cached["source"]["cache"]["hit"])
        self.assertEqual(cached["source"]["cache"]["ttl_seconds"], 21600)
        self.assertEqual(cached["source"]["retrieved_at"], notices["source"]["retrieved_at"])
        notice, = cached["notices"]
        suspended, = notice["suspended_stops"]
        alternative, = notice["alternative_stops"]
        self.assertEqual(suspended["station_code"], alternative["station_code"])
        self.assertNotEqual(suspended["label"], alternative["label"])
        self.assertTrue(notice["period"].endswith("工程結束"))
        failed = await client.call_tool("get_bus_diversions", {"route_no": "2"}, raise_on_error=False)
        self.assertTrue(failed.is_error)
        retried = await call("get_bus_diversions", {"route_no": "2"})
        self.assertFalse(retried["source"]["cache"]["hit"])
        self.assertEqual(retried["notices"], [])

import json
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx2
from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport

import macau_data_mcp as server
from bus_routes import BusNetwork
from macau_cache import TTLCache


DATASET_ID = "3546225a-2a34-4645-b01e-6752aed03993"
SOURCE = "https://data.gov.mo/sample"
RETRIEVED_AT = "2026-12-27T01:02:03+00:00"


@contextmanager
def sample_upstream():
    detail = {"title": "Visitor arrivals", "info": {"openType": "0", "updateTime": "2026-12-01"},
              "apis": [{"apiId": 12, "apiName": "Arrivals"}], "appCode": "fixture-only"}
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
    now = [0]

    def resolve(dataset_id, kind, index, params, **kwargs):
        nonlocal failed_once, bus_failed_once
        if dataset_id == server.PARKING_DETAILS:
            return "api", "Details", (
                b'<CarPark><Park CP_ID="1" X_coords="22.15" Y_coords="113.55" '
                b'NameC="Example" CarParkEntryC="Street"/></CarPark>', "text/xml", SOURCE, 200,
            )
        if dataset_id == server.PARKING_AVAILABILITY:
            return "api", "Availability", (
                b'<CarPark><Park ID="1" Car_CNT="0" maintenance="0" Time="12/27/2026 9:00:00 AM"/></CarPark>',
                "text/xml", SOURCE, 200,
            )
        if dataset_id == server.BUS_ROUTES:
            if not bus_failed_once:
                bus_failed_once = True
                raise OSError("Bus dataset temporarily unavailable")
            return "file", "Routes", (b"fixture", "application/zip", SOURCE, 200)
        year = params["from_year"]
        if year == 2022 and not failed_once:
            failed_once = True
            return "api", "Arrivals", (b'{"success":false}', "application/json", SOURCE, 200)
        records = [{"year": year, "month": month} for month in range(1, 4)]
        return "api", "Arrivals", (json.dumps(records).encode(), "application/json", SOURCE, 200)

    with (
        patch.object(server, "CACHE", TTLCache(clock=lambda: now[0])),
        patch.object(server, "dataset_detail", return_value=detail),
        patch.object(server, "portal_data", side_effect=lambda path: {"httpMethod": "POST"}
                     if path == "/api/12" else []),
        patch.object(server, "resolve", side_effect=resolve) as requests,
        patch.object(server, "bus_tables", return_value=(network, {})) as builds,
        patch.object(server, "search_catalogue", return_value={"total": 0, "items": []}),
        patch.object(server, "retrieval_time", return_value=RETRIEVED_AT),
    ):
        yield requests, builds, now


def serve_stdio():
    with sample_upstream():
        server.main()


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
        })

        async def call(tool, args):
            return (await client.call_tool(tool, args)).structured_content

        guide = await call("how_to", {"tool": "read_dataset"})
        self.assertNotIn("retrieved_at", guide)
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
        for policy, ttl in (("parking_details", 86400), ("parking_availability", 600)):
            self.assertFalse(first["sources"][policy]["cache"]["hit"])
            self.assertTrue(second["sources"][policy]["cache"]["hit"])
            self.assertEqual(second["sources"][policy]["cache"]["ttl_seconds"], ttl)
            self.assertEqual(second["sources"][policy]["retrieved_at"], RETRIEVED_AT)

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

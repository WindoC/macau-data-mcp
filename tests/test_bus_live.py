import json
import unittest
from unittest.mock import patch

from bus_live import arrivals_for_pole, join_live_direction, load_bus_diversions, load_live_direction


class LiveFeedValidationTest(unittest.TestCase):
    def test_invalid_live_payloads_do_not_look_like_empty_routes(self):
        for payload in (
            b"<html>upstream error</html>",
            b'{"header":"1000","data":""}',
            b'{"header":"000","data":{"routeInfo":null}}',
            b'{"header":"000","data":{"routeInfo":[{"staCode":"M127","busInfo":[null]}]}}',
        ):
            with self.subTest(payload=payload), patch("bus_live.fetch", return_value=(payload, None, None, 200)):
                with self.assertRaises(ValueError):
                    load_live_direction("102", 0)

    def test_invalid_diversion_payloads_do_not_look_like_empty_notices(self):
        for payload in (
            b"<html>upstream error</html>",
            b'{"status":"1000","data":""}',
            b'{"status":"000","data":{"msgList":[{"time":"","suspendBusStop":[]}]}}',
            b'{"status":"000","data":{"msgList":[{"time":"Now","temporaryBusStop":[null]}]}}',
        ):
            with self.subTest(payload=payload), patch("bus_live.fetch", return_value=(payload, None, None, 200)):
                with self.assertRaises(ValueError):
                    load_bus_diversions("26A")

    def test_notice_preserves_last_bus_period_and_can_omit_alternative_stops(self):
        document = {"status": "000", "data": {"msgList": [
            {"time": "2026年12月31日<br />尾班車", "suspendBusStop": [{"suspendStop": "M127 海邊新街"}]},
        ]}}
        with patch("bus_live.fetch", return_value=(json.dumps(document).encode(), None, None, 200)):
            notice, = load_bus_diversions("26A")["notices"]
        self.assertEqual(notice["period"], "2026年12月31日\n尾班車")
        self.assertEqual(notice["alternative_stops"], [])
        self.assertEqual(notice["suspended_stops"], [{"station_code": "M127", "label": "M127 海邊新街"}])


class LiveStationMatchingTest(unittest.TestCase):
    def setUp(self):
        self.route = {"route_id": "17", "direction": "C", "display_label": "17",
                      "passenger_direction": None, "stops": [
                          {"code": "M124_1", "pole_id": 1}, {"code": "M206_2", "pole_id": 2},
                          {"code": "M124_1", "pole_id": 1},
                      ]}
        self.snapshot = {"status": "ok", "stations": [
            {"sequence": 1, "station_code": "M124", "vehicles": [{"busCode": "start", "status": "1"}]},
            {"sequence": 2, "station_code": "M206", "vehicles": [{"busCode": "middle", "status": "0"}]},
            {"sequence": 3, "station_code": "M124/1", "vehicles": []},
        ]}

    def test_bare_code_matches_route_occurrence_and_repeated_stop_stays_separate(self):
        joined = join_live_direction(self.snapshot, [self.route])
        self.assertEqual([row["pole"]["code"] for row in joined["stations"]], ["M124_1", "M206_2", "M124_1"])
        first, last = arrivals_for_pole(joined, 1, 2)["occurrences"]
        self.assertEqual((first["sequence"], last["sequence"]), (1, 3))
        self.assertEqual(first["vehicles"], [])
        self.assertEqual([row["stops_away"] for row in first["at_station_vehicles"]], [0])
        self.assertEqual([row["stops_away"] for row in last["vehicles"]], [1])
        self.assertTrue(last["is_last_stop"])

    def test_departure_from_first_occurrence_can_approach_the_next_occurrence(self):
        self.snapshot["stations"][0]["vehicles"][0]["status"] = "0"
        joined = join_live_direction(self.snapshot, [self.route])
        first, last = arrivals_for_pole(joined, 1, 2)["occurrences"]
        self.assertEqual([row["vehicle"]["busCode"] for row in first["departed_vehicles"]], ["start"])
        self.assertEqual([row["vehicle"]["busCode"] for row in last["vehicles"]], ["middle", "start"])

    def test_only_upstream_known_vehicles_count_toward_approaching_limit(self):
        self.snapshot["stations"][0]["vehicles"][0]["status"] = "0"
        self.snapshot["stations"][1]["vehicles"] = [
            {"busCode": "at-target", "status": "1"},
            {"busCode": "past-target", "status": "0"},
            {"busCode": "unknown"},
        ]
        self.snapshot["stations"][2]["vehicles"] = [{"busCode": "later", "status": "1"}]
        joined = join_live_direction(self.snapshot, [self.route])
        occurrence, = arrivals_for_pole(joined, 2, 1)["occurrences"]
        self.assertEqual([(row["vehicle"]["busCode"], row["stops_away"]) for row in occurrence["vehicles"]],
                         [("start", 1)])
        for field, code in (("at_station_vehicles", "at-target"), ("departed_vehicles", "past-target"),
                            ("unconfirmed_vehicles", "unknown")):
            self.assertEqual([row["vehicle"]["busCode"] for row in occurrence[field]], [code])

    def test_departed_bus_is_ahead_of_bus_still_at_same_upstream_stop(self):
        self.snapshot["stations"][0]["vehicles"] = [
            {"busCode": "still-at-stop", "status": "1"}, {"busCode": "left-stop", "status": "0"},
        ]
        joined = join_live_direction(self.snapshot, [self.route])
        occurrence, = arrivals_for_pole(joined, 2, 1)["occurrences"]
        self.assertEqual([(row["vehicle"]["busCode"], row["stops_away"]) for row in occurrence["vehicles"]],
                         [("left-stop", 1)])

    def test_explicit_pole_conflict_remains_unmatched(self):
        self.snapshot["stations"][1]["station_code"] = "M206/1"
        joined = join_live_direction(self.snapshot, [self.route])
        self.assertIsNone(joined["stations"][1]["pole"])
        self.assertEqual(joined["stations"][1]["station_code"], "M206/1")
        self.assertEqual(arrivals_for_pole(joined, 2, 2)["status"], "pole_not_matched")

    def test_ambiguous_route_cannot_resolve_bare_pole(self):
        other = self.route | {"route_id": "18", "stops": [
            self.route["stops"][0], {"code": "M206_1", "pole_id": 3}, self.route["stops"][2]
        ]}
        joined = join_live_direction(self.snapshot, [self.route, other])
        self.assertIsNone(joined["static_route"])
        self.assertTrue(all(row["pole"] is None for row in joined["stations"]))

    def test_one_temporary_stop_alias_preserves_unchanged_poles(self):
        route = self.route | {"stops": [
            {"code": code, "pole_id": sequence} for sequence, code in enumerate(
                ("M807_1", "TEMP_17_1", "M805_1", "M126_1", "M127_1", "M125_1"), 1)
        ]}
        snapshot = {"status": "ok", "stations": [
            {"sequence": sequence, "station_code": code, "vehicles": []}
            for sequence, code in enumerate(("M807", "L17", "M805", "M126", "M127", "M125"), 1)
        ]}
        joined = join_live_direction(snapshot, [route])
        self.assertIsNone(joined["stations"][1]["pole"])
        self.assertEqual(joined["stations"][4]["pole"]["code"], "M127_1")

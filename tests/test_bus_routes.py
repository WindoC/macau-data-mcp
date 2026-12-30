import unittest

from bus_routes import BusNetwork


def make_network(stops, services):
    poles = [{"POLE_ID": i, "SID": i, "P_NAME": name, "NAME": name,
              "P_ALIAS": f"M{i}_1", "ALIAS": f"M{i}"}
             for i, name in enumerate(stops, 1)]
    positions = [{"POLE_ID": i, "POINT_X": 20_000 + i, "POINT_Y": 19_000}
                 for i in range(1, len(stops) + 1)]
    sequence = []
    for number, route_id, direction, route_stops in services:
        name = f"{stops[route_stops[0] - 1]} <==> {stops[route_stops[-1] - 1]}"
        sequence.extend(
            {"ROUTE_NO": number, "ROUTE_ID": route_id, "DIRECTION": direction, "NAME": name,
             "SEQ": index, "POLE_ID": pole}
            for index, pole in enumerate(route_stops, 1)
        )
    return BusNetwork(reversed(sequence), poles, positions)


class BusRouteTest(unittest.TestCase):
    def setUp(self):
        stops = ("起點", "轉車站", "另一站", "第二轉車站", "終點", "轉車站")
        poles = [{"POLE_ID": i, "SID": 2 if i == 6 else i, "P_NAME": name, "NAME": name,
                  "P_ALIAS": f"M{i}_1", "ALIAS": f"M{2 if i == 6 else i}"}
                 for i, name in enumerate(stops, 1)]
        positions = [{"POLE_ID": i, "POINT_X": 20_000 + i, "POINT_Y": 19_000}
                     for i in range(1, len(stops) + 1)]
        services = [
            ("1", "101", "A", [1, None, 2]),
            ("1", "102", "B", [2, 1]),
            ("2", "201", "C", [2, 3, 4, 2]),
            ("3", "301", "A", [4, 5]),
            ("4", "401", "A", [6, 5]),
        ]
        names = {"1": "起點 <==> 轉車站", "2": "轉車站 <==> 第二轉車站", "3": "第二轉車站 <=> 終點"}
        sequence = [{"ROUTE_NO": number, "ROUTE_ID": route_id, "DIRECTION": direction, "NAME": names.get(number, ""),
                     "SEQ": str(index * 6), "POLE_ID": pole}
                    for number, route_id, direction, stops in services
                    for index, pole in enumerate(stops)]
        self.network = BusNetwork(reversed(sequence), poles, positions)

    def test_passenger_labels_change_at_the_circular_turnaround(self):
        outbound, = self.network.journeys((2,), (4,), 0, (), 5)
        inbound, = self.network.journeys((4,), (2,), 0, (), 5)
        self.assertEqual(outbound["legs"][0]["display_label"], "2 號往第二轉車站")
        self.assertEqual(inbound["legs"][0]["display_label"], "2 號往轉車站")
        self.assertEqual(inbound["legs"][0]["direction"], "C")
        reverse, = self.network.journeys((2,), (1,), 0, (), 5)
        self.assertEqual(reverse["legs"][0]["display_label"], "1 號往起點")
        self.assertEqual(reverse["legs"][0]["direction"], "B")

    def test_default_search_keeps_transfer_options_when_there_is_a_direct_route(self):
        direct = self.network.journeys((4,), (5,), 1, (), 5)
        self.assertEqual(direct[0]["legs"][0]["display_label"], "3 號往終點")
        start = self.network.match_stops("轉車站")
        options = self.network.journeys(start, (5,), 1, (), 5)
        self.assertEqual([option["transfers"] for option in options], [0, 1])
        self.assertEqual(options[0]["legs"][0]["display_label"], "4 號")
        self.assertIsNone(options[0]["legs"][0]["passenger_direction"])

    def test_route_stops_follow_numeric_sequence_and_direction(self):
        route, = self.network.route_stops("1", "A")
        self.assertEqual(route["route_id"], "101")
        self.assertEqual([stop["code"] for stop in route["stops"]], ["M1_1", "M2_1"])
        self.assertEqual(route["stops"][0]["macau_grid"], {"x": 20001, "y": 19000})
        loop, = self.network.route_stops("2", "C")
        self.assertEqual([stop["pole_id"] for stop in loop["stops"]], [2, 3, 4, 2])

    def test_transfers_only_at_the_same_pole(self):
        origins = self.network.match_stops("m1_1")
        destination = self.network.match_stops("終點")
        self.assertEqual(self.network.match_stops("轉車站"), (2, 6))
        self.assertEqual(self.network.journeys(origins, destination, 1, (), 5), [])
        journey, = self.network.journeys(origins, destination, 2, (), 5)
        self.assertEqual(journey["transfers"], 2)
        self.assertEqual(journey["stop_count"], 4)
        self.assertEqual([leg["route_no"] for leg in journey["legs"]], ["1", "2", "3"])
        self.assertEqual(journey["legs"][0]["alight"], journey["legs"][1]["board"])
        self.assertEqual(journey["legs"][1]["alight"], journey["legs"][2]["board"])
        self.assertEqual(self.network.journeys(origins, destination, 2, ("2",), 5), [])

    def test_route_endpoint_lists_require_exact_codes_and_keep_distinct_poles(self):
        self.assertEqual(self.network.match_route_endpoints("轉車站", "from_stop"), (2, 6))
        self.assertEqual(self.network.match_route_endpoints(["m6_1", " Ｍ２＿１ ", "M6_1"], "from_stop"), (2, 6))
        for term in ("M6", "轉車站", "   ", "M999_1"):
            with self.subTest(term=term), self.assertRaisesRegex(ValueError, "to_stop.*Unknown codes"):
                self.network.match_route_endpoints(["M6_1", term], "to_stop")

    def test_nearby_boarding_and_alighting_can_enable_a_direct_trip(self):
        self.assertEqual(self.network.journeys((1,), (5,), 0, (), 5), [])
        access = self.network.nearby_poles((1,), 1)
        egress = self.network.nearby_poles((5,), 1)
        self.assertEqual(access, {2: (1, 1)})
        self.assertEqual(egress, {4: (1, 5), 6: (1, 5)})
        journey, = self.network.journeys((1,), (5,), 0, (), 5, access=access, egress=egress)
        self.assertEqual(journey["transfers"], 0)
        self.assertEqual(journey["legs"][0]["board"]["code"], "M2_1")
        self.assertEqual(journey["legs"][0]["alight"]["code"], "M4_1")
        self.assertEqual(journey["access"]["straight_line_distance_m"], 1)
        self.assertEqual(journey["egress"]["straight_line_distance_m"], 1)

    def test_circular_route_does_not_wrap_past_end_of_sequence(self):
        self.assertEqual(self.network.journeys((4,), (3,), 0, (), 5), [])
        journey, = self.network.journeys((4,), (2,), 0, (), 5)
        self.assertEqual(journey["stop_count"], 1)

    def test_ambiguous_stop_query_returns_every_matching_pole(self):
        self.assertEqual(self.network.match_stops("轉"), (2, 6))

    def test_macau_stop_alias_uses_the_official_name_and_pole_codes(self):
        network = make_network(
            ("關閘總站", "轉車站", "媽閣交通樞紐", "媽閣交通樞紐", "媽閣廟站"),
            (("1", "101", "A", (1, 3)), ("25B", "251", "A", (1, 2)),
             ("61", "611", "A", (2, 3))),
        )

        self.assertEqual(network.match_stops("媽閣交通樞紐"), (3, 4))
        matches = network.match_stops("  媽閣總站  ")
        self.assertEqual(matches, (3, 4))
        self.assertEqual([network.poles[pole]["name"] for pole in matches],
                         ["媽閣交通樞紐", "媽閣交通樞紐"])
        self.assertEqual([network.poles[pole]["code"] for pole in matches], ["M3_1", "M4_1"])

    def test_alias_destination_preserves_direct_and_same_pole_transfer_journeys(self):
        network = make_network(
            ("關閘總站", "轉車站", "媽閣交通樞紐", "媽閣交通樞紐", "媽閣廟站"),
            (("1", "101", "A", (1, 3)), ("25B", "251", "A", (1, 2)),
             ("61", "611", "A", (2, 3))),
        )

        origins = network.match_stops("關閘總站")
        destinations = network.match_stops("媽閣總站")
        direct, transfer = network.journeys(origins, destinations, 1, (), 5)

        self.assertEqual(direct["transfers"], 0)
        self.assertEqual(direct["legs"][0]["route_no"], "1")
        self.assertEqual(transfer["transfers"], 1)
        self.assertEqual([leg["route_no"] for leg in transfer["legs"]], ["25B", "61"])
        self.assertEqual(transfer["legs"][0]["alight"], transfer["legs"][1]["board"])

    def test_unknown_stop_returns_ranked_candidates_without_selecting_one(self):
        network = make_network(
            ("關閘總站", "媽閣交通樞紐", "媽閣交通樞紐", "媽閣廟站"),
            (("1", "101", "A", (1, 2)),),
        )

        self.assertEqual(network.match_stops("媽閣總"), ())
        candidates = network.suggest_stops("媽閣總")
        self.assertEqual(candidates[0], {
            "name": "媽閣交通樞紐",
            "pole_ids": [2, 3],
            "pole_codes": ["M2_1", "M3_1"],
        })
        self.assertEqual(network.suggest_stops("媽閣交通紐")[0]["name"], "媽閣交通樞紐")
        self.assertEqual(network.match_stops("不存在嘅站"), ())
        self.assertEqual(network.suggest_stops("不存在嘅站"), [])

    def test_official_stop_name_takes_precedence_over_curated_alias(self):
        network = make_network(("媽閣總站", "媽閣交通樞紐"), (("1", "101", "A", (1,)),))

        self.assertEqual(network.match_stops("媽閣總站"), (1,))

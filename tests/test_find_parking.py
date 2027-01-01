import unittest
from unittest.mock import patch

from fastmcp.exceptions import ToolError

from dataset_records import read_records
from macau_data_mcp import nearby_parking, parking_feed, parking_origin


class FindParkingTest(unittest.TestCase):
    def test_parking_feed_joins_records_beyond_first_output_page(self):
        archive = (
            '<CarPark>'
            f'<Park CP_ID="1" Remarks="{"a" * 55_000}"/>'
            f'<Park CP_ID="2" Remarks="{"b" * 55_000}"/>'
            '</CarPark>'
        ).encode()
        page = read_records(archive, "text/xml", offset=0, limit=200, where=None)
        self.assertEqual(page["next_offset"], 1)

        with (
            patch("macau_data_mcp.dataset_detail", return_value={"info": {}}),
            patch("macau_data_mcp.resolve") as resolve,
        ):
            resolve.side_effect = lambda *args, validate, **kwargs: (
                "api", "title", (validate(archive), "text/xml", "https://data.gov.mo/sample", 200),
            )
            (payload, _, _, _), records = parking_feed("dataset", "CP_ID")

        self.assertEqual(payload, archive)
        self.assertEqual(list(records), ["1", "2"])
        self.assertEqual(resolve.call_args.args, ("dataset", "api", 0, {}))

    def test_rank_nearby_parking_even_when_no_vacancies_are_reported(self):
        origin = parking_origin(None, 22.15, 113.55)
        detail = {"NameC": "Car park", "X_coords": "22.15", "Y_coords": "113.55",
                  "CarParkEntryC": "Street", "Lcar_price_C": "MOP 4"}
        details = {
            "far": detail | {"X_coords": "22.151"},
            "close": detail,
            "blank": detail,
            "full": detail,
            "paused": detail,
            "outside": detail | {"X_coords": "22.2"},
            "heavy": detail | {"Lcar_price_C": "-"},
            "no_entrance": detail | {"CarParkEntryC": " "},
            "motorcycle_only": detail | {"Lcar_price_C": "-"},
        }
        live = {"Car_CNT": "4", "maintenance": "0", "Time": "12/26/2026 11:38:01 AM"}
        availability = dict.fromkeys((*details, "unmatched"), live)
        availability["blank"] = live | {"Car_CNT": ""}
        availability["full"] = live | {"Car_CNT": "0"}
        availability["paused"] = live | {"maintenance": "1"}
        availability["motorcycle_only"] = live | {
            "Car_CNT": "", "MB_CNT": "47", "ELC_CNT": "0", "OT_A_CNT": "5", "DC_CNT": "-",
        }

        result = nearby_parking(origin, details, availability, 2000, "light_car")

        self.assertEqual([row["parking_id"] for row in result], ["close", "full", "far"])
        self.assertEqual([row["distance_m"] for row in result], [0, 0, 111])
        self.assertEqual(result[0]["updated_at"], "2026-12-26T11:38:01+08:00")
        self.assertEqual(result[1]["available_spaces"], 0)
        self.assertEqual(result[1]["availability_status"], "no_reported_vacancies")

        all_types = nearby_parking(origin, details, availability, 2000, "any")
        self.assertEqual([row["parking_id"] for row in all_types],
                         ["blank", "close", "full", "heavy", "motorcycle_only", "paused", "far"])
        self.assertEqual([row["availability_status"] for row in all_types],
                         ["unknown", "available", "no_reported_vacancies", "available",
                          "available", "suspended", "available"])
        self.assertIsNone(all_types[0]["available_spaces"])
        self.assertTrue(all(value is None for value in all_types[5]["available_spaces_by_type"].values()))

        motorcycles = nearby_parking(origin, details, availability, 2000, "motorcycle")
        self.assertEqual([row["parking_id"] for row in motorcycles], ["motorcycle_only"])
        self.assertEqual(motorcycles[0]["available_spaces"], 47)
        self.assertEqual(motorcycles[0]["available_spaces_by_type"], {
            "car": None, "motorcycle": 47, "electric_car": 0, "electric_motorcycle": 5, "accessible": None,
        })

    def test_place_resolution_requires_unambiguous_input(self):
        self.assertEqual(parking_origin("  Rua  do Cunha ", None, None)["name"], "官也街")
        self.assertEqual(parking_origin("凼仔客运码头", None, None)["name"], "氹仔客運碼頭")
        with self.assertRaisesRegex(ToolError, "verified latitude and longitude"):
            parking_origin("澳門", None, None)
        with self.assertRaisesRegex(ToolError, "either"):
            parking_origin("官也街", 22.15, 113.55)

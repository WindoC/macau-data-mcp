import io
import json
import unittest
from zipfile import ZipFile

from openpyxl import Workbook
from shapefile import Writer

from dataset_records import read_records


class DatasetRecordsTest(unittest.TestCase):
    def test_parking_attributes_keep_empty_and_zero_distinct(self):
        payload = b'<CarPark><Car_park_info ID="1" Car_CNT="0"/><Car_park_info ID="2" Car_CNT=""/></CarPark>'
        first = read_records(payload, "text/xml", offset=0, limit=1, where={})
        second = read_records(payload, "text/xml", offset=first["next_offset"], limit=1, where={})
        self.assertEqual(first["records"], [{"ID": "1", "Car_CNT": "0"}])
        self.assertEqual(second["records"], [{"ID": "2", "Car_CNT": ""}])
        self.assertIsNone(second["next_offset"])

    def test_json_gateway_wrapper_preserves_statistics_metadata(self):
        response = {"success": True, "value": {"unit": "千人", "periodType": "季度",
                    "values": [{"periodString": "2026年第3季", "value": "688"}]}}
        payload = json.dumps({"errCode": 0, "data": json.dumps(json.dumps(response))}).encode()
        result = read_records(payload, "application/json", offset=0, limit=1, where={})
        self.assertEqual(result["series"], {"unit": "千人", "periodType": "季度"})
        self.assertEqual(result["records"], response["value"]["values"])

    def test_signature_recognizes_workbook_despite_catalogue_csv_label(self):
        workbook = Workbook()
        workbook.active.append(["編號", "名稱"])
        workbook.active.append([1, "第一"])
        workbook.active.append([2, "第二"])
        data = io.BytesIO()
        workbook.save(data)
        workbook.close()
        result = read_records(data.getvalue(), "application/octet-stream", offset=0, limit=1,
                              where={"編號": "2"}, suffix="csv")
        self.assertEqual(result["format"], "xlsx")
        self.assertEqual(result["records"], [{"編號": 2, "名稱": "第二"}])
        self.assertIsNone(result["next_offset"])

    def test_xlsx_ignores_leading_blank_and_whitespace_rows(self):
        workbook = Workbook()
        workbook.active.append([None, None])
        workbook.active.append([" ", "\t"])
        workbook.active.append(["year", "amount"])
        workbook.active.append([2026, 450])
        workbook.active.append([2027, 0])
        data = io.BytesIO()
        workbook.save(data)
        workbook.close()
        result = read_records(data.getvalue(), "application/octet-stream", offset=0, limit=1,
                              where={"year": 2026})
        self.assertEqual(result["records"], [{"year": 2026, "amount": 450}])
        self.assertIsNone(result["next_offset"])

    def test_zip_member_listing_and_dbf_stop_names(self):
        dbf = io.BytesIO()
        with Writer(dbf=dbf, encoding="utf-8") as writer:
            writer.field("POLE_ID", "N", 8)
            writer.field("P_NAME", "C", 40)
            writer.record(735, "關閘總站")
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("first/BUS_POLE.dbf", dbf.getvalue())
            archive.writestr("first/BUS_POLE.cpg", "65001")
            archive.writestr("second/BUS_POLE.dbf", dbf.getvalue())
            archive.writestr("notes.txt", "documentation")
        payload = data.getvalue()
        result = read_records(payload, "application/zip", offset=0, limit=1, where={})
        self.assertEqual([member["name"] for member in result["members"]], ["first/BUS_POLE.dbf"])
        self.assertEqual(result["next_offset"], 1)
        with self.assertRaisesRegex(ValueError, "full path"):
            read_records(payload, "application/zip", offset=0, limit=1, where={}, archive_member="BUS_POLE.dbf")
        result = read_records(payload, "application/zip", offset=0, limit=1, where={"POLE_ID": "735"},
                              archive_member="first/BUS_POLE.dbf")
        self.assertEqual(result["records"], [{"POLE_ID": 735, "P_NAME": "關閘總站"}])

    def test_csv_and_application_errors(self):
        result = read_records(b"id,name\n1,first\n2,second\n", "text/csv", offset=1, limit=1, where={})
        self.assertEqual(result["records"], [{"id": "2", "name": "second"}])
        with self.assertRaisesRegex(ValueError, "unsuccessful"):
            read_records(b'{"errCode":1,"data":[]}', "application/json", offset=0, limit=1, where={})

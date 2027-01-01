import unittest
from io import BytesIO
from math import nextafter
from unittest.mock import patch
from zipfile import ZipFile

import shapefile

from bus_routes import WGS84, BusNetwork, bus_tables
from dataset_records import archive_table


ORIGIN = (22.200277, 113.538819)
# WebServices BUS_STOP rows from ExportShapeFile20261211.
REFERENCE = (
    (85, "M124_1", "白鴿巢總站", 19995.7, 18682.4, 125),
    (143, "M201_1", "白鴿巢前地", 19999.9, 18670.5, 137),
    (87, "M127_1", "海邊新街", 19795.0, 18833.0, 145),
    (837, "M129_1", "沙梨頭街市", 19803.8, 18898.8, 169),
    (142, "M200_1", "沙欄仔", 19789.4, 18627.5, 217),
    (562, "M112_1", "沙梨頭/華寶工業大廈", 19916.7, 19050.4, 260),
    (89, "M131_1", "十月初五街", 19827.2, 18532.9, 279),
)
PRJ = (
    'PROJCS["Macau_Grid",GEOGCS["GCS_Macau",DATUM["D_Macau",'
    'SPHEROID["International_1924",6378388.0,297.0]],PRIMEM["Greenwich",0.0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
    'PARAMETER["False_Easting",20000.0],PARAMETER["False_Northing",20000.0],'
    'PARAMETER["Central_Meridian",113.5364694],PARAMETER["Scale_Factor",1.0],'
    'PARAMETER["Latitude_Of_Origin",22.21239722],UNIT["Meter",1.0]]'
)


def pole(pole_id, code, name):
    return {"POLE_ID": pole_id, "P_ALIAS": code, "P_NAME": name,
            "SID": pole_id, "ALIAS": code.split("_")[0]}


def position(pole_id, x, y):
    return {"POLE_ID": pole_id, "POINT_X": x, "POINT_Y": y}


def route(*pole_ids):
    return [{"POLE_ID": pole_id, "SEQ": seq, "ROUTE_NO": "17",
             "ROUTE_ID": 17, "DIRECTION": "C", "NAME": "17"}
            for seq, pole_id in enumerate(pole_ids)]


class BusStopTest(unittest.TestCase):
    def test_reference_order_and_distances(self):
        poles = [pole(pole_id, code, name) for pole_id, code, name, *_ in REFERENCE]
        positions = [position(pole_id, x, y) for pole_id, _, _, x, y, _ in REFERENCE]
        network = BusNetwork(route(85, 143, 85), poles, reversed(positions))
        stops, total = network.nearby_stops(*ORIGIN, 300, 10)
        self.assertEqual(total, 7)
        self.assertEqual([stop["code"] for stop in stops], [row[1] for row in REFERENCE])
        for stop, expected in zip(stops, REFERENCE):
            self.assertAlmostEqual(stop["distance_m"], expected[-1], delta=0.6)
        self.assertAlmostEqual(stops[0]["latitude"], 22.199301, places=6)
        self.assertAlmostEqual(stops[0]["longitude"], 113.539424, places=6)
        self.assertEqual([stop["routes"] for stop in stops[:3]], [["17"], ["17"], []])

    def test_boundary_ties_limit_and_missing_coordinates(self):
        poles = [pole(2, "M1_2", "同名"), pole(1, "M1_1", "同名"), pole(3, "M1_3", "同名")]
        point = position(1, 19995.7, 18682.4)
        network = BusNetwork([], poles, [point, point, position(2, 19995.7, 18682.4), position(3, None, 18682.4)])
        lon, lat = network.gps_positions[1]
        _, _, radius = WGS84.inv(ORIGIN[1], ORIGIN[0], lon, lat)
        self.assertEqual(network.nearby_stops(*ORIGIN, nextafter(radius, 0), 10), ([], 0))
        stops, total = network.nearby_stops(*ORIGIN, radius, 10)
        self.assertEqual([stop["code"] for stop in stops], ["M1_1", "M1_2"])
        self.assertEqual(total, 2)
        self.assertEqual(network.nearby_stops(*ORIGIN, radius, 1), (stops[:1], total))
        with self.assertRaisesRegex(ValueError, "no usable stop coordinates"):
            BusNetwork([], poles, []).nearby_stops(*ORIGIN, 300, 10)

    def test_zip_geometry_fallback_and_projection(self):
        web_dbf = BytesIO()
        with shapefile.Writer(dbf=web_dbf) as writer:
            writer.field("POLE_ID", "N")
            writer.field("POINT_X", "N", decimal=1)
            writer.field("POINT_Y", "N", decimal=1)
            writer.record(1, 19995.7, 18682.4)
        pole_shp, pole_dbf = BytesIO(), BytesIO()
        with shapefile.Writer(shp=pole_shp, dbf=pole_dbf, shapeType=shapefile.POINT) as writer:
            for name, kind in (("POLE_ID", "N"), ("SID", "N"), ("P_ALIAS", "C"), ("ALIAS", "C"), ("P_NAME", "C")):
                writer.field(name, kind)
            # Pole 1 has a WebServices coordinate, pole 2 needs geometry, pole 3 has neither.
            writer.point(22000, 22000)
            writer.record(1, 1, "M1_1", "M1", "起點")
            writer.point(19999.9, 18670.5)
            writer.record(2, 2, "M2_1", "M2", "終點")
            writer.null()
            writer.record(3, 3, "M3_1", "M3", "缺座標")

        def zip_data(projection, *, legacy=True, duplicate=False, geometry=True):
            with BytesIO() as data:
                with ZipFile(data, "w") as archive:
                    prefix = "" if legacy else "ExportShapeFile20270101/"
                    archive.writestr(f"{prefix}BUS_ROUTE_SEQ.xls", b"")
                    archive.writestr(f"{prefix}BUS_POLE.dbf", pole_dbf.getvalue())
                    if geometry:
                        shape = f"{prefix}Bus_Pole.SHP" if prefix else "BUS_POLE.shp"
                        archive.writestr(shape, pole_shp.getvalue())
                        archive.writestr(f"{prefix}BUS_POLE.prj", projection)
                        if duplicate:
                            archive.writestr(f"{prefix}BUS_POLE.shp", pole_shp.getvalue())
                    if legacy:
                        archive.writestr("ExportShapeFile4WebServices/BUS_STOP.dbf", web_dbf.getvalue())
                        archive.writestr("ExportShapeFile4WebServices/BUS_STOP.prj", PRJ)
                return data.getvalue()

        sequence = route(1, 2)

        def read_table(data, member, *args):
            if member and member.endswith("BUS_ROUTE_SEQ.xls"):
                return {"archive_member": member, "records": sequence}
            return archive_table(data, member, *args)

        with patch("bus_routes.archive_table", side_effect=read_table):
            network, members = bus_tables(zip_data(PRJ))
            stops, total = network.nearby_stops(*ORIGIN, 300, 10)
            self.assertEqual(total, 2)
            self.assertEqual([stop["code"] for stop in stops], ["M1_1", "M2_1"])
            self.assertEqual(stops[1]["routes"], ["17"])
            self.assertEqual(members["fallback_geometry"], "BUS_POLE.shp")
            self.assertEqual(network.poles[1]["macau_grid"], {"x": 19995.7, "y": 18682.4})
            self.assertEqual(network.poles[2]["macau_grid"], {"x": 19999.9, "y": 18670.5})
            self.assertIn(2, network.nearby_poles([1], 15))
            self.assertNotIn("macau_grid", network.poles[3])
            with self.assertRaisesRegex(ValueError, "Unexpected Macau Grid parameters"):
                bus_tables(zip_data(PRJ.replace("113.5364694", "114.5364694")))

            network, members = bus_tables(zip_data(PRJ, legacy=False))
            stops, total = network.nearby_stops(*ORIGIN, 300, 10)
            self.assertEqual(total, 1)
            self.assertEqual([stop["code"] for stop in stops], ["M2_1"])
            self.assertEqual(members["stop_coordinates"], "ExportShapeFile20270101/Bus_Pole.SHP")
            self.assertEqual(members["stop_projection"], "ExportShapeFile20270101/BUS_POLE.prj")
            self.assertEqual(network.poles[1]["macau_grid"], {"x": 22000, "y": 22000})
            self.assertIn(2, network.nearby_poles([1], 4000))
            self.assertEqual([p["code"] for p in network.route_stops("17", None)[0]["stops"]], ["M1_1", "M2_1"])

            with self.assertRaisesRegex(ValueError, "Expected BUS_POLE.shp"):
                bus_tables(zip_data(PRJ, legacy=False, geometry=False))
            with self.assertRaisesRegex(ValueError, "Ambiguous bus archive member"):
                bus_tables(zip_data(PRJ, legacy=False, duplicate=True))
            sequence.append(route(3)[0])
            with self.assertRaisesRegex(ValueError, "no usable coordinates for 1 route poles"):
                bus_tables(zip_data(PRJ, legacy=False))

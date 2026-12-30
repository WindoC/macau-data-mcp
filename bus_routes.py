"""Build a stop-level bus network from a single DSAT route ZIP."""

import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from io import BytesIO
from math import hypot, isclose, isfinite
from pathlib import PurePosixPath
from unicodedata import normalize
from zipfile import ZipFile

import shapefile
from pyproj import CRS, Geod, Transformer
from pyproj.exceptions import ProjError

from dataset_records import MAX_MEMBER_BYTES, archive_table


MACAU_GRID = CRS.from_epsg(8433)
GRID_TO_WGS84 = Transformer.from_crs(MACAU_GRID, 4326, always_xy=True, allow_ballpark=False)
WGS84 = Geod(ellps="WGS84")


@dataclass(frozen=True)
class Route:
    number: str
    route_id: str
    direction: str
    name: str
    poles: tuple[int, ...]


def normalized(value):
    return " ".join(normalize("NFKC", value).casefold().split())


# Common passenger queries mapped to exact Chinese P_NAME values in BUS_POLE.dbf.
# These are used only when the archive itself has no exact official name or code match.
STOP_NAME_ALIASES = {
    "媽閣總站": "媽閣交通樞紐",
}
_NORMALIZED_STOP_ALIASES = {
    normalized(alias): normalized(canonical) for alias, canonical in STOP_NAME_ALIASES.items()
}
_STOP_ALIASES_BY_CANONICAL = {
    canonical: tuple(alias for alias, target in _NORMALIZED_STOP_ALIASES.items() if target == canonical)
    for canonical in set(_NORMALIZED_STOP_ALIASES.values())
}
_CANDIDATE_MIN_SCORE = 0.5


def grid_positions(rows):
    points = {}
    for row in rows:
        if not row.get("POLE_ID") or row.get("POINT_X") in (None, "") or row.get("POINT_Y") in (None, ""):
            continue
        pole_id = int(row["POLE_ID"])
        x, y = float(row["POINT_X"]), float(row["POINT_Y"])
        if isfinite(x) and isfinite(y):
            if points.setdefault(pole_id, (x, y)) != (x, y):
                raise ValueError(f"Conflicting Macau Grid coordinates for bus pole {pole_id}")
    return points


def check_grid_projection(archive, member):
    if member not in archive.namelist() or archive.getinfo(member).file_size > 4096:
        raise ValueError(f"Missing or invalid projection for {PurePosixPath(member).stem}")
    try:
        crs = CRS.from_wkt(archive.read(member).decode("utf-8-sig").strip())
    except ProjError as error:
        raise ValueError(f"Cannot read bus stop projection {member}") from error
    operation = crs.coordinate_operation
    expected = MACAU_GRID.coordinate_operation
    # DSAT uses ESRI's D_Macau name and rounds the grid origin in its WKT.
    if (not crs.is_projected or crs.datum.name not in {"D_Macau", MACAU_GRID.datum.name}
            or crs.ellipsoid != MACAU_GRID.ellipsoid or crs.prime_meridian != MACAU_GRID.prime_meridian
            or {axis.direction: axis.unit_conversion_factor for axis in crs.axis_info} != {"east": 1, "north": 1}
            or operation.method_name != expected.method_name):
        raise ValueError(f"Unexpected Macau Grid projection in {member}")
    params = {param.name: param.value * param.unit_conversion_factor for param in operation.params}
    if len(params) != len(expected.params) or any(
        not isclose(params.get(param.name, float("nan")), param.value * param.unit_conversion_factor,
                    rel_tol=0, abs_tol=1e-9)
        for param in expected.params
    ):
        raise ValueError(f"Unexpected Macau Grid parameters in {member}")


def pole_geometry(archive, dbf, encoding, missing):
    shape = str(PurePosixPath(dbf).with_suffix(".shp"))
    if shape not in archive.namelist():
        return {}, {}
    if archive.getinfo(shape).file_size > MAX_MEMBER_BYTES:
        raise ValueError("BUS_POLE geometry exceeds the 32 MiB archive member limit")
    projection = str(PurePosixPath(dbf).with_suffix(".prj"))
    check_grid_projection(archive, projection)
    try:
        with shapefile.Reader(shp=BytesIO(archive.read(shape)), dbf=BytesIO(archive.read(dbf)),
                              encoding=encoding) as reader:
            if reader.shapeType not in (shapefile.POINT, shapefile.POINTM, shapefile.POINTZ):
                raise ValueError("Expected point geometry for BUS_POLE")
            points = grid_positions(
                {"POLE_ID": entry.record["POLE_ID"], "POINT_X": entry.shape.points[0][0],
                 "POINT_Y": entry.shape.points[0][1]}
                for entry in reader.iterShapeRecords()
                if entry.shape.points and entry.record["POLE_ID"] in missing
            )
    except shapefile.ShapefileException as error:
        raise ValueError("Could not read BUS_POLE geometry") from error
    return points, {"fallback_geometry": shape, "fallback_projection": projection}


def bus_tables(data):
    sequence = archive_table(data, "BUS_ROUTE_SEQ.xls", None, None, 0, None)
    poles = archive_table(data, "BUS_POLE.dbf", None, None, 0, None)
    listing = archive_table(data, None, None, None, 0, None)
    matches = [
        entry["name"] for entry in listing["members"]
        if PurePosixPath(entry["name"]).name.casefold() == "bus_stop.dbf"
        and "exportshapefile4webservices" in PurePosixPath(entry["name"]).parent.name.casefold()
    ]
    if len(matches) != 1:
        raise ValueError("Expected one WebServices BUS_STOP.dbf in the bus route archive")
    positions = archive_table(data, matches[0], None, None, 0, None)
    projection = str(PurePosixPath(matches[0]).with_suffix(".prj"))
    members = {"route_sequence": sequence["archive_member"], "stop_names": poles["archive_member"],
               "stop_coordinates": positions["archive_member"], "stop_projection": projection}
    with ZipFile(BytesIO(data)) as archive:
        check_grid_projection(archive, projection)
        network = BusNetwork(sequence["records"], poles["records"], positions["records"])
        missing = network.poles.keys() - network.gps_positions.keys()
        if missing:
            fallback, fallback_members = pole_geometry(archive, poles["archive_member"], poles["encoding"], missing)
            network.add_gps_positions(fallback)
            members.update(fallback_members)
    return network, members


class BusNetwork:
    def __init__(self, sequence, poles, positions):
        self.poles = {}
        self.stop_aliases = defaultdict(set)
        self.stop_names = {}
        self.alias_by_pole = {}
        for row in poles:
            pole_id = int(row["POLE_ID"])
            self.poles[pole_id] = {"pole_id": pole_id, "stop_id": int(row["SID"]),
                                   "code": row["P_ALIAS"], "name": row["P_NAME"]}
            self.alias_by_pole[pole_id] = row["ALIAS"]
            names = tuple(normalized(row[key]) for key in
                          ("P_NAME", "P_NAME_POR", "P_NAME_EN", "NAME", "NAME_POR", "NAME_EN") if row.get(key))
            self.stop_names[pole_id] = names
            for alias in (*names, normalized(row["P_ALIAS"]), normalized(row["ALIAS"])):
                if alias:
                    self.stop_aliases[alias].add(pole_id)

        points = grid_positions(row for row in positions
                                if row.get("POLE_ID") and int(row["POLE_ID"]) in self.poles)
        for pole_id, (x, y) in points.items():
            self.poles[pole_id]["macau_grid"] = {"x": x, "y": y}
        self.gps_positions = {}
        self.add_gps_positions(points)

        services = defaultdict(list)
        for row in sequence:
            if row.get("POLE_ID"):
                services[(str(row["ROUTE_ID"]), str(row["DIRECTION"]))].append(row)
        self.routes = []
        self.boardings = defaultdict(list)
        self.route_numbers = defaultdict(set)
        for (route_id, direction), rows in sorted(services.items()):
            ordered = sorted(rows, key=lambda row: int(row["SEQ"]))
            number = str(ordered[0]["ROUTE_NO"])
            pole_ids = tuple(int(row["POLE_ID"]) for row in ordered)
            if any(pole_id not in self.poles for pole_id in pole_ids):
                raise ValueError(f"Bus route {route_id}/{direction} references an unknown pole")
            route_index = len(self.routes)
            self.routes.append(Route(number, route_id, direction, ordered[0]["NAME"], pole_ids))
            for pole_id in pole_ids:
                self.route_numbers[pole_id].add(number)
            for stop_index, pole_id in enumerate(pole_ids[:-1]):
                self.boardings[pole_id].append((route_index, stop_index))

    def add_gps_positions(self, points):
        for pole_id, (x, y) in points.items():
            lon, lat = GRID_TO_WGS84.transform(x, y)
            if -180 <= lon <= 180 and -90 <= lat <= 90:
                self.gps_positions[pole_id] = (lon, lat)

    def nearby_stops(self, latitude, longitude, radius_m, limit):
        if not self.gps_positions:
            raise ValueError("Official bus data has no usable stop coordinates")
        matches = []
        for pole_id, (lon, lat) in self.gps_positions.items():
            _, _, distance = WGS84.inv(longitude, latitude, lon, lat)
            if distance <= radius_m:
                matches.append((distance, pole_id, lon, lat))
        matches.sort()
        stops = [
            {**self.poles[pole_id], "alias": self.alias_by_pole[pole_id],
             "latitude": lat, "longitude": lon, "distance_m": round(distance, 2),
             "routes": sorted(self.route_numbers.get(pole_id, ()))}
            for distance, pole_id, lon, lat in matches[:limit]
        ]
        return stops, len(matches)

    def match_stops(self, query):
        term = normalized(query)
        if not term:
            raise ValueError("Enter a stop name or pole code")
        matches = self.stop_aliases.get(term)
        if not matches:
            canonical = _NORMALIZED_STOP_ALIASES.get(term)
            if canonical:
                matches = self.stop_aliases.get(canonical)
        if not matches:
            matches = {pole for pole, names in self.stop_names.items()
                       if any(part.strip().startswith(term) for name in names for part in name.split("/"))}
        if len(matches) > 30:
            raise ValueError("Stop search matches more than 30 poles. Provide a more specific name or pole code.")
        return tuple(sorted(matches))

    def suggest_stops(self, query, limit=5):
        term = normalized(query)
        if not term or limit <= 0:
            return []

        groups = {}
        for pole_id, pole in self.poles.items():
            canonical_name = pole["name"]
            terms = set()
            for value in (*self.stop_names[pole_id], pole["code"]):
                if not value:
                    continue
                terms.add(value)
                terms.update(part.strip() for part in value.split("/") if part.strip())
            terms.update(_STOP_ALIASES_BY_CANONICAL.get(normalized(canonical_name), ()))
            score = max((_stop_similarity(term, value) for value in terms), default=0)
            if score < _CANDIDATE_MIN_SCORE:
                continue
            group = groups.setdefault(canonical_name, {"name": canonical_name, "score": score, "poles": {}})
            group["score"] = max(group["score"], score)
            group["poles"][pole_id] = pole["code"]

        candidates = []
        for group in sorted(groups.values(), key=lambda item: (-item["score"], normalized(item["name"])))[:limit]:
            poles = sorted(group["poles"].items())
            candidates.append({
                "name": group["name"],
                "pole_ids": [pole_id for pole_id, _ in poles],
                "pole_codes": [code for _, code in poles],
            })
        return candidates

    def match_route_endpoints(self, query, parameter):
        if isinstance(query, str):
            return self.match_stops(query)
        matches = set()
        unknown = []
        for code in query:
            term = normalized(code)
            poles = {pole for pole in self.stop_aliases.get(term, ())
                     if normalized(self.poles[pole]["code"]) == term}
            if poles:
                matches.update(poles)
            else:
                unknown.append(repr(code))
        if unknown:
            raise ValueError(f"{parameter} requires full pole codes. Unknown codes: {', '.join(unknown)}")
        if len(matches) > 30:
            raise ValueError(f"{parameter} matches more than 30 poles. Provide fewer pole codes.")
        return tuple(sorted(matches))

    def nearby_poles(self, anchors, radius_m):
        nearby = {}
        if not radius_m:
            return nearby
        for anchor in anchors:
            origin = self.poles[anchor].get("macau_grid")
            if origin is None:
                continue
            for pole_id, pole in self.poles.items():
                point = pole.get("macau_grid")
                if point is None or pole_id in anchors:
                    continue
                distance = hypot(point["x"] - origin["x"], point["y"] - origin["y"])
                candidate = (distance, anchor)
                if distance <= radius_m and (pole_id not in nearby or candidate < nearby[pole_id]):
                    nearby[pole_id] = candidate
        return nearby

    def route_stops(self, number, direction):
        return [
            {**self.passenger_fields(route, 0),
             "route_no": route.number, "route_id": route.route_id, "direction": route.direction,
             "route_name": route.name, "stops": [self.poles[pole] for pole in route.poles]}
            for route in self.routes
            if normalized(route.number) == normalized(number)
            and (direction is None or route.direction == direction)
        ]

    def passenger_fields(self, route, board_index):
        endpoints = re.split(r"\s*<=+>\s*", route.name.strip(), maxsplit=1)
        destination = None
        basis = None
        if len(endpoints) == 2 and all(endpoints):
            origin_name, outbound_name = endpoints
            if route.direction in ("A", "B"):
                destination = outbound_name if route.direction == "A" else origin_name
                basis = "route_endpoints"
            elif route.direction == "C":
                target = normalized(outbound_name)
                stations = [
                    tuple(part.strip() for part in normalized(self.poles[pole]["name"]).split("/"))
                    for pole in route.poles
                ]
                turns = [index for index, names in enumerate(stations) if target in names]
                if not turns:
                    turns = [index for index, names in enumerate(stations)
                             if any(name.startswith(target) for name in names)]
                if len(turns) == 1 and 0 < turns[0] < len(stations) - 1:
                    destination = outbound_name if board_index < turns[0] else origin_name
                    basis = "route_endpoints_and_stop_order"
        label = f"{route.number} 號"
        if destination:
            label += f"往{destination}"
        return {"display_label": label, "passenger_direction": destination, "direction_basis": basis}

    def journeys(self, origins, destinations, max_transfers, excluded, limit, *, access=None, egress=None):
        access = {**{pole: (0, pole) for pole in origins}, **(access or {})}
        egress = {**{pole: (0, pole) for pole in destinations}, **(egress or {})}
        excluded = {normalized(number) for number in excluded}
        # Arrival states hold the best path to a pole through the last service number.
        frontier = {(pole, ""): (distance, 0, ()) for pole, (distance, _) in access.items()}
        visited = set(frontier)
        journeys = []
        for transfers in range(max_transfers + 1):
            arrivals = {}
            completed = {}
            for (pole, previous_number), (access_distance, stop_count, path) in frontier.items():
                for route_index, start in self.boardings[pole]:
                    route = self.routes[route_index]
                    if normalized(route.number) in excluded or route.number == previous_number:
                        continue
                    for end in range(start + 1, len(route.poles)):
                        alight = route.poles[end]
                        if alight == pole:
                            continue
                        state = (alight, route.number)
                        candidate = (access_distance, stop_count + end - start, (*path, (route_index, start, end)))
                        if alight in egress:
                            # Keep one best boarding and transfer choice for each sequence of services.
                            key = tuple(leg[0] for leg in candidate[2])
                            rank = (access_distance + egress[alight][0], *candidate[1:])
                            if key not in completed or rank < completed[key]:
                                completed[key] = rank
                        elif transfers < max_transfers and alight not in access and state not in visited:
                            if state not in arrivals or candidate < arrivals[state]:
                                arrivals[state] = candidate
            for _, stop_count, path in sorted(completed.values())[:limit - len(journeys)]:
                legs = []
                for route_index, start, end in path:
                    route = self.routes[route_index]
                    legs.append({**self.passenger_fields(route, start),
                                 "route_no": route.number, "route_id": route.route_id,
                                 "direction": route.direction, "route_name": route.name,
                                 "board": self.poles[route.poles[start]], "alight": self.poles[route.poles[end]],
                                 "stop_count": end - start})
                access_distance, origin = access[legs[0]["board"]["pole_id"]]
                egress_distance, destination = egress[legs[-1]["alight"]["pole_id"]]
                journeys.append({"transfers": transfers, "stop_count": stop_count, "legs": legs,
                                 "access": {"reference_stop": self.poles[origin],
                                            "straight_line_distance_m": round(access_distance)},
                                 "egress": {"reference_stop": self.poles[destination],
                                            "straight_line_distance_m": round(egress_distance)}})
            if len(journeys) == limit or not arrivals:
                break
            visited.update(arrivals)
            frontier = arrivals
        return journeys


def _stop_similarity(term, candidate):
    score = SequenceMatcher(None, term, candidate).ratio()
    if term in candidate or candidate in term:
        score = max(score, 0.8)
    return score

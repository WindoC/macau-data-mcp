"""Read DSAT bus snapshots and route diversion notices."""

import re
from datetime import datetime, timezone
from html import unescape
from threading import BoundedSemaphore
from urllib.parse import urlencode

from fetch_dataset import DSAT_BUS_DIVERSION_API, decode_feed_json, fetch
from upstream import UpstreamError


LIVE_URL = "https://bis.dsat.gov.mo/macauweb/routestation/bus"
DIVERSION_PAGE = "https://bis.dsat.gov.mo:37011/its/routeChangeMsgWeb.html"
LIVE_CONCURRENCY = 4
LIVE_REQUESTS = BoundedSemaphore(LIVE_CONCURRENCY)
VEHICLE_FIELDS = ("busCode", "busPlate", "busType", "status", "isFacilities", "passengerFlow", "speed")
BUS_TYPE_LABELS = {"1": "大巴", "2": "中巴", "3": "小巴"}
STATION_STATES = {"0": "reported_departed", "1": "reported_at_station"}


def route_number(value):
    number = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{1,20}", number):
        raise ValueError("Use a public bus route number such as 1, 3X or MT4")
    return number


def pole_code(value):
    return value.strip().upper().replace("/", "_")


def base_code(code):
    base, separator, suffix = code.rpartition("_")
    return base if separator and suffix.isdecimal() else code


def notice_stops(entries, field):
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise UpstreamError("DSAT diversion feed returned an invalid stop list")
    stops = []
    for entry in entries:
        text = entry.get(field) if isinstance(entry, dict) else None
        label = unescape(text).strip() if isinstance(text, str) else ""
        if not label:
            raise UpstreamError("DSAT diversion feed returned an invalid stop description")
        code = label.split(maxsplit=1)[0]
        stops.append({"station_code": code if re.fullmatch(r"[A-Z]+\d+(?:[/_]\d+)?", code) else None,
                      "label": label})
    return stops


def parse_diversions(payload):
    response = decode_feed_json(payload, "DSAT diversion feed")
    if not isinstance(response, dict) or response.get("status") != "000":
        raise UpstreamError("DSAT diversion feed did not return a successful application status")
    data = response.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("msgList"), list):
        raise UpstreamError("DSAT diversion feed returned an invalid notice list")
    notices = []
    for entry in data["msgList"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("time"), str) or not entry["time"].strip():
            raise UpstreamError("DSAT diversion feed returned an invalid notice period")
        notices.append({
            "period": unescape(re.sub(r"<br\s*/?>", "\n", entry["time"], flags=re.IGNORECASE)).strip(),
            "suspended_stops": notice_stops(entry.get("suspendBusStop"), "suspendStop"),
            "alternative_stops": notice_stops(entry.get("temporaryBusStop"), "temporaryStop"),
        })
    offer = data.get("msgOffer")
    provider = offer.get("part2") if isinstance(offer, dict) else None
    return notices, provider if isinstance(provider, str) else None


def load_bus_diversions(number):
    (notices, provider), _, _, _ = fetch(
        DSAT_BUS_DIVERSION_API, method="POST", government_only=True, timeout=8,
        form={"lang": "zh_tw", "routeName": number}, validate=parse_diversions,
    )
    retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    page = f"{DIVERSION_PAGE}?{urlencode({'action': 'route', 'lang': 'zh_tw', 'routeName': number})}"
    return {"route_no": number, "notices": notices, "source": {
        "source": page, "api_source": DSAT_BUS_DIVERSION_API, "retrieved_at": retrieved_at,
        "provider": provider,
    }}


def parse_live_direction(payload):
    response = decode_feed_json(payload, "DSAT bus feed")
    if not isinstance(response, dict) or response.get("header") != "000":
        raise UpstreamError("DSAT bus feed did not return a successful application status")
    data = response.get("data")
    if not isinstance(data, dict):
        raise UpstreamError("DSAT bus feed returned invalid route data")
    rows = data.get("routeInfo", [] if not data else None)
    if not isinstance(rows, list):
        raise UpstreamError("DSAT bus feed returned an invalid station list")
    stations = []
    for sequence, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("staCode"), str) or not row["staCode"].strip():
            raise UpstreamError("DSAT bus feed returned an invalid station code")
        vehicles = row.get("busInfo")
        if not isinstance(vehicles, list) or any(not isinstance(vehicle, dict) for vehicle in vehicles):
            raise UpstreamError("DSAT bus feed returned an invalid vehicle list")
        stations.append({"sequence": sequence, "station_code": row["staCode"], "vehicles": [
            {field: vehicle[field] for field in VEHICLE_FIELDS
             if field in vehicle and isinstance(vehicle[field], (str, int, float, bool, type(None)))}
            for vehicle in vehicles
        ]})
    status = "ok" if stations else ("no_stations" if data else "route_not_found")
    return status, stations


def load_live_direction(number, direction):
    url = f"{LIVE_URL}?{urlencode({'routeName': number, 'dir': direction})}"
    (status, stations), _, _, _ = fetch(url, government_only=True, timeout=8,
                                       validate=parse_live_direction, gate=LIVE_REQUESTS)
    retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {"route_no": number, "api_direction": direction, "status": status, "stations": stations,
            "source": {"source": url, "retrieved_at": retrieved_at, "observed_at": None}}


def join_live_direction(snapshot, static_routes):
    """Match ordered base codes, using explicit suffixes to distinguish competing routes."""
    live_codes = [pole_code(row["station_code"]) for row in snapshot["stations"]]
    live_bases = [base_code(code) for code in live_codes]
    candidates = []
    for route in static_routes:
        static_codes = [pole_code(pole["code"]) for pole in route["stops"]]
        if not live_bases or len(static_codes) != len(live_codes):
            continue
        differences = [index for index, static in enumerate(static_codes) if base_code(static) != live_bases[index]]
        # An isolated interior replacement can be a temporary stop with its own naming scheme.
        # Join only the unchanged positions in this otherwise aligned sequence.
        if differences and (len(differences) != 1 or len(live_codes) < 5
                            or differences[0] in (0, len(live_codes) - 1)):
            continue
        scores = [live == static for live, static in zip(live_codes, static_codes) if base_code(live) != live]
        candidates.append(((-len(differences), sum(scores), -scores.count(False)), route, static_codes))
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    matched = bool(candidates) and (len(candidates) == 1 or candidates[0][0] > candidates[1][0])
    route = candidates[0][1] if matched else None
    stations = []
    for index, (station, live_code) in enumerate(zip(snapshot["stations"], live_codes)):
        pole = None
        if route is not None:
            static_code = candidates[0][2][index]
            if live_code == static_code or live_code == base_code(static_code):
                pole = route["stops"][index]
        vehicles = [
            {**vehicle, "station_state": STATION_STATES.get(str(vehicle.get("status")), "unknown"),
             "bus_type_label": BUS_TYPE_LABELS.get(str(vehicle.get("busType")))}
            for vehicle in station["vehicles"]
        ]
        stations.append({**station, "pole": pole, "vehicles": vehicles})
    route_match = ({key: route[key] for key in ("route_id", "direction", "display_label", "passenger_direction")}
                   if route is not None else None)
    return {**snapshot, "static_route": route_match, "stations": stations}


def arrivals_for_pole(snapshot, pole_id, limit):
    """Find approaching vehicles and report target-station states separately."""
    stations = snapshot["stations"]
    occurrences = []
    previous = -1
    for index, station in enumerate(stations):
        if station["pole"] is None or station["pole"]["pole_id"] != pole_id:
            continue
        approaching, at_station, departed, unconfirmed = [], [], [], []
        for row_index in range(index, max(previous, 0) - 1, -1):
            row = stations[row_index]
            distance = station["sequence"] - row["sequence"]
            for vehicle in row["vehicles"]:
                state = vehicle.get("station_state", "unknown")
                if row_index == previous and state != "reported_departed":
                    continue
                item = {"station_code": row["station_code"], "sequence": row["sequence"],
                        "stops_away": distance, "vehicle": vehicle}
                if state == "unknown":
                    unconfirmed.append(item)
                elif distance > 0:
                    approaching.append(item)
                elif state == "reported_at_station":
                    at_station.append(item)
                else:
                    departed.append(item)
        approaching.sort(key=lambda item: (item["stops_away"],
                                           item["vehicle"]["station_state"] != "reported_departed"))
        occurrences.append({"sequence": station["sequence"], "station_code": station["station_code"],
                            "is_last_stop": index == len(stations) - 1, "vehicles": approaching[:limit],
                            "at_station_vehicles": at_station[:limit], "departed_vehicles": departed[:limit],
                            "unconfirmed_vehicles": unconfirmed[:limit]})
        previous = index
    status = snapshot["status"]
    if status == "ok" and not occurrences:
        status = "pole_not_matched"
    return {key: value for key, value in snapshot.items() if key != "stations"} | {
        "status": status, "occurrences": occurrences,
    }

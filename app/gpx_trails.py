import asyncio
import datetime
import json
import math
import uuid
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import httpx


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def mercator_to_wgs84(x: float, y: float) -> Tuple[float, float]:
    lon = (x / 20037508.34) * 180.0
    lat = (math.atan(math.sinh((y / 20037508.34) * math.pi)) * 180.0) / math.pi
    return round(lat, 6), round(lon, 6)


def wgs84_to_mercator(lat: float, lon: float) -> Tuple[float, float]:
    x = lon * 20037508.34 / 180.0
    y = math.log(math.tan((90.0 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    y = y * 20037508.34 / 180.0
    return x, y


def stitch_polylines_topologically(
    chains: List[List[Dict[str, Any]]],
    merge_threshold_m: float = 180.0,
) -> List[List[Dict[str, Any]]]:
    """
    Stitches unordered and arbitrarily oriented trail segments into continuous chains,
    reversing segments when end-to-end or start-to-start connections match within merge_threshold_m.
    Remaining disconnected branches (> merge_threshold_m) are kept as separate clean segments
    so no straight spiderweb lines are ever drawn across gaps.
    """
    pool = [list(c) for c in chains if len(c) >= 2]
    if len(pool) <= 1:
        return pool

    # Deduplicate near-identical overlapping ways (e.g., duplicate relation members)
    unique_pool: List[List[Dict[str, Any]]] = []
    for seg in pool:
        is_dup = False
        for u in unique_pool:
            d_same = haversine_m(seg[0]["lat"], seg[0]["lon"], u[0]["lat"], u[0]["lon"]) + haversine_m(seg[-1]["lat"], seg[-1]["lon"], u[-1]["lat"], u[-1]["lon"])
            d_rev = haversine_m(seg[0]["lat"], seg[0]["lon"], u[-1]["lat"], u[-1]["lon"]) + haversine_m(seg[-1]["lat"], seg[-1]["lon"], u[0]["lat"], u[0]["lon"])
            if min(d_same, d_rev) < 12.0 and abs(len(seg) - len(u)) <= max(3, len(u) // 4):
                is_dup = True
                break
        if not is_dup:
            unique_pool.append(seg)
    pool = unique_pool

    # Iteratively merge the closest endpoint pair within merge_threshold_m
    while len(pool) > 1:
        best_dist = merge_threshold_m + 1.0
        best_pair = None  # (i, j, mode)

        for i in range(len(pool)):
            a_s, a_e = pool[i][0], pool[i][-1]
            for j in range(i + 1, len(pool)):
                b_s, b_e = pool[j][0], pool[j][-1]
                # 4 orientation possibilities:
                # 0: A_end -> B_start (A + B)
                # 1: A_end -> B_end   (A + rev(B))
                # 2: A_start -> B_end (B + A)
                # 3: A_start -> B_start (rev(A) + B)
                d0 = haversine_m(a_e["lat"], a_e["lon"], b_s["lat"], b_s["lon"])
                if d0 < best_dist:
                    best_dist, best_pair = d0, (i, j, 0)
                d1 = haversine_m(a_e["lat"], a_e["lon"], b_e["lat"], b_e["lon"])
                if d1 < best_dist:
                    best_dist, best_pair = d1, (i, j, 1)
                d2 = haversine_m(a_s["lat"], a_s["lon"], b_e["lat"], b_e["lon"])
                if d2 < best_dist:
                    best_dist, best_pair = d2, (i, j, 2)
                d3 = haversine_m(a_s["lat"], a_s["lon"], b_s["lat"], b_s["lon"])
                if d3 < best_dist:
                    best_dist, best_pair = d3, (i, j, 3)

        if best_pair is None:
            break

        i, j, mode = best_pair
        seg_a = pool[i]
        seg_b = pool[j]
        if mode == 0:
            merged = seg_a + (seg_b[1:] if best_dist < 5.0 else seg_b)
        elif mode == 1:
            rb = list(reversed(seg_b))
            merged = seg_a + (rb[1:] if best_dist < 5.0 else rb)
        elif mode == 2:
            merged = seg_b + (seg_a[1:] if best_dist < 5.0 else seg_a)
        else:
            ra = list(reversed(seg_a))
            merged = ra + (seg_b[1:] if best_dist < 5.0 else seg_b)

        pool[i] = merged
        pool.pop(j)

    # Order remaining disconnected segments logically starting with the longest main trunk
    def _seg_len(s: List[Dict[str, Any]]) -> float:
        return sum(haversine_m(s[k - 1]["lat"], s[k - 1]["lon"], s[k]["lat"], s[k]["lon"]) for k in range(1, len(s)))

    pool.sort(key=_seg_len, reverse=True)
    ordered = [pool.pop(0)]
    while pool:
        cur_end = ordered[-1][-1]
        best_idx = 0
        best_d = 1e12
        rev_flag = False
        for idx, cand in enumerate(pool):
            ds = haversine_m(cur_end["lat"], cur_end["lon"], cand[0]["lat"], cand[0]["lon"])
            de = haversine_m(cur_end["lat"], cur_end["lon"], cand[-1]["lat"], cand[-1]["lon"])
            if ds < best_d:
                best_d, best_idx, rev_flag = ds, idx, False
            if de < best_d:
                best_d, best_idx, rev_flag = de, idx, True
        chosen = pool.pop(best_idx)
        if rev_flag:
            chosen = list(reversed(chosen))
        ordered.append(chosen)

    return ordered


async def bridge_segment_gaps_via_foot_router(
    segments: List[List[Dict[str, Any]]],
    max_bridge_gap_m: float = 5000.0,
) -> List[List[Dict[str, Any]]]:
    """
    Connects broken trail gaps (<= max_bridge_gap_m) between adjacent ordered segments
    using OpenStreetMap's dedicated mountain hiking/footpath router (`routed-foot`),
    producing a single continuous unbroken trail just like top-downloaded 2bulu tracks.
    """
    if len(segments) <= 1:
        return segments

    merged_list: List[List[Dict[str, Any]]] = [list(segments[0])]
    async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": "SummitPulse/2.2"}) as client:
        for nxt in segments[1:]:
            prev_end = merged_list[-1][-1]
            nxt_start = nxt[0]
            gap_m = haversine_m(prev_end["lat"], prev_end["lon"], nxt_start["lat"], nxt_start["lon"])
            if gap_m <= 180.0:
                merged_list[-1].extend(nxt)
                continue
            if gap_m <= max_bridge_gap_m:
                try:
                    coords = f"{prev_end['lon']},{prev_end['lat']};{nxt_start['lon']},{nxt_start['lat']}"
                    r = await client.get(
                        f"https://routing.openstreetmap.de/routed-foot/route/v1/driving/{coords}",
                        params={"overview": "full", "geometries": "geojson"},
                    )
                    if r.status_code == 200:
                        routes = (r.json() or {}).get("routes") or []
                        if routes and routes[0].get("distance", 9e9) <= gap_m * 3.2:
                            bridge_coords = routes[0]["geometry"]["coordinates"]
                            e1 = float(prev_end.get("ele") or 0.0)
                            e2 = float(nxt_start.get("ele") or e1)
                            n_b = max(1, len(bridge_coords) - 1)
                            bridge_pts = [
                                {
                                    "lat": round(float(c[1]), 6),
                                    "lon": round(float(c[0]), 6),
                                    "ele": round(e1 + (e2 - e1) * (idx / n_b), 1),
                                }
                                for idx, c in enumerate(bridge_coords[1:-1], start=1)
                            ]
                            merged_list[-1].extend(bridge_pts)
                            merged_list[-1].extend(nxt)
                            continue
                except Exception:
                    pass
            merged_list.append(list(nxt))

    return merged_list


async def fill_missing_elevations(points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not points:
        return points
    has_ele = sum(1 for p in points if p.get("ele") is not None and abs(float(p["ele"])) > 0.5)
    if has_ele >= len(points) * 0.5:
        return points

    async with httpx.AsyncClient(timeout=14.0) as client:
        for i in range(0, len(points), 90):
            chunk = points[i : i + 90]
            lats = ",".join(str(round(p["lat"], 5)) for p in chunk)
            lons = ",".join(str(round(p["lon"], 5)) for p in chunk)
            try:
                resp = await client.get(
                    "https://api.open-meteo.com/v1/elevation",
                    params={"latitude": lats, "longitude": lons},
                )
                elevs = (resp.json() or {}).get("elevation") or []
                for j, e in enumerate(elevs):
                    if e is not None:
                        chunk[j]["ele"] = round(float(e), 1)
            except Exception:
                pass
    return points


def analyze_track_segments(
    segments: List[List[Dict[str, Any]]],
    jump_split_threshold_m: float = 400.0,
) -> Dict[str, Any]:
    """
    Analyzes one or more ordered trail segments without ever adding fake straight-line jump
    distances or fake elevation jumps across disconnected gaps. Preserves `seg` index on
    each sampled point so Leaflet renders clean multi-polylines without fold-backs.
    """
    clean_segs: List[List[Dict[str, Any]]] = []
    for raw_seg in segments:
        if len(raw_seg) < 2:
            continue
        cur: List[Dict[str, Any]] = [raw_seg[0]]
        for pt in raw_seg[1:]:
            gap = haversine_m(cur[-1]["lat"], cur[-1]["lon"], pt["lat"], pt["lon"])
            if gap > jump_split_threshold_m:
                if len(cur) >= 2:
                    clean_segs.append(cur)
                cur = [pt]
            else:
                cur.append(pt)
        if len(cur) >= 2:
            clean_segs.append(cur)

    if not clean_segs:
        return {
            "distance_km": 0.0,
            "total_ascent_m": 0,
            "total_descent_m": 0,
            "max_altitude_m": 0,
            "min_altitude_m": 0,
            "steep_downhill_km": 0.0,
            "very_steep_downhill_km": 0.0,
            "segment_count": 0,
            "track_points": [],
        }

    cum_m = 0.0
    gain = 0.0
    loss = 0.0
    steep_down_m = 0.0
    very_steep_down_m = 0.0
    all_enriched: List[Dict[str, Any]] = []
    last_ele = float(clean_segs[0][0].get("ele") or 0.0)

    for seg_id, seg in enumerate(clean_segs):
        seg_enriched = []
        for idx, pt in enumerate(seg):
            lat, lon = float(pt["lat"]), float(pt["lon"])
            ele = float(pt["ele"]) if pt.get("ele") is not None else last_ele
            last_ele = ele
            if idx > 0:
                prev = seg_enriched[-1]
                cum_m += haversine_m(prev["lat"], prev["lon"], lat, lon)
            seg_enriched.append({
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "ele": round(ele, 1),
                "d_m": cum_m,
                "seg": seg_id,
                "slope": 0.0,
            })

        # Compute 60m bucketed elevation gain/loss & slope WITHIN this continuous segment only
        anchors = [seg_enriched[0]]
        for p in seg_enriched[1:]:
            if p["d_m"] - anchors[-1]["d_m"] >= 55.0:
                anchors.append(p)
        if seg_enriched[-1]["d_m"] > anchors[-1]["d_m"]:
            anchors.append(seg_enriched[-1])

        a_slopes = [0.0] * len(anchors)
        for i in range(1, len(anchors)):
            dd = anchors[i]["d_m"] - anchors[i - 1]["d_m"]
            de = anchors[i]["ele"] - anchors[i - 1]["ele"]
            if de > 1.2:
                gain += de
            elif de < -1.2:
                loss += abs(de)
            slp = (de / dd * 100.0) if dd >= 12.0 else 0.0
            slp = round(max(-45.0, min(45.0, slp)), 1)
            a_slopes[i] = slp
            if slp <= -8.0:
                steep_down_m += dd
            if slp <= -15.0:
                very_steep_down_m += dd

        a_idx = 0
        for p in seg_enriched:
            while a_idx + 1 < len(anchors) and anchors[a_idx + 1]["d_m"] <= p["d_m"]:
                a_idx += 1
            p["slope"] = a_slopes[min(a_idx + 1, len(a_slopes) - 1)]

        all_enriched.extend(seg_enriched)

    # Downsample while strictly preserving start & end point of every segment so multi-polylines stay crisp
    target_max = 360
    step = max(1, len(all_enriched) // target_max)
    sampled = []
    for i, p in enumerate(all_enriched):
        is_seg_start = i == 0 or all_enriched[i - 1]["seg"] != p["seg"]
        is_seg_end = i == len(all_enriched) - 1 or all_enriched[i + 1]["seg"] != p["seg"]
        if is_seg_start or is_seg_end or (i % step == 0):
            sampled.append({
                "d_km": round(p["d_m"] / 1000.0, 2),
                "lat": p["lat"],
                "lon": p["lon"],
                "ele": p["ele"],
                "slope": p["slope"],
                "seg": p["seg"],
            })

    eles = [p["ele"] for p in all_enriched]
    return {
        "distance_km": round(cum_m / 1000.0, 2),
        "total_ascent_m": int(round(gain, 0)),
        "total_descent_m": int(round(loss, 0)),
        "max_altitude_m": int(round(max(eles), 0)),
        "min_altitude_m": int(round(min(eles), 0)),
        "steep_downhill_km": round(steep_down_m / 1000.0, 2),
        "very_steep_downhill_km": round(very_steep_down_m / 1000.0, 2),
        "segment_count": len(clean_segs),
        "track_points": sampled,
    }


def analyze_track_geometry(raw_points: List[Dict[str, Any]]) -> Dict[str, Any]:
    return analyze_track_segments([raw_points], jump_split_threshold_m=15000.0)


async def parse_gpx_content(xml_text: str, fallback_name: str = "导入的 GPX 路线") -> Dict[str, Any]:
    root = ET.fromstring(xml_text.strip())

    def _strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    gpx_name = fallback_name
    segments: List[List[Dict[str, Any]]] = []
    rte_pts: List[Dict[str, Any]] = []
    waypoints: List[Dict[str, Any]] = []

    for elem in root.iter():
        tname = _strip_ns(elem.tag)
        if tname == "name" and gpx_name == fallback_name and elem.text and elem.text.strip():
            gpx_name = elem.text.strip()
        elif tname == "trkseg":
            seg_pts = []
            for pt in elem:
                if _strip_ns(pt.tag) != "trkpt":
                    continue
                lat = pt.attrib.get("lat")
                lon = pt.attrib.get("lon")
                if lat is None or lon is None:
                    continue
                ele_val = None
                for child in pt:
                    if _strip_ns(child.tag) == "ele" and child.text:
                        try:
                            ele_val = float(child.text.strip())
                        except Exception:
                            pass
                seg_pts.append({"lat": float(lat), "lon": float(lon), "ele": ele_val})
            if len(seg_pts) >= 2:
                segments.append(seg_pts)
        elif tname == "rtept":
            lat = elem.attrib.get("lat")
            lon = elem.attrib.get("lon")
            if lat is not None and lon is not None:
                ele_val = None
                for child in elem:
                    if _strip_ns(child.tag) == "ele" and child.text:
                        try:
                            ele_val = float(child.text.strip())
                        except Exception:
                            pass
                rte_pts.append({"lat": float(lat), "lon": float(lon), "ele": ele_val})
        elif tname == "wpt":
            lat = elem.attrib.get("lat")
            lon = elem.attrib.get("lon")
            if lat is None or lon is None:
                continue
            w_name = "航点"
            w_ele = 0.0
            for child in elem:
                ct = _strip_ns(child.tag)
                if ct == "name" and child.text:
                    w_name = child.text.strip()
                elif ct == "ele" and child.text:
                    try:
                        w_ele = float(child.text.strip())
                    except Exception:
                        pass
            waypoints.append({"name": w_name, "lat": round(float(lat), 6), "lon": round(float(lon), 6), "ele": round(w_ele, 1)})

    if not segments and len(rte_pts) >= 2:
        segments = [rte_pts]
    if not segments:
        raise ValueError("该 GPX 文件中未检测到有效的轨迹段 (<trkseg>/<trkpt> 或 <rtept>)")

    # Stitch unordered/reversed GPX segments if multiple <trkseg> blocks exist
    if len(segments) > 1:
        segments = stitch_polylines_topologically(segments, merge_threshold_m=150.0)

    # Downsample overly dense raw segments & fill missing DEM elevations
    flat_for_dem: List[Dict[str, Any]] = []
    trimmed_segs: List[List[Dict[str, Any]]] = []
    total_pts = sum(len(s) for s in segments)
    thin_step = max(1, total_pts // 1200)
    for s in segments:
        ts = s[::thin_step]
        if s[-1] is not ts[-1]:
            ts.append(s[-1])
        trimmed_segs.append(ts)
        flat_for_dem.extend(ts)

    await fill_missing_elevations(flat_for_dem)
    stats = analyze_track_segments(trimmed_segs, jump_split_threshold_m=450.0)

    return {
        "name": gpx_name,
        "waypoints": waypoints[:30],
        **stats,
    }


def split_track_into_days(track_points: List[Dict[str, Any]], total_km: float, total_ascent_m: int, capability: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]]]:
    th = capability.get("thresholds") or {}
    comfort_km = max(8.0, float(th.get("comfort_daily_km") or 14.0))
    comfort_asc = max(450.0, float(th.get("comfort_daily_ascent_m") or 750.0))

    rec_days = max(1, int(math.ceil(max(total_km / comfort_km, total_ascent_m / comfort_asc))))
    rec_days = min(16, rec_days)
    if not track_points or rec_days == 1:
        max_e = max((p["ele"] for p in track_points), default=1500)
        return 1, [{
            "title": "全程单日连穿",
            "km": round(total_km, 1),
            "ascent_m": int(total_ascent_m),
            "alt_m": int(max_e),
            "camp_lat": track_points[-1]["lat"] if track_points else 0,
            "camp_lon": track_points[-1]["lon"] if track_points else 0,
            "highlight": f"沿真实步道行进 {round(total_km, 1)}km，累计爬升 +{int(total_ascent_m)}m",
        }]

    stages = []
    seg_km = total_km / rec_days
    prev_idx = 0
    for day_i in range(1, rec_days + 1):
        target_d = seg_km * day_i
        end_idx = len(track_points) - 1
        for idx in range(prev_idx + 1, len(track_points)):
            if track_points[idx]["d_km"] >= target_d:
                end_idx = idx
                break
        if day_i == rec_days:
            end_idx = len(track_points) - 1

        sub = track_points[prev_idx : end_idx + 1]
        d_km = round(max(1.0, sub[-1]["d_km"] - sub[0]["d_km"]), 1) if len(sub) >= 2 else round(seg_km, 1)
        asc = 0.0
        max_e = 0.0
        for j in range(1, len(sub)):
            if sub[j].get("seg", 0) == sub[j - 1].get("seg", 0):
                de = sub[j]["ele"] - sub[j - 1]["ele"]
                if de > 0:
                    asc += de
            if sub[j]["ele"] > max_e:
                max_e = sub[j]["ele"]
        camp_pt = sub[-1]
        stages.append({
            "title": f"第 {day_i} 段 · 里程 {round(sub[0]['d_km'],1)}km → {round(camp_pt['d_km'],1)}km 宿营点",
            "km": d_km,
            "ascent_m": int(round(asc, 0)),
            "alt_m": int(round(max_e or camp_pt["ele"], 0)),
            "camp_lat": camp_pt["lat"],
            "camp_lon": camp_pt["lon"],
            "highlight": f"终点/营地坐标 ({camp_pt['lat']:.4f}, {camp_pt['lon']:.4f})，营地海拔 {int(camp_pt['ele'])}m",
        })
        prev_idx = end_idx

    return rec_days, stages


def export_trail_to_gpx(trail: Dict[str, Any]) -> str:
    name = trail.get("name") or "SummitPulse Route"
    desc = trail.get("summary") or ""
    pts = trail.get("track_points") or []
    wpts = trail.get("waypoints") or []
    now_iso = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _esc(s: str) -> str:
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="SummitPulse COROS Hiking Hub" xmlns="http://www.topografix.com/GPX/1/1">',
        "  <metadata>",
        f"    <name>{_esc(name)}</name>",
        f"    <desc>{_esc(desc)}</desc>",
        f"    <time>{now_iso}</time>",
        "  </metadata>",
    ]

    for w in wpts:
        lines.append(f'  <wpt lat="{w["lat"]}" lon="{w["lon"]}">')
        if w.get("ele"):
            lines.append(f'    <ele>{w["ele"]}</ele>')
        lines.append(f'    <name>{_esc(w.get("name", "航点"))}</name>')
        lines.append("  </wpt>")

    lines.append("  <trk>")
    lines.append(f"    <name>{_esc(name)}</name>")

    # Group by `seg` so multi-segment trails export as clean separate <trkseg> blocks
    grouped: Dict[int, List[Dict[str, Any]]] = {}
    for p in pts:
        grouped.setdefault(int(p.get("seg") or 0), []).append(p)

    for seg_id in sorted(grouped.keys()):
        lines.append("    <trkseg>")
        for p in grouped[seg_id]:
            lines.append(f'      <trkpt lat="{p["lat"]}" lon="{p["lon"]}">')
            if p.get("ele") is not None:
                lines.append(f'        <ele>{p["ele"]}</ele>')
            lines.append("      </trkpt>")
        lines.append("    </trkseg>")

    lines.append("  </trk>")
    lines.append("</gpx>")
    return "\n".join(lines)


OVERPASS_MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]


async def _geocode_bbox(query: str, client: httpx.AsyncClient) -> Optional[Dict[str, Any]]:
    try:
        r = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": query, "count": 1, "language": "zh", "format": "json"},
            timeout=8.0,
        )
        results = (r.json() or {}).get("results") or []
        if results:
            p = results[0]
            return {
                "name": p.get("name") or query,
                "country": p.get("country") or "",
                "admin1": p.get("admin1") or "",
                "lat": float(p["latitude"]),
                "lon": float(p["longitude"]),
            }
    except Exception:
        pass
    return None


async def search_waymarked_real_trails(query: str, limit: int = 24) -> List[Dict[str, Any]]:
    """
    Combines 3 real trail discovery channels so searching a city name like '杭州' returns
    dozens of real mountain trails in and around that city:
    1) Waymarked Trails name search
    2) Geographic bounding-box Waymarked Trails `by_area` search (~55km around geocoded city/mountain)
    3) Overpass OSM named mountain hiking trails (`古道|登山|步道|琅珰|十八涧|标毅|岭|峰|山|Trail|Track`)
    """
    q = query.strip()
    if not q:
        return []
    headers = {"User-Agent": "SummitPulse-Hiking-Planner/2.1"}
    seen_ids = set()
    items: List[Dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
        # Step A: Direct keyword search + Geocoding in parallel
        kw_task = client.get("https://hiking.waymarkedtrails.org/api/v1/list/search", params={"query": q, "limit": 12})
        geo_task = _geocode_bbox(q, client)
        kw_resp, geo_info = await asyncio.gather(kw_task, geo_task, return_exceptions=True)

        if not isinstance(kw_resp, Exception) and kw_resp.status_code == 200:
            for r in (kw_resp.json() or {}).get("results") or []:
                if r.get("type") == "relation" and r.get("id"):
                    key = f"rel:{r['id']}"
                    seen_ids.add(key)
                    items.append({
                        "source_type": "waymarked_relation",
                        "osm_relation_id": r["id"],
                        "name": r.get("name") or q,
                        "ref": r.get("ref") or "",
                        "group": "公开标定长线步道",
                        "country_hint": geo_info["country"] if isinstance(geo_info, dict) and geo_info else "",
                    })

        # Step B & C: If query resolves to a geographic city/mountain, search surrounding ~50km mountain area!
        if isinstance(geo_info, dict) and geo_info:
            lat, lon = geo_info["lat"], geo_info["lon"]
            x1, y1 = wgs84_to_mercator(lat - 0.45, lon - 0.55)
            x2, y2 = wgs84_to_mercator(lat + 0.45, lon + 0.55)

            # B: Waymarked `by_area`
            try:
                area_resp = await client.get(
                    "https://hiking.waymarkedtrails.org/api/v1/list/by_area",
                    params={"bbox": f"{x1},{y1},{x2},{y2}", "limit": 20},
                )
                if area_resp.status_code == 200:
                    for r in (area_resp.json() or {}).get("results") or []:
                        if r.get("type") == "relation" and r.get("id"):
                            key = f"rel:{r['id']}"
                            if key not in seen_ids:
                                seen_ids.add(key)
                                items.append({
                                    "source_type": "waymarked_relation",
                                    "osm_relation_id": r["id"],
                                    "name": r.get("name") or q,
                                    "ref": r.get("ref") or "",
                                    "group": f"{geo_info['name']}周边公开穿越线",
                                    "country_hint": geo_info.get("country") or "",
                                })
            except Exception:
                pass

            # C: Fast tag-only Overpass OSM named mountain paths/steps within ~22km (no slow `center` computation!)
            s_lat, n_lat = round(lat - 0.16, 4), round(lat + 0.16, 4)
            w_lon, e_lon = round(lon - 0.18, 4), round(lon + 0.18, 4)
            ov_query = (
                f'[out:json][timeout:10];'
                f'way["highway"~"path|steps"]["name"]({s_lat},{w_lon},{n_lat},{e_lon});'
                f'out tags 2500;'
            )
            hike_kws = ("古道", "登山", "步道", "山径", "琅珰", "十八涧", "标毅", "穿越", "岭", "峰", "山", "尖", "涧", "坞", "洞", "岩", "Trail", "Track", "Path", "Peak", "Pass")
            skip_kws = ("停车场", "公交", "地铁", "隧道", "高架", "大桥", "地下通道", "人行天桥", "小区", "广场")
            for mirror in OVERPASS_MIRRORS:
                try:
                    ov_resp = await client.post(mirror, data={"data": ov_query}, timeout=10.0)
                    if ov_resp.status_code == 200:
                        els = (ov_resp.json() or {}).get("elements") or []
                        name_groups: Dict[str, int] = {}
                        for e in els:
                            nm = (e.get("tags") or {}).get("name", "").strip()
                            if not nm or any(sk in nm for sk in skip_kws):
                                continue
                            if not any(hk in nm for hk in hike_kws):
                                continue
                            name_groups[nm] = name_groups.get(nm, 0) + 1
                        for nm, cnt in sorted(name_groups.items(), key=lambda x: (-x[1], x[0]))[:20]:
                            items.append({
                                "source_type": "overpass_named_trail",
                                "osm_relation_id": 0,
                                "trail_name": nm,
                                "bbox": [s_lat, w_lon, n_lat, e_lon],
                                "name": nm,
                                "ref": f"{cnt}段山径拼接",
                                "group": f"{geo_info['name']}实测山野步道",
                                "country_hint": geo_info.get("country") or "中国",
                            })
                        break
                except Exception:
                    continue

    return items[:limit]


async def fetch_overpass_named_trail_track(trail_name: str, bbox: List[float]) -> Dict[str, Any]:
    s_lat, w_lon, n_lat, e_lon = bbox
    safe_name = trail_name.replace('"', "")
    ov_query = (
        f'[out:json][timeout:18];'
        f'way["highway"~"path|steps|footway|track"]["name"="{safe_name}"]({s_lat},{w_lon},{n_lat},{e_lon});'
        f'out geom;'
    )
    elements = []
    async with httpx.AsyncClient(timeout=18.0, headers={"User-Agent": "SummitPulse/2.1"}) as client:
        for mirror in OVERPASS_MIRRORS:
            try:
                r = await client.post(mirror, data={"data": ov_query})
                if r.status_code == 200:
                    elements = (r.json() or {}).get("elements") or []
                    if elements:
                        break
            except Exception:
                continue

    if not elements:
        raise ValueError(f"未能拉取到「{trail_name}」的几何坐标，请重试")

    chains: List[List[Dict[str, Any]]] = []
    for el in elements:
        geom = el.get("geometry") or []
        seg = [{"lat": float(g["lat"]), "lon": float(g["lon"]), "ele": None} for g in geom if "lat" in g and "lon" in g]
        if len(seg) >= 2:
            chains.append(seg)

    stitched = stitch_polylines_topologically(chains, merge_threshold_m=180.0)
    stitched = await bridge_segment_gaps_via_foot_router(stitched, max_bridge_gap_m=4500.0)
    flat_pts = [p for s in stitched for p in s]
    # Thin if huge before SRTM DEM query
    if len(flat_pts) > 600:
        thin = len(flat_pts) // 450
        stitched = [s[::thin] + ([s[-1]] if s[-1] is not s[::thin][-1] else []) for s in stitched]
        flat_pts = [p for s in stitched for p in s]

    await fill_missing_elevations(flat_pts)
    stats = analyze_track_segments(stitched, jump_split_threshold_m=400.0)
    first_pt = stats["track_points"][0]
    return {
        "name": trail_name,
        "summary": f"源自 OpenStreetMap 户外实测山野步道（共拼接 {len(chains)} 段路径，{stats['segment_count']} 条连续分支）",
        "lat": first_pt["lat"],
        "lon": first_pt["lon"],
        **stats,
    }


async def fetch_waymarked_relation_track(relation_id: int) -> Dict[str, Any]:
    headers = {"User-Agent": "SummitPulse-Hiking-Planner/2.1"}
    async with httpx.AsyncClient(timeout=25.0, headers=headers, follow_redirects=True) as client:
        det_resp = await client.get(f"https://hiking.waymarkedtrails.org/api/v1/details/relation/{relation_id}")
        det = det_resp.json() if det_resp.status_code == 200 else {}
        elev_resp = await client.get(f"https://hiking.waymarkedtrails.org/api/v1/details/relation/{relation_id}/way-elevation")
        if elev_resp.status_code != 200:
            raise ValueError("该公开路线暂无完整高程几何数据，请尝试其他步道或导入本地 GPX")
        elev_data = elev_resp.json()

    segments_dict = elev_data.get("segments") or {}
    route_obj = det.get("route") or {}
    main_chains = (route_obj.get("main") or []) + (route_obj.get("appendices") or [])

    raw_chains: List[List[Dict[str, Any]]] = []
    used_way_ids = set()

    # 1. Extract ways in the ordered chain sequence provided by `route.main`, orienting each way properly!
    for chain in main_chains:
        if not isinstance(chain, dict):
            continue
        chain_pts: List[Dict[str, Any]] = []
        for w in chain.get("ways") or []:
            wid = str(w.get("id"))
            used_way_ids.add(wid)
            seg_info = segments_dict.get(wid)
            elev_list = (seg_info or {}).get("elevation") or []
            if elev_list:
                w_pts = [
                    {
                        "lat": mercator_to_wgs84(float(pt["x"]), float(pt["y"]))[0],
                        "lon": mercator_to_wgs84(float(pt["x"]), float(pt["y"]))[1],
                        "ele": float(pt.get("ele") or 0),
                    }
                    for pt in elev_list
                ]
                # Match orientation against `w.geometry.coordinates` or previous point in chain!
                geom_coords = ((w.get("geometry") or {}).get("coordinates")) or []
                if len(geom_coords) >= 2 and len(w_pts) >= 2:
                    gx0, gy0 = float(geom_coords[0][0]), float(geom_coords[0][1])
                    glat0, glon0 = mercator_to_wgs84(gx0, gy0)
                    d_fwd = haversine_m(glat0, glon0, w_pts[0]["lat"], w_pts[0]["lon"])
                    d_rev = haversine_m(glat0, glon0, w_pts[-1]["lat"], w_pts[-1]["lon"])
                    if d_rev + 5.0 < d_fwd:
                        w_pts.reverse()
                elif chain_pts and len(w_pts) >= 2:
                    prev_end = chain_pts[-1]
                    if haversine_m(prev_end["lat"], prev_end["lon"], w_pts[-1]["lat"], w_pts[-1]["lon"]) < haversine_m(prev_end["lat"], prev_end["lon"], w_pts[0]["lat"], w_pts[0]["lon"]):
                        w_pts.reverse()

                if chain_pts:
                    gap = haversine_m(chain_pts[-1]["lat"], chain_pts[-1]["lon"], w_pts[0]["lat"], w_pts[0]["lon"])
                    if gap > 220.0:
                        if len(chain_pts) >= 2:
                            raw_chains.append(chain_pts)
                        chain_pts = list(w_pts)
                    else:
                        chain_pts.extend(w_pts[1:] if gap < 5.0 else w_pts)
                else:
                    chain_pts.extend(w_pts)

        if len(chain_pts) >= 2:
            raw_chains.append(chain_pts)

    # Fallback for any segment in `way-elevation` not listed in `route.main`
    for wid, seg_info in segments_dict.items():
        if wid in used_way_ids:
            continue
        elev_list = (seg_info or {}).get("elevation") or []
        if len(elev_list) >= 2:
            raw_chains.append([
                {
                    "lat": mercator_to_wgs84(float(pt["x"]), float(pt["y"]))[0],
                    "lon": mercator_to_wgs84(float(pt["x"]), float(pt["y"]))[1],
                    "ele": float(pt.get("ele") or 0),
                }
                for pt in elev_list
            ])

    if not raw_chains:
        raise ValueError("未能解析到足够轨迹坐标点")

    # 2. Run topological stitcher + OSM hiking foot-router gap bridger so broken segments become continuous!
    stitched_chains = stitch_polylines_topologically(raw_chains, merge_threshold_m=200.0)
    stitched_chains = await bridge_segment_gaps_via_foot_router(stitched_chains, max_bridge_gap_m=5000.0)
    stats = analyze_track_segments(stitched_chains, jump_split_threshold_m=800.0)

    tags = det.get("tags") or {}
    return {
        "osm_relation_id": relation_id,
        "name": det.get("name") or tags.get("name") or f"OSM Trail #{relation_id}",
        "summary": det.get("description") or tags.get("description") or f"源自 OpenStreetMap 公开标定步道 (Relation #{relation_id}，共 {stats['segment_count']} 条连续轨迹段)",
        "lat": stats["track_points"][0]["lat"],
        "lon": stats["track_points"][0]["lon"],
        **stats,
    }

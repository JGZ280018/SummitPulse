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


async def fill_missing_elevations(points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not points:
        return points
    has_ele = sum(1 for p in points if p.get("ele") and abs(float(p["ele"])) > 0.5)
    if has_ele >= len(points) * 0.5:
        return points

    # Batch query Open-Meteo DEM Elevation API (supports up to 100 coords per request)
    async with httpx.AsyncClient(timeout=12.0) as client:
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


def analyze_track_geometry(raw_points: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(raw_points) < 2:
        return {
            "distance_km": 0.0,
            "total_ascent_m": 0,
            "total_descent_m": 0,
            "max_altitude_m": int(raw_points[0].get("ele", 0)) if raw_points else 0,
            "min_altitude_m": int(raw_points[0].get("ele", 0)) if raw_points else 0,
            "steep_downhill_km": 0.0,
            "very_steep_downhill_km": 0.0,
            "track_points": [],
        }

    cum_m = 0.0
    enriched = []
    last_ele = float(raw_points[0].get("ele") or 0.0)
    for idx, pt in enumerate(raw_points):
        lat, lon = float(pt["lat"]), float(pt["lon"])
        ele = float(pt["ele"]) if pt.get("ele") is not None else last_ele
        last_ele = ele
        if idx > 0:
            prev = enriched[-1]
            cum_m += haversine_m(prev["lat"], prev["lon"], lat, lon)
        enriched.append({"lat": round(lat, 6), "lon": round(lon, 6), "ele": round(ele, 1), "d_m": cum_m})

    # Bucket every ~60m to filter GPS/DEM noise when computing elevation gain & steepness
    anchors = [enriched[0]]
    for pt in enriched[1:]:
        if pt["d_m"] - anchors[-1]["d_m"] >= 60.0:
            anchors.append(pt)
    if enriched[-1]["d_m"] > anchors[-1]["d_m"]:
        anchors.append(enriched[-1])

    gain = 0.0
    loss = 0.0
    steep_down_m = 0.0
    very_steep_down_m = 0.0
    anchor_slopes = [0.0] * len(anchors)

    for i in range(1, len(anchors)):
        dd = anchors[i]["d_m"] - anchors[i - 1]["d_m"]
        de = anchors[i]["ele"] - anchors[i - 1]["ele"]
        if de > 1.2:
            gain += de
        elif de < -1.2:
            loss += abs(de)
        slope = (de / dd * 100.0) if dd >= 15.0 else 0.0
        slope = max(-45.0, min(45.0, slope))
        anchor_slopes[i] = round(slope, 1)
        if slope <= -8.0:
            steep_down_m += dd
        if slope <= -15.0:
            very_steep_down_m += dd

    # Downsample to max 280 points for fast UI map & chart rendering
    step = max(1, len(enriched) // 280)
    sampled = []
    a_idx = 0
    for i in range(0, len(enriched), step):
        p = enriched[i]
        while a_idx + 1 < len(anchors) and anchors[a_idx + 1]["d_m"] <= p["d_m"]:
            a_idx += 1
        sampled.append({
            "d_km": round(p["d_m"] / 1000.0, 2),
            "lat": p["lat"],
            "lon": p["lon"],
            "ele": p["ele"],
            "slope": anchor_slopes[min(a_idx + 1, len(anchor_slopes) - 1)],
        })
    if (len(enriched) - 1) % step != 0:
        p = enriched[-1]
        sampled.append({
            "d_km": round(p["d_m"] / 1000.0, 2),
            "lat": p["lat"],
            "lon": p["lon"],
            "ele": p["ele"],
            "slope": anchor_slopes[-1],
        })

    eles = [p["ele"] for p in enriched]
    return {
        "distance_km": round(cum_m / 1000.0, 2),
        "total_ascent_m": int(round(gain, 0)),
        "total_descent_m": int(round(loss, 0)),
        "max_altitude_m": int(round(max(eles), 0)),
        "min_altitude_m": int(round(min(eles), 0)),
        "steep_downhill_km": round(steep_down_m / 1000.0, 2),
        "very_steep_downhill_km": round(very_steep_down_m / 1000.0, 2),
        "track_points": sampled,
    }


async def parse_gpx_content(xml_text: str, fallback_name: str = "导入的 GPX 路线") -> Dict[str, Any]:
    root = ET.fromstring(xml_text.strip())

    def _strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    gpx_name = fallback_name
    raw_pts: List[Dict[str, Any]] = []
    waypoints: List[Dict[str, Any]] = []

    for elem in root.iter():
        tname = _strip_ns(elem.tag)
        if tname == "name" and gpx_name == fallback_name and elem.text and elem.text.strip():
            gpx_name = elem.text.strip()
        elif tname in ("trkpt", "rtept"):
            lat = elem.attrib.get("lat")
            lon = elem.attrib.get("lon")
            if lat is None or lon is None:
                continue
            ele_val = None
            for child in elem:
                if _strip_ns(child.tag) == "ele" and child.text:
                    try:
                        ele_val = float(child.text.strip())
                    except Exception:
                        pass
            raw_pts.append({"lat": float(lat), "lon": float(lon), "ele": ele_val})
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

    if len(raw_pts) < 2:
        raise ValueError("该 GPX 文件中未检测到有效的轨迹点 (<trkpt> 或 <rtept>)")

    # Downsample overly dense raw GPX (>2000 points) before DEM fill
    if len(raw_pts) > 1500:
        step = len(raw_pts) // 1200
        raw_pts = raw_pts[::step] + ([raw_pts[-1]] if raw_pts[-1] != raw_pts[::step][-1] else [])

    raw_pts = await fill_missing_elevations(raw_pts)
    stats = analyze_track_geometry(raw_pts)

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
            "highlight": f"沿真实 GPX 轨迹行进 {round(total_km, 1)}km，累计爬升 +{int(total_ascent_m)}m",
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
    lines.append("    <trkseg>")
    for p in pts:
        lines.append(f'      <trkpt lat="{p["lat"]}" lon="{p["lon"]}">')
        if p.get("ele") is not None:
            lines.append(f'        <ele>{p["ele"]}</ele>')
        lines.append("      </trkpt>")
    lines.append("    </trkseg>")
    lines.append("  </trk>")
    lines.append("</gpx>")
    return "\n".join(lines)


async def search_waymarked_real_trails(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    q = query.strip()
    if not q:
        return []
    headers = {"User-Agent": "SummitPulse-Hiking-Planner/2.0"}
    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
        resp = await client.get(
            "https://hiking.waymarkedtrails.org/api/v1/list/search",
            params={"query": q, "limit": limit},
        )
        if resp.status_code != 200:
            return []
        results = (resp.json() or {}).get("results") or []
        items = []
        for r in results:
            if r.get("type") == "relation" and r.get("id"):
                items.append({
                    "osm_relation_id": r["id"],
                    "name": r.get("name") or q,
                    "ref": r.get("ref") or "",
                    "group": r.get("group") or "",
                })
        return items


async def fetch_waymarked_relation_track(relation_id: int) -> Dict[str, Any]:
    headers = {"User-Agent": "SummitPulse-Hiking-Planner/2.0"}
    async with httpx.AsyncClient(timeout=25.0, headers=headers, follow_redirects=True) as client:
        det_resp = await client.get(f"https://hiking.waymarkedtrails.org/api/v1/details/relation/{relation_id}")
        det = det_resp.json() if det_resp.status_code == 200 else {}
        elev_resp = await client.get(f"https://hiking.waymarkedtrails.org/api/v1/details/relation/{relation_id}/way-elevation")
        if elev_resp.status_code != 200:
            raise ValueError("该公开路线暂无完整高程几何数据，请尝试相邻主路线或导入本地 GPX")
        elev_data = elev_resp.json()

    segments = elev_data.get("segments") or {}
    raw_pts: List[Dict[str, Any]] = []
    for seg in segments.values():
        for pt in seg.get("elevation") or []:
            lat, lon = mercator_to_wgs84(float(pt["x"]), float(pt["y"]))
            raw_pts.append({"lat": lat, "lon": lon, "ele": float(pt.get("ele") or 0)})

    if len(raw_pts) < 2:
        raise ValueError("未能解析到足够轨迹坐标点")

    stats = analyze_track_geometry(raw_pts)
    tags = det.get("tags") or {}
    return {
        "osm_relation_id": relation_id,
        "name": det.get("name") or tags.get("name") or f"OSM Trail #{relation_id}",
        "summary": det.get("description") or tags.get("description") or f"源自 OpenStreetMap 官方标定步道 (Relation #{relation_id})",
        "lat": stats["track_points"][0]["lat"],
        "lon": stats["track_points"][0]["lon"],
        **stats,
    }

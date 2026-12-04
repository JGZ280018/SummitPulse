import asyncio
import gzip
import hashlib
import json
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

REGION_BASES = {
    "cn": "https://teamcnapi.coros.com",
    "global": "https://teamapi.coros.com",
    "eu": "https://teameuapi.coros.com",
}

SPORT_TYPE_LABELS = {
    100: ("户外跑步", "run"),
    101: ("室内跑步", "run"),
    102: ("越野跑", "trail"),
    103: ("操场跑步", "run"),
    104: ("徒步", "hike"),
    105: ("登山", "hike"),
    106: ("健走", "hike"),
    107: ("雪山攀登", "hike"),
    200: ("公路骑行", "ride"),
    201: ("室内骑行", "ride"),
    202: ("山地骑行", "ride"),
    300: ("泳池游泳", "swim"),
    301: ("公开水域", "swim"),
    400: ("力量训练", "workout"),
    401: ("有氧运动", "workout"),
    500: ("双板滑雪", "ski"),
    501: ("单板滑雪", "ski"),
    502: ("越野滑雪", "ski"),
}

HIKE_SPORT_TYPES = {102, 104, 105, 106, 107}

DEFAULT_HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
}


def get_sport_info(sport_type: int) -> Tuple[str, str]:
    return SPORT_TYPE_LABELS.get(sport_type, (f"运动({sport_type})", "other"))


def mask_account(account: str) -> str:
    s = account.strip()
    if "@" in s:
        name, domain = s.split("@", 1)
        return f"{name[:2]}***@{domain}"
    if len(s) >= 7:
        return f"{s[:3]}****{s[-4:]}"
    return f"{s[:2]}***"


async def coros_login(account: str, password: str, preferred_region: str = "auto") -> Dict[str, Any]:
    account = account.strip()
    pwd_md5 = hashlib.md5(password.encode("utf-8")).hexdigest()

    regions_order = (
        [preferred_region] + [r for r in ["cn", "global", "eu"] if r != preferred_region]
        if preferred_region in REGION_BASES
        else ["cn", "global", "eu"]
    )
    acct_types = [2, 1] if "@" in account else [1, 2]

    last_msg = "账号或密码错误，请检查高驰账号"
    async with httpx.AsyncClient(timeout=15.0) as client:
        for region in regions_order:
            base = REGION_BASES[region]
            for acct_type in acct_types:
                try:
                    resp = await client.post(
                        f"{base}/account/login",
                        headers=DEFAULT_HEADERS,
                        json={
                            "account": account,
                            "accountType": acct_type,
                            "pwd": pwd_md5,
                        },
                    )
                    res = resp.json()
                    if res.get("result") == "0000" and res.get("data", {}).get("accessToken"):
                        data = res["data"]
                        return {
                            "region": region,
                            "access_token": data["accessToken"],
                            "user_id": str(data.get("userId") or hashlib.sha1(account.encode()).hexdigest()[:16]),
                            "nickname": data.get("nickname") or mask_account(account),
                            "avatar_url": data.get("headPic") or "",
                        }
                    if res.get("message"):
                        last_msg = res["message"]
                except Exception as exc:
                    last_msg = f"连接高驰服务器超时 ({exc})"

    raise ValueError(f"高驰登录失败：{last_msg}")


async def fetch_activity_list(access_token: str, region: str = "cn", max_pages: int = 5, page_size: int = 100) -> List[Dict[str, Any]]:
    base = REGION_BASES.get(region, REGION_BASES["cn"])
    headers = {**DEFAULT_HEADERS, "accesstoken": access_token}
    all_items: List[Dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=20.0) as client:
        for page in range(1, max_pages + 1):
            resp = await client.get(
                f"{base}/activity/query",
                params={"size": page_size, "pageNumber": page},
                headers=headers,
            )
            res = resp.json()
            if res.get("result") != "0000":
                if page == 1:
                    raise ValueError(res.get("message") or "高驰登录令牌已过期，请重新登录同步")
                break
            data = res.get("data") or {}
            batch = data.get("dataList") or []
            if not batch:
                break
            all_items.extend(batch)
            total_count = int(data.get("count") or 0)
            if len(all_items) >= total_count:
                break

    return all_items


def _parse_stream_and_track(freq_list: List[Dict[str, Any]], summary: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    if not freq_list:
        return {}, []

    # Carry forward omitted fields (COROS delta-compresses unchanged/missing fields in frequencyList)
    norm_pts = []
    last_ele = float(summary.get("minElev") or 0.0)
    last_dist_m = 0.0
    last_ts_s = 0.0
    start_ts_raw = float(summary.get("startTimestamp") or 0)
    if start_ts_raw > 1e10:
        last_ts_s = start_ts_raw / 100.0

    for idx, pt in enumerate(freq_list):
        dist_raw = pt.get("distance")
        if dist_raw is not None and float(dist_raw) / 100.0 >= last_dist_m:
            last_dist_m = float(dist_raw) / 100.0
        dist_m = last_dist_m

        ele_raw = pt.get("altitude")
        if ele_raw is not None:
            last_ele = float(ele_raw)
        ele = last_ele

        lat_raw = pt.get("gpsLat") or 0
        lon_raw = pt.get("gpsLon") or 0
        lat = float(lat_raw) / 1e7 if abs(lat_raw) > 100000 else 0.0
        lon = float(lon_raw) / 1e7 if abs(lon_raw) > 100000 else 0.0
        hr = int(pt.get("heart") or 0)

        ts_raw = pt.get("timestamp")
        if ts_raw is not None and ts_raw > 0:
            cand_ts = float(ts_raw) / 100.0 if ts_raw > 1e10 else float(ts_raw)
            if cand_ts >= last_ts_s:
                last_ts_s = cand_ts
        else:
            last_ts_s += 1.0
        norm_pts.append((dist_m, ele, lat, lon, hr, last_ts_s))

    # Build 50m distance-bucketed anchors to eliminate barometric jitter and pause spikes
    anchors = [norm_pts[0]]
    for pt in norm_pts[1:]:
        if pt[0] - anchors[-1][0] >= 50.0:
            anchors.append(pt)
    if norm_pts[-1][0] > anchors[-1][0]:
        anchors.append(norm_pts[-1])

    steep_down_m = 0.0       # <= -8%
    very_steep_down_m = 0.0  # <= -15%
    steep_down_s = 0.0
    steep_down_loss_m = 0.0
    climb_gain_m = 0.0
    climb_time_s = 0.0

    anchor_grades = [0.0] * len(anchors)
    for i in range(1, len(anchors)):
        d_cur, e_cur, _, _, _, t_cur = anchors[i]
        d_prev, e_prev, _, _, _, t_prev = anchors[i - 1]
        dd = max(0.0, d_cur - d_prev)
        dt = max(1.0, t_cur - t_prev)
        # Cap walking/paused segment time to active moving estimate (min 0.4 m/s on steep terrain)
        active_dt = min(dt, dd / 0.35) if dd > 0 else dt

        de = e_cur - e_prev
        grade_pct = (de / dd * 100.0) if dd >= 15.0 else 0.0
        grade_pct = max(-45.0, min(45.0, grade_pct))
        anchor_grades[i] = round(grade_pct, 1)

        if grade_pct <= -8.0 and dd > 0:
            steep_down_m += dd
            steep_down_s += active_dt
            if de < 0:
                steep_down_loss_m += abs(de)
        if grade_pct <= -15.0 and dd > 0:
            very_steep_down_m += dd
        if grade_pct >= 5.0 and de > 0:
            climb_gain_m += de
            climb_time_s += active_dt

    vam = round(climb_gain_m / (climb_time_s / 3600.0), 0) if climb_time_s > 300 else 0
    vam = min(1400, vam)
    descent_rate = round(steep_down_loss_m / (steep_down_s / 3600.0), 0) if steep_down_s > 300 else 0
    descent_rate = min(1500, descent_rate)

    metrics = {
        "steep_downhill_km_le_minus8pct": round(steep_down_m / 1000.0, 2),
        "very_steep_downhill_km_le_minus15pct": round(very_steep_down_m / 1000.0, 2),
        "steep_downhill_time_min": round(steep_down_s / 60.0, 1),
        "steep_descent_rate_m_per_hr": descent_rate,
        "vam_m_per_hr": vam,
    }

    # Map anchor grades back to ~300 sampled track points for UI map + elevation chart
    total_n = len(norm_pts)
    step = max(1, total_n // 300)
    sampled_track = []
    a_idx = 0
    for i in range(0, total_n, step):
        d_m, ele, lat, lon, hr, _ = norm_pts[i]
        while a_idx + 1 < len(anchors) and anchors[a_idx + 1][0] <= d_m:
            a_idx += 1
        sampled_track.append({
            "d_km": round(d_m / 1000.0, 2),
            "ele": round(ele, 1),
            "lat": round(lat, 6) if lat else 0,
            "lon": round(lon, 6) if lon else 0,
            "slope": anchor_grades[min(a_idx + 1, len(anchor_grades) - 1)],
            "hr": hr,
        })
    if total_n > 1 and (total_n - 1) % step != 0:
        d_m, ele, lat, lon, hr, _ = norm_pts[-1]
        sampled_track.append({
            "d_km": round(d_m / 1000.0, 2),
            "ele": round(ele, 1),
            "lat": round(lat, 6) if lat else 0,
            "lon": round(lon, 6) if lon else 0,
            "slope": anchor_grades[-1],
            "hr": hr,
        })

    return metrics, sampled_track


async def fetch_activity_detail(
    access_token: str,
    label_id: str,
    sport_type: int,
    region: str = "cn",
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    base = REGION_BASES.get(region, REGION_BASES["cn"])
    headers = {**DEFAULT_HEADERS, "accesstoken": access_token}
    url = f"{base}/activity/detail/query?labelId={label_id}&sportType={sport_type}"

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=25.0)
    try:
        resp = await client.post(url, headers=headers, content=b"{}")
        raw = resp.content
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        payload = json.loads(raw.decode("utf-8"))
        if payload.get("result") != "0000":
            return {}
        data = payload.get("data") or {}
        summary = data.get("summary") or {}
        freq_list = data.get("frequencyList") or []
        stream_metrics, track_points = _parse_stream_and_track(freq_list, summary)
        return {
            "summary": summary,
            "stream_metrics": stream_metrics,
            "track_points": track_points,
        }
    finally:
        if own_client and client:
            await client.aclose()


def normalize_list_item(act: Dict[str, Any]) -> Dict[str, Any]:
    cal_raw = float(act.get("calorie") or 0)
    calories_kcal = round(cal_raw / 1000.0, 1) if cal_raw > 15000 else round(cal_raw, 1)
    descent = float(act.get("totalDescent") or act.get("descent") or 0)
    return {
        "label_id": str(act.get("labelId")),
        "sport_type": int(act.get("sportType") or 0),
        "mode": int(act.get("mode") or 0),
        "sub_mode": int(act.get("subMode") or 0),
        "date_int": int(act.get("date") or 0),
        "start_time": int(act.get("startTime") or 0),
        "name": str(act.get("name") or "未命名运动"),
        "distance_m": float(act.get("distance") or 0),
        "ascent_m": float(act.get("ascent") or 0),
        "descent_m": descent,
        "total_time_s": float(act.get("totalTime") or 0),
        "workout_time_s": float(act.get("workoutTime") or act.get("totalTime") or 0),
        "avg_hr": int(act.get("avgHr") or 0),
        "avg_cadence": int(act.get("avgCadence") or act.get("cadence") or 0),
        "avg_speed": float(act.get("avgSpeed") or 0),
        "calories_kcal": calories_kcal,
        "training_load": int(act.get("trainingLoad") or 0),
        "device_name": str(act.get("device") or ""),
    }


async def sync_user_activities(conn, user_id: str, access_token: str, region: str = "cn", detail_limit: int = 15) -> Dict[str, Any]:
    raw_items = await fetch_activity_list(access_token, region=region)

    existing_rows = conn.execute(
        "SELECT label_id, has_detail FROM activities WHERE user_id = ?",
        (user_id,),
    ).fetchall()
    detail_done = {r["label_id"] for r in existing_rows if r["has_detail"]}

    for raw in raw_items:
        norm = normalize_list_item(raw)
        if norm["label_id"] in detail_done:
            conn.execute(
                """
                UPDATE activities
                SET name = ?, distance_m = ?, ascent_m = ?, total_time_s = ?, training_load = ?
                WHERE user_id = ? AND label_id = ?
                """,
                (
                    norm["name"], norm["distance_m"], norm["ascent_m"],
                    norm["total_time_s"], norm["training_load"], user_id, norm["label_id"],
                ),
            )
        else:
            conn.execute(
                """
                INSERT OR REPLACE INTO activities (
                    user_id, label_id, sport_type, mode, sub_mode, date_int, start_time,
                    name, distance_m, ascent_m, descent_m, total_time_s, workout_time_s,
                    avg_hr, avg_cadence, avg_speed, calories_kcal, training_load,
                    device_name, raw_summary_json, has_detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    user_id, norm["label_id"], norm["sport_type"], norm["mode"], norm["sub_mode"],
                    norm["date_int"], norm["start_time"], norm["name"], norm["distance_m"],
                    norm["ascent_m"], norm["descent_m"], norm["total_time_s"], norm["workout_time_s"],
                    norm["avg_hr"], norm["avg_cadence"], norm["avg_speed"], norm["calories_kcal"],
                    norm["training_load"], norm["device_name"], json.dumps(raw, ensure_ascii=False),
                ),
            )

    # Fetch second-by-second detail for recent hikes + 1 recent run (to capture VO2Max if needed)
    need_detail = conn.execute(
        """
        SELECT label_id, sport_type FROM activities
        WHERE user_id = ? AND has_detail = 0 AND sport_type IN (102, 104, 105, 106, 107)
        ORDER BY date_int DESC LIMIT ?
        """,
        (user_id, detail_limit),
    ).fetchall()

    run_sample = conn.execute(
        """
        SELECT label_id, sport_type FROM activities
        WHERE user_id = ? AND has_detail = 0 AND sport_type IN (100, 101)
        ORDER BY date_int DESC LIMIT 1
        """,
        (user_id,),
    ).fetchall()

    targets = list(need_detail) + list(run_sample)
    sem = asyncio.Semaphore(4)
    latest_vo2max = 0.0

    async with httpx.AsyncClient(timeout=25.0) as client:
        async def _pull(lid: str, st: int):
            async with sem:
                try:
                    return lid, await fetch_activity_detail(access_token, lid, st, region=region, client=client)
                except Exception:
                    return lid, {}

        results = await asyncio.gather(*[_pull(r["label_id"], r["sport_type"]) for r in targets])

    detailed_count = 0
    for lid, det in results:
        if not det:
            continue
        detailed_count += 1
        s = det.get("summary") or {}
        vo2 = float(s.get("currentVo2Max") or 0)
        if vo2 > latest_vo2max:
            latest_vo2max = vo2
        cal_raw = float(s.get("calories") or 0)
        cal_kcal = round(cal_raw / 1000.0, 1) if cal_raw > 15000 else round(cal_raw, 1)

        conn.execute(
            """
            UPDATE activities SET
                descent_m = COALESCE(NULLIF(?, 0), descent_m),
                max_elev_m = ?,
                min_elev_m = ?,
                avg_hr = COALESCE(NULLIF(?, 0), avg_hr),
                max_hr = ?,
                avg_cadence = COALESCE(NULLIF(?, 0), avg_cadence),
                calories_kcal = COALESCE(NULLIF(?, 0), calories_kcal),
                aerobic_effect = ?,
                vo2max = ?,
                stream_metrics_json = ?,
                track_points_json = ?,
                has_detail = 1
            WHERE user_id = ? AND label_id = ?
            """,
            (
                float(s.get("totalDescent") or 0),
                float(s.get("maxElev") or 0),
                float(s.get("minElev") or 0),
                int(s.get("avgHr") or 0),
                int(s.get("maxHr") or 0),
                int(s.get("avgCadence") or 0),
                cal_kcal,
                float(s.get("aerobicEffect") or 0),
                vo2,
                json.dumps(det.get("stream_metrics") or {}, ensure_ascii=False),
                json.dumps(det.get("track_points") or [], ensure_ascii=False),
                user_id,
                lid,
            ),
        )

    now = int(time.time())
    if latest_vo2max > 0:
        conn.execute("UPDATE users SET vo2max = ?, last_sync_at = ? WHERE user_id = ?", (latest_vo2max, now, user_id))
    else:
        conn.execute("UPDATE users SET last_sync_at = ? WHERE user_id = ?", (now, user_id))

    return {
        "total_synced": len(raw_items),
        "new_details_parsed": detailed_count,
        "vo2max": latest_vo2max,
    }

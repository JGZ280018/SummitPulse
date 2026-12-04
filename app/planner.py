import datetime
import json
import uuid
from typing import Any, Dict, List, Optional

import httpx

from .config import BASE_DIR, load_system_settings
from .database import get_db
from .weather import fetch_trip_weather, search_global_places

TRAILS_FILE = BASE_DIR / "data" / "global_trails.json"


def load_all_trails() -> List[Dict[str, Any]]:
    trails: List[Dict[str, Any]] = []
    if TRAILS_FILE.exists():
        try:
            trails.extend(json.loads(TRAILS_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    with get_db() as conn:
        rows = conn.execute("SELECT trail_json FROM custom_trails ORDER BY created_at DESC").fetchall()
        for r in rows:
            try:
                trails.append(json.loads(r["trail_json"]))
            except Exception:
                pass
    return trails


def evaluate_trail_for_user(trail: Dict[str, Any], capability: Dict[str, Any]) -> Dict[str, Any]:
    th = capability.get("thresholds") or {}
    comfort_km = float(th.get("comfort_daily_km") or 12.0)
    limit_km = float(th.get("limit_daily_km") or 18.0)
    comfort_asc = float(th.get("comfort_daily_ascent_m") or 650.0)
    limit_asc = float(th.get("limit_daily_ascent_m") or 1100.0)
    safe_alt = float(th.get("safe_altitude_m") or 3000.0)
    rest_n = int(th.get("rest_every_n_days") or 3)

    peak_km = float(trail.get("peak_daily_km") or (trail.get("distance_km", 15) / max(1, trail.get("days", 1))))
    peak_asc = float(trail.get("peak_daily_ascent_m") or (trail.get("total_ascent_m", 600) / max(1, trail.get("days", 1))))
    max_alt = float(trail.get("max_altitude_m") or 1500)
    days = int(trail.get("days") or 2)

    penalties = 0.0
    warnings = []

    if peak_km > limit_km:
        ratio = (peak_km - limit_km) / max(5.0, limit_km)
        penalties += min(28, 12 + ratio * 35)
        warnings.append(f"单日峰值里程 {peak_km:.1f}km 超出个人建议上限 ({limit_km:.1f}km)，建议多预留 1 天拆分路段")
    elif peak_km > comfort_km:
        penalties += 5

    if peak_asc > limit_asc:
        ratio = (peak_asc - limit_asc) / max(300.0, limit_asc)
        penalties += min(30, 12 + ratio * 35)
        warnings.append(f"单日最大爬升 +{int(peak_asc)}m 高于个人安全阈 (+{int(limit_asc)}m)，建议轻装或借助索道/马帮减负")
    elif peak_asc > comfort_asc:
        penalties += 6

    if max_alt > safe_alt:
        diff_alt = int(max_alt - safe_alt)
        penalties += min(25, 8 + diff_alt / 80.0)
        warnings.append(f"最高海拔 {int(max_alt)}m 超出当前高原适应阈 {diff_alt}m，务必提前安排 1–2 天阶梯海拔适应")

    if days > rest_n + 2:
        penalties += min(12, (days - rest_n) * 2.5)
        warnings.append(f"全程连续 {days} 天，建议按你的恢复节奏每 {rest_n} 天安排半日休整")

    match_score = int(round(max(35, min(99, 96 - penalties))))
    if match_score >= 88 and peak_km <= comfort_km and peak_asc <= comfort_asc:
        badge = "轻松胜任"
        level = "easy_fit"
    elif match_score >= 76:
        badge = "最佳匹配"
        level = "matched"
    elif match_score >= 62:
        badge = "进阶挑战"
        level = "stretch"
    else:
        badge = "越级预警"
        level = "warning"

    return {
        **trail,
        "match_score": match_score,
        "match_badge": badge,
        "match_level": level,
        "match_warnings": warnings,
    }


def _estimate_duration_hours(km: float, ascent_m: float, alt_m: float, flat_speed_kmh: float) -> float:
    # Modified Naismith + high-altitude slowdown factor
    base_hr = km / max(2.8, flat_speed_kmh) + ascent_m / 520.0
    alt_factor = 1.0 + max(0.0, (alt_m - 2600.0) / 1000.0) * 0.12
    return round(max(1.5, base_hr * alt_factor), 1)


def _build_gear_checklist(max_alt: float, days: int, weather_map: Dict[str, Any]) -> List[str]:
    gear = [
        "双登山杖 + 运动护膝（陡下坡减缓髌骨冲击）",
        "中帮防滑徒步鞋（Vibram 大底）+ 羊毛徒步袜 2-3 双",
        "头灯及备用电池（防凌晨冲垭口或摸黑下撤）",
        "急救包、电解质盐丸/能量胶、个人常备药",
    ]
    min_temps = [w.get("temp_min_c", 10) for w in weather_map.values()]
    max_precip = max([w.get("precip_prob_pct", 0) for w in weather_map.values()] or [0])

    if max_precip >= 40 or days >= 2:
        gear.append("三层穿衣法：速干排汗内层 + 抓绒/软壳中间层 + 硬壳防水冲锋衣裤")
    if (min_temps and min(min_temps) <= 3) or max_alt >= 3200:
        gear.append("高蓬松度轻薄羽绒服、防风保暖帽、触屏保暖手套、保温水壶")
    if max_alt >= 3500:
        gear.append("高原防护：指夹式血氧仪、防晒霜 SPF50+、防雪盲墨镜")
    if min_temps and min(min_temps) <= -1:
        gear.append("轻便冰爪与雪套（应对垭口背阴面暗冰或积雪）")
    return gear


async def _try_llm_enrichment(
    destination: str,
    country: str,
    days: int,
    pace_style: str,
    user_notes: str,
    capability: Dict[str, Any],
    base_days: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    settings = load_system_settings()
    api_key = settings.get("llm_api_key", "").strip()
    if not api_key:
        return None

    th = capability.get("thresholds") or {}
    prompt = (
        f"你是一位资深户外领队与旅行规划师。请为用户定制【{country} · {destination}】共 {days} 天的“徒步+在地旅行”计划。\n"
        f"用户真实高驰手表能力画像：综合评分 {capability.get('overall_score')} ({capability.get('tier_title')})，"
        f"单日舒适里程 {th.get('comfort_daily_km')}km / 上限 {th.get('limit_daily_km')}km，"
        f"单日舒适爬升 +{th.get('comfort_daily_ascent_m')}m / 上限 +{th.get('limit_daily_ascent_m')}m，"
        f"安全适应海拔 {th.get('safe_altitude_m')}m。风格偏好：{pace_style}。补充诉求：{user_notes or '兼顾自然风光与地道休整美食'}。\n"
        f"请严格返回纯 JSON 对象（不要 markdown 代码块），格式如下：\n"
        f'{{"overview_advice": "100字内总体体能分配与旅行亮点建议", "local_tips": "交通接驳、住宿预订与特色美食贴士", '
        f'"days": [{{"day": 1, "title": "当日主题", "route_desc": "具体路线与风景亮点及食宿建议", "km": 12.5, "ascent_m": 600, "alt_m": 2800, "pacing_tip": "配速与护膝/高反提醒"}}]}}'
    )

    try:
        model = settings.get("llm_model") or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(
                url,
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
                },
            )
            res = resp.json()
            text = res["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
    except Exception:
        return None


async def generate_trip_plan(
    user_row: Dict[str, Any],
    capability: Dict[str, Any],
    trail_id: str = "",
    custom_destination: str = "",
    country: str = "",
    start_date: str = "",
    days: int = 3,
    pace_style: str = "standard",
    user_notes: str = "",
) -> Dict[str, Any]:
    if not start_date:
        start_date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    days = max(1, min(20, int(days or 3)))

    selected_trail: Optional[Dict[str, Any]] = None
    if trail_id:
        for t in load_all_trails():
            if t.get("trail_id") == trail_id:
                selected_trail = evaluate_trail_for_user(t, capability)
                break

    lat, lon, max_alt_m = 30.67, 104.06, 1800.0
    dest_name = custom_destination.strip()
    region_name = ""

    if selected_trail:
        dest_name = selected_trail["name"]
        country = selected_trail.get("country", country or "中国")
        region_name = selected_trail.get("region", "")
        lat = float(selected_trail.get("lat") or 0)
        lon = float(selected_trail.get("lon") or 0)
        max_alt_m = float(selected_trail.get("max_altitude_m") or 2000)
        if not custom_destination:
            days = int(selected_trail.get("days") or days)
    else:
        places = await search_global_places(f"{country} {dest_name}".strip(), count=1)
        if not places and dest_name:
            places = await search_global_places(dest_name, count=1)
        if places:
            p = places[0]
            country = country or p["country"]
            region_name = p["admin1"]
            lat, lon = p["lat"], p["lon"]
            max_alt_m = max(600.0, float(p["elevation_m"]) + 650.0)

    th = capability.get("thresholds") or {}
    scale = {"relaxed": 0.78, "standard": 1.0, "challenge": 1.18}.get(pace_style, 1.0)
    target_daily_km = round(float(th.get("comfort_daily_km", 13.0)) * scale, 1)
    target_daily_asc = int(round(float(th.get("comfort_daily_ascent_m", 650.0)) * scale, -1))
    flat_speed = float(th.get("avg_flat_speed_kmh", 4.0))
    rest_every_n = int(th.get("rest_every_n_days", 3))

    weather_map = await fetch_trip_weather(lat, lon, start_date, days, target_altitude_m=max_alt_m * 0.85)
    start_dt = datetime.date.fromisoformat(start_date)

    # Construct deterministic structured itinerary
    daily_items: List[Dict[str, Any]] = []
    preset_stages = (selected_trail or {}).get("stages") or []

    for i in range(days):
        day_num = i + 1
        d_str = (start_dt + datetime.timedelta(days=i)).isoformat()
        w = weather_map.get(d_str, {})

        if preset_stages and i < len(preset_stages) and len(preset_stages) == days:
            st = preset_stages[i]
            d_km = round(float(st["km"]), 1)
            d_asc = int(st["ascent_m"])
            d_alt = int(st["alt_m"])
            title = f"D{day_num} · {st['title']}"
            route_desc = st["highlight"]
        else:
            # Smart adaptive multi-day pacing curve (arrival acclimatization -> core peak days -> recovery/cultural -> exit)
            is_rest_day = days >= 5 and day_num % (rest_every_n + 1) == 0 and day_num < days
            if selected_trail:
                avg_km = float(selected_trail["distance_km"]) / days
                avg_asc = float(selected_trail["total_ascent_m"]) / days
            else:
                avg_km = target_daily_km
                avg_asc = target_daily_asc

            if is_rest_day:
                d_km = round(min(6.5, avg_km * 0.4), 1)
                d_asc = int(min(220, avg_asc * 0.25))
                d_alt = int(max_alt_m * 0.72)
                title = f"D{day_num} · {dest_name} 轻装休整与周边人文探索"
                route_desc = "依据你的连续恢复周期安排主动恢复日：漫步当地古镇/山谷湖泊，补充碳水与蛋白质，检查鞋袜装备。"
            elif day_num == 1 and max_alt_m >= 3200 and days >= 3:
                d_km = round(avg_km * 0.78, 1)
                d_asc = int(avg_asc * 0.72)
                d_alt = int(min(max_alt_m * 0.82, float(th.get("safe_altitude_m", 3500)) - 200))
                title = f"D{day_num} · 抵达 {dest_name} 阶梯海拔适应徒步"
                route_desc = "首日控制心率在有氧二区（不超过最大心率 75%），遵循高走低睡原则稳步适应高原气压。"
            elif day_num == max(1, (days + 1) // 2):
                d_km = round(min(float(th.get("limit_daily_km", 22.0)), avg_km * 1.15), 1)
                d_asc = int(min(float(th.get("limit_daily_ascent_m", 1300)), avg_asc * 1.2))
                d_alt = int(max_alt_m)
                title = f"D{day_num} · {dest_name} 核心观景垭口/主峰挑战段"
                route_desc = "全线景观精华日：建议日出后尽早拔营出发，避开午后山区对流云雾与阵风。"
            elif day_num == days and days >= 2:
                d_km = round(avg_km * 0.88, 1)
                d_asc = int(avg_asc * 0.55)
                d_alt = int(max_alt_m * 0.68)
                title = f"D{day_num} · {dest_name} 峡谷下撤返程与庆功休整"
                route_desc = "出山返程路段以下坡为主，收紧鞋带防止顶脚趾，结束后进行股四头肌与髂胫束拉伸。"
            else:
                d_km = round(avg_km, 1)
                d_asc = int(avg_asc)
                d_alt = int(max_alt_m * 0.88)
                title = f"D{day_num} · {dest_name} 纵深山野穿越段"
                route_desc = "匀速行进保持呼吸节奏，每 60–75 分钟小休补水 150ml 与能量零食。"

        est_hours = _estimate_duration_hours(d_km, d_asc, d_alt, flat_speed)
        pacing_tips = []
        if d_asc > float(th.get("comfort_daily_ascent_m", 700)):
            pacing_tips.append(f"今日爬升 +{d_asc}m 接近挑战区，爬坡建议维持约 {int(capability['stats_overview'].get('avg_vam_m_hr', 450) * 0.85)}m/h 稳健节奏")
        else:
            pacing_tips.append(f"强度处于个人舒适区，预计净行进约 {est_hours} 小时")
        if d_alt >= 3300:
            pacing_tips.append(f"途经最高海拔约 {d_alt}m，注意防风保暖并避免剧烈冲坡")

        daily_items.append({
            "day": day_num,
            "date": d_str,
            "title": title,
            "route_desc": route_desc,
            "km": d_km,
            "ascent_m": d_asc,
            "alt_m": d_alt,
            "est_hours": est_hours,
            "pacing_tip": "；".join(pacing_tips),
            "weather": w,
        })

    # Optional Gemini LLM deep enrichment when API key is present
    llm_data = await _try_llm_enrichment(dest_name, country, days, pace_style, user_notes, capability, daily_items)
    overview_advice = (
        f"基于你的高驰运动能力画像（综合 {capability.get('overall_score')} 分 · {capability.get('tier_title')}），"
        f"本方案按单日舒适里程 {th.get('comfort_daily_km')}km、安全爬升 +{th.get('comfort_daily_ascent_m')}m 为基准编排。"
    )
    local_tips = (
        f"目的地：{country} {region_name} {dest_name}。建议提前下载离线等高线轨迹至高驰手表（COROS App 导入 GPX 路线导航），"
        f"并开启手表暴风雨预警与血氧监测。"
    )
    if selected_trail and selected_trail.get("match_warnings"):
        overview_advice += " 重点提示：" + "；".join(selected_trail["match_warnings"])

    if llm_data and isinstance(llm_data.get("days"), list) and len(llm_data["days"]) == days:
        overview_advice = llm_data.get("overview_advice") or overview_advice
        local_tips = llm_data.get("local_tips") or local_tips
        for idx, ld in enumerate(llm_data["days"]):
            daily_items[idx]["title"] = f"D{idx + 1} · {str(ld.get('title') or '').lstrip('D0123456789·. ')}"
            daily_items[idx]["route_desc"] = ld.get("route_desc") or daily_items[idx]["route_desc"]
            if ld.get("km") is not None:
                daily_items[idx]["km"] = round(float(ld["km"]), 1)
            if ld.get("ascent_m") is not None:
                daily_items[idx]["ascent_m"] = int(ld["ascent_m"])
            if ld.get("alt_m") is not None:
                daily_items[idx]["alt_m"] = int(ld["alt_m"])
            if ld.get("pacing_tip"):
                daily_items[idx]["pacing_tip"] = ld["pacing_tip"]
            daily_items[idx]["est_hours"] = _estimate_duration_hours(
                daily_items[idx]["km"], daily_items[idx]["ascent_m"], daily_items[idx]["alt_m"], flat_speed
            )

    gear_list = _build_gear_checklist(max_alt_m, days, weather_map)
    match_score = selected_trail["match_score"] if selected_trail else 88
    match_badge = selected_trail["match_badge"] if selected_trail else "量身定制"

    plan_id = f"plan_{uuid.uuid4().hex[:12]}"
    now = int(datetime.datetime.now().timestamp())
    plan_payload = {
        "plan_id": plan_id,
        "title": f"{country} · {dest_name} {days}日徒步旅行计划",
        "country": country,
        "region": region_name,
        "destination_name": dest_name,
        "lat": lat,
        "lon": lon,
        "max_altitude_m": int(max_alt_m),
        "start_date": start_date,
        "days": days,
        "pace_style": pace_style,
        "match_score": match_score,
        "match_badge": match_badge,
        "ai_enhanced": bool(llm_data),
        "overview_advice": overview_advice,
        "local_tips": local_tips,
        "gear_checklist": gear_list,
        "daily_itinerary": daily_items,
    }

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO trip_plans (
                plan_id, user_id, title, country, region, destination_name,
                lat, lon, max_altitude_m, start_date, days,
                difficulty_match, match_score, plan_json, weather_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan_id,
                user_row["user_id"],
                plan_payload["title"],
                country,
                region_name,
                dest_name,
                lat,
                lon,
                max_alt_m,
                start_date,
                days,
                match_badge,
                match_score,
                json.dumps(plan_payload, ensure_ascii=False),
                json.dumps(weather_map, ensure_ascii=False),
                now,
                now,
            ),
        )

    return plan_payload

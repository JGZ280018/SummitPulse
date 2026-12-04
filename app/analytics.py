import datetime
import json
import math
from typing import Any, Dict, List

from .coros_client import HIKE_SPORT_TYPES, get_sport_info


def _percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * p
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> int:
    return int(round(max(lo, min(hi, val))))


def _parse_date_int(d: int) -> datetime.date:
    s = str(d)
    if len(s) == 8:
        try:
            return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
        except Exception:
            pass
    return datetime.date(2026, 1, 1)


def compute_user_capability(user_row: Dict[str, Any], activity_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    custom_override = {}
    try:
        custom_override = json.loads(user_row.get("custom_profile_json") or "{}")
    except Exception:
        pass

    hikes = [a for a in activity_rows if int(a["sport_type"]) in HIKE_SPORT_TYPES and a["distance_m"] >= 1000]
    runs = [a for a in activity_rows if int(a["sport_type"]) in {100, 101, 102, 103} and a["distance_m"] >= 1000]

    # Monthly trend aggregation (last 6 active months)
    monthly_map: Dict[str, Dict[str, float]] = {}
    for a in activity_rows:
        ds = str(a["date_int"])
        if len(ds) == 8:
            ym = f"{ds[:4]}-{ds[4:6]}"
            bucket = monthly_map.setdefault(ym, {"hike_km": 0.0, "run_km": 0.0, "ascent_m": 0.0, "count": 0})
            if int(a["sport_type"]) in HIKE_SPORT_TYPES:
                bucket["hike_km"] += a["distance_m"] / 1000.0
                bucket["ascent_m"] += a["ascent_m"]
            elif int(a["sport_type"]) in {100, 101, 102, 103}:
                bucket["run_km"] += a["distance_m"] / 1000.0
            bucket["count"] += 1

    monthly_trends = [
        {
            "month": ym,
            "hike_km": round(v["hike_km"], 1),
            "run_km": round(v["run_km"], 1),
            "ascent_m": round(v["ascent_m"], 0),
            "count": int(v["count"]),
        }
        for ym, v in sorted(monthly_map.items())[-8:]
    ]

    # 1. Endurance (Single-day distance)
    hike_kms = sorted([h["distance_m"] / 1000.0 for h in hikes])
    max_hike_km = custom_override.get("max_hike_km") or (hike_kms[-1] if hike_kms else 10.0)
    p75_hike_km = custom_override.get("comfort_hike_km") or (_percentile(hike_kms, 0.75) if hike_kms else 8.0)
    total_hike_km = sum(hike_kms)

    endurance_score = _clamp(20 + p75_hike_km * 2.1 + max_hike_km * 1.15 + min(12, len(hikes) * 0.3), 18, 97)

    # 2. Climbing & VAM
    ascents = sorted([h["ascent_m"] for h in hikes])
    max_ascent_m = custom_override.get("max_ascent_m") or (ascents[-1] if ascents else 400.0)
    p75_ascent_m = _percentile(ascents, 0.75) if ascents else 300.0
    vams = []
    steep_downs = []
    descent_rates = []
    for h in hikes:
        try:
            sm = json.loads(h.get("stream_metrics_json") or "{}")
            if sm.get("vam_m_per_hr", 0) > 100:
                vams.append(float(sm["vam_m_per_hr"]))
            if sm.get("steep_downhill_km_le_minus8pct", 0) > 0:
                steep_downs.append(float(sm["steep_downhill_km_le_minus8pct"]))
            if sm.get("steep_descent_rate_m_per_hr", 0) > 100:
                descent_rates.append(float(sm["steep_descent_rate_m_per_hr"]))
        except Exception:
            pass

    avg_vam = round(sum(vams) / len(vams), 0) if vams else round(max(280.0, p75_ascent_m / 2.2), 0)
    climbing_score = _clamp(18 + max_ascent_m / 36.0 + p75_ascent_m / 42.0 + avg_vam / 42.0, 20, 97)

    # 3. Descent & Knee Resilience
    descents = sorted([max(h["descent_m"], h["ascent_m"] * 0.85) for h in hikes])
    max_descent_m = descents[-1] if descents else max_ascent_m
    max_steep_down_km = max(steep_downs) if steep_downs else round(max_hike_km * 0.25, 1)
    avg_descent_rate = round(sum(descent_rates) / len(descent_rates), 0) if descent_rates else 550
    descent_score = _clamp(22 + max_descent_m / 38.0 + max_steep_down_km * 2.8 + min(12, len(hikes) * 0.3), 22, 96)

    # 4. High-Altitude Readiness
    elevs = [h["max_elev_m"] for h in hikes if h["max_elev_m"] > 0]
    max_elev_m = custom_override.get("max_altitude_m") or (max(elevs) if elevs else 1200.0)
    high_alt_count = sum(1 for e in elevs if e >= 2500)
    if max_elev_m >= 4500:
        alt_base = 88 + min(10, (max_elev_m - 4500) / 100.0)
    elif max_elev_m >= 3500:
        alt_base = 72 + (max_elev_m - 3500) / 62.5
    elif max_elev_m >= 2000:
        alt_base = 50 + (max_elev_m - 2000) / 68.0
    else:
        alt_base = 28 + max_elev_m / 95.0
    altitude_score = _clamp(alt_base + min(8, high_alt_count * 2), 20, 99)

    # 5. Cardio & VO2Max Base
    vo2max = float(custom_override.get("vo2max") or user_row.get("vo2max") or 0)
    if vo2max <= 0:
        vo2_candidates = [a["vo2max"] for a in activity_rows if a.get("vo2max", 0) > 0]
        vo2max = max(vo2_candidates) if vo2_candidates else 46.0
    total_run_km = sum(r["distance_m"] / 1000.0 for r in runs)
    avg_load = (
        sum(a["training_load"] for a in activity_rows[:20] if a["training_load"] > 0) / max(1, min(20, len(activity_rows)))
        if activity_rows else 80
    )
    cardio_score = _clamp((vo2max - 28) * 2.1 + min(20, len(runs) * 0.35) + min(12, avg_load / 15.0), 25, 99)

    # 6. Multi-day Back-to-Back Recovery
    sorted_by_date = sorted(hikes, key=lambda x: x["date_int"])
    best_streak_days = 1 if hikes else 0
    best_streak_km = max_hike_km if hikes else 0.0
    cur_days = 1
    cur_km = sorted_by_date[0]["distance_m"] / 1000.0 if sorted_by_date else 0.0
    for i in range(1, len(sorted_by_date)):
        d_prev = _parse_date_int(sorted_by_date[i - 1]["date_int"])
        d_curr = _parse_date_int(sorted_by_date[i]["date_int"])
        gap = (d_curr - d_prev).days
        if gap == 0:
            cur_km += sorted_by_date[i]["distance_m"] / 1000.0
        elif 1 <= gap <= 2:
            cur_days += 1
            cur_km += sorted_by_date[i]["distance_m"] / 1000.0
        else:
            cur_days = 1
            cur_km = sorted_by_date[i]["distance_m"] / 1000.0
        if cur_days > best_streak_days or (cur_days == best_streak_days and cur_km > best_streak_km):
            best_streak_days = cur_days
            best_streak_km = cur_km

    recovery_score = _clamp(
        35 + best_streak_days * 14 + min(22, best_streak_km * 0.35) + min(10, len(hikes) * 0.25),
        25,
        98,
    )

    overall_score = _clamp(
        endurance_score * 0.22
        + climbing_score * 0.22
        + descent_score * 0.14
        + altitude_score * 0.16
        + cardio_score * 0.14
        + recovery_score * 0.12
    )

    if overall_score >= 82:
        tier_title = "雪线重装远征家 (Lv.5)"
        tier_desc = "具备高强度连续多日穿越、大爬升及高海拔适应底蕴，可胜任绝大部分高阶雪山大环线。"
    elif overall_score >= 68:
        tier_title = "进阶高山行者 (Lv.4)"
        tier_desc = "单日耐力与爬升表现扎实，能从容应对中长线山地穿越与 3500m+ 高原轻装徒步。"
    elif overall_score >= 52:
        tier_title = "稳健山野驴友 (Lv.3)"
        tier_desc = "具备良好的周末中短途山野徒步基础，挑战高海拔或连续 4 天以上长线需注意阶梯适应。"
    else:
        tier_title = "山系探索新秀 (Lv.2)"
        tier_desc = "适合风景优美的轻装休闲步道与单日 8–14km 路线，建议循序渐进提升爬升与护膝力量。"

    # Safe Planning Thresholds used by the Route Matcher & Trip Planner
    comfort_daily_km = round(max(7.0, p75_hike_km * 1.05), 1)
    limit_daily_km = round(max(12.0, max_hike_km * 1.12), 1)
    comfort_daily_ascent_m = int(round(max(400.0, p75_ascent_m * 1.08), -1))
    limit_daily_ascent_m = int(round(max(700.0, max_ascent_m * 1.15), -1))
    safe_altitude_m = int(round(max(2500.0, max_elev_m + 600.0), -2))
    avg_flat_speed_kmh = round(
        max(3.2, min(5.2, 3.4 + (endurance_score + cardio_score) / 140.0)),
        2,
    )
    rest_every_n_days = 4 if recovery_score >= 75 else (3 if recovery_score >= 58 else 2)

    # Knee & Pacing Insight Tips
    insights = []
    if avg_descent_rate > 700 or max_steep_down_km >= 4.0:
        insights.append(
            f"检测到陡下坡冲刺较快（峰值陡坡距离 {max_steep_down_km:.1f}km，下降速率约 {int(avg_descent_rate)}m/h），长距离下撤务必使用双登山杖并保持小步高频保护髌骨。"
        )
    else:
        insights.append(
            f"下坡节奏控制稳健，单日舒适下降上限约 {int(max_descent_m * 0.9)}m，面对累计下降超 1000m 路段建议佩戴运动护膝。"
        )
    if max_elev_m >= 3200:
        insights.append(
            f"已有最高 {int(max_elev_m)}m 高原运动记录，前往 {safe_altitude_m}m 以内路线适应性良好；若挑战更高垭口建议遵循“高走低睡（每日营地爬升不超 500m）”原则。"
        )
    else:
        insights.append(
            f"历史最高记录海拔为 {int(max_elev_m)}m，若规划 3200m+ 川西/尼泊尔/安第斯高原路线，建议首日安排海拔 2600–2900m 适应日。"
        )
    if best_streak_days >= 2:
        insights.append(
            f"曾完成连续 {best_streak_days} 天背靠背徒步（累计 {best_streak_km:.1f}km），多日长线建议每徒步 {rest_every_n_days} 天穿插半天轻装观景休整。"
        )

    return {
        "overall_score": overall_score,
        "tier_title": tier_title,
        "tier_desc": tier_desc,
        "stats_overview": {
            "total_activities": len(activity_rows),
            "hike_count": len(hikes),
            "run_count": len(runs),
            "total_hike_km": round(total_hike_km, 1),
            "total_run_km": round(total_run_km, 1),
            "total_hike_ascent_m": int(round(sum(ascents), 0)),
            "max_single_hike_km": round(max_hike_km, 2),
            "max_single_ascent_m": int(round(max_ascent_m, 0)),
            "max_recorded_elev_m": int(round(max_elev_m, 0)),
            "vo2max": round(vo2max, 1),
            "avg_vam_m_hr": int(avg_vam),
            "best_streak_days": best_streak_days,
            "best_streak_km": round(best_streak_km, 1),
        },
        "dimensions": [
            {"key": "endurance", "name": "单日耐力里程", "score": endurance_score, "detail": f"舒适 {comfort_daily_km}km · 峰值 {max_hike_km:.1f}km"},
            {"key": "climbing", "name": "垂直爬升能力", "score": climbing_score, "detail": f"峰值 +{int(max_ascent_m)}m · VAM {int(avg_vam)}m/h"},
            {"key": "descent", "name": "下坡护膝耐受", "score": descent_score, "detail": f"最大陡下坡 {max_steep_down_km:.1f}km"},
            {"key": "altitude", "name": "高海拔适应力", "score": altitude_score, "detail": f"实测最高 {int(max_elev_m)}m · 适应阈 {safe_altitude_m}m"},
            {"key": "cardio", "name": "有氧心肺底座", "score": cardio_score, "detail": f"VO2Max {vo2max:.0f} · 跑步 {len(runs)} 次"},
            {"key": "recovery", "name": "连续多日恢复", "score": recovery_score, "detail": f"最长连走 {best_streak_days} 天 · 建议 {rest_every_n_days} 休 1"},
        ],
        "thresholds": {
            "comfort_daily_km": comfort_daily_km,
            "limit_daily_km": limit_daily_km,
            "comfort_daily_ascent_m": comfort_daily_ascent_m,
            "limit_daily_ascent_m": limit_daily_ascent_m,
            "safe_altitude_m": safe_altitude_m,
            "avg_flat_speed_kmh": avg_flat_speed_kmh,
            "rest_every_n_days": rest_every_n_days,
        },
        "insights": insights,
        "monthly_trends": monthly_trends,
    }

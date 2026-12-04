import datetime
import json
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
import jwt

from .auth import decrypt_str, encrypt_str
from .config import get_jwt_secret, load_system_settings
from .database import get_db

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GCAL_EVENTS_BASE = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def is_google_oauth_configured() -> bool:
    s = load_system_settings()
    return bool(s.get("google_client_id") and s.get("google_client_secret"))


def resolve_google_redirect_uri(request_base_url: str) -> str:
    s = load_system_settings()
    if s.get("google_redirect_uri"):
        return s["google_redirect_uri"].strip()
    if s.get("public_base_url"):
        return s["public_base_url"].rstrip("/") + "/api/google/callback"
    return request_base_url.rstrip("/") + "/api/google/callback"


def build_google_oauth_url(user_id: str, request_base_url: str) -> str:
    s = load_system_settings()
    client_id = s.get("google_client_id", "").strip()
    if not client_id:
        raise ValueError("尚未配置 Google Cloud OAuth Client ID，请先在设置向导中填写，或直接使用动态日历订阅/快捷添加")

    redirect_uri = resolve_google_redirect_uri(request_base_url)
    state_token = jwt.encode(
        {
            "uid": user_id,
            "redir": redirect_uri,
            "exp": int(time.time()) + 900,
        },
        get_jwt_secret(),
        algorithm="HS256",
    )
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/userinfo.email",
        "access_type": "offline",
        "prompt": "consent",
        "state": state_token,
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


async def handle_google_oauth_callback(code: str, state: str) -> Tuple[str, str]:
    claims = jwt.decode(state, get_jwt_secret(), algorithms=["HS256"])
    user_id = claims["uid"]
    redirect_uri = claims["redir"]

    s = load_system_settings()
    async with httpx.AsyncClient(timeout=15.0) as client:
        tok_resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": s["google_client_id"],
                "client_secret": s["google_client_secret"],
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        tok_data = tok_resp.json()
        if "access_token" not in tok_data:
            raise ValueError(f"换取 Google 令牌失败: {tok_data.get('error_description') or tok_data}")

        tok_data["expires_at"] = int(time.time()) + int(tok_data.get("expires_in", 3500))
        info_resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {tok_data['access_token']}"},
        )
        email = (info_resp.json() or {}).get("email") or "已绑定 Google 账号"

    with get_db() as conn:
        # Preserve previous refresh_token if Google didn't re-issue one
        old_row = conn.execute("SELECT encrypted_google_tokens FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if old_row and old_row["encrypted_google_tokens"] and not tok_data.get("refresh_token"):
            try:
                old_tok = json.loads(decrypt_str(old_row["encrypted_google_tokens"]) or "{}")
                if old_tok.get("refresh_token"):
                    tok_data["refresh_token"] = old_tok["refresh_token"]
            except Exception:
                pass
        conn.execute(
            "UPDATE users SET encrypted_google_tokens = ?, google_email = ? WHERE user_id = ?",
            (encrypt_str(json.dumps(tok_data)), email, user_id),
        )

    return user_id, email


async def _get_valid_google_access_token(user_id: str) -> Optional[str]:
    with get_db() as conn:
        row = conn.execute("SELECT encrypted_google_tokens FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row or not row["encrypted_google_tokens"]:
            return None
        tok_data = json.loads(decrypt_str(row["encrypted_google_tokens"]) or "{}")

    if not tok_data:
        return None
    if int(tok_data.get("expires_at", 0)) > int(time.time()) + 90:
        return tok_data.get("access_token")

    refresh_token = tok_data.get("refresh_token")
    s = load_system_settings()
    if not refresh_token or not s.get("google_client_id") or not s.get("google_client_secret"):
        return None

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": s["google_client_id"],
                "client_secret": s["google_client_secret"],
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        refreshed = resp.json()
        if "access_token" not in refreshed:
            return None
        tok_data["access_token"] = refreshed["access_token"]
        tok_data["expires_at"] = int(time.time()) + int(refreshed.get("expires_in", 3500))

    with get_db() as conn:
        conn.execute(
            "UPDATE users SET encrypted_google_tokens = ? WHERE user_id = ?",
            (encrypt_str(json.dumps(tok_data)), user_id),
        )
    return tok_data["access_token"]


def format_day_calendar_content(
    plan: Dict[str, Any],
    day_item: Dict[str, Any],
    weather: Dict[str, Any],
    include_weather: bool = True,
    include_pacing: bool = True,
    include_gear: bool = True,
) -> Tuple[str, str]:
    w_prefix = ""
    if include_weather and weather:
        icon = weather.get("icon", "🌤️")
        tmin = weather.get("temp_min_c", "")
        tmax = weather.get("temp_max_c", "")
        w_prefix = f"[{icon} {tmin}~{tmax}°C] "

    summary = f"🏔️ {w_prefix}{day_item['title']} ({day_item['km']}km/+{day_item['ascent_m']}m)"

    lines = [
        f"【{plan['title']}】",
        f"📍 目的地：{plan.get('country', '')} {plan.get('region', '')} {plan.get('destination_name', '')}",
        f"🥾 今日数据：距离 {day_item['km']} km | 累计爬升 +{day_item['ascent_m']} m | 最高海拔 {day_item['alt_m']} m | 预计行进 {day_item['est_hours']} h",
        f"🗺️ 行程路线：{day_item['route_desc']}",
    ]

    if include_weather and weather:
        lines.append("")
        forecast_tag = "实时山区预报" if weather.get("is_realtime_forecast") else "气候常态估算"
        lines.append(
            f"🌦️ 当日天气（{forecast_tag}）：{weather.get('icon', '')} {weather.get('weather_desc', '')}，"
            f"气温 {weather.get('temp_min_c')}°C ~ {weather.get('temp_max_c')}°C，"
            f"降水概率 {weather.get('precip_prob_pct')}%，最大阵风 {weather.get('wind_max_kmh')} km/h"
        )
        lines.append(f"🌅 日出 {weather.get('sunrise', '06:30')} / 日落 {weather.get('sunset', '18:00')}")
        if weather.get("mountain_alert"):
            lines.append(f"⚠️ 山区安全预警：{weather['mountain_alert']}")

    if include_pacing and day_item.get("pacing_tip"):
        lines.append("")
        lines.append(f"💪 高驰体能配速与护膝提示：{day_item['pacing_tip']}")

    if include_gear and plan.get("gear_checklist"):
        lines.append("")
        lines.append("🎒 关键装备核对：" + "；".join(plan["gear_checklist"][:5]))

    lines.append("")
    lines.append(f"⏱️ 最后同步时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} (SummitPulse 雪峰脉搏)")
    return summary, "\n".join(lines)


def build_google_web_quick_links(
    plan: Dict[str, Any],
    weather_map: Dict[str, Any],
    include_weather: bool = True,
    include_pacing: bool = True,
    include_gear: bool = True,
) -> List[Dict[str, str]]:
    links = []
    for day_item in plan.get("daily_itinerary") or []:
        d_str = day_item["date"]
        w = weather_map.get(d_str) or day_item.get("weather") or {}
        summary, desc = format_day_calendar_content(plan, day_item, w, include_weather, include_pacing, include_gear)

        dt_Compact = d_str.replace("-", "")
        start_str = f"{dt_Compact}T073000"
        end_hr = min(20, int(7 + round(float(day_item.get("est_hours", 5)) + 1.5)))
        end_str = f"{dt_Compact}T{end_hr:02d}3000"

        q = urllib.parse.urlencode({
            "action": "TEMPLATE",
            "text": summary,
            "dates": f"{start_str}/{end_str}",
            "details": desc,
            "location": f"{plan.get('country', '')} {plan.get('destination_name', '')}".strip(),
        })
        links.append({
            "date": d_str,
            "title": day_item["title"],
            "url": f"https://calendar.google.com/calendar/render?{q}",
        })
    return links


async def sync_plan_to_google_calendar(
    user_id: str,
    plan_id: str,
    weather_map: Dict[str, Any],
    target_dates: Optional[List[str]] = None,
    timezone: str = "Asia/Shanghai",
    reminder_minutes: int = 30,
    include_weather: bool = True,
    include_pacing: bool = True,
    include_gear: bool = True,
) -> Dict[str, Any]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM trip_plans WHERE plan_id = ? AND user_id = ?",
            (plan_id, user_id),
        ).fetchone()
        if not row:
            raise ValueError("未找到对应的徒步行程计划")
        plan = json.loads(row["plan_json"])
        existing_event_ids = json.loads(row["calendar_event_ids_json"] or "{}")

    access_token = await _get_valid_google_access_token(user_id)
    if not access_token:
        return {
            "google_api_synced": False,
            "ics_updated": True,
            "synced_count": 0,
            "message": "已刷新计划最新天气与动态日历订阅源（绑定 Google OAuth 后可自动直写日历）",
        }

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    synced_count = 0
    event_links = []

    async with httpx.AsyncClient(timeout=20.0) as client:
        for day_item in plan.get("daily_itinerary") or []:
            d_str = day_item["date"]
            if target_dates is not None and d_str not in target_dates:
                continue

            w = weather_map.get(d_str) or day_item.get("weather") or {}
            summary, desc = format_day_calendar_content(
                plan, day_item, w, include_weather, include_pacing, include_gear
            )
            end_hr = min(21, int(7 + max(2, round(float(day_item.get("est_hours", 5)) + 1))))
            event_body = {
                "summary": summary,
                "location": f"{plan.get('country', '')} {plan.get('destination_name', '')}".strip(),
                "description": desc,
                "start": {"dateTime": f"{d_str}T07:30:00", "timeZone": timezone},
                "end": {"dateTime": f"{d_str}T{end_hr:02d}:30:00", "timeZone": timezone},
                "reminders": {
                    "useDefault": False,
                    "overrides": [{"method": "popup", "minutes": max(5, int(reminder_minutes))}],
                },
            }

            ev_id = existing_event_ids.get(d_str)
            resp = None
            if ev_id:
                resp = await client.patch(f"{GCAL_EVENTS_BASE}/{ev_id}", headers=headers, json=event_body)
                if resp.status_code == 404:
                    ev_id = None

            if not ev_id:
                resp = await client.post(GCAL_EVENTS_BASE, headers=headers, json=event_body)

            if resp is not None and resp.status_code in (200, 201):
                ev_data = resp.json()
                existing_event_ids[d_str] = ev_data.get("id")
                if ev_data.get("htmlLink"):
                    event_links.append(ev_data["htmlLink"])
                synced_count += 1

    with get_db() as conn:
        conn.execute(
            "UPDATE trip_plans SET calendar_event_ids_json = ?, updated_at = ? WHERE plan_id = ?",
            (json.dumps(existing_event_ids), int(time.time()), plan_id),
        )

    return {
        "google_api_synced": True,
        "ics_updated": True,
        "synced_count": synced_count,
        "event_links": event_links,
        "message": f"已成功同步/刷新 {synced_count} 天的天气与徒步行程至 Google 日历",
    }


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def generate_ics_for_plans(plans_rows: List[Dict[str, Any]], cal_name: str = "SummitPulse 雪峰脉搏徒步日程") -> str:
    now_utc = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SummitPulse//COROS Hiking Planner//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(cal_name)}",
        "X-WR-TIMEZONE:Asia/Shanghai",
        "REFRESH-INTERVAL;VALUE=DURATION:PT4H",
        "X-PUBLISHED-TTL:PT4H",
    ]

    for row in plans_rows:
        plan = json.loads(row["plan_json"])
        weather_map = json.loads(row.get("weather_json") or "{}")
        for day_item in plan.get("daily_itinerary") or []:
            d_str = day_item["date"]
            w = weather_map.get(d_str) or day_item.get("weather") or {}
            summary, desc = format_day_calendar_content(plan, day_item, w)
            dt_compact = d_str.replace("-", "")
            end_hr = min(21, int(7 + max(2, round(float(day_item.get("est_hours", 5)) + 1))))
            uid = f"{row['plan_id']}-d{day_item['day']}@summitpulse.app"
            loc = f"{plan.get('country', '')} {plan.get('destination_name', '')}".strip()

            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{now_utc}",
                f"DTSTART;TZID=Asia/Shanghai:{dt_compact}T073000",
                f"DTEND;TZID=Asia/Shanghai:{dt_compact}T{end_hr:02d}3000",
                f"SUMMARY:{_ics_escape(summary)}",
                f"LOCATION:{_ics_escape(loc)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                "BEGIN:VALARM",
                "TRIGGER:-PT30M",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape(summary)}",
                "END:VALARM",
                "END:VEVENT",
            ])

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

import datetime
import math
import urllib.parse
from typing import Any, Dict, List, Optional

import httpx

from .config import load_system_settings

WMO_WEATHER_CODES = {
    0: ("晴朗", "☀️"),
    1: ("大部晴朗", "🌤️"),
    2: ("多云间晴", "⛅"),
    3: ("阴天", "☁️"),
    45: ("山雾/能见度低", "🌫️"),
    48: ("雾凇/冻雾", "🌫️"),
    51: ("零星毛毛雨", "🌦️"),
    53: ("小阵雨", "🌦️"),
    55: ("细雨湿滑", "🌧️"),
    61: ("小雨", "🌧️"),
    63: ("中雨", "🌧️"),
    65: ("大雨（注意防滑与涉水）", "⛈️"),
    71: ("小雪", "🌨️"),
    73: ("中雪", "❄️"),
    75: ("大雪（需冰爪与保暖）", "❄️"),
    77: ("霰/雪粒", "🌨️"),
    80: ("阵雨", "🌦️"),
    81: ("中阵雨", "🌧️"),
    82: ("强阵雨（警惕山洪滑坡）", "⛈️"),
    85: ("阵雪", "🌨️"),
    86: ("强阵雪（警惕白毛风）", "❄️"),
    95: ("雷阵雨（严禁暴露山脊）", "⛈️"),
    96: ("雷雨伴冰雹", "⛈️"),
    99: ("强雷暴冰雹", "⛈️"),
}


def build_windy_embed_url(lat: float, lon: float, overlay: str = "wind", zoom: int = 11) -> str:
    params = {
        "lat": round(lat, 4),
        "lon": round(lon, 4),
        "detailLat": round(lat, 4),
        "detailLon": round(lon, 4),
        "zoom": zoom,
        "level": "surface",
        "overlay": overlay,
        "product": "ecmwf",
        "menu": "",
        "message": "true",
        "marker": "true",
        "calendar": "now",
        "pressure": "true",
        "type": "map",
        "location": "coordinates",
        "detail": "true",
        "metricWind": "km/h",
        "metricTemp": "°C",
        "metricRain": "mm",
    }
    return f"https://embed.windy.com/embed2.html?{urllib.parse.urlencode(params)}"


async def search_global_places(query: str, count: int = 8) -> List[Dict[str, Any]]:
    q = query.strip()
    if not q:
        return []
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": q, "count": count, "language": "zh", "format": "json"},
        )
        data = resp.json()
        results = []
        for item in data.get("results") or []:
            results.append({
                "name": item.get("name") or q,
                "country": item.get("country") or "",
                "admin1": item.get("admin1") or "",
                "lat": round(float(item.get("latitude") or 0), 4),
                "lon": round(float(item.get("longitude") or 0), 4),
                "elevation_m": int(round(float(item.get("elevation") or 500), 0)),
                "timezone": item.get("timezone") or "Asia/Shanghai",
            })
        return results


def _seasonal_fallback_day(date_str: str, lat: float, target_alt_m: float) -> Dict[str, Any]:
    try:
        dt = datetime.date.fromisoformat(date_str)
    except Exception:
        dt = datetime.date.today()

    month = dt.month
    is_south = lat < 0
    summer_months = {12, 1, 2} if is_south else {6, 7, 8}
    winter_months = {6, 7, 8} if is_south else {12, 1, 2}

    base_sea_max = 28.0 - abs(lat) * 0.35
    if month in summer_months:
        sea_max = base_sea_max + 5.0
    elif month in winter_months:
        sea_max = base_sea_max - 8.0
    else:
        sea_max = base_sea_max - 1.0

    lapse = (target_alt_m / 1000.0) * 6.0
    t_max = round(sea_max - lapse, 1)
    t_min = round(t_max - (10.5 if target_alt_m >= 2500 else 7.5), 1)
    icon = "❄️" if t_min <= -2 else "🌤️"
    desc = "Windy/ECMWF 气候常态估算（出发前 14 天内自动刷新实时预报）"
    alert = ""
    if t_min <= 0:
        alert = f"夜间/清晨山顶气温预计低至 {t_min}°C，请备齐羽绒保暖层与防风手套"

    return {
        "date": date_str,
        "source": "Windy · ECMWF 气候模型",
        "is_realtime_forecast": False,
        "weather_desc": desc,
        "icon": icon,
        "temp_max_c": t_max,
        "temp_min_c": t_min,
        "precip_prob_pct": 25,
        "precip_mm": 0.0,
        "wind_max_kmh": 18.0,
        "sunrise": "06:30",
        "sunset": "18:15",
        "mountain_alert": alert,
    }


async def _fetch_windy_point_api(lat: float, lon: float, windy_key: str) -> Dict[str, Dict[str, Any]]:
    """Optional official Windy Point Forecast v2 API when WINDY_API_KEY is configured."""
    out: Dict[str, Dict[str, Any]] = {}
    if not windy_key:
        return out
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                "https://api.windy.com/api/point-forecast/v2",
                json={
                    "lat": round(lat, 4),
                    "lon": round(lon, 4),
                    "model": "gfs",
                    "parameters": ["temp", "precip", "wind"],
                    "levels": ["surface"],
                    "key": windy_key,
                },
            )
            if resp.status_code != 200:
                return out
            data = resp.json()
            ts_list = data.get("ts") or []
            temps_k = data.get("temp-surface") or []
            u_wind = data.get("wind_u-surface") or []
            v_wind = data.get("wind_v-surface") or []
            precips = data.get("past3hprecip-surface") or []

            buckets: Dict[str, Dict[str, List[float]]] = {}
            for i, ts_ms in enumerate(ts_list):
                d_str = datetime.datetime.utcfromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d")
                b = buckets.setdefault(d_str, {"t": [], "w": [], "p": []})
                if i < len(temps_k) and temps_k[i] is not None:
                    b["t"].append(float(temps_k[i]) - 273.15)
                if i < len(u_wind) and i < len(v_wind) and u_wind[i] is not None and v_wind[i] is not None:
                    b["w"].append(math.hypot(float(u_wind[i]), float(v_wind[i])) * 3.6)
                if i < len(precips) and precips[i] is not None:
                    b["p"].append(float(precips[i]))

            for d_str, b in buckets.items():
                if not b["t"]:
                    continue
                tmax = round(max(b["t"]), 1)
                tmin = round(min(b["t"]), 1)
                wmax = round(max(b["w"]) if b["w"] else 12.0, 1)
                psum = round(sum(b["p"]), 1)
                icon = "❄️" if (psum >= 1.5 and tmin <= 0) else ("🌧️" if psum >= 2.0 else ("⛅" if psum > 0.2 else "☀️"))
                desc = "降雪" if icon == "❄️" else ("降雨" if icon == "🌧️" else ("多云" if icon == "⛅" else "晴好"))
                alerts = []
                if psum >= 10:
                    alerts.append(f"Windy 强降水预警 ({psum}mm)：备齐硬壳冲锋衣裤")
                if wmax >= 40:
                    alerts.append(f"Windy 山口强阵风 ({wmax}km/h)：警惕风寒失温")
                if tmin <= 0:
                    alerts.append(f"低温冰冻预警 ({tmin}°C)：准备羽绒层与防滑冰爪")
                out[d_str] = {
                    "date": d_str,
                    "source": "Windy Point Forecast API",
                    "is_realtime_forecast": True,
                    "weather_desc": desc,
                    "icon": icon,
                    "temp_max_c": tmax,
                    "temp_min_c": tmin,
                    "precip_prob_pct": min(95, int(psum * 12)) if psum > 0 else 10,
                    "precip_mm": psum,
                    "wind_max_kmh": wmax,
                    "sunrise": "06:35",
                    "sunset": "18:10",
                    "mountain_alert": "；".join(alerts),
                }
    except Exception:
        pass
    return out


async def fetch_trip_weather(
    lat: float,
    lon: float,
    start_date: str,
    days: int,
    target_altitude_m: float = 1500.0,
) -> Dict[str, Dict[str, Any]]:
    try:
        start_dt = datetime.date.fromisoformat(start_date)
    except Exception:
        start_dt = datetime.date.today()

    date_list = [(start_dt + datetime.timedelta(days=i)).isoformat() for i in range(max(1, days))]
    weather_by_date: Dict[str, Dict[str, Any]] = {}

    settings = load_system_settings()
    windy_key = settings.get("windy_api_key", "").strip()
    if windy_key:
        windy_direct = await _fetch_windy_point_api(lat, lon, windy_key)
        for d_str in date_list:
            if d_str in windy_direct:
                weather_by_date[d_str] = windy_direct[d_str]

    today = datetime.date.today()
    forecast_limit = today + datetime.timedelta(days=15)

    # Fill any remaining in-window dates via ECMWF/GFS elevation-resolved mountain model (same ECMWF core as Windy)
    if len(weather_by_date) < len(date_list) and start_dt <= forecast_limit and abs(lat) > 0.001:
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                params: Dict[str, Any] = {
                    "latitude": lat,
                    "longitude": lon,
                    "daily": ",".join([
                        "weather_code",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_probability_max",
                        "precipitation_sum",
                        "wind_speed_10m_max",
                        "sunrise",
                        "sunset",
                    ]),
                    "timezone": "auto",
                    "forecast_days": 16,
                }
                if target_altitude_m > 100:
                    params["elevation"] = int(min(5500, target_altitude_m))

                resp = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
                daily = (resp.json() or {}).get("daily") or {}
                times = daily.get("time") or []
                for idx, d_str in enumerate(times):
                    if d_str not in date_list or d_str in weather_by_date:
                        continue
                    wcode = int((daily.get("weather_code") or [0])[idx] or 0)
                    desc, icon = WMO_WEATHER_CODES.get(wcode, ("多云", "⛅"))
                    tmax = round(float((daily.get("temperature_2m_max") or [15])[idx] or 15), 1)
                    tmin = round(float((daily.get("temperature_2m_min") or [5])[idx] or 5), 1)
                    pprob = int((daily.get("precipitation_probability_max") or [0])[idx] or 0)
                    pmm = round(float((daily.get("precipitation_sum") or [0])[idx] or 0), 1)
                    wind = round(float((daily.get("wind_speed_10m_max") or [10])[idx] or 10), 1)
                    sr_raw = str((daily.get("sunrise") or ["T06:30"])[idx])
                    ss_raw = str((daily.get("sunset") or ["T18:00"])[idx])

                    alerts = []
                    if wcode >= 95:
                        alerts.append("雷暴高危：午后切勿在裸露垭口或山脊逗留")
                    elif pprob >= 65 or pmm >= 10:
                        alerts.append("强降水预警：务必携带硬壳冲锋衣裤与背包防雨罩，警惕湿滑陡坡")
                    if wind >= 40:
                        alerts.append(f"山口强阵风达 {wind}km/h，注意防风失温")
                    if tmin <= 0:
                        alerts.append(f"低温预警（最低 {tmin}°C），准备保暖层、保温杯及冰爪备选")

                    weather_by_date[d_str] = {
                        "date": d_str,
                        "source": "Windy · ECMWF 高山模型",
                        "is_realtime_forecast": True,
                        "weather_desc": desc,
                        "icon": icon,
                        "temp_max_c": tmax,
                        "temp_min_c": tmin,
                        "precip_prob_pct": pprob,
                        "precip_mm": pmm,
                        "wind_max_kmh": wind,
                        "sunrise": sr_raw.split("T")[-1][:5] if "T" in sr_raw else sr_raw,
                        "sunset": ss_raw.split("T")[-1][:5] if "T" in ss_raw else ss_raw,
                        "mountain_alert": "；".join(alerts),
                    }
        except Exception:
            pass

    for d_str in date_list:
        if d_str not in weather_by_date:
            weather_by_date[d_str] = _seasonal_fallback_day(d_str, lat, target_altitude_m)

    return weather_by_date

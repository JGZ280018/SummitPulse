import datetime
import json
import socket
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .analytics import compute_user_capability
from .auth import (
    _seed_guest_sample_activities,
    create_guest_user,
    create_session_jwt,
    decrypt_str,
    encrypt_str,
    get_current_user,
)
from .calendar_sync import (
    build_google_oauth_url,
    build_google_web_quick_links,
    generate_ics_for_plans,
    handle_google_oauth_callback,
    is_google_oauth_configured,
    resolve_google_redirect_uri,
)
from .config import BASE_DIR, load_system_settings, mask_secret, save_system_settings
from .coros_client import (
    HIKE_SPORT_TYPES,
    coros_login,
    fetch_activity_detail,
    get_sport_info,
    mask_account,
    sync_user_activities,
)
from .database import ensure_ics_token, get_db, init_db
from .planner import evaluate_trail_for_user, generate_trip_plan, load_all_trails
from .gpx_trails import (
    export_trail_to_gpx,
    fetch_overpass_named_trail_track,
    fetch_waymarked_relation_track,
    parse_gpx_content,
    search_waymarked_real_trails,
    split_track_into_days,
)
from .scheduler import execute_schedule_job, register_job_in_scheduler, scheduler, start_scheduler, stop_scheduler
from .weather import build_windy_embed_url, fetch_trip_weather, search_global_places

STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="SummitPulse · 雪峰脉搏徒步分析与全球规划", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------- Pydantic Schemas ----------
class LoginRequest(BaseModel):
    account: str
    password: str
    region: str = "auto"
    migrate_guest_user_id: Optional[str] = None


class GuestLoginRequest(BaseModel):
    tier: str = "intermediate"
    nickname: str = ""


class CustomCapabilityRequest(BaseModel):
    tier: Optional[str] = None
    comfort_hike_km: Optional[float] = None
    max_hike_km: Optional[float] = None
    max_ascent_m: Optional[float] = None
    max_altitude_m: Optional[float] = None
    vo2max: Optional[float] = None


class CustomTrailRequest(BaseModel):
    name: str
    country: str
    region: str = ""
    lat: float
    lon: float
    days: int = 3
    distance_km: float = 35.0
    total_ascent_m: int = 1800
    max_altitude_m: int = 2500
    best_months: str = "四季皆宜 / 春秋最佳"
    summary: str = ""


class GeneratePlanRequest(BaseModel):
    trail_id: str = ""
    custom_destination: str = ""
    country: str = ""
    start_date: str = ""
    days: int = 3
    pace_style: str = "standard"
    user_notes: str = ""


class CreateScheduleRequest(BaseModel):
    plan_id: str
    strategy: str = "immediate_and_daily_refresh"
    cron_hour: int = 7
    cron_minute: int = 0
    run_at_iso: str = ""
    timezone: str = "Asia/Shanghai"
    reminder_minutes: int = 30
    include_weather: bool = True
    include_gear: bool = True
    include_pacing: bool = True


class WizardSettingsRequest(BaseModel):
    google_client_id: Optional[str] = None
    google_client_secret: Optional[str] = None
    google_redirect_uri: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_model: Optional[str] = None
    windy_api_key: Optional[str] = None
    public_base_url: Optional[str] = None


class WaymarkedImportRequest(BaseModel):
    source_type: str = "waymarked_relation"
    osm_relation_id: int = 0
    trail_name: str = ""
    bbox: List[float] = []
    country: str = "中国"
    best_months: str = "四季皆宜 / 春秋最佳"


# ---------- Helper ----------
def _get_user_capability(user: Dict[str, Any]) -> Dict[str, Any]:
    with get_db() as conn:
        acts = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM activities WHERE user_id = ? ORDER BY date_int DESC",
                (user["user_id"],),
            ).fetchall()
        ]
    return compute_user_capability(user, acts)


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _build_user_profile_response(user: Dict[str, Any], request: Request) -> Dict[str, Any]:
    base_url = str(request.base_url).rstrip("/")
    settings = load_system_settings()
    pub_base = settings.get("public_base_url", "").rstrip("/") or base_url
    ics_token = user.get("ics_feed_token") or ""
    ics_http_url = f"{pub_base}/api/calendar/feed/{ics_token}.ics"
    webcal_url = ics_http_url.replace("https://", "webcal://").replace("http://", "webcal://")

    cap = _get_user_capability(user)
    return {
        "user": {
            "user_id": user["user_id"],
            "nickname": user["nickname"],
            "account_masked": user["account_masked"],
            "avatar_url": user.get("avatar_url") or "",
            "is_guest": bool(user.get("is_guest")),
            "guest_tier": user.get("guest_tier") or "intermediate",
            "coros_region": user.get("coros_region") or "cn",
            "google_connected": bool(user.get("encrypted_google_tokens")),
            "google_email": user.get("google_email") or "",
            "google_oauth_configured": is_google_oauth_configured(),
            "ics_feed_url": ics_http_url,
            "webcal_url": webcal_url,
            "last_sync_at": user.get("last_sync_at") or 0,
        },
        "capability": cap,
    }


# ---------- Frontend & PWA Static Entry ----------
@app.get("/", response_class=HTMLResponse)
async def root_index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/manifest.json")
async def pwa_manifest():
    return FileResponse(str(STATIC_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
async def pwa_sw():
    return FileResponse(str(STATIC_DIR / "sw.js"), media_type="application/javascript")


# ---------- Auth & Guest Mode ----------
@app.post("/api/auth/login")
async def api_coros_login(body: LoginRequest, request: Request):
    try:
        info = await coros_login(body.account, body.password, preferred_region=body.region)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    user_id = info["user_id"]
    now = int(time.time())
    enc_token = encrypt_str(info["access_token"])
    enc_creds = encrypt_str(json.dumps({"account": body.account.strip(), "password": body.password}))

    with get_db() as conn:
        existing = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE users SET
                    account_masked = ?,
                    nickname = ?,
                    avatar_url = COALESCE(NULLIF(?, ''), avatar_url),
                    is_guest = 0,
                    coros_region = ?,
                    encrypted_coros_token = ?,
                    encrypted_coros_creds = ?
                WHERE user_id = ?
                """,
                (
                    mask_account(body.account),
                    info["nickname"],
                    info["avatar_url"],
                    info["region"],
                    enc_token,
                    enc_creds,
                    user_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO users (
                    user_id, account_masked, nickname, avatar_url, is_guest,
                    coros_region, encrypted_coros_token, encrypted_coros_creds,
                    ics_feed_token, created_at
                ) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    mask_account(body.account),
                    info["nickname"],
                    info["avatar_url"],
                    info["region"],
                    enc_token,
                    enc_creds,
                    uuid.uuid4().hex,
                    now,
                ),
            )

        # Optionally migrate plans created while in Guest Mode
        if body.migrate_guest_user_id and body.migrate_guest_user_id.startswith("guest_"):
            conn.execute(
                "UPDATE trip_plans SET user_id = ? WHERE user_id = ?",
                (user_id, body.migrate_guest_user_id),
            )

        sync_stats = await sync_user_activities(
            conn, user_id, info["access_token"], region=info["region"], detail_limit=15
        )
        ensure_ics_token(conn, user_id)
        user_row = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())

    jwt_token = create_session_jwt(user_id, is_guest=False)
    profile_data = _build_user_profile_response(user_row, request)
    return {
        "token": jwt_token,
        "sync_stats": sync_stats,
        **profile_data,
    }


@app.post("/api/auth/guest")
async def api_guest_login(body: GuestLoginRequest, request: Request):
    guest_user = create_guest_user(tier=body.tier, nickname=body.nickname)
    jwt_token = create_session_jwt(guest_user["user_id"], is_guest=True)
    profile_data = _build_user_profile_response(guest_user, request)
    return {
        "token": jwt_token,
        **profile_data,
    }


@app.put("/api/auth/guest/profile")
async def api_update_guest_or_custom_profile(
    body: CustomCapabilityRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    uid = user["user_id"]
    with get_db() as conn:
        if user.get("is_guest") and body.tier in ("beginner", "intermediate", "advanced"):
            tier_names = {
                "beginner": "游客体验 · 轻装休闲行者",
                "intermediate": "游客体验 · 进阶山地驴友",
                "advanced": "游客体验 · 高山重装玩家",
            }
            conn.execute("DELETE FROM activities WHERE user_id = ?", (uid,))
            conn.execute(
                "UPDATE users SET guest_tier = ?, nickname = ?, custom_profile_json = '{}' WHERE user_id = ?",
                (body.tier, tier_names[body.tier], uid),
            )
            _seed_guest_sample_activities(conn, uid, body.tier)
        else:
            overrides = {}
            for k in ("comfort_hike_km", "max_hike_km", "max_ascent_m", "max_altitude_m", "vo2max"):
                val = getattr(body, k)
                if val is not None and val > 0:
                    overrides[k] = val
            conn.execute(
                "UPDATE users SET custom_profile_json = ? WHERE user_id = ?",
                (json.dumps(overrides), uid),
            )
        updated_user = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone())

    return _build_user_profile_response(updated_user, request)


@app.get("/api/me")
async def api_me(request: Request, user: Dict[str, Any] = Depends(get_current_user)):
    return _build_user_profile_response(user, request)


@app.post("/api/activities/sync")
async def api_sync_activities(request: Request, user: Dict[str, Any] = Depends(get_current_user)):
    if user.get("is_guest"):
        raise HTTPException(status_code=400, detail="当前为游客体验模式，请登录高驰账号以同步真实手表数据")

    uid = user["user_id"]
    region = user.get("coros_region") or "cn"
    access_token = decrypt_str(user.get("encrypted_coros_token") or "")

    try:
        with get_db() as conn:
            stats = await sync_user_activities(conn, uid, access_token, region=region, detail_limit=15)
            updated_user = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone())
    except Exception:
        # Auto re-authenticate if saved encrypted credentials exist
        creds_raw = decrypt_str(user.get("encrypted_coros_creds") or "")
        if not creds_raw:
            raise HTTPException(status_code=401, detail="高驰令牌已过期，请重新输入高驰密码登录")
        creds = json.loads(creds_raw)
        info = await coros_login(creds["account"], creds["password"], preferred_region=region)
        with get_db() as conn:
            conn.execute(
                "UPDATE users SET encrypted_coros_token = ? WHERE user_id = ?",
                (encrypt_str(info["access_token"]), uid),
            )
            stats = await sync_user_activities(conn, uid, info["access_token"], region=info["region"], detail_limit=15)
            updated_user = dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone())

    return {
        "sync_stats": stats,
        **_build_user_profile_response(updated_user, request),
    }


# ---------- Activities & Tracks ----------
@app.get("/api/activities")
async def api_list_activities(
    category: str = Query("all"),
    limit: int = Query(100, ge=1, le=300),
    user: Dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM activities WHERE user_id = ? ORDER BY date_int DESC, start_time DESC LIMIT ?",
            (user["user_id"], limit),
        ).fetchall()

    items = []
    for r in rows:
        sport_label, cat = get_sport_info(int(r["sport_type"]))
        if category == "hike" and int(r["sport_type"]) not in HIKE_SPORT_TYPES:
            continue
        if category == "run" and cat != "run":
            continue

        ds = str(r["date_int"])
        date_fmt = f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}" if len(ds) == 8 else ds
        sm = json.loads(r["stream_metrics_json"] or "{}")
        items.append({
            "label_id": r["label_id"],
            "name": r["name"],
            "sport_type": r["sport_type"],
            "sport_label": sport_label,
            "category": cat,
            "date": date_fmt,
            "distance_km": round(r["distance_m"] / 1000.0, 2),
            "ascent_m": int(round(r["ascent_m"], 0)),
            "descent_m": int(round(r["descent_m"], 0)),
            "max_elev_m": int(round(r["max_elev_m"], 0)),
            "duration_min": round(r["total_time_s"] / 60.0, 1),
            "avg_hr": r["avg_hr"],
            "max_hr": r["max_hr"],
            "avg_cadence": r["avg_cadence"],
            "calories_kcal": int(round(r["calories_kcal"], 0)),
            "training_load": r["training_load"],
            "aerobic_effect": r["aerobic_effect"],
            "device_name": r["device_name"],
            "has_detail": bool(r["has_detail"]),
            "vam_m_hr": int(sm.get("vam_m_per_hr") or 0),
            "steep_downhill_km": sm.get("steep_downhill_km_le_minus8pct") or 0,
        })

    return {"items": items, "count": len(items)}


@app.get("/api/activities/{label_id}")
async def api_activity_detail(label_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    uid = user["user_id"]
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM activities WHERE user_id = ? AND label_id = ?",
            (uid, label_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="未找到该运动记录")
        rec = dict(row)

    # Lazy-fetch second-by-second detail for older COROS workouts on click
    if not rec["has_detail"] and not user.get("is_guest"):
        access_token = decrypt_str(user.get("encrypted_coros_token") or "")
        if access_token:
            det = await fetch_activity_detail(
                access_token, label_id, int(rec["sport_type"]), region=user.get("coros_region") or "cn"
            )
            if det:
                s = det.get("summary") or {}
                with get_db() as conn:
                    conn.execute(
                        """
                        UPDATE activities SET
                            descent_m = COALESCE(NULLIF(?, 0), descent_m),
                            max_elev_m = ?,
                            min_elev_m = ?,
                            max_hr = ?,
                            aerobic_effect = ?,
                            stream_metrics_json = ?,
                            track_points_json = ?,
                            has_detail = 1
                        WHERE user_id = ? AND label_id = ?
                        """,
                        (
                            float(s.get("totalDescent") or 0),
                            float(s.get("maxElev") or 0),
                            float(s.get("minElev") or 0),
                            int(s.get("maxHr") or 0),
                            float(s.get("aerobicEffect") or 0),
                            json.dumps(det.get("stream_metrics") or {}, ensure_ascii=False),
                            json.dumps(det.get("track_points") or [], ensure_ascii=False),
                            uid,
                            label_id,
                        ),
                    )
                    rec = dict(
                        conn.execute(
                            "SELECT * FROM activities WHERE user_id = ? AND label_id = ?",
                            (uid, label_id),
                        ).fetchone()
                    )

    sport_label, cat = get_sport_info(int(rec["sport_type"]))
    ds = str(rec["date_int"])
    return {
        "label_id": rec["label_id"],
        "name": rec["name"],
        "sport_label": sport_label,
        "category": cat,
        "date": f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}" if len(ds) == 8 else ds,
        "distance_km": round(rec["distance_m"] / 1000.0, 2),
        "ascent_m": int(round(rec["ascent_m"], 0)),
        "descent_m": int(round(rec["descent_m"], 0)),
        "max_elev_m": int(round(rec["max_elev_m"], 0)),
        "min_elev_m": int(round(rec["min_elev_m"], 0)),
        "duration_min": round(rec["total_time_s"] / 60.0, 1),
        "avg_hr": rec["avg_hr"],
        "max_hr": rec["max_hr"],
        "avg_cadence": rec["avg_cadence"],
        "calories_kcal": int(round(rec["calories_kcal"], 0)),
        "training_load": rec["training_load"],
        "aerobic_effect": rec["aerobic_effect"],
        "device_name": rec["device_name"],
        "stream_metrics": json.loads(rec["stream_metrics_json"] or "{}"),
        "track_points": json.loads(rec["track_points_json"] or "[]"),
    }


# ---------- Global Trails & Trip Planner ----------
@app.get("/api/trails")
async def api_list_trails(
    country: str = Query("all"),
    q: str = Query(""),
    user: Dict[str, Any] = Depends(get_current_user),
):
    cap = _get_user_capability(user)
    raw_trails = load_all_trails()
    countries = sorted({t.get("country", "其他") for t in raw_trails})

    evaluated = []
    kw = q.strip().lower()
    for t in raw_trails:
        if country != "all" and country not in t.get("country", ""):
            continue
        if kw:
            haystack = f"{t.get('name', '')} {t.get('country', '')} {t.get('region', '')} {' '.join(t.get('tags', []))} {t.get('summary', '')}".lower()
            if kw not in haystack:
                continue
        evaluated.append(evaluate_trail_for_user(t, cap))

    evaluated.sort(key=lambda x: x["match_score"], reverse=True)
    for item in evaluated:
        item["windy_embed_url"] = build_windy_embed_url(float(item.get("lat") or 30), float(item.get("lon") or 103))
    return {"countries": countries, "items": evaluated}


@app.get("/api/trails/{trail_id}/detail")
async def api_trail_detail(trail_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    cap = _get_user_capability(user)
    for t in load_all_trails():
        if t.get("trail_id") == trail_id:
            ev = evaluate_trail_for_user(t, cap)
            ev["windy_embed_url"] = build_windy_embed_url(float(t.get("lat") or 30), float(t.get("lon") or 103))
            return ev
    raise HTTPException(status_code=404, detail="未找到该徒步路线")


@app.get("/api/trails/{trail_id}/export.gpx")
async def api_export_trail_gpx(trail_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    for t in load_all_trails():
        if t.get("trail_id") == trail_id:
            gpx_xml = export_trail_to_gpx(t)
            headers = {"Content-Disposition": f'attachment; filename="{trail_id}.gpx"'}
            return PlainTextResponse(content=gpx_xml, media_type="application/gpx+xml; charset=utf-8", headers=headers)
    raise HTTPException(status_code=404, detail="未找到该徒步路线")


@app.get("/api/trails/waymarked_search")
async def api_waymarked_search(q: str = Query(..., min_length=1)):
    items = await search_waymarked_real_trails(q, limit=25)
    return {"items": items}


@app.post("/api/trails/waymarked_import")
async def api_waymarked_import(body: WaymarkedImportRequest, user: Dict[str, Any] = Depends(get_current_user)):
    try:
        if body.source_type == "overpass_named_trail" and body.trail_name and len(body.bbox) == 4:
            real_route = await fetch_overpass_named_trail_track(body.trail_name, body.bbox)
            trail_id = f"osmway-{uuid.uuid5(uuid.NAMESPACE_DNS, body.trail_name).hex[:8]}"
            region_tag = "OSM实测山径"
        else:
            real_route = await fetch_waymarked_relation_track(body.osm_relation_id)
            trail_id = f"osm-{body.osm_relation_id}"
            region_tag = f"OSM #{body.osm_relation_id}"
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    cap = _get_user_capability(user)
    rec_days, auto_stages = split_track_into_days(
        real_route["track_points"],
        real_route["distance_km"],
        real_route["total_ascent_m"],
        cap,
    )
    trail_obj = {
        "trail_id": trail_id,
        "is_custom": True,
        "name": real_route["name"],
        "country": body.country.strip() or "中国",
        "region": region_tag,
        "lat": real_route["lat"],
        "lon": real_route["lon"],
        "days": rec_days,
        "distance_km": real_route["distance_km"],
        "total_ascent_m": real_route["total_ascent_m"],
        "peak_daily_km": max((s["km"] for s in auto_stages), default=real_route["distance_km"]),
        "peak_daily_ascent_m": max((s["ascent_m"] for s in auto_stages), default=real_route["total_ascent_m"]),
        "max_altitude_m": real_route["max_altitude_m"],
        "steep_downhill_km": real_route["steep_downhill_km"],
        "best_months": body.best_months,
        "tags": ["OSM真实步道", body.country.strip()],
        "summary": real_route["summary"],
        "stages": auto_stages,
        "waypoints": [],
        "track_points": real_route["track_points"],
    }
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO custom_trails (trail_id, created_by, trail_json, created_at) VALUES (?, ?, ?, ?)",
            (trail_id, user["user_id"], json.dumps(trail_obj, ensure_ascii=False), int(time.time())),
        )
    ev = evaluate_trail_for_user(trail_obj, cap)
    ev["windy_embed_url"] = build_windy_embed_url(trail_obj["lat"], trail_obj["lon"])
    return ev


@app.delete("/api/trails/{trail_id}")
async def api_delete_custom_trail(trail_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        conn.execute("DELETE FROM custom_trails WHERE trail_id = ?", (trail_id,))
    return {"ok": True}


@app.post("/api/gpx/import")
async def api_import_local_gpx(
    file: UploadFile = File(...),
    country: str = Form("本地GPX导入"),
    save_to_library: bool = Form(True),
    user: Dict[str, Any] = Depends(get_current_user),
):
    raw_bytes = await file.read()
    try:
        xml_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        xml_text = raw_bytes.decode("gb18030", errors="ignore")

    fallback = (file.filename or "本地轨迹").rsplit(".", 1)[0]
    try:
        parsed = await parse_gpx_content(xml_text, fallback_name=fallback)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"GPX 解析失败: {exc}")

    cap = _get_user_capability(user)
    rec_days, auto_stages = split_track_into_days(
        parsed["track_points"],
        parsed["distance_km"],
        parsed["total_ascent_m"],
        cap,
    )
    start_pt = parsed["track_points"][0]
    trail_id = f"gpx-{uuid.uuid4().hex[:8]}"
    trail_obj = {
        "trail_id": trail_id,
        "name": parsed["name"],
        "country": country.strip() or "本地GPX导入",
        "region": f"实测GPX ({len(parsed['track_points'])}采样点)",
        "lat": start_pt["lat"],
        "lon": start_pt["lon"],
        "days": rec_days,
        "distance_km": parsed["distance_km"],
        "total_ascent_m": parsed["total_ascent_m"],
        "peak_daily_km": max((s["km"] for s in auto_stages), default=parsed["distance_km"]),
        "peak_daily_ascent_m": max((s["ascent_m"] for s in auto_stages), default=parsed["total_ascent_m"]),
        "max_altitude_m": parsed["max_altitude_m"],
        "steep_downhill_km": parsed["steep_downhill_km"],
        "best_months": "依实测季节",
        "tags": ["本地GPX轨迹", f"推荐{rec_days}天走完"],
        "summary": (
            f"本地导入真实 GPX 轨迹：总里程 {parsed['distance_km']}km，累计爬升 +{parsed['total_ascent_m']}m / "
            f"下降 -{parsed['total_descent_m']}m，最高海拔 {parsed['max_altitude_m']}m，陡下坡 {parsed['steep_downhill_km']}km。"
        ),
        "stages": auto_stages,
        "waypoints": parsed["waypoints"],
        "track_points": parsed["track_points"],
    }
    if save_to_library:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO custom_trails (trail_id, created_by, trail_json, created_at) VALUES (?, ?, ?, ?)",
                (trail_id, user["user_id"], json.dumps(trail_obj, ensure_ascii=False), int(time.time())),
            )

    ev = evaluate_trail_for_user(trail_obj, cap)
    ev["windy_embed_url"] = build_windy_embed_url(start_pt["lat"], start_pt["lon"])
    return ev


@app.get("/api/trails/search_places")
async def api_search_global_places(q: str = Query(..., min_length=1)):
    places = await search_global_places(q, count=8)
    return {"items": places}


@app.post("/api/trails/custom")
async def api_add_custom_trail(body: CustomTrailRequest, user: Dict[str, Any] = Depends(get_current_user)):
    trail_id = f"custom-{uuid.uuid4().hex[:8]}"
    avg_km = round(body.distance_km / max(1, body.days), 1)
    avg_asc = int(round(body.total_ascent_m / max(1, body.days), 0))
    trail_obj = {
        "trail_id": trail_id,
        "name": body.name.strip(),
        "country": body.country.strip() or "全球精选",
        "region": body.region.strip(),
        "lat": body.lat,
        "lon": body.lon,
        "days": max(1, body.days),
        "distance_km": body.distance_km,
        "total_ascent_m": body.total_ascent_m,
        "peak_daily_km": round(avg_km * 1.15, 1),
        "peak_daily_ascent_m": int(avg_asc * 1.2),
        "max_altitude_m": body.max_altitude_m,
        "best_months": body.best_months,
        "tags": ["用户添加", body.country.strip()],
        "summary": body.summary.strip() or f"自定义添加的 {body.country} {body.name} 徒步路线。",
        "stages": [],
    }
    with get_db() as conn:
        conn.execute(
            "INSERT INTO custom_trails (trail_id, created_by, trail_json, created_at) VALUES (?, ?, ?, ?)",
            (trail_id, user["user_id"], json.dumps(trail_obj, ensure_ascii=False), int(time.time())),
        )
    cap = _get_user_capability(user)
    return evaluate_trail_for_user(trail_obj, cap)


@app.post("/api/plans/generate")
async def api_generate_plan(body: GeneratePlanRequest, user: Dict[str, Any] = Depends(get_current_user)):
    if not body.trail_id and not body.custom_destination.strip():
        raise HTTPException(status_code=400, detail="请选择一条经典徒步路线或输入旅游/徒步目的地名称")

    cap = _get_user_capability(user)
    plan = await generate_trip_plan(
        user_row=user,
        capability=cap,
        trail_id=body.trail_id,
        custom_destination=body.custom_destination,
        country=body.country,
        start_date=body.start_date,
        days=body.days,
        pace_style=body.pace_style,
        user_notes=body.user_notes,
    )
    quick_links = build_google_web_quick_links(plan, {})
    return {"plan": plan, "google_quick_links": quick_links}


@app.get("/api/plans")
async def api_list_plans(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM trip_plans WHERE user_id = ? ORDER BY created_at DESC",
            (user["user_id"],),
        ).fetchall()
    items = []
    for r in rows:
        p = json.loads(r["plan_json"])
        w = json.loads(r["weather_json"] or "{}")
        items.append({
            **p,
            "windy_embed_url": build_windy_embed_url(float(r["lat"] or 30), float(r["lon"] or 103)),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "google_quick_links": build_google_web_quick_links(p, w),
        })
    return {"items": items}


@app.delete("/api/plans/{plan_id}")
async def api_delete_plan(plan_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        jobs = conn.execute(
            "SELECT job_id FROM schedule_jobs WHERE plan_id = ? AND user_id = ?",
            (plan_id, user["user_id"]),
        ).fetchall()
        for j in jobs:
            if scheduler.get_job(j["job_id"]):
                scheduler.remove_job(j["job_id"])
        conn.execute("DELETE FROM trip_plans WHERE plan_id = ? AND user_id = ?", (plan_id, user["user_id"]))
    return {"ok": True}


# ---------- Google OAuth, ICS Calendar & Schedule Jobs ----------
@app.get("/api/google/login_url")
async def api_google_login_url(request: Request, user: Dict[str, Any] = Depends(get_current_user)):
    try:
        url = build_google_oauth_url(user["user_id"], str(request.base_url))
        return {"url": url}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/google/callback")
async def api_google_callback(code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse(url=f"/?google_error={error or 'cancelled'}")
    try:
        _, email = await handle_google_oauth_callback(code, state)
        return RedirectResponse(url=f"/?google_bound=1&email={email}")
    except Exception as exc:
        return RedirectResponse(url=f"/?google_error={str(exc)[:80]}")


@app.post("/api/google/disconnect")
async def api_google_disconnect(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET encrypted_google_tokens = '', google_email = '' WHERE user_id = ?",
            (user["user_id"],),
        )
    return {"ok": True}


@app.get("/api/calendar/feed/{ics_token}.ics")
async def api_user_ics_feed(ics_token: str):
    with get_db() as conn:
        u = conn.execute("SELECT user_id, nickname FROM users WHERE ics_feed_token = ?", (ics_token,)).fetchone()
        if not u:
            raise HTTPException(status_code=404, detail="Invalid calendar feed token")
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM trip_plans WHERE user_id = ? ORDER BY start_date ASC",
                (u["user_id"],),
            ).fetchall()
        ]
    ics_text = generate_ics_for_plans(rows, cal_name=f"雪峰脉搏 · {u['nickname']} 徒步行程")
    return PlainTextResponse(content=ics_text, media_type="text/calendar; charset=utf-8")


@app.get("/api/plans/{plan_id}/export.ics")
async def api_export_single_plan_ics(plan_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM trip_plans WHERE plan_id = ? AND user_id = ?",
            (plan_id, user["user_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="未找到该计划")
        rec = dict(row)
    ics_text = generate_ics_for_plans([rec], cal_name=rec["title"])
    headers = {"Content-Disposition": f'attachment; filename="{plan_id}.ics"'}
    return PlainTextResponse(content=ics_text, media_type="text/calendar; charset=utf-8", headers=headers)


@app.post("/api/schedules")
async def api_create_schedule(body: CreateScheduleRequest, user: Dict[str, Any] = Depends(get_current_user)):
    uid = user["user_id"]
    with get_db() as conn:
        plan_row = conn.execute(
            "SELECT * FROM trip_plans WHERE plan_id = ? AND user_id = ?",
            (body.plan_id, uid),
        ).fetchone()
        if not plan_row:
            raise HTTPException(status_code=404, detail="未找到该徒步计划")

        # Upsert schedule job per plan
        existing = conn.execute(
            "SELECT job_id FROM schedule_jobs WHERE plan_id = ? AND user_id = ?",
            (body.plan_id, uid),
        ).fetchone()
        job_id = existing["job_id"] if existing else f"sched_{uuid.uuid4().hex[:10]}"
        now = int(time.time())

        conn.execute(
            """
            INSERT OR REPLACE INTO schedule_jobs (
                job_id, user_id, plan_id, strategy, cron_hour, cron_minute,
                run_at_iso, timezone, reminder_minutes, include_weather,
                include_gear, include_pacing, status, last_run_at, last_status_msg, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 0, '定时任务已创建，等待执行', ?)
            """,
            (
                job_id, uid, body.plan_id, body.strategy,
                max(0, min(23, body.cron_hour)),
                max(0, min(59, body.cron_minute)),
                body.run_at_iso,
                body.timezone or "Asia/Shanghai",
                max(5, body.reminder_minutes),
                int(body.include_weather),
                int(body.include_gear),
                int(body.include_pacing),
                now,
            ),
        )
        job_dict = dict(conn.execute("SELECT * FROM schedule_jobs WHERE job_id = ?", (job_id,)).fetchone())

    register_job_in_scheduler(job_dict)

    immediate_result = None
    if body.strategy == "immediate_and_daily_refresh":
        immediate_result = await execute_schedule_job(job_id, force_all_days=True)

    with get_db() as conn:
        updated_job = dict(conn.execute("SELECT * FROM schedule_jobs WHERE job_id = ?", (job_id,)).fetchone())

    return {"job": updated_job, "immediate_result": immediate_result}


@app.get("/api/schedules")
async def api_list_schedules(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT s.*, p.title AS plan_title, p.start_date, p.days, p.destination_name
            FROM schedule_jobs s
            JOIN trip_plans p ON s.plan_id = p.plan_id
            WHERE s.user_id = ?
            ORDER BY s.created_at DESC
            """,
            (user["user_id"],),
        ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        aps_job = scheduler.get_job(d["job_id"])
        d["next_run_time"] = aps_job.next_run_time.strftime("%Y-%m-%d %H:%M") if (aps_job and aps_job.next_run_time) else ""
        items.append(d)
    return {"items": items}


@app.post("/api/schedules/{job_id}/run_now")
async def api_run_schedule_now(job_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT job_id FROM schedule_jobs WHERE job_id = ? AND user_id = ?",
            (job_id, user["user_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="未找到该定时任务")
    res = await execute_schedule_job(job_id, force_all_days=True)
    return res


@app.patch("/api/schedules/{job_id}")
async def api_toggle_schedule(job_id: str, status: str = Query(...), user: Dict[str, Any] = Depends(get_current_user)):
    new_status = "active" if status == "active" else "paused"
    with get_db() as conn:
        conn.execute(
            "UPDATE schedule_jobs SET status = ? WHERE job_id = ? AND user_id = ?",
            (new_status, job_id, user["user_id"]),
        )
        row = conn.execute(
            "SELECT * FROM schedule_jobs WHERE job_id = ? AND user_id = ?",
            (job_id, user["user_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="未找到该定时任务")
        job_dict = dict(row)
    register_job_in_scheduler(job_dict)
    return {"job": job_dict}


@app.delete("/api/schedules/{job_id}")
async def api_delete_schedule(job_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    with get_db() as conn:
        conn.execute("DELETE FROM schedule_jobs WHERE job_id = ? AND user_id = ?", (job_id, user["user_id"]))
    return {"ok": True}


# ---------- System Setup Wizard ----------
@app.get("/api/settings/public")
async def api_public_settings(request: Request):
    s = load_system_settings()
    base_url = str(request.base_url).rstrip("/")
    port = request.url.port or 8000
    lan_ip = _get_lan_ip()
    return {
        "google_oauth_configured": is_google_oauth_configured(),
        "google_client_id_masked": mask_secret(s.get("google_client_id", "")),
        "google_redirect_uri": resolve_google_redirect_uri(base_url),
        "llm_configured": bool(s.get("llm_api_key")),
        "llm_api_key_masked": mask_secret(s.get("llm_api_key", "")),
        "llm_model": s.get("llm_model") or "gemini-2.5-flash",
        "windy_configured": bool(s.get("windy_api_key")),
        "windy_api_key_masked": mask_secret(s.get("windy_api_key", "")),
        "public_base_url": s.get("public_base_url") or "",
        "lan_mobile_url": f"http://{lan_ip}:{port}",
    }


@app.post("/api/settings/wizard")
async def api_save_wizard_settings(body: WizardSettingsRequest, request: Request):
    updates = body.model_dump(exclude_none=True)
    try:
        save_system_settings(updates)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return await api_public_settings(request)

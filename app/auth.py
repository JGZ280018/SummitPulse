import json
import time
import uuid
from typing import Any, Dict, Optional

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request

from .config import get_jwt_secret, get_or_create_secret_key
from .database import ensure_ics_token, get_db

JWT_ALGO = "HS256"
TOKEN_TTL_SECONDS = 30 * 24 * 3600  # 30 days


def _fernet() -> Fernet:
    return Fernet(get_or_create_secret_key().encode("utf-8"))


def encrypt_str(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode("utf-8")).decode("utf-8")


def decrypt_str(cipher: str) -> str:
    if not cipher:
        return ""
    try:
        return _fernet().decrypt(cipher.encode("utf-8")).decode("utf-8")
    except Exception:
        return ""


def create_session_jwt(user_id: str, is_guest: bool = False) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "guest": bool(is_guest),
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGO)


def decode_session_jwt(token: str) -> Dict[str, Any]:
    try:
        return jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGO])
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"登录状态已失效，请重新登录或进入游客模式 ({exc})")


def get_current_user(request: Request) -> Dict[str, Any]:
    auth_header = request.headers.get("Authorization", "")
    token = ""
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif "session_token" in request.cookies:
        token = request.cookies["session_token"]
    elif "token" in request.query_params:
        token = request.query_params["token"]

    if not token:
        raise HTTPException(status_code=401, detail="未登录，请使用高驰账号登录或开启游客模式")

    claims = decode_session_jwt(token)
    user_id = claims.get("sub")
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="用户不存在或会话已过期")
        user_dict = dict(row)
        if not user_dict.get("ics_feed_token"):
            user_dict["ics_feed_token"] = ensure_ics_token(conn, user_id)
        return user_dict


def create_guest_user(tier: str = "intermediate", nickname: str = "") -> Dict[str, Any]:
    guest_id = f"guest_{uuid.uuid4().hex[:12]}"
    now = int(time.time())
    tier_labels = {
        "beginner": "游客体验 · 轻装休闲行者",
        "intermediate": "游客体验 · 进阶山地驴友",
        "advanced": "游客体验 · 高山重装玩家",
    }
    tier = tier if tier in tier_labels else "intermediate"
    display_name = nickname.strip() or tier_labels[tier]
    ics_token = uuid.uuid4().hex

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO users (
                user_id, account_masked, nickname, is_guest, guest_tier,
                coros_region, ics_feed_token, created_at
            ) VALUES (?, ?, ?, 1, ?, 'guest', ?, ?)
            """,
            (guest_id, "游客免登录模式", display_name, tier, ics_token, now),
        )
        # Seed realistic sample hiking activities so guest mode has rich charts & demo tracks immediately
        _seed_guest_sample_activities(conn, guest_id, tier)
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (guest_id,)).fetchone()
        return dict(row)


def _seed_guest_sample_activities(conn, user_id: str, tier: str):
    scale = {"beginner": 0.6, "intermediate": 1.0, "advanced": 1.45}.get(tier, 1.0)
    vo2 = {"beginner": 42.0, "intermediate": 50.0, "advanced": 58.0}.get(tier, 50.0)
    conn.execute("UPDATE users SET vo2max = ? WHERE user_id = ?", (vo2, user_id))

    samples = [
        ("sample_1", 104, 20261124, "示例 · 四姑娘山海子沟徒步", 18500 * scale, 980 * scale, 940 * scale, 3920 if scale >= 1 else 2600, 3150 if scale >= 1 else 1900, 21600 * scale, 128, 164, 96, 165, 3.6, [(30.992, 102.835, 3200, 5, 115), (31.001, 102.848, 3550, 14, 138), (31.012, 102.861, 3880, 18, 156), (31.004, 102.849, 3520, -13, 124), (30.992, 102.835, 3200, -10, 112)]),
        ("sample_2", 104, 20261110, "示例 · 括苍山脊线穿越", 14200 * scale, 820 * scale, 810 * scale, 1382, 560, 16200 * scale, 122, 158, 102, 140, 3.3, [(28.810, 120.915, 580, 8, 110), (28.822, 120.926, 980, 15, 136), (28.831, 120.935, 1380, 16, 150), (28.820, 120.923, 920, -14, 121), (28.810, 120.915, 585, -9, 108)]),
        ("sample_3", 104, 20261026, "示例 · 徽杭古道背靠背 Day1", 19800 * scale, 1050 * scale, 760 * scale, 1050, 280, 20400 * scale, 125, 161, 100, 172, 3.8, [(30.058, 118.672, 310, 6, 112), (30.072, 118.701, 740, 12, 134), (30.085, 118.732, 1050, 15, 152), (30.092, 118.752, 790, -11, 119)]),
        ("sample_4", 104, 20261027, "示例 · 徽杭古道背靠背 Day2", 15600 * scale, 690 * scale, 920 * scale, 1120, 320, 16800 * scale, 119, 152, 98, 135, 3.2, [(30.092, 118.752, 790, 9, 114), (30.105, 118.771, 1120, 14, 142), (30.118, 118.795, 520, -16, 126), (30.125, 118.810, 320, -8, 110)]),
        ("sample_5", 100, 20261118, "示例 · 城市有氧耐力跑", 10000 * scale, 65, 65, 45, 18, 3300 * scale, 146, 171, 174, 118, 3.5, []),
        ("sample_6", 100, 20261104, "示例 · 节奏跑训练", 8200 * scale, 42, 42, 38, 15, 2650 * scale, 151, 176, 178, 110, 3.4, []),
    ]

    for lid, st, dt, name, dist, asc, desc, max_e, min_e, t_sec, hr, mhr, cad, load, ae, pts in samples:
        track_pts = []
        for idx, p in enumerate(pts):
            track_pts.append({
                "d_km": round((dist / 1000.0) * (idx / max(1, len(pts) - 1)), 2),
                "lat": p[0],
                "lon": p[1],
                "ele": round(p[2], 1),
                "slope": p[3],
                "hr": p[4],
            })
        stream_metrics = {
            "steep_downhill_km_le_minus8pct": round((dist / 1000.0) * 0.28, 2),
            "very_steep_downhill_km_le_minus15pct": round((dist / 1000.0) * 0.11, 2),
            "vam_m_per_hr": round(asc / max(0.8, (t_sec / 3600.0) * 0.48), 0),
            "steep_descent_rate_m_per_hr": round(desc / max(0.6, (t_sec / 3600.0) * 0.36), 0),
        } if st == 104 else {}

        conn.execute(
            """
            INSERT OR REPLACE INTO activities (
                user_id, label_id, sport_type, mode, sub_mode, date_int, start_time,
                name, distance_m, ascent_m, descent_m, max_elev_m, min_elev_m,
                total_time_s, workout_time_s, avg_hr, max_hr, avg_cadence,
                avg_speed, calories_kcal, training_load, aerobic_effect, vo2max,
                device_name, stream_metrics_json, track_points_json, has_detail
            ) VALUES (?, ?, ?, 16, 1, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, '示例设备 (游客模式)', ?, ?, ?)
            """,
            (
                user_id, lid, st, dt, name, round(dist, 1), round(asc, 1), round(desc, 1),
                round(max_e, 1), round(min_e, 1), round(t_sec, 1), round(t_sec * 0.9, 1),
                hr, mhr, cad, round(dist * 0.065, 0), int(load), ae, vo2,
                json.dumps(stream_metrics), json.dumps(track_pts), 1 if track_pts else 0,
            ),
        )

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DATA_DIR

DB_PATH = DATA_DIR / "coros_hub.db"


@contextmanager
def get_db():
    conn = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                account_masked TEXT NOT NULL,
                nickname TEXT NOT NULL,
                avatar_url TEXT DEFAULT '',
                is_guest INTEGER DEFAULT 0,
                guest_tier TEXT DEFAULT 'intermediate',
                coros_region TEXT DEFAULT 'cn',
                encrypted_coros_token TEXT DEFAULT '',
                encrypted_coros_creds TEXT DEFAULT '',
                encrypted_google_tokens TEXT DEFAULT '',
                google_email TEXT DEFAULT '',
                ics_feed_token TEXT UNIQUE,
                vo2max REAL DEFAULT 0,
                custom_profile_json TEXT DEFAULT '{}',
                capability_cache_json TEXT DEFAULT '{}',
                last_sync_at INTEGER DEFAULT 0,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS activities (
                user_id TEXT NOT NULL,
                label_id TEXT NOT NULL,
                sport_type INTEGER NOT NULL,
                mode INTEGER DEFAULT 0,
                sub_mode INTEGER DEFAULT 0,
                date_int INTEGER NOT NULL,
                start_time INTEGER DEFAULT 0,
                name TEXT NOT NULL,
                distance_m REAL DEFAULT 0,
                ascent_m REAL DEFAULT 0,
                descent_m REAL DEFAULT 0,
                max_elev_m REAL DEFAULT 0,
                min_elev_m REAL DEFAULT 0,
                total_time_s REAL DEFAULT 0,
                workout_time_s REAL DEFAULT 0,
                avg_hr INTEGER DEFAULT 0,
                max_hr INTEGER DEFAULT 0,
                avg_cadence INTEGER DEFAULT 0,
                avg_speed REAL DEFAULT 0,
                calories_kcal REAL DEFAULT 0,
                training_load INTEGER DEFAULT 0,
                aerobic_effect REAL DEFAULT 0,
                vo2max REAL DEFAULT 0,
                device_name TEXT DEFAULT '',
                raw_summary_json TEXT DEFAULT '{}',
                stream_metrics_json TEXT DEFAULT '{}',
                track_points_json TEXT DEFAULT '[]',
                has_detail INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, label_id),
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_activities_user_date
            ON activities(user_id, date_int DESC);

            CREATE TABLE IF NOT EXISTS trip_plans (
                plan_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                country TEXT DEFAULT '',
                region TEXT DEFAULT '',
                destination_name TEXT NOT NULL,
                lat REAL DEFAULT 0,
                lon REAL DEFAULT 0,
                max_altitude_m REAL DEFAULT 0,
                start_date TEXT NOT NULL,
                days INTEGER NOT NULL,
                difficulty_match TEXT DEFAULT 'matched',
                match_score INTEGER DEFAULT 80,
                plan_json TEXT NOT NULL,
                weather_json TEXT DEFAULT '{}',
                calendar_event_ids_json TEXT DEFAULT '{}',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_plans_user
            ON trip_plans(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS schedule_jobs (
                job_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                plan_id TEXT NOT NULL,
                strategy TEXT NOT NULL,
                cron_hour INTEGER DEFAULT 7,
                cron_minute INTEGER DEFAULT 0,
                run_at_iso TEXT DEFAULT '',
                timezone TEXT DEFAULT 'Asia/Shanghai',
                reminder_minutes INTEGER DEFAULT 30,
                include_weather INTEGER DEFAULT 1,
                include_gear INTEGER DEFAULT 1,
                include_pacing INTEGER DEFAULT 1,
                status TEXT DEFAULT 'active',
                last_run_at INTEGER DEFAULT 0,
                last_status_msg TEXT DEFAULT '',
                created_at INTEGER NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
                FOREIGN KEY (plan_id) REFERENCES trip_plans(plan_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS custom_trails (
                trail_id TEXT PRIMARY KEY,
                created_by TEXT DEFAULT '',
                trail_json TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )


def ensure_ics_token(conn: sqlite3.Connection, user_id: str) -> str:
    row = conn.execute("SELECT ics_feed_token FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if row and row["ics_feed_token"]:
        return row["ics_feed_token"]
    token = uuid.uuid4().hex
    conn.execute("UPDATE users SET ics_feed_token = ? WHERE user_id = ?", (token, user_id))
    return token

import datetime
import json
import time
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from .calendar_sync import sync_plan_to_google_calendar
from .database import get_db
from .weather import fetch_trip_weather

scheduler = AsyncIOScheduler()


async def execute_schedule_job(job_id: str, force_all_days: bool = False) -> Dict[str, Any]:
    with get_db() as conn:
        job_row = conn.execute("SELECT * FROM schedule_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if not job_row:
            return {"ok": False, "message": "定时任务不存在"}
        job = dict(job_row)

        plan_row = conn.execute(
            "SELECT * FROM trip_plans WHERE plan_id = ? AND user_id = ?",
            (job["plan_id"], job["user_id"]),
        ).fetchone()
        if not plan_row:
            return {"ok": False, "message": "关联的徒步计划已被删除"}
        plan_rec = dict(plan_row)
        plan_data = json.loads(plan_rec["plan_json"])

    # 1. Refresh latest mountain weather from Open-Meteo for the plan's destination & elevation
    fresh_weather = await fetch_trip_weather(
        lat=float(plan_rec["lat"]),
        lon=float(plan_rec["lon"]),
        start_date=plan_rec["start_date"],
        days=int(plan_rec["days"]),
        target_altitude_m=float(plan_rec["max_altitude_m"]) * 0.85,
    )

    # Update embedded weather inside daily_itinerary as well
    for item in plan_data.get("daily_itinerary") or []:
        if item["date"] in fresh_weather:
            item["weather"] = fresh_weather[item["date"]]

    now_ts = int(time.time())
    with get_db() as conn:
        conn.execute(
            "UPDATE trip_plans SET plan_json = ?, weather_json = ?, updated_at = ? WHERE plan_id = ?",
            (
                json.dumps(plan_data, ensure_ascii=False),
                json.dumps(fresh_weather, ensure_ascii=False),
                now_ts,
                job["plan_id"],
            ),
        )

    # 2. Determine which days to push to Google Calendar based on strategy
    strategy = job["strategy"]
    target_dates: Optional[List[str]] = None
    today_iso = datetime.date.today().isoformat()
    tomorrow_iso = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    if not force_all_days and strategy == "daily_push":
        # If scheduled in evening (>= 16:00), push tomorrow's hike; if morning, push today's hike
        target_day = tomorrow_iso if int(job["cron_hour"]) >= 16 else today_iso
        plan_dates = [d["date"] for d in plan_data.get("daily_itinerary") or []]
        target_dates = [target_day] if target_day in plan_dates else [plan_dates[0]]

    sync_res = await sync_plan_to_google_calendar(
        user_id=job["user_id"],
        plan_id=job["plan_id"],
        weather_map=fresh_weather,
        target_dates=target_dates,
        timezone=job.get("timezone") or "Asia/Shanghai",
        reminder_minutes=int(job.get("reminder_minutes") or 30),
        include_weather=bool(job.get("include_weather", 1)),
        include_pacing=bool(job.get("include_pacing", 1)),
        include_gear=bool(job.get("include_gear", 1)),
    )

    # Mark one-shot jobs or expired trips completed
    end_dt = datetime.date.fromisoformat(plan_rec["start_date"]) + datetime.timedelta(days=int(plan_rec["days"]))
    new_status = job["status"]
    if strategy == "scheduled_once" and not force_all_days:
        new_status = "completed"
    elif datetime.date.today() > end_dt:
        new_status = "completed"
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)

    msg = f"[{datetime.datetime.now().strftime('%m-%d %H:%M')}] {sync_res['message']}"
    with get_db() as conn:
        conn.execute(
            "UPDATE schedule_jobs SET status = ?, last_run_at = ?, last_status_msg = ? WHERE job_id = ?",
            (new_status, now_ts, msg, job_id),
        )

    return {"ok": True, "status": new_status, "message": msg, "sync_detail": sync_res}


def register_job_in_scheduler(job: Dict[str, Any]):
    job_id = job["job_id"]
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    if job.get("status") != "active":
        return

    tz = job.get("timezone") or "Asia/Shanghai"
    strategy = job.get("strategy")
    if strategy in ("immediate_and_daily_refresh", "daily_push"):
        trigger = CronTrigger(
            hour=int(job.get("cron_hour", 7)),
            minute=int(job.get("cron_minute", 0)),
            timezone=tz,
        )
        scheduler.add_job(
            execute_schedule_job,
            trigger=trigger,
            id=job_id,
            args=[job_id],
            replace_existing=True,
            misfire_grace_time=3600,
        )
    elif strategy == "scheduled_once" and job.get("run_at_iso"):
        try:
            run_dt = datetime.datetime.fromisoformat(job["run_at_iso"])
            if run_dt > datetime.datetime.now(run_dt.tzinfo):
                scheduler.add_job(
                    execute_schedule_job,
                    trigger=DateTrigger(run_date=run_dt, timezone=tz),
                    id=job_id,
                    args=[job_id],
                    replace_existing=True,
                )
        except Exception:
            pass


def start_scheduler():
    if not scheduler.running:
        scheduler.start()
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM schedule_jobs WHERE status = 'active'").fetchall()
        for r in rows:
            register_job_in_scheduler(dict(r))


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)

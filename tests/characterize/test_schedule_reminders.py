"""Focused characterization tests for optional local schedule reminders.

Uses only synthetic tempfile SQLite databases and synthetic clocks.
Never touches production data/ or config/.
"""
from __future__ import annotations

from pathlib import Path

from flask import Flask
import pytest

from server.blueprints.schedule_bp import schedule_bp
from server.repositories import db as repo_db
from server.repositories import schedule_repo
from server.schema import ensure_schedule_schema
from server.services import schedule as schedule_service


REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEDULE_JS = REPO_ROOT / "static" / "modules" / "schedule" / "index.js"
INDEX_HTML = REPO_ROOT / "src" / "index.html"


@pytest.fixture
def reminder_app(tmp_path):
    db_path = str(tmp_path / "synthetic_schedule.db")
    conn = repo_db.connect(db_path)
    try:
        ensure_schedule_schema(conn)
    finally:
        conn.close()

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["_db_path"] = db_path
    app.extensions["sal"] = {"db_path": db_path}
    app.register_blueprint(schedule_bp)
    return app


def test_default_off_and_no_side_effects(reminder_app):
    client = reminder_app.test_client()

    res = client.get("/api/schedule/reminders/settings")
    assert res.status_code == 200
    data = res.get_json()
    assert data["enabled"] is False
    assert data["lead_minutes"] == 10
    assert data["updated_at"] is None

    # Seed a weekly entry on Wednesday (2026-12-30 -> weekday 2) for am1 (08:00)
    r = client.post(
        "/api/schedule/weekly",
        json={"day_of_week": 2, "slot_id": "am1", "activity": "数学复习"},
    )
    assert r.status_code == 200

    due = client.get("/api/schedule/reminders/due?now=2026-12-30T07:55:00")
    assert due.status_code == 200
    payload = due.get_json()
    assert payload["enabled"] is False
    assert payload["reminders"] == []
    assert payload["deduped_count"] == 0

    # Enabling later should still deliver the occurrence (disabled poll must not record it)
    saved = client.post(
        "/api/schedule/reminders/settings",
        json={"enabled": True, "lead_minutes": 10},
    )
    assert saved.status_code == 200
    due2 = client.get("/api/schedule/reminders/due?now=2026-12-30T07:55:00")
    assert due2.status_code == 200
    assert len(due2.get_json()["reminders"]) == 1


def test_settings_validation_enable_lead_and_disable(reminder_app):
    client = reminder_app.test_client()

    # Reject non-boolean enabled and out-of-range lead_minutes
    bad_payloads = [
        {"enabled": "true", "lead_minutes": 10},
        {"enabled": True, "lead_minutes": -1},
        {"enabled": True, "lead_minutes": 181},
        {"enabled": True, "lead_minutes": True},
        {"enabled": True, "lead_minutes": "15"},
    ]
    for bad in bad_payloads:
        res = client.post("/api/schedule/reminders/settings", json=bad)
        assert res.status_code == 400, f"expected 400 for {bad}"

    # Explicit enable with custom lead time
    res = client.post(
        "/api/schedule/reminders/settings",
        json={"enabled": True, "lead_minutes": 15},
    )
    assert res.status_code == 200
    assert res.get_json()["enabled"] is True
    assert res.get_json()["lead_minutes"] == 15

    # Read back
    got = client.get("/api/schedule/reminders/settings").get_json()
    assert got["enabled"] is True
    assert got["lead_minutes"] == 15

    # Explicit disable
    res = client.post(
        "/api/schedule/reminders/settings",
        json={"enabled": False, "lead_minutes": 15},
    )
    assert res.status_code == 200
    assert res.get_json()["enabled"] is False
    got = client.get("/api/schedule/reminders/settings").get_json()
    assert got["enabled"] is False
    assert got["lead_minutes"] == 15


def test_window_and_weekly_daily_precedence(reminder_app):
    client = reminder_app.test_client()

    client.post(
        "/api/schedule/reminders/settings",
        json={"enabled": True, "lead_minutes": 10},
    )
    # Weekly entry on Wednesday (2026-12-30) am1 (08:00)
    client.post(
        "/api/schedule/weekly",
        json={"day_of_week": 2, "slot_id": "am1", "activity": "每周课程"},
    )
    # Daily override for same slot
    client.post(
        "/api/schedule/daily",
        json={"date": "2026-12-30", "slot_id": "am1", "activity": "临时实验"},
    )

    # Too early (07:49 < 07:50)
    assert client.get("/api/schedule/reminders/due?now=2026-12-30T07:49:00").get_json()["reminders"] == []

    # At exact start (08:00 is outside [07:50, 08:00) for lead_minutes=10)
    assert client.get("/api/schedule/reminders/due?now=2026-12-30T08:00:00").get_json()["reminders"] == []

    # Inside window -> daily overrides weekly
    due = client.get("/api/schedule/reminders/due?now=2026-12-30T07:50:00").get_json()
    assert len(due["reminders"]) == 1
    item = due["reminders"][0]
    assert item["activity"] == "临时实验"
    assert item["source"] == "daily"
    assert item["slot_id"] == "am1"

    # Next Wednesday (2027-01-06) falls back to weekly
    due_next = client.get("/api/schedule/reminders/due?now=2027-01-06T07:50:00").get_json()
    assert len(due_next["reminders"]) == 1
    assert due_next["reminders"][0]["activity"] == "每周课程"
    assert due_next["reminders"][0]["source"] == "weekly"

    # Zero lead_minutes fires within [start, start + 5m)
    client.post(
        "/api/schedule/reminders/settings",
        json={"enabled": True, "lead_minutes": 0},
    )
    client.post(
        "/api/schedule/daily",
        json={"date": "2026-12-30", "slot_id": "am2", "activity": "整点复习"},
    )
    assert client.get("/api/schedule/reminders/due?now=2026-12-30T08:59:00").get_json()["reminders"] == []
    due_zero = client.get("/api/schedule/reminders/due?now=2026-12-30T09:00:00").get_json()
    assert len(due_zero["reminders"]) == 1
    assert due_zero["reminders"][0]["slot_id"] == "am2"


def test_dedup_per_occurrence_no_repeated_disturbance(reminder_app):
    client = reminder_app.test_client()

    client.post(
        "/api/schedule/reminders/settings",
        json={"enabled": True, "lead_minutes": 10},
    )
    client.post(
        "/api/schedule/weekly",
        json={"day_of_week": 2, "slot_id": "pm1", "activity": "英语阅读"},
    )

    first = client.get("/api/schedule/reminders/due?now=2026-12-30T13:52:00").get_json()
    assert len(first["reminders"]) == 1
    assert first["deduped_count"] == 0

    second = client.get("/api/schedule/reminders/due?now=2026-12-30T13:55:00").get_json()
    assert second["reminders"] == []
    assert second["deduped_count"] == 1

    # Updating the same date+slot to a daily entry must NOT re-trigger the already delivered occurrence
    client.post(
        "/api/schedule/daily",
        json={"date": "2026-12-30", "slot_id": "pm1", "activity": "英语阅读（改）"},
    )
    third = client.get("/api/schedule/reminders/due?now=2026-12-30T13:58:00").get_json()
    assert third["reminders"] == []
    assert third["deduped_count"] == 1


def test_existing_schedule_endpoints_and_data_preserved(reminder_app):
    client = reminder_app.test_client()

    # Pre-populate existing user data
    assert client.post(
        "/api/schedule/weekly",
        json={"day_of_week": 0, "slot_id": "am1", "activity": "高数"},
    ).status_code == 200
    assert client.post(
        "/api/schedule/daily",
        json={"date": "2026-12-28", "slot_id": "am2", "activity": "背单词", "notes": "unit 3"},
    ).status_code == 200
    act_res = client.post(
        "/api/schedule/activities",
        json={"name": "晨跑", "type": "exercise", "duration_minutes": 30},
    )
    assert act_res.status_code == 200
    act_id = act_res.get_json()["id"]

    # Toggle reminders on and off
    client.post("/api/schedule/reminders/settings", json={"enabled": True, "lead_minutes": 5})
    client.post("/api/schedule/reminders/settings", json={"enabled": False, "lead_minutes": 5})

    # Verify all existing data and routes still match baseline behavior
    assert len(client.get("/api/schedule/slots").get_json()) == len(schedule_service.SCHEDULE_SLOTS)
    assert client.get("/api/schedule/weekly").get_json()["0"]["am1"]["activity"] == "高数"
    daily = client.get("/api/schedule/daily?date=2026-12-28").get_json()
    assert len(daily) == 1 and daily[0]["activity"] == "背单词" and daily[0]["notes"] == "unit 3"
    assert any(a["name"] == "晨跑" for a in client.get("/api/schedule/activities").get_json())
    assert client.delete(f"/api/schedule/activities/{act_id}").status_code == 200


def test_invalid_now_timestamp_rejected(reminder_app):
    client = reminder_app.test_client()
    res = client.get("/api/schedule/reminders/due?now=not-a-timestamp")
    assert res.status_code == 400
    assert "error" in res.get_json()


def test_schedule_page_entry_and_frontend_contracts():
    html = INDEX_HTML.read_text(encoding="utf-8")
    js = SCHEDULE_JS.read_text(encoding="utf-8")

    # Existing schedule page entry preserved
    assert 'id="page-schedule"' in html
    assert 'id="schedGrid"' in html

    # Reminder UI injected inside schedule owner with default-off, disable, and dedup
    for marker in (
        "schedReminderBar",
        "schedReminderEnabled",
        "schedReminderLead",
        "schedReminderSaveBtn",
        "loadReminderSettings",
        "saveReminderSettings",
        "checkDueReminders",
        "stopReminderPolling",
        "clearInterval",
        "seenOccurrences",
        "/api/schedule/reminders/settings",
        "/api/schedule/reminders/due",
    ):
        assert marker in js, f"missing {marker} in static/modules/schedule/index.js"

    # Existing renderSchedule request ordering stays before reminder loading
    slots_idx = js.index("api('/api/schedule/slots')")
    weekly_idx = js.index("api('/api/schedule/weekly')")
    daily_idx = js.index("api('/api/schedule/daily?date=' + ds)")
    reminder_idx = js.index("loadReminderSettings();")
    assert slots_idx < weekly_idx < daily_idx < reminder_idx

    # No external calendar/system notification APIs
    for forbidden in ("new Notification", "Notification.requestPermission", "EventSource", "WebSocket"):
        assert forbidden not in js

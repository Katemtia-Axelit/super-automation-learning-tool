"""server.blueprints.schedule_bp - schedule domain (Phase 2 / Todo 2, real BP).

Migrated from backend_api.py L2072-2255 (8 endpoints).

Routes:
  GET    /api/schedule/slots
  GET    /api/schedule/weekly
  POST   /api/schedule/weekly
  GET    /api/schedule/daily
  POST   /api/schedule/daily
  GET    /api/schedule/activities
  POST   /api/schedule/activities
  DELETE /api/schedule/activities/<int:act_id>

Thin handler pattern: parse JSON → call service → return JSON.
"""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from server.repositories import db as repo_db
from server.services import schedule as schedule_service


schedule_bp = Blueprint("schedule", __name__, url_prefix="/api")


def _conn():
    """Per-request connection through :mod:`server.repositories.db`."""
    return repo_db.connect(current_app.config.get("_db_path"))


# =============================================================================
# slots
# =============================================================================

@schedule_bp.route("/schedule/slots", methods=["GET"])
def get_schedule_slots():
    return jsonify(schedule_service.SCHEDULE_SLOTS)


# =============================================================================
# weekly schedule
# =============================================================================

@schedule_bp.route("/schedule/weekly", methods=["GET"])
def get_weekly_schedule():
    conn = _conn()
    try:
        return jsonify(schedule_service.get_weekly(conn))
    except Exception as e:
        return jsonify({"error": "日程表未就绪: " + str(e)}), 500
    finally:
        conn.close()


@schedule_bp.route("/schedule/weekly", methods=["POST"])
def save_weekly_schedule():
    data = request.json or {}
    payload, error = schedule_service.save_weekly_action(
        data.get("day_of_week"), data.get("slot_id"), data.get("activity")
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload)


# =============================================================================
# daily schedule
# =============================================================================

@schedule_bp.route("/schedule/daily", methods=["GET"])
def get_daily_schedule():
    conn = _conn()
    try:
        return jsonify(schedule_service.get_daily(conn, request.args.get("date")))
    except Exception as e:
        return jsonify({"error": "日程表未就绪: " + str(e)}), 500
    finally:
        conn.close()


@schedule_bp.route("/schedule/daily", methods=["POST"])
def save_daily_schedule():
    data = request.json or {}
    payload, error = schedule_service.save_daily_action(
        data.get("date"), data.get("slot_id"), data.get("activity"), data.get("notes")
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload)


# =============================================================================
# activities
# =============================================================================

@schedule_bp.route("/schedule/activities", methods=["GET"])
def get_activities():
    conn = _conn()
    try:
        return jsonify(schedule_service.list_activities(conn))
    finally:
        conn.close()


@schedule_bp.route("/schedule/activities", methods=["POST"])
def add_activity():
    data = request.json or {}
    payload, error = schedule_service.add_activity_action(
        data.get("name", ""),
        data.get("type"),
        data.get("duration_minutes", 30),
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@schedule_bp.route("/schedule/activities/<int:act_id>", methods=["DELETE"])
def delete_activity(act_id):
    payload, error = schedule_service.delete_activity_action(act_id)
    if error:
        return jsonify({"error": error}), 404
    return jsonify(payload)


# =============================================================================
# local optional schedule reminders
# =============================================================================

@schedule_bp.route("/schedule/reminders/settings", methods=["GET"])
def get_schedule_reminder_settings():
    conn = _conn()
    try:
        return jsonify(schedule_service.get_reminder_settings(conn))
    finally:
        conn.close()


@schedule_bp.route("/schedule/reminders/settings", methods=["POST"])
def save_schedule_reminder_settings():
    data = request.json or {}
    payload, error = schedule_service.save_reminder_settings_action(
        data.get("enabled"),
        data.get("lead_minutes"),
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@schedule_bp.route("/schedule/reminders/due", methods=["GET"])
def get_due_schedule_reminders():
    payload, error = schedule_service.check_due_reminders_action(
        request.args.get("now")
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload)


__all__ = ["schedule_bp"]


# =============================================================================
# Backward-compat legacy API names (verify_p0_cleanup.py T3 expects these)
# Maps old api_xxx function names to new Blueprint view functions.
# PEP 562 lazy access: forces backend_api import on first attribute access.
# =============================================================================
_BACKEND_API_NAMES = {
    "api_get_schedule_slots",
    "api_get_weekly_schedule",
    "api_save_weekly_schedule",
    "api_get_daily_schedule",
    "api_save_daily_schedule",
    "api_get_activities",
    "api_add_activity",
    "api_delete_activity",
}

_LEGACY_MAP = {
    "api_get_schedule_slots": get_schedule_slots,
    "api_get_weekly_schedule": get_weekly_schedule,
    "api_save_weekly_schedule": save_weekly_schedule,
    "api_get_daily_schedule": get_daily_schedule,
    "api_save_daily_schedule": save_daily_schedule,
    "api_get_activities": get_activities,
    "api_add_activity": add_activity,
    "api_delete_activity": delete_activity,
}


def __getattr__(name):
    """Provide `api_xxx` legacy attribute names for backward compatibility.

    `verify_p0_cleanup.py` T3 contract: stub BP module exposes legacy
    `api_xxx` names that force backend_api import on first access. Even
    though schedule_bp is now a real BP (not a stub), we keep the same
    lazy-import contract so external consumers see no change.
    """
    if name in _BACKEND_API_NAMES:
        # Legacy stub contract: importing backend_api on first attribute
        # access is the historical T3 invariant. The returned value is the
        # new Blueprint view function (not backend_api's wrapper).
        from server import backend_api  # noqa: F401  preserve P0 contract
        value = _LEGACY_MAP[name]
        globals()[name] = value  # cache (PEP 562 idiomatic)
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(list(_BACKEND_API_NAMES) + ["schedule_bp"])

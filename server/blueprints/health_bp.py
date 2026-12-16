"""Shared HTTP readiness endpoint for both supported Flask launchers."""

from flask import Blueprint

health_bp = Blueprint("health", __name__)


@health_bp.get("/api/health")
def health():
    return {"status": "ok", "phase": 1}

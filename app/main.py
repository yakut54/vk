"""vk-bot-api — HTTP-морда (пока health/status, далее управление)."""
from __future__ import annotations

import logging
import os

from fastapi import FastAPI
from sqlalchemy import text

from db import session_factory

log = logging.getLogger("api")

app = FastAPI(title="vk-bot-api", version="0.2.0")


@app.get("/")
def root() -> dict:
    return {"status": "ok", "message": "hello world", "service": "vk-bot-api",
            "host": os.uname().nodename}


@app.get("/health")
def health() -> dict:
    checks = {"api": "ok"}

    try:
        with session_factory()() as s:
            s.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["postgres"] = f"error: {exc.__class__.__name__}"

    ok = checks["api"] == "ok" and checks["postgres"] == "ok"
    return {"status": "healthy" if ok else "degraded", **checks}


@app.get("/version")
def version() -> dict:
    return {"version": app.version, "title": app.title}


@app.get("/status")
def status() -> dict:
    from db import Store
    with Store() as s:
        return {
            "groups": s.group_counts(),
            "posts": s.post_counts(),
            "ai": s.ai_usage_summary(),
        }
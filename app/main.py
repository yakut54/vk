"""vk-bot-api — каркас сервиса (пока Hello World)."""
from __future__ import annotations

import os

from fastapi import FastAPI

app = FastAPI(title="vk-bot-api", version="0.1.0")


@app.get("/")
def root() -> dict:
    return {
        "status": "ok",
        "message": "hello world",
        "service": "vk-bot-api",
        "host": os.uname().nodename,
    }


@app.get("/health")
def health() -> dict:
    return {"status": "healthy"}


@app.get("/version")
def version() -> dict:
    return {"version": app.version, "title": app.title}
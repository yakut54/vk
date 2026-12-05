"""Клиент VK API.

- Глобальный лимитер ~3 запроса/сек (официальное ограничение VK).
- Ретраи с бэкоффом на кодах 5/6/10, резкая остановка на 29 (flood control).
- execute(): упаковка до 25 вызовов в один HTTP-запрос + fallback на
  последовательные вызовы, если внутри execute упал один вызов.
"""
from __future__ import annotations

import logging
import random
import threading
import time

import requests

from config import settings

log = logging.getLogger("vk.client")

RETRY_CODES = {5, 6, 10}
FLOOD_CODES = {9, 29}             # 9 — лимит конкретного метода (wall.get и т.п.)
NO_ACCESS_CODES = {15, 201, 203, 210}
POST_DENIED_CODES = {15, 214, 201, 210, 203}

# Отдельные лимиты на «тяжёлые» методы (строже общих 3 rps)
METHOD_RPS = {
    "wall.get": 1.0,
    "wall.getComments": 0.5,
    "wall.createComment": 0.2,     # комментарии — максимум 1 в 5 секунд
    "groups.join": 0.05,
}


class VKError(Exception):
    def __init__(self, code, message, method=None):
        self.code = int(code or 0)
        self.message = message
        self.method = method
        super().__init__(f"VKError[{self.code}] {method or ''}: {message}")

    @property
    def is_retryable(self) -> bool:
        return self.code in RETRY_CODES

    @property
    def is_flood(self) -> bool:
        return self.code in FLOOD_CODES

    @property
    def is_no_access(self) -> bool:
        return self.code in NO_ACCESS_CODES

    @property
    def is_post_denied(self) -> bool:
        return self.code in POST_DENIED_CODES


class RateLimiter:
    def __init__(self, rps: float):
        self.min_interval = 1.0 / rps if rps > 0 else 0.0
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self, extra: float = 0.0) -> None:
        with self._lock:
            interval = self.min_interval + extra
            now = time.monotonic()
            if interval > 0 and now < self._next_allowed:
                time.sleep(self._next_allowed - now)
                now = time.monotonic()
            self._next_allowed = max(now, self._next_allowed) + interval


def _js(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _js_obj(params: dict) -> str:
    return "{" + ", ".join(f'"{k}": {_js(v)}' for k, v in params.items()) + "}"


class VKClient:
    API_URL = "https://api.vk.com/method/"

    def __init__(self, token: str | None = None, version: str | None = None,
                 rps: float | None = None, timeout: int = 20):
        self.token = token or settings.vk_token
        self.version = version or settings.vk_version
        self.rps = rps or settings.vk_rps
        self.timeout = timeout
        self.session = requests.Session()
        self.rl = RateLimiter(self.rps)
        self.method_limiters: dict[str, RateLimiter] = {}
        self.extra_delay = 0.0
        # учёт расхода вызовов (VK с 07.09.2026 режет по месячному лимиту методов)
        self.stats = {"requests": 0, "methods": 0}

    def _limiter_for(self, method: str) -> RateLimiter:
        if method not in self.method_limiters:
            rps = METHOD_RPS.get(method, self.rps)
            self.method_limiters[method] = RateLimiter(rps)
        return self.method_limiters[method]

    # ----------------------------------------------------------- базовый вызов
    def call(self, method: str, max_attempts: int = 5, **params):
        attempt = 0
        while True:
            attempt += 1
            self._limiter_for(method).wait(self.extra_delay)
            self.stats["requests"] += 1
            payload = {"access_token": self.token, "v": self.version, "lang": "ru"}
            payload.update({k: v for k, v in params.items() if v is not None})
            try:
                resp = self.session.post(
                    self.API_URL + method, data=payload, timeout=self.timeout)
                try:
                    data = resp.json()
                except ValueError:
                    raise VKError(0, f"не JSON (HTTP {resp.status_code}): {resp.text[:150]}", method)
            except requests.RequestException as exc:
                if attempt >= max_attempts:
                    raise VKError(0, f"сеть/HTTP: {exc}", method)
                time.sleep(min(2 ** attempt, 15) * 0.5 + random.random() + self.extra_delay)
                continue

            if "error" in data:
                err = data["error"]
                code = err.get("error_code", 0)
                msg = err.get("error_msg", "unknown")
                if code in RETRY_CODES and attempt < max_attempts:
                    self.extra_delay = min(1.0, self.extra_delay + 0.25)
                    time.sleep(0.4 * (2 ** (attempt - 1)) + random.random() + self.extra_delay)
                    continue
                if code in FLOOD_CODES and attempt < 4:
                    delay = 2.0 * (2 ** (attempt - 1)) + random.random()
                    log.warning("%s: flood control (%s) — пауза %.1f с, попытка %d/3",
                                method, code, delay, attempt)
                    time.sleep(delay)
                    self.extra_delay = min(1.5, self.extra_delay + 0.25)
                    continue
                raise VKError(code, msg, method)
            return data.get("response")

    # ----------------------------------------------------------- execute
    def execute(self, calls: list[tuple[str, dict]], chunk_size: int = 25) -> list:
        if not calls:
            return []
        self.stats["methods"] += len(calls)
        results: list = []
        for i in range(0, len(calls), chunk_size):
            results.extend(self._execute_chunk(calls[i:i + chunk_size]))
        return results

    def _execute_chunk(self, chunk: list[tuple[str, dict]]) -> list:
        lines = ["var out = [];"]
        for idx, (method, params) in enumerate(chunk):
            lines.append(f"var r{idx} = API.{method}({_js_obj(params)});")
            lines.append(f'out.push({{"i": {idx}, "ok": r{idx}}});')
        lines.append("return out;")
        code = "\n".join(lines)
        try:
            return self.call("execute", code=code)
        except VKError as exc:
            log.warning("execute упал (code=%s: %s) — пошаговый режим", exc.code, exc.message)
        out: list = []
        for method, params in chunk:
            try:
                out.append({"ok": self.call(method, **params)})
            except VKError as exc:
                out.append({"error": {"code": exc.code, "msg": exc.message}})
        return out

    # ----------------------------------------------------------- хелперы
    def me(self) -> dict:
        users = self.call("users.get")
        return users[0] if users else {}

    def group_info(self, gid):
        resp = self.call(
            "groups.getById", group_ids=str(gid),
            fields=("members_count,city,status,activity,description,verified,"
                    "is_closed,is_admin,admin_level,manager_role,wall"))
        items = []
        if isinstance(resp, dict):
            items = resp.get("groups") or []
        elif isinstance(resp, list):
            items = resp
        return items[0] if items else {}

    def resolve_screen(self, ref):
        if isinstance(ref, int):
            return ref
        ref = ref.strip()
        if ref.lstrip("-").isdigit():
            return int(ref)
        info = self.call("groups.getById", group_ids=ref, fields="members_count")
        if info:
            return int(info[0]["id"])
        return None

    def wall_page(self, owner_id: int, count: int = 100, offset: int = 0,
                  filter_: str = "all") -> dict:
        return self.call("wall.get", owner_id=owner_id, count=count, offset=offset,
                         filter=filter_)

    def wall_comments(self, owner_id: int, post_id: int, count: int = 10) -> dict:
        return self.call("wall.getComments", owner_id=owner_id, post_id=post_id,
                         count=count, sort="desc")

    def ping(self) -> dict:
        try:
            return {"ok": True, "user": self.me()}
        except VKError as exc:
            return {"ok": False, "error": str(exc)}
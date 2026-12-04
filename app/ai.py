"""DeepSeek (OpenAI-совместимый API): классификация постов."""
from __future__ import annotations

import json
import logging
import re
import time

import requests

from config import settings

log = logging.getLogger("ai")

SYSTEM_PROMPT = """Ты — аналитик объявлений о работе из постов пабликов ВКонтакте.
Классифицируй пост строго по правилам.

Ответ — ТОЛЬКО один JSON-объект, без markdown, без пояснений:
{"category":"job_offer|job_seeking|other","confidence":0.0,"city":"","role":"","payment":"","contact":"","reason":""}

category:
  job_offer   — кто-то предлагает работу/смену/вакансию/исполнителя (работодатель, бригада, прораб);
  job_seeking — человек ищет работу/подработку/смену;
  other       — всё остальное: новости, продажа, реклама услуг без найма, спам.
confidence 0..1; reason — до 80 символов по-русски. Пост не по теме -> "other".
"""

USER_TEMPLATE = """Пост из паблика "{group}" (автор vk.com/id{author}):
---
{text}
---
Верни JSON."""


def _parse_json_object(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        parts = text.split("```")
        text = parts[1] if len(parts) > 1 else text[3:]
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return {"category": "other", "confidence": 0.0, "reason": "не JSON"}
    try:
        obj = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {"category": "other", "confidence": 0.0, "reason": "JSON parse error"}
    return obj if isinstance(obj, dict) else {"category": "other", "confidence": 0.0,
                                              "reason": "не объект"}


class DeepSeekError(RuntimeError):
    pass


class DeepSeek:
    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, timeout: int = 60):
        self.api_key = api_key if api_key is not None else settings.deepseek_key
        self.base_url = (base_url or settings.deepseek_base).rstrip("/")
        self.model = model or settings.deepseek_model
        self.timeout = timeout
        self.session = requests.Session()
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cost = 0.0

    @property
    def enabled(self) -> bool:
        return settings.ai_enabled and bool(self.api_key)

    def chat(self, system: str, user: str, *, temperature: float = 0.0,
             max_tokens: int = 500, json_mode: bool = True) -> tuple[str, dict]:
        if not self.api_key:
            raise DeepSeekError("DEEPSEEK_API_KEY не задан")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                resp = self.session.post(
                    f"{self.base_url}/chat/completions", json=payload,
                    headers=headers, timeout=self.timeout)
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_exc = DeepSeekError(f"HTTP {resp.status_code}: {resp.text[:150]}")
                    time.sleep(2 * attempt)
                    continue
                if resp.status_code >= 400:
                    raise DeepSeekError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                data = resp.json()
                break
            except requests.RequestException as exc:
                last_exc = exc
                time.sleep(2 * attempt)
        else:
            raise DeepSeekError(f"DeepSeek недоступен: {last_exc}")

        choices = data.get("choices") or []
        text = ""
        if choices:
            text = (choices[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        ptok = int(usage.get("prompt_tokens") or 0)
        ctok = int(usage.get("completion_tokens") or 0)
        cost = ptok / 1e6 * settings.deepseek_price_in + ctok / 1e6 * settings.deepseek_price_out
        self.total_prompt_tokens += ptok
        self.total_completion_tokens += ctok
        self.total_cost += cost
        return text, {"prompt_tokens": ptok, "completion_tokens": ctok, "cost": cost}

    def analyze_post(self, text: str, group_name: str = "", author_id: str = ""):
        user = USER_TEMPLATE.format(
            text=text[:1600], group=group_name or "-", author=author_id or "-")
        raw, usage = self.chat(SYSTEM_PROMPT, user)
        obj = _parse_json_object(raw)
        obj.setdefault("category", "other")
        obj.setdefault("confidence", 0.0)
        return obj, usage
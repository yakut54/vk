"""Сканер постов: wall.get → keyword-фильтр → БД → ИИ-классификация."""
from __future__ import annotations

import logging
import time

from config import settings
from db import Store
from vk import VKClient, VKError

log = logging.getLogger("scanner")


class Keywords:
    """Простой текстовый фильтр: подстрока в нижнем регистре."""

    def __init__(self, store: Store):
        self.include = [k.text.lower() for k in store.keywords(kind="include")]
        self.exclude = [k.text.lower() for k in store.keywords(kind="exclude")]

    def match(self, text: str) -> tuple[bool, str]:
        low = text.lower()
        for bad in self.exclude:
            if bad in low:
                return False, f"exclude:{bad}"
        for good in self.include:
            if good in low:
                return True, good
        return False, ""


def scan_groups(vk: VKClient, store: Store, days: int | None = None,
                per_group: int | None = None,
                statuses=("verified", "alive_readonly")) -> dict:
    if days is None:
        days = settings.scan_days
    if per_group is None:
        per_group = settings.scan_per_group
    cutoff = int(time.time()) - days * 86400
    keywords = Keywords(store)

    groups = store.groups_by_status(list(statuses))
    if not groups:
        log.info("Нет групп со статусом verified/alive_readonly — сначала search + verify")
        return {"groups": 0, "new": 0, "seen": 0}

    total_new, total_seen = 0, 0
    for gi, g in enumerate(groups, 1):
        offset, seen_g = 0, 0
        new_g = 0
        while seen_g < per_group:
            try:
                resp = vk.wall_page(owner_id=-g.id, count=100, offset=offset)
            except VKError as exc:
                if exc.is_no_access:
                    store.set_group(g.id, status="no_access",
                                    note=f"wall: {exc.code} {exc.message}"[:300])
                    store.commit()
                else:
                    log.warning("group %s wall: %s", g.id, exc)
                break

            items = (resp or {}).get("items", [])
            if not items:
                break

            stop = False
            for item in items:
                date = int(item.get("date") or 0)
                if date < cutoff:
                    stop = True
                    continue
                seen_g += 1
                if item.get("marked_as_ads"):
                    continue

                text = item.get("text") or ""
                history = item.get("copy_history") or []
                if history and isinstance(history, list):
                    text += "\n---\n" + (history[0].get("text") or "")
                if not text.strip():
                    continue

                ok, _why = keywords.match(text)
                if not ok:
                    continue

                saved = store.save_post({
                    "id": item.get("id"),
                    "owner_id": -g.id,
                    "group_id": g.id,
                    "date": date,
                    "text": text[:8000],
                    "author_id": item.get("from_id", 0),
                    "likes": ((item.get("likes") or {}).get("count") or 0),
                    "comments": ((item.get("comments") or {}).get("count") or 0),
                    "reposts": ((item.get("reposts") or {}).get("count") or 0),
                    "marked_as_ads": item.get("marked_as_ads"),
                    "post_type": item.get("post_type"),
                })
                if saved:
                    new_g += 1

            store.commit()
            if stop or len(items) < 100:
                break
            offset += 100

        total_new += new_g
        total_seen += seen_g
        if new_g:
            store.bump_priority(g.id, new_g)
            store.commit()
        log.info("[%d/%d] group %s: новых постов %d, просмотрено %d",
                 gi, len(groups), g.screen_name or g.id, new_g, seen_g)

    return {"groups": len(groups), "new": total_new, "seen": total_seen}


def analyze_posts(store: Store, ai, limit: int = 50, force: bool = False) -> dict:
    if not ai or not getattr(ai, "enabled", False):
        log.error("DeepSeek не настроен (DEEPSEEK_API_KEY в .env)")
        return {"analyzed": 0}

    rows = store.posts(statuses=("new",), limit=limit)
    if not rows:
        log.info("Нет новых постов для анализа")
        return {"analyzed": 0}

    done, approved, used_cache = 0, 0, 0
    for p in rows:
        text = (p.text or "")[:1600]
        if not text.strip():
            store.set_post_result(p.owner_id, p.id, category="other",
                                  confidence=0.0, status="analyzed",
                                  note="пустой текст")
            store.commit()
            continue

        key = Store.cache_key(text)
        cached = None if force else store.cache_get(key)
        if cached is not None:
            result, usage = cached, None
            used_cache += 1
        else:
            group = store.get_group(p.group_id) if p.group_id else None
            try:
                result, usage = ai.analyze_post(
                    text, group_name=(group.name if group else ""), author_id=str(p.author_id or ""))
            except Exception as exc:  # noqa: BLE001 — не роняем весь прогон
                log.error("DeepSeek ошибка на посте %s_%s: %s", p.owner_id, p.id, exc)
                store.set_post_result(p.owner_id, p.id, status="error", note=str(exc)[:300])
                store.commit()
                continue
            store.cache_put(key, result)
            if usage:
                store.log_ai(ai.model, usage["prompt_tokens"],
                             usage["completion_tokens"], usage["cost"])

        category = str(result.get("category") or "other").strip()
        confidence = float(result.get("confidence") or 0)
        note = str(result.get("reason") or "")[:300]
        status = "approved" if (category in ("job_offer", "job_seeking")
                                and confidence >= settings.ai_min_confidence) else "analyzed"
        store.set_post_result(p.owner_id, p.id, category=category,
                              confidence=confidence, status=status, note=note)
        store.commit()
        done += 1
        if status == "approved":
            approved += 1

    usage = store.ai_usage_summary()
    log.info("ИИ: проанализировано %d (из кэша %d), отобрано %d. Всего: %s токенов, $%s",
             done, used_cache, approved, usage["pt"] + usage["ct"], usage["cost"])
    return {"analyzed": done, "approved": approved, "cached": used_cache}
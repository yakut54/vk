"""Поиск пабликов ВК (groups.search) и их верификация.

verify проверяет батчами через execute:
  - живой ли паблик (пост за последние N дней),
  - права нашего пользователя: стена открыта (wall=1) и comments.can_post,
  - is_admin (на будущее — если появятся админские права, включаем постинг).
"""
from __future__ import annotations

import logging
import time

from db import Group, Store
from vk import VKClient, VKError

log = logging.getLogger("finder")

ADMIN_FIELDS = "members_count,wall,is_admin,admin_level"


def search_groups(vk: VKClient, store: Store, queries: list[str] | None = None,
                  min_members: int | None = None) -> int:
    if queries is None:
        queries = [k.text for k in store.keywords(kind="group")]
    if not queries:
        log.error("Пустой список ключевиков (kind=group) — добавь через cli.py keywords --add ...")
        return 0
    if min_members is None:
        from config import settings
        min_members = settings.min_members

    total = 0
    for q in queries:
        try:
            resp = vk.call(
                "groups.search", q=q, count=1000,
                fields="members_count,city,status,activity,verified,description")
        except VKError as exc:
            log.error("groups.search '%s': %s", q, exc)
            continue
        items = (resp or {}).get("items", [])
        saved = 0
        for item in items:
            gid = item.get("id")
            if not gid or item.get("type") not in ("group", "page"):
                continue
            if item.get("is_closed") == 2:
                continue
            members = item.get("members_count") or 0
            if min_members and members and members < min_members:
                continue
            city = item.get("city")
            store.upsert_group(
                gid,
                screen_name=item.get("screen_name"),
                name=item.get("name"),
                description=(item.get("description") or "")[:500],
                members=members,
                city=city.get("title") if isinstance(city, dict) else None,
                source_keyword=q,
            )
            saved += 1
            total += 1
        log.info("q='%s': %d результатов, кандидатов сохранено: %d", q, len(items), saved)
    store.commit()
    log.info("Всего кандидатов: %d", len(store.groups_by_status("candidate")))
    return total


def _unwrap(res):
    if isinstance(res, dict) and "ok" in res:
        return True, res["ok"]
    if isinstance(res, dict) and "error" in res:
        return False, res["error"]
    return True, res


def _latest_dates(items: list[dict], cutoff: int) -> tuple[int, int]:
    last, recent = 0, 0
    for it in items:
        date = int(it.get("date") or 0)
        if it.get("is_pinned"):
            continue
        if date > last:
            last = date
        if date >= cutoff:
            recent += 1
    return last, recent


def _unwrap_group(res) -> dict:
    """groups.getById: {"groups":[...]} (новый формат) или список."""
    if not res:
        return {}
    if isinstance(res, dict):
        items = res.get("groups") or []
        return items[0] if isinstance(items, list) and items else {}
    if isinstance(res, list) and res:
        return res[0] if isinstance(res[0], dict) else {}
    return {}


def verify_groups(vk: VKClient, store: Store,
                  statuses=("candidate", "no_access", "dead"),
                  days_alive: int | None = None, limit: int = 500) -> dict:
    if days_alive is None:
        from config import settings
        days_alive = settings.days_alive
    cutoff = int(time.time()) - days_alive * 86400
    groups = store.groups_by_status(list(statuses), limit=limit)
    if not groups:
        log.info("Нет групп для проверки")
        return {"checked": 0}

    calls: list[tuple[str, dict]] = []
    for g in groups:
        calls.append(("groups.getById", {"group_ids": g.id, "fields": ADMIN_FIELDS}))
        calls.append(("wall.get", {"owner_id": -g.id, "count": 3, "filter": "owner"}))

    results = vk.execute(calls)
    stats = {"verified": 0, "alive_readonly": 0, "dead": 0, "no_access": 0}

    for i, g in enumerate(groups):
        admin_ok, admin_data = _unwrap(results[2 * i] if 2 * i < len(results) else {"error": {}})
        wall_ok, wall_data = _unwrap(results[2 * i + 1] if 2 * i + 1 < len(results) else {"error": {}})

        info = _unwrap_group(admin_data) if admin_ok else {}
        wall_flag = int(info.get("wall") or 0)          # 0 выкл / 1 открыта / 2 ограничена
        wall_open = 1 if wall_flag == 1 else 0
        is_admin = int(bool(info.get("is_admin")))

        if not wall_ok:
            err = wall_data if isinstance(wall_data, dict) else {}
            code = int(err.get("code") or 0)
            store.set_group(
                g.id, status="no_access", alive="no",
                note=f"wall недоступен: {code} {err.get('msg', '')}"[:300])
            stats["no_access"] += 1
            continue

        items = (wall_data or {}).get("items", []) if isinstance(wall_data, dict) else []
        last_date, recent = _latest_dates(items, cutoff)
        alive = last_date >= cutoff

        if alive and (wall_open or is_admin):
            new_status = "verified"          # живой + стена открыта (можно комментить)
        elif alive:
            new_status = "alive_readonly"    # живой, но стена ограничена (только чтение)
        else:
            new_status = "dead"

        store.set_group(
            g.id, status=new_status, alive="yes" if alive else "no",
            last_post_date=last_date, posts_3d=recent,
            is_admin=is_admin, can_post=is_admin,
            note={0: "стена выключена", 1: "стена открыта", 2: "стена ограничена (только участники)"}.get(wall_flag, ""),
        )
        stats[new_status] += 1

    store.commit()
    log.info("Верификация: %s (проверено %d)", stats, len(groups))
    return stats
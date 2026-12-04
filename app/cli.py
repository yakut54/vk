"""CLI: python cli.py <команда>

  init                                — создать таблицы + сиды
  ping                                — проверить VK-токен и показать профиль
  search [--q слово ...]              — groups.search по ключевикам (kind=group)
  verify [--limit N] [--days-alive N] — живость пабликов + права
  scan [--days N]                     — wall.get → keyword-фильтр → БД
  analyze [--limit N]                 — DeepSeek: job_offer/job_seeking/other
  top [--limit N] [--status S]        — показать найденные посты
  groups [--status S]                 — список пабликов
  status                              — сводка по БД
  keywords ...                        — управление ключевиками
  templates ...                       — управление шаблонами
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from config import require_vk_token, settings, setup_logging
from db import init_db, session_factory, Store

log = logging.getLogger("cli")


def _run(args) -> int:
    if args.cmd == "init":
        init_db()
        with Store() as s:
            print("Таблицы созданы.")
            print("Ключевики:", {k: len(s.keywords(kind=k)) for k in ("group", "include", "exclude")})
            print("Шаблоны:", len(s.templates()))
        return 0

    if args.cmd == "status":
        with Store() as s:
            print("Группы:", s.group_counts())
            print("Посты:  ", s.post_counts())
            print("Постов всего:", s.posts_total())
            print("ИИ:    ", s.ai_usage_summary())
            print("Публикации (с момента запуска):", s.log_posting_counts(since=0))
        return 0

    if args.cmd == "keywords":
        with Store() as s:
            if args.add:
                s.add_keyword(args.add, kind=args.kind)
                s.commit()
                print(f"Добавлен [{args.kind}] {args.add}")
            elif args.delete is not None:
                s.del_keyword(args.delete)
                s.commit()
                print(f"Удалён keyword id={args.delete}")
            else:
                for kind in ("group", "include", "exclude"):
                    rows = s.keywords(kind=kind)
                    print(f"\n[{kind}] {len(rows)} шт.")
                    print(", ".join(k.text for k in rows))
        return 0

    if args.cmd == "templates":
        with Store() as s:
            if args.add:
                s.add_template(args.add)
                s.commit()
                print("Шаблон добавлен")
            elif args.delete is not None:
                s.del_template(args.delete)
                s.commit()
                print(f"Шаблон id={args.delete} удалён")
            else:
                for t in s.templates():
                    print(f"[{t.id}] ({t.uses} исп.) {t.text[:120]}")
        return 0

    if args.cmd == "top":
        with Store() as s:
            rows = s.posts(statuses=(args.status or "approved",), limit=args.limit)
            if not rows:
                print("Пусто. Сначала scan + analyze.")
                return 0
            for p in rows:
                g = s.get_group(p.group_id) if p.group_id else None
                link = f"https://vk.com/wall{p.owner_id}_{p.id}"
                print("=" * 70)
                print(f"{link}  | {p.category} ({p.confidence:.2f}) | {p.status} | {time.strftime('%d.%m %H:%M', time.localtime(p.date))}")
                if g:
                    print(f"паблик: {g.name} (vk.com/{g.screen_name or g.id})")
                print((p.text or "")[:600].replace("\n", " "))
        return 0

    if args.cmd == "groups":
        with Store() as s:
            rows = s.groups_by_status(args.status or "verified", limit=args.limit or 100)
            for g in rows:
                print(f"[{g.id}] {g.name or '-'} | {g.status} | alive={g.alive} | "
                      f"members={g.members} | prio={g.priority} | vk.com/{g.screen_name or g.id}")
            if not rows:
                print("Пусто")
        return 0

    # дальше команды, которым нужен VK/ИИ
    from ai import DeepSeek
    from finder import search_groups, verify_groups
    from scanner import analyze_posts, scan_groups
    from vk import VKClient

    if args.cmd == "ping":
        require_vk_token()
        res = VKClient().ping()
        print(res)
        return 0 if res.get("ok") else 1

    if args.cmd in ("search", "verify", "scan"):
        require_vk_token()
        vk, st = VKClient(), Store()
        try:
            if args.cmd == "search":
                queries = args.q or None
                n = search_groups(vk, st, queries=queries,
                                  min_members=args.min_members if args.min_members is not None else settings.min_members)
                print(f"Сохранено кандидатов: {n}")
            elif args.cmd == "verify":
                res = verify_groups(vk, st, days_alive=args.days_alive, limit=args.limit)
                print("Итог:", res)
            else:
                res = scan_groups(vk, st, days=args.days, per_group=args.per_group)
                print("Итог скана:", res)
        finally:
            st.session.close()
        return 0

    if args.cmd == "analyze":
        with Store() as s:
            res = analyze_posts(s, DeepSeek(), limit=args.limit, force=args.force)
        print("Итог:", res)
        return 0

    log.error("Неизвестная команда: %s", args.cmd)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="vk-bot CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="создать таблицы и сиды")
    p = sub.add_parser("status", help="сводка")
    p = sub.add_parser("ping", help="проверить VK-токен")

    p = sub.add_parser("search", help="поиск пабликов")
    p.add_argument("--q", action="append", help="ключевик (можно несколько)")
    p.add_argument("--min-members", type=int, default=None)

    p = sub.add_parser("verify", help="верификация пабликов")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--days-alive", type=int, default=None)

    p = sub.add_parser("scan", help="скан постов")
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--per-group", type=int, default=None)

    p = sub.add_parser("analyze", help="ИИ-классификация")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--force", action="store_true", help="игнорировать кэш ИИ")

    p = sub.add_parser("top", help="показать посты")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--status", default="approved")

    p = sub.add_parser("groups", help="список пабликов")
    p.add_argument("--status", default="verified")
    p.add_argument("--limit", type=int, default=100)

    p = sub.add_parser("keywords", help="ключевики")
    p.add_argument("--add")
    p.add_argument("--kind", choices=("group", "include", "exclude"), default="include")
    p.add_argument("--del", dest="delete", type=int)

    p = sub.add_parser("templates", help="шаблоны сообщений")
    p.add_argument("--add")
    p.add_argument("--del", dest="delete", type=int)

    args = parser.parse_args()
    setup_logging()
    return _run(args)


if __name__ == "__main__":
    sys.exit(main())
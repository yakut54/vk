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
        import time as _t
        today, month = _t.strftime("%Y-%m-%d"), _t.strftime("%Y-%m")
        with Store() as s:
            print("Группы:", s.group_counts())
            print("Посты:  ", s.post_counts())
            print("Постов всего:", s.posts_total())
            print("ИИ:    ", s.ai_usage_summary())

            def vk_used(period: str, datepart: str, metric: str) -> int:
                return s.get_kv_int(f"vk:{period}:{metric}:{datepart}", 0)

            req_d, mth_d = vk_used("d", today, "requests"), vk_used("d", today, "methods")
            req_m, mth_m = vk_used("m", month, "requests"), vk_used("m", month, "methods")
            print(f"VK API: сегодня {req_d} запросов / {mth_d} методов; "
                  f"за месяц {req_m} / {mth_m} (лимит методов — {settings.vk_monthly_limit})")
            used = max(mth_m, req_m)
            if used >= settings.vk_monthly_limit * settings.vk_warn_at:
                print(f"ВНИМАНИЕ: использовано {used/settings.vk_monthly_limit:.0%} "
                      f"месячного лимита вызовов VK API!")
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
    from vk import VKClient, VKError

    if args.cmd == "token":
        from vkauth import TokenManager
        tm = TokenManager()
        print("Статус токена:", tm.status())
        if args.qr:
            tm.qr_login()
        elif args.grab or args.force:
            token = tm.get(force=True, allow_qr=False)
            print("Токен:", "получен" if token else "НЕ получен (см. лог)")
        print("Статус:", tm.status())
        return 0

    if args.cmd == "ping":
        from vkauth import resolve_token
        token = resolve_token()
        if not token:
            print("Нет токена ВК: задай VK_TOKEN (ручной режим) "
                  "или VK_COOKIES (автономный режим) в .env")
            return 1
        res = VKClient(token=token).ping()
        if res.get("ok"):
            u = res["user"]
            print(f"VK ок: {u.get('first_name', '')} {u.get('last_name', '')} "
                  f"(id{u.get('id')}), токен рабочий")
        else:
            print(f"VK ошибка: {res.get('error')}")
        return 0 if res.get("ok") else 1

    def _vk_error_hint(exc) -> None:
        if exc.code == 5:
            log.error("ТОКЕН ПРОТУХ (code 5). Обнови VK_TOKEN в .env: "
                      "vk.com → F12 → Network → метод → access_token (vk1.a...)")
        elif exc.is_flood:
            log.error("Flood control (code 29) — слишком часто. Ждём и снижаем темп.")
        elif exc.is_no_access:
            log.error("Нет доступа (code %s) — проверь токен/куки/стену.", exc.code)

    def _persist_vk_usage(vk, store) -> None:
        import time as _t
        today, month = _t.strftime("%Y-%m-%d"), _t.strftime("%Y-%m")
        for metric, val in (("requests", vk.stats["requests"]),
                            ("methods", vk.stats["methods"])):
            for period, datepart in (("d", today), ("m", month)):
                key = f"vk:{period}:{metric}:{datepart}"
                store.set_kv(key, store.get_kv_int(key, 0) + val)
        store.commit()
        used_m = store.get_kv_int(f"vk:m:methods:{month}", 0)
        print(f"VK API за прогон: {vk.stats['requests']} запросов, "
              f"{vk.stats['methods']} методов; за месяц {used_m}/{settings.vk_monthly_limit}")

    def _fresh_token():
        """Токен с проверкой: если кэш умер (код 5) — сразу перезахват через браузер."""
        from vkauth import resolve_token, TokenManager
        from vk import VKError
        token = resolve_token()
        if not token:
            return None
        try:
            VKClient(token=token).me()
            return token
        except VKError as exc:
            if exc.code == 5:
                log.info("Кэш токена истёк — обновляю через браузер")
                return TokenManager().get(force=True)
            raise

    if args.cmd in ("search", "verify", "scan"):
        token = _fresh_token()
        if not token:
            raise SystemExit("Нет токена ВК: настрой профиль (token --qr) или VK_TOKEN в .env")
        vk, st = VKClient(token=token), Store()
        try:
            if args.cmd == "search":
                queries = args.q or None
                n = search_groups(vk, st, queries=queries,
                                  min_members=args.min_members if args.min_members is not None else settings.min_members)
                print(f"Сохранено кандидатов: {n}")
            elif args.cmd == "verify":
                statuses = ([s.strip() for s in args.status.split(",") if s.strip()]
                            if args.status else None)
                res = verify_groups(vk, st, days_alive=args.days_alive,
                                    limit=args.limit,
                                    statuses=statuses or ("candidate", "no_access", "dead"))
                print("Итог:", res)
            else:
                res = scan_groups(vk, st, days=args.days, per_group=args.per_group,
                                  max_groups=args.max_groups)
                print("Итог скана:", res)
        except VKError as exc:
            _vk_error_hint(exc)
            raise SystemExit(f"VK ошибка: {exc}")
        _persist_vk_usage(vk, st)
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

    p = sub.add_parser("token", help="статус/получение VK-токена")
    p.add_argument("--force", action="store_true", help="пересобрать токен (кэш/браузер)")
    p.add_argument("--grab", action="store_true", help="принудительно через браузер")
    p.add_argument("--qr", action="store_true", help="вход по QR (один раз) и сессия в профиль")

    p = sub.add_parser("search", help="поиск пабликов")
    p.add_argument("--q", action="append", help="ключевик (можно несколько)")
    p.add_argument("--min-members", type=int, default=None)

    p = sub.add_parser("verify", help="верификация пабликов")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--days-alive", type=int, default=None)
    p.add_argument("--status", default=None,
                   help="какие статусы перепроверять (напр. alive_readonly,dead)")

    p = sub.add_parser("scan", help="скан постов")
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--per-group", type=int, default=None)
    p.add_argument("--max-groups", type=int, default=None)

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
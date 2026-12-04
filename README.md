# vk-bot

См. [plan.md](plan.md) — концепция, решения, прогресс.

## Локально (Docker)

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec api python cli.py init      # создать таблицы + сиды
curl http://127.0.0.1:8000/health               # api / postgres / redis
curl http://127.0.0.1:8000/status               # сводка по БД
```

Утилиты:

```bash
docker compose logs -f api
docker compose exec api python cli.py status
docker compose down            # остановить (данные в volume остаются)
docker compose down -v        # остановить и снести данные
```

## Деплой на VDS (Ubuntu + docker)

```bash
cd ~
git clone https://github.com/yakut54/vk.git vkbot    # первый раз
cd vkbot && cp .env.example .env
docker compose --profile web up -d --build           # api + postgres + redis + caddy
docker compose exec api python cli.py init
curl https://vk.exali54.ru/health
```

Обновление после пуша:

```bash
cd ~/vkbot && git pull && docker compose --profile web up -d --build
```

`--profile web` поднимает Caddy (80/443 + TLS для `vk.exali54.ru`).
Локально Caddy не нужен — поэтому он вынесен в профиль.

## VK-токен

1. Открой `https://oauth.vk.com/authorize?client_id=6287487&display=page&scope=groups,wall,offline&response_type=token&v=5.199`
   (client_id 6287487 — Kate Mobile; логинься **отдельной страницей**, не основным аккаунтом).
2. Скопируй `access_token` из адресной строки в `.env` → `VK_TOKEN=...`.
3. Проверка: `docker compose exec api python cli.py ping` — покажет твой профиль.

## Пайплайн

```
cli.py search   → groups.search       → groups (candidate)
cli.py verify   → живость + стена     → groups (verified / dead / no_access)
cli.py scan     → wall.get + keywords → posts (new)
cli.py analyze  → DeepSeek            → posts (approved: job_offer/job_seeking)
cli.py top      → список для ручной работы
```

## DeepSeek

Ключ с https://platform.deepseek.com → API Keys → `.env` → `DEEPSEEK_API_KEY=...`
(OpenAI-совместимый API, `deepseek-chat`). Расход считается автоматически и
виден в `cli.py status` → строка «ИИ».
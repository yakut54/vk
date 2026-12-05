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

## VK-токен: два режима

### Автономный (основной) — куки браузера
1. Войди на vk.com под **отдельной страницей** (не основной аккаунт).
2. F12 → вкладка **Application/Приложение** → Cookies → `https://vk.com`.
3. Скопируй значения **`remixsid`** и **`remixnsid`**.
4. В `.env`: `VK_COOKIES=remixsid=<значение>; remixnsid=<значение>`.
5. Проверка: `docker compose exec api python cli.py token` — статус;
   `docker compose exec api python cli.py token --grab` — получить токен через браузер.

Дальше токен (живёт ~сутки) система берёт **сама** при каждом прогоне.
Если куки протухнут — система скажет «обнови куки» (бывает раз в месяцы).

### Ручной (резерв) — статический токен
1. vk.com → F12 → **Network** → фильтр **`method`** → любой запрос к `api.vk.ru`
   → **Payload** → `access_token` (`vk1.a...`).
2. В `.env`: `VK_TOKEN=vk1.a...`. Живёт ~сутки, обновлять вручную.

Проверка любого режима: `docker compose exec api python cli.py ping`.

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
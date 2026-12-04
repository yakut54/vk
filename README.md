# vk-bot

Каркас проекта. См. [plan.md](plan.md) — концепция, решения и прогресс.

## Локально

```bash
cp .env.example .env
docker compose up --build
# проверить API напрямую:
curl http://127.0.0.1:8000/
curl http://127.0.0.1:8000/health
```

Caddy-часть заработает только там, где домен `bot.exali54.ru` смотрит на этот сервер
(A-запись → IP VPS).

## Деплой на VDS

```bash
# один раз
apt update && apt install -y docker.io docker-compose-plugin git
git clone https://github.com/yakut54/vk.git /opt/vk-bot
cd /opt/vk-bot
cp .env.example .env

# старт
docker compose up -d --build
docker compose logs -f api
```

Обновление после пуша:

```bash
cd /opt/vk-bot && git pull && docker compose up -d --build
```

Проверка: `https://bot.exali54.ru/health`

## Дальше

Этап 2: Postgres + Redis, VK-клиент (groups.search, wall.get), DeepSeek-фильтр, морда.
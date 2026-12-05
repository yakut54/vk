"""Конфиг: из переменных окружения (см. .env в корне проекта)."""
from __future__ import annotations

import logging
import os

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def load_dotenv() -> None:
    for path in (os.path.join(PROJECT_DIR, ".env"), os.path.join(PROJECT_DIR, "..", ".env")):
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value


def _env(name: str, default, cast):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    if cast is bool:
        return raw.strip().lower() in ("1", "true", "yes", "y", "on")
    return cast(raw)


class Settings:
    def __init__(self) -> None:
        load_dotenv()

        # VK
        self.vk_token = _env("VK_TOKEN", "", str)
        # Куки браузера для автономного получения токена (remixsid/remixnsid)
        self.vk_cookies = _env("VK_COOKIES", "", str)
        self.vk_version = _env("VK_API_VERSION", "5.199", str)
        self.vk_rps = _env("VK_REQUESTS_PER_SECOND", 3.0, float)

        # DeepSeek
        self.deepseek_key = _env("DEEPSEEK_API_KEY", "", str)
        self.deepseek_base = _env("DEEPSEEK_BASE_URL", "https://api.deepseek.com", str).rstrip("/")
        self.deepseek_model = _env("DEEPSEEK_MODEL", "deepseek-chat", str)
        self.ai_enabled = _env("AI_ENABLED", True, bool) and bool(self.deepseek_key)
        self.ai_min_confidence = _env("AI_MIN_CONFIDENCE", 0.55, float)
        self.deepseek_price_in = _env("DEEPSEEK_PRICE_IN", 0.27, float)
        self.deepseek_price_out = _env("DEEPSEEK_PRICE_OUT", 1.10, float)

        # БД
        self.database_url = _env(
            "DATABASE_URL", "postgresql+psycopg://vkbot:vkbot@postgres:5432/vkbot", str)

        # Поиск / сканирование
        self.min_members = _env("MIN_MEMBERS", 300, int)
        self.days_alive = _env("DAYS_ALIVE", 3, int)
        self.scan_days = _env("SCAN_DAYS", 3, int)
        self.scan_per_group = _env("SCAN_PER_GROUP", 200, int)

        # Лимиты VK API (с 07.09.2026: без верификации бизнес-профиля — 10 000
        # вызовов методов в месяц на аккаунт; после верификации — 100 000 000).
        self.vk_monthly_limit = _env("VK_MONTHLY_LIMIT", 10000, int)
        self.vk_warn_at = _env("VK_WARN_AT", 0.8, float)


settings = Settings()


def setup_logging(level: str | None = None) -> None:
    logging.basicConfig(
        level=getattr(logging, (level or _env("LOG_LEVEL", "INFO", str)).upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)-12s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def require_vk_token() -> None:
    if not settings.vk_token:
        raise SystemExit(
            "Нет VK_TOKEN. Положи токен в .env (см. README → «Как получить токен»)."
        )
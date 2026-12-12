import os

# --- Core secrets (set in Replit Secrets / .env) ---
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")

# --- Provider: anthropic (по умолчанию) или openai ---
GM_PROVIDER = os.getenv("GM_PROVIDER", "anthropic").strip().lower()

# --- Models ---
GM_MODEL = os.getenv("GM_MODEL", "claude-haiku-4-5")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.1-terra")  # gpt-5-mini снят OpenAI 11.12.2026
# Telegram ID админов через запятую (в dev-режиме админ всегда)
ADMIN_TG_IDS = {int(x) for x in os.getenv("ADMIN_TG_IDS", "").replace(" ", "").split(",") if x}

# Второй проход-корректор русского текста (для openai включён по умолчанию)
GM_PROOFREAD = os.getenv("GM_PROOFREAD", "1") == "1"
# Глубина размышлений openai-моделей: minimal | low | medium
OPENAI_REASONING = os.getenv("OPENAI_REASONING", "low")
if GM_PROVIDER == "openai" and GM_MODEL.startswith("claude"):
    GM_MODEL = OPENAI_MODEL  # GM_MODEL в секретах остался клодовским — берём openai-дефолт
SUMMARY_MODEL = os.getenv("SUMMARY_MODEL", GM_MODEL)

# --- Database: sqlite locally, postgres on Replit via DATABASE_URL ---
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./game.db")
if DATABASE_URL.startswith("postgres://"):
    # SQLAlchemy needs the +psycopg2/postgresql scheme
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
# SQLAlchemy 2.1 по умолчанию берёт psycopg 3, а у нас psycopg2-binary: драйвер указываем явно
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

# --- Попытки забегов: N за окно часов; трон сокращает окно ---
RUNS_PER_WINDOW = int(os.getenv("RUNS_PER_WINDOW", "2"))
RUN_WINDOW_HOURS = int(os.getenv("RUN_WINDOW_HOURS", "6"))

# --- Game limits / economics ---
# Ходы не лимитируются по дням (начатый забег всегда доигрывается). Длина забега ограничена
# факелом: после MAX_TURNS_PER_RUN ходов искатель выходит наружу и теряет половину рюкзака.
MAX_TURNS_PER_RUN = int(os.getenv("MAX_TURNS_PER_RUN", "60"))
TORCH_WARN_TURNS = int(os.getenv("TORCH_WARN_TURNS", "10"))
CONTEXT_RECENT_TURNS = int(os.getenv("CONTEXT_RECENT_TURNS", "10"))
SUMMARIZE_EVERY = int(os.getenv("SUMMARIZE_EVERY", "12"))
MAX_TOKENS_TURN = int(os.getenv("MAX_TOKENS_TURN", "2000"))

# --- Вход вне Telegram ---
# Секрет подписи гостевых токенов (Android, браузер). Длинная случайная строка. НЕ менять после
# запуска: смена секрета разлогинит всех гостей.
# Сгенерировать: python -c "import secrets; print(secrets.token_urlsafe(48))"
AUTH_SECRET = os.getenv("AUTH_SECRET", "")
# OAuth Client ID Google через запятую (веб и Android) — для привязки аккаунта Google
GOOGLE_CLIENT_IDS = [x for x in os.getenv("GOOGLE_CLIENT_IDS", "").replace(" ", "").split(",") if x]
# Гостевых аккаунтов с одного IP в час (защита бесплатных ходов от накрутки)
GUESTS_PER_IP_HOUR = int(os.getenv("GUESTS_PER_IP_HOUR", "5"))

# --- Dev mode: все запросы без входа — один общий игрок id=1 ---
# Только для локальной отладки. По умолчанию выключен: браузер вне Telegram получает гостевой аккаунт.
_dev_raw = os.getenv("ALLOW_DEV_AUTH", "0").strip().strip("\"'").lower()
ALLOW_DEV_AUTH = _dev_raw not in ("0", "false", "no", "off")

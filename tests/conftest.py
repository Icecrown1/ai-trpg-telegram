"""Общее окружение тестов: задаётся ДО импорта server.* (config читает переменные при импорте)."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_db = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_db}",
    "AUTH_SECRET": "test-secret-" + "x" * 40,
    "ALLOW_DEV_AUTH": "0",
    "GOOGLE_CLIENT_IDS": "test-client.apps.googleusercontent.com",
    "TELEGRAM_BOT_TOKEN": "123456:TEST",
    "GUESTS_PER_IP_HOUR": "5",
    "MAX_TURNS_PER_RUN": "60",
    "TORCH_WARN_TURNS": "10",
})

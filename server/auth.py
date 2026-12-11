"""Кто игрок: Telegram, гостевой токен или (позже) Google — одна точка входа для всех роутеров.

Идентификатор игрока — колонка users.tg_id (исторически так названа):
  * > 0 — настоящий Telegram ID (Mini App);
  * < 0 — аккаунт вне Telegram (гость Android/браузера), выдаётся сервером случайно.
Так существующие запросы `User.tg_id == player["id"]` работают без переписывания.

Гостевой токен: "v1.<player_id>.<hmac>" — подпись секретом AUTH_SECRET. Токен бессрочный:
потерял токен — потерял аккаунт, поэтому есть привязка Google (/api/auth/google).
"""
import base64
import hashlib
import hmac
import secrets

from fastapi import Header, HTTPException

from .config import AUTH_SECRET, ALLOW_DEV_AUTH
from .telegram_auth import validate_init_data

TOKEN_VERSION = "v1"
DEV_PLAYER = {"id": 1, "username": "dev", "first_name": "Dev", "kind": "dev"}


def _require_secret() -> bytes:
    if not AUTH_SECRET:
        # без секрета токены нельзя ни выдать, ни проверить; случайный секрет на старте
        # молча разлогинил бы всех гостей после перезапуска — поэтому явный отказ
        raise HTTPException(503, "Вход вне Telegram не настроен: задай AUTH_SECRET в секретах сервера")
    return AUTH_SECRET.encode()


def _sign(player_id: int) -> str:
    mac = hmac.new(_require_secret(), f"{TOKEN_VERSION}.{player_id}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def issue_token(player_id: int) -> str:
    return f"{TOKEN_VERSION}.{player_id}.{_sign(player_id)}"


def verify_token(token: str) -> int:
    """Вернуть player_id из подписанного токена или 401."""
    try:
        version, pid, sig = token.split(".", 2)
        pid_int = int(pid)
    except ValueError:
        raise HTTPException(401, "Неверный токен входа")
    # pid > 0 тоже законен: игрок из Telegram, привязавший Google, входит им на Android
    if version != TOKEN_VERSION or pid_int == 0:
        raise HTTPException(401, "Неверный токен входа")
    if not hmac.compare_digest(sig, _sign(pid_int)):
        raise HTTPException(401, "Подпись токена не совпала")
    return pid_int


def new_guest_id() -> int:
    """Случайный отрицательный ID: не пересекается с Telegram и не угадывается перебором."""
    return -(secrets.randbelow(2 ** 52) + 1)


def get_player(x_telegram_init_data: str = Header(default=""),
               authorization: str = Header(default="")) -> dict:
    """FastAPI dependency: {"id", "username", "first_name", "kind": telegram|guest|dev}."""
    if x_telegram_init_data:
        tg = validate_init_data(x_telegram_init_data)
        return {"id": int(tg["id"]), "username": tg.get("username"),
                "first_name": tg.get("first_name"), "kind": "telegram"}
    if authorization.lower().startswith("bearer "):
        pid = verify_token(authorization[7:].strip())
        return {"id": pid, "username": None, "first_name": None,
                "kind": "guest" if pid < 0 else "telegram"}
    if ALLOW_DEV_AUTH:
        return dict(DEV_PLAYER)
    raise HTTPException(401, "Нужен вход: Telegram или гостевой токен")

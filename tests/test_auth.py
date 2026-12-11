"""Вход вне Telegram: гости, токены, привязка Google, Telegram по-прежнему работает.

Запуск из корня репозитория:  python -m pytest tests -q
Нейросеть не вызывается: проверяются только вход и /api/me.
"""
import hashlib
import hmac
import json
import os
import tempfile
import time
from urllib.parse import urlencode

_db = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_db}",
    "AUTH_SECRET": "test-secret-" + "x" * 40,
    "ALLOW_DEV_AUTH": "0",
    "GOOGLE_CLIENT_IDS": "test-client.apps.googleusercontent.com",
    "TELEGRAM_BOT_TOKEN": "123456:TEST",
    "GUESTS_PER_IP_HOUR": "5",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from server import auth as auth_mod  # noqa: E402
from server.main import app  # noqa: E402
from server.routers import auth as auth_router  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    auth_router._guest_stamps.clear()


def _guest() -> str:
    r = client.post("/api/auth/guest")
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _account(token: str) -> dict:
    r = client.get("/api/auth/account", headers=_h(token))
    assert r.status_code == 200, r.text
    return r.json()


def test_no_login_is_rejected_when_dev_auth_off():
    assert client.get("/api/me").status_code == 401


def test_guest_gets_own_account_and_can_play():
    token = _guest()
    acc = _account(token)
    assert acc["kind"] == "guest" and acc["player_id"] < 0 and not acc["google_linked"]
    r = client.get("/api/me", headers=_h(token))
    assert r.status_code == 200, r.text
    assert r.json()["user"]["first_name"] == "Странник"


def test_two_guests_are_different_players():
    a, b = _guest(), _guest()
    assert _account(a)["player_id"] != _account(b)["player_id"]


def test_tampered_token_rejected():
    token = _guest()
    v, pid, sig = token.split(".", 2)
    forged = f"{v}.{int(pid) - 1}.{sig}"
    assert client.get("/api/me", headers=_h(forged)).status_code == 401
    assert client.get("/api/me", headers=_h("garbage")).status_code == 401


def test_guest_rate_limit_per_ip():
    for _ in range(5):
        _guest()
    assert client.post("/api/auth/guest").status_code == 429


def test_no_secret_means_no_guests(monkeypatch):
    monkeypatch.setattr(auth_mod, "AUTH_SECRET", "")
    assert client.post("/api/auth/guest").status_code == 503


def _fake_google(monkeypatch, sub: str):
    monkeypatch.setattr(auth_router, "verify_google", lambda _tok: {"sub": sub})


def test_google_link_then_login_on_new_device(monkeypatch):
    a = _guest()
    pid_a = _account(a)["player_id"]
    _fake_google(monkeypatch, "sub-A")

    r = client.post("/api/auth/google", json={"id_token": "x" * 30}, headers=_h(a))
    assert r.status_code == 200 and r.json()["switched"] is False
    assert _account(a)["google_linked"]

    # чистое устройство: без входа, тот же Google → тот же аккаунт
    r = client.post("/api/auth/google", json={"id_token": "x" * 30})
    assert r.status_code == 200 and r.json()["switched"] is True
    assert _account(r.json()["token"])["player_id"] == pid_a

    # другой гость входит этим Google → переключается на аккаунт A
    b = _guest()
    r = client.post("/api/auth/google", json={"id_token": "x" * 30}, headers=_h(b))
    assert r.json()["switched"] is True
    assert _account(r.json()["token"])["player_id"] == pid_a

    # к аккаунту A нельзя привязать второй Google
    _fake_google(monkeypatch, "sub-OTHER")
    r = client.post("/api/auth/google", json={"id_token": "x" * 30}, headers=_h(a))
    assert r.status_code == 409


def test_google_on_clean_device_creates_account(monkeypatch):
    _fake_google(monkeypatch, "sub-NEW")
    r = client.post("/api/auth/google", json={"id_token": "x" * 30})
    assert r.status_code == 200
    acc = _account(r.json()["token"])
    assert acc["kind"] == "guest" and acc["google_linked"]


def _telegram_init_data(user_id: int) -> str:
    pairs = {"auth_date": str(int(time.time())), "user": json.dumps({"id": user_id, "first_name": "Тест"})}
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", os.environ["TELEGRAM_BOT_TOKEN"].encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(pairs)


def test_telegram_still_works_and_can_link_google(monkeypatch):
    h = {"X-Telegram-Init-Data": _telegram_init_data(777)}
    assert client.get("/api/me", headers=h).status_code == 200
    r = client.get("/api/auth/account", headers=h)
    assert r.json()["kind"] == "telegram" and r.json()["player_id"] == 777

    # игрок Telegram привязал Google → на Android входит в тот же аккаунт
    _fake_google(monkeypatch, "sub-TG")
    assert client.post("/api/auth/google", json={"id_token": "x" * 30}, headers=h).status_code == 200
    r = client.post("/api/auth/google", json={"id_token": "x" * 30})
    assert _account(r.json()["token"])["player_id"] == 777


def test_bad_telegram_signature_rejected():
    bad = _telegram_init_data(1).replace("hash=", "hash=0")
    assert client.get("/api/me", headers={"X-Telegram-Init-Data": bad}).status_code == 401

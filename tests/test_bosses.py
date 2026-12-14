"""Фаза 0.3: победа над хозяином подземелья сохраняется в городе — если искатель вернулся живым."""
import pytest
from fastapi.testclient import TestClient

from server.game import master
from server.main import app
from server.routers import auth as auth_router

client = TestClient(app)
SEEKER = {"name": "Убийца", "race": "dwarf", "class": "fighter", "dungeon": "kar_mord"}
PRIEST = {"name": "Пепельный Жрец", "id": "ash_priest", "hp": 45}


# честный удар: сервер снимает с врага не больше брошенного (server/game/numbers.py)
KILL_ROLLS = [{"kind": "player_attack", "success": True, "target": "ash_priest"},
              {"kind": "damage", "by": "player", "total": 99, "target": "ash_priest"}]

DOOM = [{"kind": "damage", "by": "hazard", "total": 999}]  # обвал: урон по броску


def _scene(delta=None, **extra):
    return {"narration": "Пепел.", "suggested_actions": [], "rolls": extra.pop("rolls", []),
            "state_delta": delta or {}, "scene_art": None, **extra}


@pytest.fixture
def h(monkeypatch):
    auth_router._guest_stamps.clear()
    token = client.post("/api/auth/guest").json()["token"]
    monkeypatch.setattr(master, "opening_scene", lambda *a, **k: _scene())
    monkeypatch.setattr(master, "summarize", lambda old, turns: old)
    return {"Authorization": f"Bearer {token}"}


def _play(h, monkeypatch, scenes):
    """Новый забег и ходы по списку сцен. Возвращает ответ последнего хода."""
    run_id = client.post("/api/run/new", json=SEEKER, headers=h).json()["run_id"]
    r = None
    for sc in scenes:
        monkeypatch.setattr(master, "run_turn", lambda *a, _sc=sc, **k: _sc)
        r = client.post(f"/api/run/{run_id}/turn", json={"text": "в бой"}, headers=h).json()
    return r


def _trophy(h, dungeon="kar_mord"):
    city = client.get("/api/city", headers=h).json()
    return next(t for t in city["trophies"] if t["dungeon"] == dungeon)["defeated"]


def test_city_lists_three_bosses_alive(h):
    city = client.get("/api/city", headers=h).json()
    assert [t["defeated"] for t in city["trophies"]] == [False, False, False]


def test_kill_seen_by_server_and_extraction_credits_city(h, monkeypatch):
    r = _play(h, monkeypatch, [
        _scene({"combat": {"start": [PRIEST]}}),
        _scene({"combat": {"enemy_hp": {"Пепельный Жрец": -99}}}, rolls=KILL_ROLLS),
        _scene(extracted=True),
    ])
    assert r["status"] == "extracted"
    assert "выставлена на площади" in r["last"]["narration"]
    assert r["trophy"] == "Пепельный Жрец"
    assert 26 <= r["gold_profit"] <= 56  # клад хозяина (6d6+20) — в казну; дорожные 30 — нет
    assert _trophy(h)


def test_kill_without_returning_alive_does_not_count(h, monkeypatch):
    r = _play(h, monkeypatch, [
        _scene({"combat": {"start": [PRIEST]}}),
        _scene({"combat": {"enemy_hp": {"Пепельный Жрец": -99}}}, rolls=KILL_ROLLS),
        _scene({"hp": -999}, rolls=DOOM),  # очко судьбы спасает один раз
        _scene({"hp": -999}, rolls=DOOM, game_over=True, death_cause="обвал"),
    ])
    assert r["status"] == "dead"
    assert not _trophy(h)


def test_master_flag_without_a_boss_fight_is_ignored(h, monkeypatch):
    _play(h, monkeypatch, [
        _scene({"flags": {"boss_defeated": True}}),
        _scene(extracted=True),
    ])
    assert not _trophy(h)


def test_master_flag_after_engaging_the_boss_counts(h, monkeypatch):
    # мастер вёл бой с боссом без урона по очереди, но победу объявил флагом
    _play(h, monkeypatch, [
        _scene({"combat": {"start": [PRIEST]}}),
        _scene({"combat": {"end": True}, "flags": {"boss_defeated": True}}),
        _scene(extracted=True),
    ])
    assert _trophy(h)


def test_next_run_tells_master_the_boss_is_gone(h, monkeypatch):
    _play(h, monkeypatch, [
        _scene({"combat": {"start": [PRIEST]}}),
        _scene({"combat": {"enemy_hp": {"Пепельный Жрец": -99}}}, rolls=KILL_ROLLS),
        _scene(extracted=True),
    ])
    seen = {}
    monkeypatch.setattr(master, "opening_scene", lambda state, **k: seen.setdefault("st", state) and _scene())
    city = client.get("/api/city", headers=h).json()
    seeker_id = city["seekers"][0]["id"]
    client.post("/api/run/new", json={"seeker_id": seeker_id, "dungeon": "kar_mord"}, headers=h)
    assert seen["st"]["world"]["bosses_defeated"] == ["kar_mord"]
    brief = master._state_brief(seen["st"])
    assert "Пепельный Жрец" in brief and "ПОВЕРЖЕН" in brief

"""Фаза 0.2: нет дневного лимита ходов, длина забега ограничена факелом.

Мастер (нейросеть) подменён заглушкой: проверяются только серверные правила.
"""
import pytest
from fastapi.testclient import TestClient

from server.config import MAX_TURNS_PER_RUN, TORCH_WARN_TURNS
from server.game import loot, master, torch
from server.main import app
from server.routers import auth as auth_router

client = TestClient(app)
NEW_SEEKER = {"name": "Тестер", "race": "dwarf", "class": "fighter", "dungeon": "kar_mord"}


def _scene(delta=None, **extra):
    return {"narration": "Камень и тьма.", "suggested_actions": ["Идти дальше"], "rolls": [],
            "state_delta": delta or {}, "scene_art": None, **extra}


@pytest.fixture
def h(monkeypatch):
    auth_router._guest_stamps.clear()
    token = client.post("/api/auth/guest").json()["token"]
    monkeypatch.setattr(master, "opening_scene", lambda *a, **k: _scene())
    monkeypatch.setattr(master, "summarize", lambda old, turns: old + " …")
    # количество добычи бросает сервер (фаза 0.4); здесь — верхний край таблицы, чтобы считать точно
    monkeypatch.setattr(loot, "roll_amount", lambda rid, depth, bonus=0: loot.amount_range(rid, depth)[1] + bonus)
    return {"Authorization": f"Bearer {token}"}


def test_torch_math():
    assert torch.turns_left(0) == MAX_TURNS_PER_RUN
    assert not torch.is_last_turn(MAX_TURNS_PER_RUN - 2)
    assert torch.is_last_turn(MAX_TURNS_PER_RUN - 1)
    assert torch.master_note(1) == ""
    assert "осталось" in torch.master_note(MAX_TURNS_PER_RUN - TORCH_WARN_TURNS)
    st = {"backpack": {"capacity": 12, "res": {"stone": 5, "iron": 1, "wood": 4}}}
    torch.force_exit(st)
    assert st["backpack"]["res"] == {"stone": 2, "wood": 2}


def test_run_outlasts_old_daily_limit_and_torch_forces_exit(h, monkeypatch):
    seen_inputs = []

    def fake_turn(state, summary, recent, player_input, dungeon_id=None):
        seen_inputs.append(player_input)
        return _scene({"resources_add": {"stone": 2}})

    monkeypatch.setattr(master, "run_turn", fake_turn)
    r = client.post("/api/run/new", json=NEW_SEEKER, headers=h)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]

    status, last = "active", None
    for _ in range(MAX_TURNS_PER_RUN + 5):  # больше старых 30 ходов в день
        r = client.post(f"/api/run/{run_id}/turn", json={"text": "копать камень"}, headers=h)
        assert r.status_code == 200, r.text
        status, last = r.json()["status"], r.json()["last"]
        if status != "active":
            break

    assert status == "extracted"
    assert len(seen_inputs) == MAX_TURNS_PER_RUN - 1  # вступление — первый ход
    assert "Факел гаснет" in last["narration"]
    assert any("факел догорает" in t for t in seen_inputs)
    assert "факел гаснет В ЭТОМ ходу" in seen_inputs[-1]
    # рюкзак 12 слотов × 3 = 36 камня, наружу дошла половина
    city = client.get("/api/city", headers=h).json()
    assert city["resources"].get("stone") == 18


def test_extraction_before_torch_keeps_whole_pack(h, monkeypatch):
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: _scene({"resources_add": {"stone": 2}}))
    run_id = client.post("/api/run/new", json=NEW_SEEKER, headers=h).json()["run_id"]
    for _ in range(3):
        client.post(f"/api/run/{run_id}/turn", json={"text": "копать"}, headers=h)
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: _scene(extracted=True))
    r = client.post(f"/api/run/{run_id}/turn", json={"text": "к вратам"}, headers=h)
    assert r.json()["status"] == "extracted"
    assert "Факел" not in r.json()["last"]["narration"]
    assert client.get("/api/city", headers=h).json()["resources"].get("stone") == 3  # ярус 1: по одной единице за ход (фаза 0.4)


def test_failed_opening_does_not_burn_an_attempt(h, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("нейросеть недоступна")

    monkeypatch.setattr(master, "opening_scene", broken)
    for _ in range(3):  # попыток всего 2 за окно — сбои их не тратят
        assert client.post("/api/run/new", json=NEW_SEEKER, headers=h).status_code == 502
    me = client.get("/api/me", headers=h).json()
    assert me["run"] is None
    city = client.get("/api/city", headers=h).json()
    assert city["runs_left"] == city["runs_per_window"]
    assert all(s["status"] == "idle" for s in city["seekers"])


def test_city_reports_building_max_levels(h):
    city = client.get("/api/city", headers=h).json()
    assert city["building_max"] == {"tavern": 2, "throne": 3, "forge": 3, "mage_tower": 3}


def test_pacing_director_reaches_master_after_quiet_turns(h, monkeypatch):
    seen = []

    def gm(state, summary, recent, text, **k):
        seen.append(text)
        return _scene()

    monkeypatch.setattr(master, "run_turn", gm)
    run_id = client.post("/api/run/new", json=NEW_SEEKER, headers=h).json()["run_id"]
    for _ in range(5):
        r = client.post(f"/api/run/{run_id}/turn", json={"text": "осматриваю стены"}, headers=h)
    assert not any("режиссёр" in t for t in seen[:2])  # вступление + 2 тихих хода
    assert "режиссёр темпа" in seen[-1]
    assert r.json()["state"]["pace"]["quiet"] >= 4
    # игрок не видит пометку: в его ход записан только его текст
    assert "режиссёр" not in r.json()["last"].get("player_input", "")


def test_master_cannot_hand_out_xp_or_gold(h, monkeypatch):
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: _scene({"xp": 500, "gold": 999, "hp": -8}))
    run_id = client.post("/api/run/new", json=NEW_SEEKER, headers=h).json()["run_id"]
    st = client.post(f"/api/run/{run_id}/turn", json={"text": "обыскиваю зал"}, headers=h).json()["state"]
    assert st["xp"] == 0 and st["level"] == 1          # опыт — только за исходы
    assert 30 + 3 <= st["gold"] <= 30 + 8              # ярус 1: 1d6+2 поверх дорожных 30
    assert st["hp"] == st["max_hp"]                    # урон без броска не проходит


def test_successful_retreat_through_api_takes_no_damage(h, monkeypatch):
    from server.game import retreat
    import server.dice as dice_mod
    hits = [{"kind": "enemy_attack", "success": True}, {"kind": "damage", "by": "enemy", "total": 6}]
    turns = iter([_scene({"combat": {"start": [{"name": "Культист", "id": "cultist", "hp": 9}]}}),
                  _scene({"hp": -6}, rolls=hits)])
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: next(turns))
    run_id = client.post("/api/run/new", json=NEW_SEEKER, headers=h).json()["run_id"]
    client.post(f"/api/run/{run_id}/turn", json={"text": "нападаю"}, headers=h)
    real = retreat.roll
    monkeypatch.setattr(retreat, "roll", lambda **k: {**real(**k), "success": True})
    r = client.post(f"/api/run/{run_id}/turn", json={"text": "Отступаю из боя"}, headers=h).json()
    st = r["state"]
    assert st["hp"] == st["max_hp"] and st.get("combat") is None
    assert r["last"]["rolls"][0]["kind"] == "retreat"


def test_eternal_candle_keeps_the_haul_when_the_torch_dies():
    st = {"inventory": ["Огарок неугасимой свечи"], "backpack": {"res": {"leather": 4, "iron": 1}}}
    note = torch.force_exit(st)
    assert st["backpack"]["res"] == {"leather": 4, "iron": 1} and "огарок" in note
    assert "Огарок" in torch.master_note(MAX_TURNS_PER_RUN - 1, st)
    plain = {"inventory": [], "backpack": {"res": {"leather": 4}}}
    torch.force_exit(plain)
    assert plain["backpack"]["res"] == {"leather": 2}


def test_goblin_purse_goes_to_treasury_and_depth_record_kept(h, monkeypatch):
    kill = [{"kind": "player_attack", "success": True, "target": "goblin"},
            {"kind": "damage", "by": "player", "total": 7, "target": "goblin"}]
    turns = iter([_scene({"combat": {"start": [{"name": "Гоблин", "id": "goblin", "hp": 7}]}}),
                  _scene({"combat": {"enemy_hp": {"Гоблин": -7}}}, rolls=kill),
                  _scene({"depth": 4}),                       # мастер «сам» уводит на 4-й ярус
                  _scene({"depth": 1, "gold": -20}),         # вернулся, купил на дорожные
                  _scene(extracted=True)])
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: next(turns))
    run_id = client.post("/api/run/new", json=NEW_SEEKER, headers=h).json()["run_id"]
    client.post(f"/api/run/{run_id}/turn", json={"text": "нападаю"}, headers=h)
    r = client.post(f"/api/run/{run_id}/turn", json={"text": "бью гоблина"}, headers=h).json()
    coins = r["state"]["found_gold"]
    assert 3 <= coins <= 8 and "С павших" in r["last"]["narration"]
    st = client.post(f"/api/run/{run_id}/turn", json={"text": "спускаюсь"}, headers=h).json()["state"]
    assert st["depth"] == 2                                   # не глубже яруса за ход
    client.post(f"/api/run/{run_id}/turn", json={"text": "наверх, к Хрому"}, headers=h)
    r = client.post(f"/api/run/{run_id}/turn", json={"text": "к вратам"}, headers=h).json()
    assert r["gold_profit"] == coins                          # покупка на дорожные добычу не съела
    assert client.get("/api/city", headers=h).json()["gold"] == coins
    assert client.get("/api/me", headers=h).json()["user"]["deepest_level"] == 2  # рекорд, а не где вышел


def test_fate_save_drops_restart_buttons(h, monkeypatch):
    hits = [{"kind": "enemy_attack", "success": True}, {"kind": "damage", "by": "enemy", "total": 99}]
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: _scene(
        {"hp": -99}, rolls=hits, game_over=True, suggested_actions=["Начать путь заново"]))
    run_id = client.post("/api/run/new", json=NEW_SEEKER, headers=h).json()["run_id"]
    r = client.post(f"/api/run/{run_id}/turn", json={"text": "стою"}, headers=h).json()
    assert r["status"] == "active" and r["state"]["hp"] == 1
    assert not any("заново" in a for a in r["last"]["suggested_actions"])

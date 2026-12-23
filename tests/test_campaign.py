"""Фаза 2: дары за головы, коронация, Новая ночь, личные квесты побратимов."""
import pytest
from fastapi.testclient import TestClient

from server.db import SessionLocal
from server.game import abilities, artifacts, campaign, combat, loyalty, master, numbers, quests, rules
from server.main import app
from server.models import City, User
from server.routers import auth as auth_router

client = TestClient(app)
SEEKER = {"name": "Наследник", "race": "human", "class": "fighter", "dungeon": "kar_mord"}
HEADS = {"boss_kar_mord": True, "boss_forest": True, "boss_monastery": True}
BROTHER = {"name": "Борин", "cls": "fighter", "cls_name": "Воин", "hp": 20, "max_hp": 20, "loyalty": 5}


def _scene(delta=None, **extra):
    return {"narration": "Камень.", "suggested_actions": [], "rolls": extra.pop("rolls", []),
            "state_delta": delta or {}, "scene_art": None, **extra}


@pytest.fixture
def h(monkeypatch):
    auth_router._guest_stamps.clear()
    token = client.post("/api/auth/guest").json()["token"]
    monkeypatch.setattr(master, "opening_scene", lambda *a, **k: _scene())
    return {"Authorization": f"Bearer {token}"}


def _set_city(h, **fields):
    cid_flags = client.get("/api/city", headers=h).json()
    assert cid_flags["campaign"]
    with SessionLocal() as db:
        city = db.query(City).join(User, User.id == City.user_id).order_by(City.id.desc()).first()
        for k, v in fields.items():
            setattr(city, k, v)
        db.commit()


def _turn(h, monkeypatch, run_id, sc):
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: sc)
    return client.post(f"/api/run/{run_id}/turn", json={"text": "иду"}, headers=h).json()


def test_heads_give_boons_to_every_run_but_not_to_the_seeker(h, monkeypatch):
    _set_city(h, flags=HEADS)
    r = client.post("/api/run/new", json=SEEKER, headers=h).json()
    st = r["state"]
    assert st["ward"] == 1 and st["gold"] == st["start_gold"] == 50
    base = rules.new_character("Х", "human", "fighter")["backpack"]["capacity"]
    assert st["backpack"]["capacity"] == base + 2
    out = _turn(h, monkeypatch, r["run_id"], _scene(extracted=True))
    assert out["gold_profit"] == 0  # дорожные паломников в казну не идут
    sid = client.get("/api/city", headers=h).json()["seekers"][0]["id"]
    st2 = client.post("/api/run/new", json={"seeker_id": sid, "dungeon": "forest"}, headers=h).json()["state"]
    assert (st2["ward"], st2["gold"], st2["backpack"]["capacity"]) == (1, 50, base + 2)  # не копится


def test_crown_needs_heads_and_throne_and_no_active_run(h, monkeypatch):
    _set_city(h, flags={"boss_forest": True})
    r = client.post("/api/city/crown", headers=h)
    assert r.status_code == 409 and "1 из 3" in r.json()["detail"] and "Тронный зал" in r.json()["detail"]
    _set_city(h, flags=HEADS, buildings={"tavern": 1, "throne": 1})
    run = client.post("/api/run/new", json=SEEKER, headers=h).json()["run_id"]
    assert client.post("/api/city/crown", headers=h).status_code == 409
    _turn(h, monkeypatch, run, _scene(extracted=True))
    c = client.post("/api/city/crown", headers=h).json()["campaign"]
    assert c["crowned"] and [p["name"] for p in c["chronicle"]["living"]] == ["Наследник"]
    assert client.post("/api/city/crown", headers=h).status_code == 409


def test_new_night_keeps_city_and_boons_and_revives_bosses(h, monkeypatch):
    _set_city(h, flags={**HEADS, "dwarf_saved": True}, buildings={"tavern": 1, "throne": 1}, gold=77)
    assert client.post("/api/city/new_night", headers=h).status_code == 409  # без короны нельзя
    client.post("/api/city/crown", headers=h)
    c = client.post("/api/city/new_night", headers=h).json()
    assert c["campaign"]["cycle"] == 1 and not c["campaign"]["crowned"] and not c["campaign"]["can_crown"]
    assert not any(t["defeated"] for t in c["trophies"]) and all(b["active"] for b in c["campaign"]["boons"])
    assert c["gold"] == 77 and c["flags"]["dwarf_saved"] and c["buildings"]["throne"] == 1
    assert client.post("/api/city/new_night", headers=h).status_code == 409  # второй раз — только после короны
    r = client.post("/api/run/new", json=SEEKER, headers=h).json()
    st = _turn(h, monkeypatch, r["run_id"], _scene(
        {"combat": {"start": [{"name": "Волк", "id": "wolf", "hp": 12}]}}))["state"]
    foe = next(e for e in st["combat"]["order"] if e["side"] == "enemy")
    assert foe["hp"] == foe["max_hp"] == 15 and st["ward"] == 1


def test_third_head_announces_the_crown(h, monkeypatch):
    _set_city(h, flags={"boss_forest": True, "boss_monastery": True})
    run = client.post("/api/run/new", json=SEEKER, headers=h).json()["run_id"]
    _turn(h, monkeypatch, run, _scene({"combat": {"start": [{"name": "Жрец", "id": "ash_priest", "hp": 45}]}}))
    _turn(h, monkeypatch, run, _scene({"combat": {"enemy_hp": {"Жрец": -99}}}, rolls=[
        {"kind": "player_attack", "success": True, "target": "ash_priest"},
        {"kind": "damage", "by": "player", "total": 99, "target": "ash_priest"}]))
    text = _turn(h, monkeypatch, run, _scene(extracted=True))["last"]["narration"]
    assert "Горн под площадью" in text and "ждёт коронации" in text


def test_night_strength_is_server_side_and_capped():
    st = rules.new_character("Х", "human", "fighter")
    hit = {"kind": "enemy_attack", "attacker": "wolf"}
    assert master._exec_roll(hit, st)["modifier"] == 4
    st["cycle"] = 1
    assert master._exec_roll(hit, st)["modifier"] == 5
    assert master._exec_roll({"kind": "player_attack", "target": "wolf", "stat": "STR"}, st)["dc"] == 13
    assert campaign.foe_hp(45, 0) == 45 and campaign.foe_hp(40, 99) == 80
    assert campaign.scale_gold({"cycle": 2}, 10) == 15
    foe = combat._enemy_entry({"name": "Жрец", "id": "ash_priest", "hp": 45}, 1)
    assert foe["hp"] == 56


def test_night_artifacts_only_from_the_first_night():
    old = {"inventory": [], "fate": 1, "flags": {}}
    shard = artifacts.ARTIFACTS["crown_shard"]["name"]
    early = artifacts.apply_transitions(old, {**old, "inventory": [shard], "flags": {}})
    assert early["inventory"] == [] and early["fate"] == 1 and not artifacts.night_catalog(old)
    st = {**old, "cycle": 1}
    new = artifacts.apply_transitions(st, {**st, "inventory": [shard], "flags": {}})
    assert new["fate"] == 2
    again = artifacts.apply_transitions({**new, "inventory": []}, new)
    assert again["fate"] == 2  # выбросил и поднял — второго очка нет
    coal, horn = (artifacts.ARTIFACTS[a]["name"] for a in ("black_coal", "hunt_horn"))
    assert abilities.crit_from({"class": "mage", "inventory": [coal]}) == 14
    foes = {"order": [{"name": "Волк", "side": "enemy", "id": "wolf", "hp": 40, "max_hp": 40}]}
    d = numbers.settle_enemies({"combat": foes, "party": [BROTHER], "inventory": [horn]},
                               {"combat": {"enemy_hp": {"Волк": -30}}}, [])
    assert d["combat"]["enemy_hp"]["Волк"] == -(10 + 4)


def test_shard_saves_twice(h, monkeypatch):
    r = client.post("/api/run/new", json=SEEKER, headers=h).json()
    doom = _scene({"hp": -99}, rolls=[{"kind": "damage", "by": "hazard", "total": 99}])
    monkeypatch.setattr(master, "run_turn", lambda st, *a, **k: (st.update(fate=2), doom)[1])
    out = client.post(f"/api/run/{r['run_id']}/turn", json={"text": "иду"}, headers=h).json()
    assert out["status"] == "active" and out["state"]["fate"] == 1 and "одно чудо осталось" in out["last"]["narration"]


def test_quest_wakes_only_for_blood_brother_in_right_dungeon():
    assert quests.start([BROTHER], "kar_mord")[0]["title"] == "Четвёртый обвал"
    assert not quests.start([BROTHER], "forest")
    assert not quests.start([{**BROTHER, "loyalty": 4}], "kar_mord")
    assert not quests.start([{**BROTHER, "quest_done": True}], "kar_mord")


def test_quest_counts_only_when_earned():
    st = {"depth": 3, "party": [BROTHER], "quests": quests.start([BROTHER], "kar_mord")}
    delta, ok = {"flags": {"quest_done": "Борин", "x": 1}}, [{"kind": "check", "success": True}]
    assert quests.settle(st, delta, ok) == ({"flags": {"x": 1}}, "Борин")
    assert quests.settle(st, delta, [])[1] is None                                   # без броска
    assert quests.settle({**st, "depth": 2}, delta, ok)[1] is None                    # рано
    assert quests.settle({**st, "party": [{**BROTHER, "hp": 0}]}, delta, ok)[1] is None  # погиб
    assert "ВРЕМЯ НАСТАЛО" in quests.brief(st)[0]["как вести"]
    failed = [{"kind": "check", "success": False}]
    assert quests.settle(st, delta, failed)[1] == "Борин"        # провал берёт цену, а не квест
    after = dict(st)
    quests.record(st, after, failed)                              # бросок раньше, развязка позже
    assert quests.settle(after, delta, [])[1] == "Борин"
    assert "ИСПЫТАНИЕ ПРОЙДЕНО" in quests.brief(after)[0]["как вести"]


def test_quest_reward_reaches_the_tavern(h, monkeypatch):
    _set_city(h, companions=[BROTHER], flags={"barman_dead": True})
    assert client.get("/api/city", headers=h).json()["companions"][0]["quest"]["depth"] == 3
    r = client.post("/api/run/new", json=SEEKER, headers=h).json()
    for d in (2, 3):
        _turn(h, monkeypatch, r["run_id"], _scene({"depth": d}))
    out = _turn(h, monkeypatch, r["run_id"], _scene({"flags": {"quest_done": "Борин"}},
                                                    rolls=[{"kind": "check", "success": True, "dc": 10}]))
    assert "дело закрыто" in out["last"]["narration"] and "quest_done" not in out["state"]["flags"]
    _turn(h, monkeypatch, r["run_id"], _scene(extracted=True))
    c = client.get("/api/city", headers=h).json()["companions"][0]
    assert c["max_hp"] == 26 and c["quest"]["done"] and loyalty.allowance(c) == 14

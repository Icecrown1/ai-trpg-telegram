"""Фаза 0.4: количество сырья бросает сервер по таблице глубин, а не нейросеть."""
from server.game import loot
from server.game.resources import room_for


def _st(depth=1, **kw):
    return {"depth": depth, "location": "Штрек", "scene": {"place": "Штрек"},
            "backpack": {"capacity": 6, "res": {}}, **kw}


def test_master_number_is_ignored():
    # мастер щедро написал 9 камня — сервер даёт по таблице: глубина 1, лимит хода 1
    for _ in range(50):
        out = loot.roll_loot(_st(1), {"resources_add": {"stone": 9}})["resources_add"]
        assert out["stone"] == 1


def test_rare_downgraded_and_unknown_dropped():
    out = loot.roll_loot(_st(1), {"resources_add": {"mithril": 1, "living_gold": 3, "dragon": 1}})
    assert set(out["resources_add"]) <= {"stone"}  # мифрил → железо → камень; живое золото и выдумка — прочь


def test_at_most_two_types_and_turn_cap():
    for _ in range(50):
        out = loot.roll_loot(_st(1), {"resources_add": {"stone": 1, "wood": 1, "leather": 1}})["resources_add"]
        assert sum(out.values()) <= loot.TURN_CAP[1]


def test_deeper_is_richer():
    def avg(depth):
        n = 400
        return sum(sum(loot.roll_loot(_st(depth), {"resources_add": {"stone": 1, "iron": 1}})
                       ["resources_add"].values()) for _ in range(n)) / n
    assert avg(1) < avg(2) < avg(4) < avg(6)


def test_boss_turn_bonus():
    for _ in range(30):
        out = loot.roll_loot(_st(4), {"resources_add": {"stone": 1, "iron": 1, "ash_essence": 1}},
                             boss_turn=True)["resources_add"]
        assert len(out) == 3 and all(v >= 2 for v in out.values())


def test_living_gold_capped_per_run():
    st = _st(6)
    got = 0
    for _ in range(10):
        got += loot.roll_loot(st, {"resources_add": {"living_gold": 1}})["resources_add"].get("living_gold", 0)
    assert got == loot.RUN_CAP["living_gold"]


def test_pickup_from_floor_is_exact_not_rolled():
    st = _st(1, floor={"place": "Штрек", "res": {"iron": 3}, "items": [], "gear": []})
    out = loot.roll_loot(st, {"resources_add": {"iron": 5}})["resources_add"]
    assert out == {"iron": 3}           # железо на глубине 1 не понижено: это подбор выброшенного
    assert st["floor"]["res"] == {}     # с пола убрано — второй раз не подобрать


def test_overflow_stays_on_floor_and_note():
    st = _st(1)
    before = {"stone": 6}
    after = {"stone": 7}
    offered = {"stone": 2, "wood": 1}
    loot.leave_on_floor(st, before, after, offered)
    assert st["floor"]["res"] == {"stone": 1, "wood": 1}
    note = loot.pack_note(before, after, offered)
    assert "В рюкзак: Камень +1" in note and "лежит здесь" in note


def test_full_turn_writes_pack_line(monkeypatch):
    from fastapi.testclient import TestClient
    from server.game import master
    from server.main import app
    from server.routers import auth as auth_router
    client = TestClient(app)
    auth_router._guest_stamps.clear()
    h = {"Authorization": "Bearer " + client.post("/api/auth/guest").json()["token"]}
    scene = lambda delta: {"narration": "Жила.", "suggested_actions": [], "rolls": [],  # noqa: E731
                           "state_delta": delta, "scene_art": None}
    monkeypatch.setattr(master, "opening_scene", lambda *a, **k: scene({}))
    monkeypatch.setattr(master, "summarize", lambda old, turns: old)
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: scene({"resources_add": {"stone": 40}}))
    run_id = client.post("/api/run/new", headers=h, json={"name": "Т", "race": "dwarf", "class": "fighter",
                                                           "dungeon": "kar_mord"}).json()["run_id"]
    r = client.post(f"/api/run/{run_id}/turn", headers=h, json={"text": "Бью кирку в стену"}).json()
    got = r["state"]["backpack"]["res"]["stone"]
    assert got == 1
    assert f"🎒 В рюкзак: Камень +{got}" in r["last"]["narration"]
    assert room_for(r["state"]["backpack"], "stone") >= 0

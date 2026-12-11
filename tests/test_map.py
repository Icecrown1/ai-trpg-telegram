"""Фаза 1.5.3: карта яруса — сервер записывает места и переходы из scene, которую ведёт мастер."""
import copy

from server.game import mapper


def _st(place, exits=(), depth=1, **kw):
    return {"depth": depth, "location": place, "scene": {"place": place, "exits": list(exits)}, **kw}


def _walk(steps):
    """steps: [(приказ игрока, состояние после)] от стартового места; возвращает итоговое состояние."""
    cur = _st("Врата", ["внутрь, за врата"])
    for said, nxt in steps:
        nxt = copy.deepcopy(nxt)
        nxt["map"] = copy.deepcopy(cur.get("map"))
        mapper.record(cur, nxt, said)
        cur = nxt
    return cur


def test_start_and_move_make_two_nodes_and_edge():
    st = _walk([("Иду: внутрь, за врата", _st("Зал", ["левый проход", "правый проход"]))])
    m = st["map"]
    assert [n["name"] for n in m["nodes"]] == ["Врата", "Зал"]
    assert m["edges"] == [[0, 1]]
    assert m["cur"] == 1
    assert m["nodes"][0]["used"] == {"внутрь, за врата": 1}  # выход изведан
    assert m["nodes"][1]["exits"] == ["левый проход", "правый проход"]


def test_exit_matched_by_words_in_free_text():
    st = _walk([
        ("вхожу", _st("Зал", ["левый проход", "правый проход"])),
        ("сворачиваю в правый проход", _st("Кладовая", ["назад в зал"])),
    ])
    zal = st["map"]["nodes"][1]
    assert zal["used"] == {"правый проход": 2}  # левый остался неизведанным «?»


def test_return_reuses_node_without_duplicates():
    st = _walk([
        ("вхожу", _st("Зал", ["левый проход", "назад к вратам"])),
        ("иду в левый проход", _st("Штрек", ["обратно в зал"])),
        ("обратно в зал", _st("зал", ["левый проход", "назад к вратам"])),  # регистр не важен
    ])
    m = st["map"]
    assert len(m["nodes"]) == 3
    assert m["cur"] == 1
    assert sorted(map(sorted, m["edges"])) == [[0, 1], [1, 2]]


def test_same_name_on_other_depth_is_other_place():
    st = _walk([
        ("вниз", _st("Лестница", ["вниз"], depth=1)),
        ("спускаюсь вниз", _st("Лестница", ["дальше"], depth=2)),
    ])
    m = st["map"]
    assert [(n["name"], n["depth"]) for n in m["nodes"]] == [("Врата", 1), ("Лестница", 1), ("Лестница", 2)]
    assert "down" in m["nodes"][1]["marks"]


def test_marks_fight_boss_lift():
    st = _walk([
        ("вхожу", _st("Зал", [], combat={"round": 1, "order": []})),
        ("бью", _st("Зал", [], flags={"boss_killed": "ash_priest"})),
        ("к подъёмнику", _st("Грузовой подъёмник", [])),
    ])
    marks = {n["name"]: n["marks"] for n in st["map"]["nodes"]}
    assert "fight" in marks["Зал"] and "boss" in marks["Зал"]
    assert "lift" in marks["Грузовой подъёмник"]


def test_staying_in_place_adds_nothing():
    st = _walk([("осматриваюсь", _st("Врата", ["внутрь, за врата"]))])
    assert len(st["map"]["nodes"]) == 1 and st["map"]["edges"] == []


def test_map_is_capped():
    steps = [(f"иду {i}", _st(f"Место {i}", [])) for i in range(mapper.MAX_NODES + 10)]
    st = _walk(steps)
    assert len(st["map"]["nodes"]) == mapper.MAX_NODES


def test_turn_endpoint_records_map(monkeypatch):
    from fastapi.testclient import TestClient
    from server.game import master
    from server.main import app
    from server.routers import auth as auth_router
    client = TestClient(app)
    auth_router._guest_stamps.clear()
    h = {"Authorization": "Bearer " + client.post("/api/auth/guest").json()["token"]}
    scene = lambda delta: {"narration": "Ступени.", "suggested_actions": [], "rolls": [],  # noqa: E731
                           "state_delta": delta, "scene_art": None}
    monkeypatch.setattr(master, "opening_scene", lambda *a, **k: scene({}))
    monkeypatch.setattr(master, "summarize", lambda old, turns: old)
    monkeypatch.setattr(master, "run_turn", lambda *a, **k: scene(
        {"scene": {"place": "Нижние ступени", "exits": ["левый проход", "назад к вратам"]}}))
    run_id = client.post("/api/run/new", headers=h, json={"name": "Т", "race": "dwarf", "class": "fighter",
                                                           "dungeon": "kar_mord"}).json()["run_id"]
    r = client.post(f"/api/run/{run_id}/turn", headers=h, json={"text": "Иду: внутрь, за врата"}).json()
    m = r["state"]["map"]
    assert [n["name"] for n in m["nodes"]][1] == "Нижние ступени"
    assert m["edges"] == [[0, 1]] and m["cur"] == 1
    assert m["nodes"][0]["used"] == {"внутрь, за врата": 1}

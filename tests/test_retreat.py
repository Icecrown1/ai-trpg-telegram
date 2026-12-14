"""Честное отступление: ЛОВ бросает сервер, успех — без ударов в спину, провал — один удар."""
from server.game import retreat


def _st(**kw):
    st = {"depth": 1, "stats": {"DEX": 14}, "inventory": [],
          "combat": {"round": 1, "order": [{"name": "Культист 1", "side": "enemy", "id": "cultist", "hp": 9},
                                           {"name": "Культист 2", "side": "enemy", "id": "cultist", "hp": 9}]}}
    st.update(kw)
    return st


HITS = [{"kind": "enemy_attack", "success": True}, {"kind": "damage", "by": "enemy", "total": 5},
        {"kind": "enemy_attack", "success": True}, {"kind": "damage", "by": "enemy", "total": 4}]


def test_only_in_combat_and_only_when_fleeing():
    assert retreat.attempt(_st(combat=None), "Отступаю из боя") == ("", None)
    assert retreat.attempt(_st(), "Бью культиста") == ("", None)
    note, r = retreat.attempt(_st(), "Отступаю из боя")
    assert r["kind"] == "retreat" and r["dc"] == 10 and r["modifier"] == 2 and "отступление" in note


def test_dc_grows_with_depth_and_bosses():
    assert retreat.dc_for(_st(depth=4)) == 13
    boss = _st(combat={"round": 1, "order": [{"name": "Жрец", "side": "enemy", "id": "ash_priest", "hp": 45}]})
    assert retreat.dc_for(boss) == 13


def test_success_voids_all_enemy_damage_and_ends_combat():
    st = _st(**{retreat.KEY: {"ok": True}})
    d, rolls, note = retreat.settle(st, {}, HITS)
    assert all(r.get("void") for r in rolls if r["kind"] == "damage")
    assert d["combat"]["end"] is True and note


def test_failure_lets_exactly_one_blow_through():
    st = _st(**{retreat.KEY: {"ok": False}})
    d, rolls, _ = retreat.settle(st, {}, HITS)
    paid = [r for r in rolls if r["kind"] == "damage" and not r.get("void")]
    assert len(paid) == 1 and paid[0]["total"] == 5
    assert "combat" not in d


def test_drowned_compass_needs_no_roll():
    st = _st(inventory=["Компас утопленника"])
    note, r = retreat.attempt(st, "Убегаю")
    assert r is None and st[retreat.KEY] == {"ok": True} and "Компас" in note

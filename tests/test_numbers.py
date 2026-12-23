"""Честные числа: урон, золото, опыт и сложность — сервер, а не модель."""
from server.game import master, numbers


def _st(**kw):
    st = {"depth": 1, "hp": 12, "max_hp": 12, "stats": {"STR": 14, "DEX": 12, "WIS": 10},
          "equipment": {"weapon": {"name": "Меч", "dmg": "1d8"}}, "talents": [], "flags": {}}
    st.update(kw)
    return st


def test_parse_spec():
    assert numbers.parse_spec("1d8+1d4") == ([(1, 8), (1, 4)], 0)
    assert numbers.parse_spec("2d6 огнём") == ([(2, 6)], 0)
    assert numbers.parse_spec("1d6+1") == ([(1, 6)], 1)
    assert numbers.parse_spec("1d6 + яд (ВЫН СЛ 10)") == ([(1, 6)], 0)
    assert numbers.parse_spec("") == ([(1, 2)], 0)


def test_enemy_damage_uses_bestiary_dice_not_masters():
    st = _st()
    for _ in range(30):
        numbers.note_roll(st, "enemy_attack", {"attacker": "goblin"}, {"success": True})
        r = master._exec_roll({"kind": "damage", "sides": 20, "count": 5}, st)  # мастер просит 5d20
        assert r["spec"] == "1d6" and 1 <= r["total"] <= 6 and r["by"] == "enemy"


def test_player_damage_uses_weapon_and_crit_adds_a_die():
    st = _st()
    numbers.note_roll(st, "player_attack", {"target": "goblin"}, {"success": True, "crit": True})
    r = master._exec_roll({"kind": "damage", "sides": 12, "count": 3}, st)
    assert r["spec"] == "2d8" and r["count"] == 2 and r["target"] == "goblin"
    assert st[numbers.CTX]["hits"] == []  # один урон на одно попадание


def test_damage_after_a_miss_is_void():
    st = _st()
    numbers.note_roll(st, "enemy_attack", {"attacker": "rat"}, {"success": False})
    r = master._exec_roll({"kind": "damage", "sides": 4}, st)
    assert r["void"] and r["total"] == 0


def test_trap_after_failed_check_hurts_the_hero():
    st = _st()
    numbers.note_roll(st, "check", {}, {"success": False})
    r = numbers.damage_roll({"sides": 4, "count": 1}, st)
    assert r["by"] == "hazard"
    d = numbers.settle_hp(st, {"hp": 0}, [r])
    assert d["hp"] == -r["total"]


def test_hero_hp_follows_rolls_both_ways():
    hit = {"kind": "damage", "by": "enemy", "total": 5}
    assert numbers.settle_hp(_st(), {"hp": -20}, [hit])["hp"] == -5   # мастер преувеличил
    assert numbers.settle_hp(_st(), {}, [hit])["hp"] == -5            # мастер забыл
    assert numbers.settle_hp(_st(), {"hp": -7}, [])["hp"] == 0        # урон без броска
    assert numbers.settle_hp(_st(), {"hp": 3}, [])["hp"] == 3         # перевязка без броска
    assert numbers.settle_hp(_st(), {"hp": 30}, [])["hp"] == 4
    heal = {"kind": "damage", "by": "heal", "total": 6}
    assert numbers.settle_hp(_st(), {"hp": 30}, [heal])["hp"] == 6   # зелье: брошенное
    assert numbers.settle_hp(_st(), {}, [heal])["hp"] == 6           # мастер забыл hp — всё равно лечит
    assert numbers.settle_hp(_st(), {}, [heal, hit])["hp"] == 1


def test_heal_roll_is_marked_and_does_not_eat_hits():
    st = _st()
    numbers.note_roll(st, "player_attack", {"target": "goblin"}, {"success": True})
    h = numbers.damage_roll({"reason": "Лечение: зелье", "sides": 4, "count": 2}, st)
    assert h["by"] == "heal" and 2 <= h["total"] <= 8 and not h["void"]
    d = numbers.damage_roll({"reason": "Урон мечом"}, st)
    assert d["by"] == "player"  # попадание дождалось своего урона


def test_strength_adds_to_weapon_damage():
    st = _st()
    st["equipment"] = {"weapon": {"name": "Меч", "dmg": "1d2"}}
    numbers.note_roll(st, "player_attack", {"target": "goblin"}, {"success": True, "stat_mod": 3})
    d = numbers.damage_roll({"reason": "Урон"}, st)
    assert 4 <= d["total"] <= 5 and "+3" in d["spec"]
    numbers.note_roll(st, "player_attack", {"target": "goblin"}, {"success": True, "stat_mod": -4})
    assert numbers.damage_roll({"reason": "Урон"}, st)["total"] == 1  # попал — минимум 1


def _fight(*foes):
    return {"round": 1, "order": [{"name": n, "side": "enemy", "id": i, "hp": hp, "max_hp": hp} for n, i, hp in foes]}


def test_enemy_damage_capped_by_rolled_damage():
    st = _st(combat=_fight(("Гоблин 1", "goblin", 7), ("Гоблин 2", "goblin", 7)))
    rolls = [{"kind": "damage", "by": "player", "total": 4, "target": "goblin"}]
    d = numbers.settle_enemies(st, {"combat": {"enemy_hp": {"Гоблин 1": -7, "Гоблин 2": -7}}}, rolls)
    assert sum(d["combat"]["enemy_hp"].values()) == -4


def test_forgotten_enemy_damage_applied_to_target():
    st = _st(combat=_fight(("Крыса", "rat", 4), ("Гоблин", "goblin", 7)))
    rolls = [{"kind": "damage", "by": "player", "total": 5, "target": "goblin"}]
    d = numbers.settle_enemies(st, {}, rolls)
    assert d["combat"]["enemy_hp"] == {"Гоблин": -5}


def test_no_damage_without_rolls_but_companions_get_an_allowance():
    st = _st(combat=_fight(("Гоблин", "goblin", 7)))
    assert numbers.settle_enemies(st, {"combat": {"enemy_hp": {"Гоблин": -7}}}, []).get("combat", {}).get("enemy_hp") == {}
    st["party"] = [{"name": "Брам", "hp": 8}]
    d = numbers.settle_enemies(st, {"combat": {"enemy_hp": {"Гоблин": -7}}}, [])
    assert d["combat"]["enemy_hp"] == {"Гоблин": -6}


def test_instant_kill_is_not_capped_except_for_bosses():
    st = _st(combat=_fight(("Страж", "undead_guard", 14)))
    rolls = [{"kind": "player_attack", "success": True, "instant_kill": True, "target": "undead_guard"}]
    d = numbers.settle_enemies(st, {"combat": {"enemy_hp": {"Страж": -14}}}, rolls)
    assert d["combat"]["enemy_hp"] == {"Страж": -14}


def test_gold_rolled_by_depth_and_sales_capped():
    for depth, lo, hi in ((1, 3, 8), (3, 6, 21)):
        for _ in range(30):
            g = numbers.settle_gold(_st(depth=depth), {"gold": 500})["gold"]
            assert lo <= g <= hi
    assert numbers.settle_gold(_st(), {"gold": 200, "inventory_remove": ["Шлем"]})["gold"] == 20
    assert numbers.settle_gold(_st(), {"gold": -5})["gold"] == -5


def test_coin_carriers_drop_gold_beasts_do_not():
    for _ in range(20):
        assert 3 <= numbers.kill_gold([{"id": "goblin"}], 1) <= 8
        assert numbers.kill_gold([{"id": "wolf"}, {"id": "rat"}], 1) == 0
        assert 26 <= numbers.kill_gold([{"id": "ash_priest"}], 3) <= 56


def test_treasury_takes_found_gold_up_to_what_is_carried():
    assert numbers.treasury_take({"gold": 50, "start_gold": 30, "found_gold": 20}) == 20
    assert numbers.treasury_take({"gold": 35, "start_gold": 30, "found_gold": 20}) == 20  # тратил дорожные
    assert numbers.treasury_take({"gold": 8, "start_gold": 30, "found_gold": 20}) == 8    # потратил и добычу
    assert numbers.treasury_take({"gold": 45, "start_gold": 30}) == 15                     # старый забег


def test_xp_for_outcomes_not_for_looking_at_walls():
    easy = [{"kind": "check", "success": True, "dc": 8}] * 5
    assert numbers.turn_xp(_st(), _st(), easy, []) == 0
    hard = [{"kind": "check", "success": True, "dc": 12}] * 5
    assert numbers.turn_xp(_st(), _st(), hard, []) == numbers.XP_CHECKS_PER_TURN
    kills = [{"id": "goblin", "max_hp": 7}, {"id": "ash_priest", "max_hp": 45}]
    assert numbers.turn_xp(_st(), _st(), [], kills) == 7 + numbers.XP_BOSS
    assert numbers.turn_xp(_st(depth=1), _st(depth=3), [], []) == 15 * 2 + 15 * 3
    assert numbers.turn_xp(_st(depth=3, max_depth=3), _st(depth=2), [], []) == 0
    assert numbers.turn_xp(_st(), _st(), [], [], hauled=6, extracted=True) == 22


def test_check_dc_floor():
    st = _st()
    r = master._exec_roll({"kind": "check", "sides": 20, "dc": 4, "stat": "WIS", "reason": "Осмотр"}, st)
    assert r["dc"] == numbers.MIN_CHECK_DC


def test_two_attacks_then_two_damages_are_paired_in_order():
    st = _st()
    numbers.note_roll(st, "enemy_attack", {"attacker": "rat"}, {"success": True})
    numbers.note_roll(st, "enemy_attack", {"attacker": "undead_guard"}, {"success": True})
    a = numbers.damage_roll({}, st)
    b = numbers.damage_roll({}, st)
    assert a["spec"] == "1d4" and b["spec"] == "1d8" and a["by"] == b["by"] == "enemy"
    assert numbers.settle_hp(st, {}, [a, b])["hp"] == -(a["total"] + b["total"])


def test_missed_attack_does_not_steal_the_next_hits_damage():
    st = _st()
    numbers.note_roll(st, "enemy_attack", {"attacker": "rat"}, {"success": False})
    numbers.note_roll(st, "enemy_attack", {"attacker": "goblin"}, {"success": True})
    r = numbers.damage_roll({}, st)
    assert r["spec"] == "1d6" and not r["void"]


def test_sweep_attack_pays_damage_per_target():
    st = _st()
    numbers.note_roll(st, "player_attack", {"target": "goblin"}, {"success": True, "targets": 2})
    assert numbers.damage_roll({}, st)["by"] == "player"
    assert numbers.damage_roll({}, st)["by"] == "player"
    assert numbers.damage_roll({}, st)["by"] is None

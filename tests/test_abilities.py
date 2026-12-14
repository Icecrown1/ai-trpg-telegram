"""Пакет Б: герой умеет своё — главный параметр, умения классов, находчивость, пощада."""
from server.game import abilities, master, numbers, rules, combat
from server.game.dungeons import get_dungeon, DEFAULT_DUNGEON


def _hero(cls="mage", level=1, foes=()):
    st = rules.new_character("Тест", "human", cls, get_dungeon(DEFAULT_DUNGEON))
    st["level"] = level
    if foes:
        st["combat"] = {"round": 1, "order": [{"name": "Ты", "side": "ally", "you": True, "hp": 6, "max_hp": 6}] + [
            {"name": n, "side": "enemy", "id": i, "hp": hp, "max_hp": hp} for n, i, hp in foes]}
    return st


def test_primary_stat_never_below_14():
    for cls, prio in (("fighter", "STR"), ("mage", "INT"), ("rogue", "DEX"), ("cleric", "WIS")):
        for _ in range(60):
            st = rules.new_character("Т", "elf", cls)
            assert st["stats"][prio] >= 14
            second = rules.CLASSES[cls]["stat_priority"][1]
            assert st["stats"][second] >= 12


def test_new_hero_has_charges_and_fighter_gets_second_wind():
    assert _hero("mage")["charges"] == {"Сон": 2}
    f = _hero("fighter")
    assert "Второе дыхание" in f["spells"] and f["charges"] == {"Второе дыхание": 1}


def test_magic_missile_always_hits_and_lands_on_target():
    st = _hero(foes=[("Волк", "wolf", 11)])
    for _ in range(20):
        r = master._exec_roll({"kind": "spell", "spell": "Магическая стрела", "target": "wolf", "reason": "Стрела"}, st)
        assert r["kind"] == "damage" and r["by"] == "player" and 4 <= r["total"] <= 10 and r["target"] == "wolf"
    d = numbers.settle_enemies(st, {}, [r])
    assert d["combat"]["enemy_hp"]["Волк"] == -r["total"]


def test_sleep_disables_weak_foe_and_spends_charges():
    st = _hero(foes=[("Волк", "wolf", 11)])
    r = master._exec_roll({"kind": "spell", "spell": "Сон", "target": "wolf", "reason": "Сон"}, st)
    assert r["success"] and st["charges"]["Сон"] == 1
    hit = master._exec_roll({"kind": "enemy_attack", "attacker": "wolf", "reason": "Укус"}, st)
    assert hit["success"] is False and not hit["rolls"]           # спящий не кусает
    atk = master._exec_roll({"kind": "player_attack", "target": "wolf", "reason": "Добить"}, st)
    assert atk["success"] and atk["crit"]                         # по спящему — попадание и крит
    assert st["combat"]["order"][1]["held"] == 0                  # удар разбудил
    master._exec_roll({"kind": "spell", "spell": "Сон", "target": "wolf"}, st)
    out = master._exec_roll({"kind": "spell", "spell": "Сон", "target": "wolf"}, st)
    assert out["success"] is False and "зарядов не осталось" in out["reason"]


def test_sleep_fails_on_bosses_and_strong_foes():
    st = _hero(foes=[("Жрец", "ash_priest", 45)])
    r = master._exec_roll({"kind": "spell", "spell": "Сон", "target": "ash_priest"}, st)
    assert r["success"] is False and "крепок" in r["reason"]


def test_hold_wears_off_with_rounds():
    st = _hero("druid", foes=[("Кабан", "boar", 13)])
    master._exec_roll({"kind": "spell", "spell": "Опутывание", "target": "boar"}, st)
    for _ in range(2):
        combat.apply(st, {}, 1)
        assert abilities.attacker_held(st, "boar")
    combat.apply(st, {}, 1)
    assert not abilities.attacker_held(st, "boar")


def test_unknown_spell_does_nothing():
    st = _hero("fighter", foes=[("Волк", "wolf", 11)])
    r = master._exec_roll({"kind": "spell", "spell": "Магическая стрела", "target": "wolf"}, st)
    assert r["success"] is False and r["total"] == 0


def test_cleric_cure_heals_through_settle_hp():
    st = _hero("cleric")
    r = master._exec_roll({"kind": "spell", "spell": "Лечение ран"}, st)
    assert r["by"] == "heal" and numbers.settle_hp(st, {}, [r])["hp"] == r["total"] >= 1


def test_rogue_sneak_attack_with_ally():
    st = _hero("rogue", foes=[("Гоблин", "goblin", 7)])
    st["party"] = [{"name": "Брам", "hp": 8, "max_hp": 8}]
    st["equipment"] = {"weapon": {"name": "Кинжал", "dmg": "1d4"}}
    numbers.note_roll(st, "player_attack", {"target": "goblin"}, {"success": True, "sneak": "1d6"})
    d = numbers.damage_roll({"reason": "Урон"}, st)
    assert d["spec"].startswith("1d4+1d6") and d["count"] == 2


def test_archer_crits_from_14():
    assert abilities.crit_from({"class": "archer"}) == 14 and abilities.crit_from({"class": "mage"}) == 16


def test_environment_damage_is_at_least_2d6():
    st = _hero(foes=[("Волк", "wolf", 11)])
    for _ in range(20):
        r = numbers.damage_roll({"reason": "Кол", "sides": 4, "count": 1, "environment": True, "target": "wolf"}, st)
        assert r["count"] == 2 and r["sides"] == 6 and r["target"] == "wolf"


def test_spared_foes_give_xp_but_hero_fleeing_does_not():
    beaten = [{"id": "goblin", "hp": 2, "max_hp": 7}]
    fresh = [{"id": "goblin", "hp": 7, "max_hp": 7}]
    assert numbers.spared_xp(beaten, []) == 7
    assert numbers.spared_xp(fresh, []) == 0
    assert numbers.spared_xp(fresh, [{"kind": "check", "success": True, "reason": "Уговорить (ХАР +1)"}]) == 7
    assert numbers.spared_xp(beaten, [{"kind": "retreat", "success": True}]) == 0

"""Б-4 преданность, Б-6 рост HP по классу."""
from server.game import loyalty, numbers, state as state_mod


def test_ranks_and_hp_bonus_on_promotion():
    m = {"name": "Борин", "hp": 3, "max_hp": 10, "loyalty": 2}
    m = loyalty.come_home(m)
    assert m["loyalty"] == 3 and m["rank"] == "ветеран" and m["max_hp"] == 14 and m["hp"] == 14
    m = loyalty.come_home(m)
    assert m["rank"] == "ветеран" and m["max_hp"] == 14
    m = loyalty.come_home(m)
    assert m["rank"] == "побратим" and m["max_hp"] == 18


def test_veteran_hits_harder_in_the_damage_cap():
    fight = {"round": 1, "order": [{"name": "Огр", "side": "enemy", "id": "ogre", "hp": 30, "max_hp": 30}]}
    told = {"combat": {"enemy_hp": {"Огр": -30}}}
    rookie = {"combat": fight, "party": [{"name": "Б", "hp": 8, "loyalty": 0}]}
    vet = {"combat": fight, "party": [{"name": "Б", "hp": 8, "loyalty": 3}]}
    assert numbers.settle_enemies(rookie, told, [])["combat"]["enemy_hp"]["Огр"] == -6
    assert numbers.settle_enemies(vet, told, [])["combat"]["enemy_hp"]["Огр"] == -10


def _hero(cls, con=10):
    return {"class": cls, "stats": {"CON": con}, "level": 1, "xp": 0, "hp": 10, "max_hp": 10,
            "gold": 0, "inventory": []}


def test_level_hp_follows_class_hit_die():
    gains = {}
    for cls in ("mage", "rogue", "cleric", "fighter"):
        st = state_mod.apply_delta(_hero(cls), {"xp": 100})
        gains[cls] = st["max_hp"] - 10
    assert gains == {"mage": 3, "rogue": 4, "cleric": 5, "fighter": 6}
    st = state_mod.apply_delta(_hero("fighter", con=16), {"xp": 100})
    assert st["max_hp"] == 10 + 6 + 3
    st = state_mod.apply_delta(_hero("mage", con=3), {"xp": 100})
    assert st["max_hp"] == 11

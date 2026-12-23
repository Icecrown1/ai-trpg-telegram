"""Character rules in the spirit of PLATO dnd / AD&D. All numbers server-side."""
from ..dice import roll_3d6
from .resources import BACKPACK_CAPACITY_DEFAULT

STATS = ["STR", "INT", "WIS", "DEX", "CON", "CHA"]
PRIMARY_FLOOR, SECONDARY_FLOOR = 14, 12

CLASSES = {
    "fighter": {
        "stat_priority": ["STR", "CON", "DEX", "WIS", "CHA", "INT"],
        "name": "Воин", "hit_die": 10,
        "start_items": ["Меч", "Кольчуга", "Факел"],
        "desc": "Сталь решает всё. Больше HP, точнее удары.",
    },
    "mage": {
        "stat_priority": ["INT", "WIS", "DEX", "CON", "CHA", "STR"],
        "name": "Маг", "hit_die": 4,
        "start_items": ["Посох", "Гримуар", "Свеча"],
        "desc": "Хрупок, но одно заклинание меняет бой.",
        "spells": ["Магическая стрела", "Свет", "Сон"],
    },
    "cleric": {
        "stat_priority": ["WIS", "CON", "STR", "CHA", "INT", "DEX"],
        "name": "Клирик", "hit_die": 8,
        "start_items": ["Булава", "Щит", "Святой символ"],
        "desc": "Лечит раны и жжёт нежить верой.",
        "spells": ["Лечение ран", "Свет", "Защита от зла"],
    },
    "rogue": {
        "stat_priority": ["DEX", "CHA", "INT", "WIS", "CON", "STR"],
        "name": "Плут", "hit_die": 6,
        "start_items": ["Кинжал", "Отмычки", "Верёвка"],
        "desc": "Ловушки, тени, чужие карманы.",
    },
    "archer": {
        "stat_priority": ["DEX", "WIS", "CON", "STR", "INT", "CHA"],
        "name": "Лучник", "hit_die": 8,
        "start_items": ["Короткий лук", "Колчан стрел", "Охотничий нож"],
        "desc": "Смерть с расстояния. Ловкость решает.",
    },
    "templar": {
        "stat_priority": ["STR", "CON", "WIS", "CHA", "INT", "DEX"],
        "name": "Храмовник", "hit_die": 10,
        "start_items": ["Двуручный меч", "Латный нагрудник", "Обет на пергаменте"],
        "desc": "Сталь и вера в одном ударе. Медлителен, но неумолим.",
        "spells": ["Кара света", "Стойкость"],
    },
    "druid": {
        "stat_priority": ["WIS", "CON", "INT", "DEX", "CHA", "STR"],
        "name": "Друид", "hit_die": 8,
        "start_items": ["Посох из живого дуба", "Мешочек трав", "Костяной амулет"],
        "desc": "Говорит с тем, что растёт и рычит.",
        "spells": ["Опутывание", "Лечение природой", "Звериный облик"],
        "talents": ["beast_speech"],
    },
}

RACES = {
    "human": {"name": "Человек", "mods": {"STR": 1}, "hp_bonus": 0,
              "desc": "+1 СИЛ · свои среди людей: город и Обитель",
              "affinity": "monastery"},
    "elf":   {"name": "Эльф", "mods": {"DEX": 2}, "hp_bonus": 0,
              "desc": "+2 ЛОВ · лес узнаёт своего",
              "affinity": "forest"},
    "dwarf": {"name": "Дварф", "mods": {"CON": 1}, "hp_bonus": 3,
              "desc": "+1 ВЫН, +3 HP · камень Кар-Морда помнит его род",
              "affinity": "kar_mord"},
}


def level_hp(state: dict) -> int:
    """Прибавка здоровья за уровень: средний кубик хитов класса (вверх) + ВЫН, не меньше 1.
    Маг d4 → 3, плут d6 → 4, клирик d8 → 5, воин d10 → 6 (до ВЫН)."""
    die = int((CLASSES.get(state.get("class")) or {}).get("hit_die", 8))
    con = int((state.get("stats") or {}).get("CON", 10) or 10)
    return max(1, die // 2 + 1 + mod(con))


def mod(score: int) -> int:
    """Classic ability modifier."""
    return (score - 10) // 2


def _dedupe(items):
    from .state import dedupe_items
    return dedupe_items(list(items or []))


def seeker_to_state(seeker, dungeon: dict, name_override=None) -> dict:
    """Собрать боевое состояние из персистентного искателя."""
    c = CLASSES[seeker.cls]
    from .gear import normalize_loadout
    # стартовый набор — только совсем новому искателю (без вещей и без снаряжения)
    fresh = not seeker.inventory and not seeker.equipment and not getattr(seeker, "gear_bag", None)
    inv0 = list(c["start_items"]) if fresh else _dedupe(seeker.inventory or [])
    eq, bag, inv0 = normalize_loadout(seeker.equipment or {}, getattr(seeker, "gear_bag", None) or [], inv0)
    from .talents import capacity_bonus
    talents = list(seeker.talents or [])
    from .artifacts import ARTIFACTS, capacity_penalty
    pack_bonus = (int((eq.get("pack") or {}).get("capacity", 0)) + capacity_bonus(talents)
                  - capacity_penalty(seeker.inventory))
    return _with_abilities({
        "name": name_override or seeker.name,
        "race": seeker.race, "class": seeker.cls,
        "level": seeker.level, "xp": seeker.xp,
        "stats": dict(seeker.stats),
        "hp": seeker.max_hp, "max_hp": seeker.max_hp,
        "gold": 30, "start_gold": 30, "found_gold": 0,  # дорожные: в казну при выходе не идут
        "inventory": inv0,
        "bag": bag,
        # призрачный доспех заново дарит синие сердца в начале каждого забега
        "ward": 3 if "Призрачный доспех" in inv0 else 0,
        "spells": list(c.get("spells", [])),
        "location": dungeon["start_location"], "depth": 1,
        "flags": {"shard_fate": True} if ARTIFACTS["crown_shard"]["name"] in inv0 else {},
        # зубец павшей короны дарит второе очко судьбы в каждом походе
        "fate": 2 if ARTIFACTS["crown_shard"]["name"] in inv0 else 1,
        "backpack": {"capacity": BACKPACK_CAPACITY_DEFAULT + pack_bonus, "res": {}},
        "equipment": eq,
        "talents": talents,
        "stat_points": int(seeker.stat_points or 0),
        "talent_points": int(seeker.talent_points or 0),
        "scene": {"place": dungeon["start_location"],
                  "exits": list(dungeon["start_exits"]), "objects": [], "beings": []},
        "party": [],
    })


def _with_abilities(st: dict) -> dict:
    """Умения класса в листе и полные заряды на старте похода (abilities.py)."""
    from .abilities import CLASS_GRANTS, fresh_charges, KEY
    st["spells"] = list(st.get("spells") or []) + [g for g in CLASS_GRANTS.get(st.get("class"), [])
                                                     if g not in (st.get("spells") or [])]
    st[KEY] = fresh_charges(st)
    return st


def new_character(name: str, race: str, cls: str, dungeon: dict = None) -> dict:
    if race not in RACES or cls not in CLASSES:
        raise ValueError("unknown race/class")
    c = CLASSES[cls]
    # честные шесть 3d6, но лучшие броски уходят в профильные статы класса
    rolls = sorted((roll_3d6() for _ in STATS), reverse=True)
    # герой должен уметь своё: главный параметр класса не ниже 14, второй — не ниже 12
    rolls[0], rolls[1] = max(rolls[0], PRIMARY_FLOOR), max(rolls[1], SECONDARY_FLOOR)
    priority = c.get("stat_priority", list(STATS))
    stats = {stat: rolls[i] for i, stat in enumerate(priority)}
    for s, m in RACES[race]["mods"].items():
        stats[s] = max(3, min(18, stats[s] + m))
    max_hp = c["hit_die"] + max(0, mod(stats["CON"])) + int(RACES[race].get("hp_bonus", 0))
    st = {
        "name": name[:24] or "Безымянный",
        "race": race,
        "class": cls,
        "level": 1,
        "xp": 0,
        "stats": stats,
        "hp": max_hp,
        "max_hp": max_hp,
        "gold": 30, "start_gold": 30, "found_gold": 0,  # дорожные: в казну при выходе не идут
        "fate": 1,  # очко судьбы: один раз спасает от смерти за забег
        "backpack": {"capacity": BACKPACK_CAPACITY_DEFAULT, "res": {}},
        "equipment": {},
        "bag": [],
        "ward": 0,
        "talents": list(c.get("talents", [])),
        "stat_points": 0,
        "talent_points": 0,
        "inventory": list(c["start_items"]),
        "spells": list(c.get("spells", [])),
        "location": (dungeon or {}).get("start_location", "Врата подземелья Кар-Морд"),
        "scene": {"place": (dungeon or {}).get("start_location", "Врата подземелья Кар-Морд"),
                  "exits": list((dungeon or {}).get("start_exits", ["внутрь, за врата"])),
                  "objects": [], "beings": []},
        "depth": 1,
        "flags": {},
    }
    from .gear import normalize_loadout
    st["equipment"], st["bag"], st["inventory"] = normalize_loadout({}, [], st["inventory"])
    return _with_abilities(st)

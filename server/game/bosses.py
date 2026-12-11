"""Три пастыря тьмы — цель кампании. Победа засчитывается городу, только если искатель,
убивший босса, вернулся живым (экстракция): «вернись, чтобы рассказать».

Как сервер понимает, что босс убит (мастеру на слово не верим):
  * boss_killed — сервер сам видел, как HP босса в очереди боя дошло до 0;
  * boss_defeated от мастера — принимается, только если этот босс был в бою (boss_engaged).
Флаг города: boss_<id подземелья> = True.
"""
from . import bestiary
from .dungeons import DUNGEONS

BOSSES = {"kar_mord": "ash_priest", "forest": "root_pastor", "monastery": "archimandrite"}


def city_flag(dungeon_id: str) -> str:
    return f"boss_{dungeon_id}"


def is_boss(creature_id) -> bool:
    return bool((bestiary.get(creature_id) or {}).get("boss"))


def credited(state: dict, dungeon_id: str) -> bool:
    """Убил ли искатель хозяина этого подземелья в этом забеге."""
    boss = BOSSES.get(dungeon_id)
    flags = state.get("flags") or {}
    if not boss:
        return False
    if flags.get("boss_killed") == boss:
        return True
    return bool(flags.get("boss_defeated")) and flags.get("boss_engaged") == boss


def killed_in_delta(state: dict, delta: dict) -> bool:
    """Падёт ли босс в этом ходе (до применения дельты): для щедрой добычи на ходу победы."""
    delta = delta or {}
    hp = ((delta.get("combat") or {}).get("enemy_hp")) or {}
    for e in (state.get("combat") or {}).get("order", []):
        if e.get("side") == "enemy" and is_boss(e.get("id")) and e.get("name") in hp:
            try:
                if int(e.get("hp", 0)) + int(hp[e["name"]]) <= 0:
                    return True
            except (TypeError, ValueError):
                pass
    return bool((delta.get("flags") or {}).get("boss_defeated")) and \
        bool((state.get("flags") or {}).get("boss_engaged"))


def boss_name(dungeon_id: str) -> str:
    return bestiary.get(BOSSES[dungeon_id])["name"]


def defeated(city_flags: dict) -> list:
    """id подземелий, чьи хозяева повержены."""
    return [d for d in BOSSES if (city_flags or {}).get(city_flag(d))]


def trophies(city_flags: dict) -> list:
    """Для экрана города: три головы, кто уже на площади."""
    return [{"dungeon": d, "dungeon_name": DUNGEONS[d]["name"],
             "boss": bestiary.get(b)["name"], "defeated": bool((city_flags or {}).get(city_flag(d)))}
            for d, b in BOSSES.items()]

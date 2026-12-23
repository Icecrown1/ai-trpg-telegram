"""Кампания: три головы → дары городу → коронация → «Новая ночь» (новая игра+).

Флаги города:
  boss_<подземелье>  — хозяин повержен в этом правлении (bosses.py);
  crowned            — наследник коронован в этом правлении;
  cycle              — сколько раз тьма возвращалась (0 — первое правление).

Дары за головы действуют сразу и навсегда: после первой коронации все три остаются и в Новой ночи.
Новая ночь: хозяева восстают, флаги голов снимаются, город и люди остаются. Враги крепче,
золота больше, в сокровищницах встречаются артефакты, которых раньше не было.
"""
from . import bosses

BOONS = {
    "kar_mord": {"name": "Горн под площадью", "desc": "каждый искатель уходит в поход с синим сердцем "
                                                      "(гасит один удар)"},
    "forest": {"name": "Лесной обоз", "desc": "+2 слота рюкзака в каждом походе"},
    "monastery": {"name": "Дорога паломников", "desc": "+20 дорожных монет в каждый поход"},
}
WARD_BONUS, PACK_BONUS, PURSE_BONUS = 1, 2, 20
MAX_SCALE = 4  # дальше четвёртой ночи враги не растут


def cycle(flags: dict) -> int:
    try:
        return max(0, int((flags or {}).get("cycle") or 0))
    except (TypeError, ValueError):
        return 0


def boons(flags: dict) -> list:
    """id подземелий, чьи дары работают."""
    return list(BOONS) if cycle(flags) > 0 else bosses.defeated(flags)


def apply_start(state: dict, flags: dict) -> dict:
    """Дары города и счёт ночей — в состояние нового забега. На искателя не записываются."""
    have = boons(flags)
    state["cycle"] = cycle(flags)
    if "kar_mord" in have:
        state["ward"] = int(state.get("ward", 0) or 0) + WARD_BONUS
    if "forest" in have:
        state["backpack"]["capacity"] = int(state["backpack"]["capacity"]) + PACK_BONUS
    if "monastery" in have:
        state["gold"] += PURSE_BONUS
        state["start_gold"] += PURSE_BONUS
    return state


# ---------- сила Новой ночи ----------

def _scale(state: dict) -> int:
    return min(MAX_SCALE, cycle(state))


def foe_hp(hp: int, n: int) -> int:
    return round(hp * (1 + 0.25 * min(MAX_SCALE, max(0, int(n or 0)))))


def foe_ac_bonus(state: dict) -> int:
    return min(2, _scale(state))


def foe_atk_bonus(state: dict) -> int:
    return min(3, _scale(state))


def scale_gold(state: dict, amount: int) -> int:
    return round(amount * (1 + 0.25 * _scale(state)))


def master_brief(state: dict):
    n = cycle(state)
    if not n:
        return None
    return (f"Новая ночь, {n}-я по счёту: наследник коронован, но тьма вернулась. Хозяева подземелий восстали, "
            "твари матёрее прежних (HP, КД и атаку сервер уже поднял — чисел не называй). "
            "Обитатели помнят корону: кто-то боится, кто-то мстит")


# ---------- коронация ----------

def status(flags: dict, buildings: dict) -> dict:
    """Для экрана города: что сделано и чего не хватает до короны."""
    flags = flags or {}
    heads = bosses.defeated(flags)
    crowned = bool(flags.get("crowned"))
    missing = []
    if len(heads) < len(bosses.BOSSES):
        missing.append(f"головы хозяев: {len(heads)} из {len(bosses.BOSSES)}")
    if int((buildings or {}).get("throne", 0) or 0) < 1:
        missing.append("Тронный зал")
    have = boons(flags)
    return {"cycle": cycle(flags), "crowned": crowned, "missing": missing,
            "can_crown": not crowned and not missing,
            "boons": [{"dungeon": d, **b, "active": d in have} for d, b in BOONS.items()]}


def crown(flags: dict) -> dict:
    return {**(flags or {}), "crowned": True}


def new_night(flags: dict) -> dict:
    """Следующее правление: хозяева восстали, корона ждёт новых подвигов."""
    drop = {bosses.city_flag(d) for d in bosses.BOSSES} | {"crowned"}
    out = {k: v for k, v in (flags or {}).items() if k not in drop}
    out["cycle"] = cycle(flags) + 1
    return out

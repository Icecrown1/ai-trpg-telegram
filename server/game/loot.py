"""Таблицы добычи: мастер решает, ЧТО и КОГДА нашлось, сервер — СКОЛЬКО.

Раньше количество сырья называла нейросеть, и экономика города зависела от модели:
Haiku и GPT выдавали разное. Теперь из resources_add мастера берётся только тип находки
(число игнорируется), а количество бросается по таблице: тир ресурса × глубина.

Порядок обработки resources_add за ход:
  1. редкое сырьё выше своей глубины понижается до простого (MIN_DEPTH / _DOWNGRADE);
  2. сырьё, которое лежит на полу этого места (игрок выбросил), — это подбор: берётся ровно
     сколько лежит и убирается с пола (раньше оно удваивалось);
  3. остальное — находка: не больше MAX_TYPES типов за ход, количество — бросок по таблице;
  4. на мелких глубинах — не больше TURN_CAP единиц за ход (первый ярус не кормит целое здание);
  5. на ходу победы над боссом — щедрее: больше типов, +1 к броску, без лимита хода;
  6. живое золото — не больше RUN_CAP за забег.
"""
import secrets

from .resources import RESOURCES, MIN_DEPTH, _DOWNGRADE

# тир → [(с какой глубины, (мин, макс))]: берётся последняя строка, чья глубина достигнута
AMOUNT = {
    1: [(1, (1, 2)), (3, (2, 3)), (5, (2, 4))],
    2: [(2, (1, 1)), (3, (1, 2)), (5, (2, 3))],
    3: [(3, (1, 1)), (5, (1, 2))],
    4: [(5, (1, 1))],
}
MAX_TYPES = 2         # разных ресурсов за одну находку (ход)
MAX_TYPES_BOSS = 3
BOSS_BONUS = 1        # +1 к каждому броску на ходу победы над боссом
TURN_CAP = {1: 1, 2: 2}  # единиц сырья за ход на мелких глубинах (старая норма: ярус 1 — по одной)
RUN_CAP = {"living_gold": 2}


def amount_range(rid: str, depth: int) -> tuple:
    tier = RESOURCES[rid]["tier"]
    rng = (1, 1)
    for min_depth, r in AMOUNT.get(tier, []):
        if depth >= min_depth:
            rng = r
    return rng


def roll_amount(rid: str, depth: int, bonus: int = 0) -> int:
    lo, hi = amount_range(rid, depth)
    return lo + secrets.randbelow(hi - lo + 1) + bonus


def _downgrade(rid: str, depth: int):
    while rid and MIN_DEPTH.get(rid, 1) > depth:
        rid = _DOWNGRADE.get(rid)
    return rid


def roll_loot(state: dict, delta: dict, boss_turn: bool = False) -> dict:
    """Переписать resources_add мастера серверными количествами. Пол этого места — в state."""
    d = dict(delta or {})
    add = d.get("resources_add")
    if not isinstance(add, dict) or not add:
        return d
    depth = max(1, int(state.get("depth", 1) or 1))
    # мастер мог в этом же ходе спустить игрока глубже: находка — уже на новой глубине
    try:
        depth = max(depth, int(d.get("depth") or 0))
    except (TypeError, ValueError):
        pass

    place = (state.get("scene") or {}).get("place") or state.get("location")
    floor = state.get("floor") or {}
    floor_res = dict(floor.get("res") or {}) if floor.get("place") == place else {}

    out, found_types = {}, []
    for rid, cnt in add.items():
        try:
            want = max(0, int(cnt))
        except (TypeError, ValueError):
            continue
        if rid not in RESOURCES or RESOURCES[rid].get("crafted") or want == 0:
            continue
        on_floor = int(floor_res.get(rid, 0))
        if on_floor > 0:  # подбор выброшенного: ровно сколько лежит, без броска
            take = min(want, on_floor)
            out[rid] = out.get(rid, 0) + take
            floor_res[rid] = on_floor - take
            continue
        rid = _downgrade(rid, depth)
        if rid and rid not in found_types:
            found_types.append(rid)

    taken = state.setdefault("loot_taken", {})  # счётчик редкого за забег (не во flags: их режут до 30)
    budget = None if boss_turn else TURN_CAP.get(depth)
    for rid in found_types[:MAX_TYPES_BOSS if boss_turn else MAX_TYPES]:
        n = roll_amount(rid, depth, BOSS_BONUS if boss_turn else 0)
        if budget is not None:
            n = min(n, budget)
            budget -= n
        cap = RUN_CAP.get(rid)
        if cap is not None:
            got = int(taken.get(rid, 0) or 0)
            n = max(0, min(n, cap - got))
            if n:
                taken[rid] = got + n
        if n:
            out[rid] = out.get(rid, 0) + n

    if floor.get("place") == place and floor.get("res") is not None:
        floor["res"] = {k: v for k, v in floor_res.items() if v > 0}
        state["floor"] = floor
    d["resources_add"] = out
    return d


def _left(before: dict, after: dict, offered: dict) -> dict:
    got = {k: after.get(k, 0) - before.get(k, 0) for k in offered}
    return {k: offered[k] - max(0, got.get(k, 0)) for k in offered if offered[k] - max(0, got.get(k, 0)) > 0}


def leave_on_floor(state: dict, before: dict, after: dict, offered: dict) -> None:
    """Не влезло в рюкзак — осталось лежать здесь: освободи место и подбери."""
    left = _left(before, after, offered)
    if not left:
        return
    place = (state.get("scene") or {}).get("place") or state.get("location")
    fl = state.get("floor") or {}
    if fl.get("place") != place:
        fl = {"place": place, "res": {}, "items": [], "gear": []}
    res = fl.setdefault("res", {})
    for k, v in left.items():
        res[k] = int(res.get(k, 0)) + v
    state["floor"] = fl


def pack_note(before: dict, after: dict, offered: dict) -> str:
    """Строка игроку: что реально легло в рюкзак, что не влезло."""
    from .resources import res_brief
    got = {k: after.get(k, 0) - before.get(k, 0) for k in offered}
    got = {k: v for k, v in got.items() if v > 0}
    left = _left(before, after, offered)
    parts = []
    if got:
        parts.append("🎒 В рюкзак: " + ", ".join(f"{n} +{v}" for n, v in res_brief(got).items()))
    if left:
        parts.append("Не влезло, лежит здесь: " + ", ".join(f"{n} ×{v}" for n, v in res_brief(left).items()))
    return ". ".join(parts) + ("." if parts else "")

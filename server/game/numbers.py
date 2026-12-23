"""Честные числа: урон, золото и опыт считает сервер, мастер только рассказывает.

Раньше попадание проверял сервер, а сколько снять хитов, сколько дать золота и опыта, писала
модель в state_delta. Модели разной щедрости давали разную игру: экономику города нельзя было
балансировать, опыт капал за осмотр стен.

Урон. Кубик урона сервер выбирает сам по последней атаке хода: удар врага — кубик из бестиария,
удар игрока — кубик оружия (крит добавляет кубик), проваленная проверка — ловушка.
HP героя меняется ровно на сумму показанных бросков урона по нему; урон врагам не больше
брошенного игроком (плюс запас на соратников).

Золото. Мастер решает, ЧТО нашлось (монеты), сервер — СКОЛЬКО, по таблице глубины.
Продажа вещи (inventory_remove в том же ходу) — цена мастера, но с потолком.

Опыт. За исход, а не за бросок: убитый враг, новая глубина, трудная проверка, вынесенная добыча.
"""
import re
import secrets

from . import bestiary as _bestiary

CTX = "_roll_ctx"  # служебное поле хода: последняя атака/проверка, перед сохранением убирается

# ---------- кубики ----------

_TERM = re.compile(r"([+-]?)\s*(\d*)\s*[dдк]\s*(\d+)|([+-])\s*(\d+)(?!\s*[dдк])", re.I)


def parse_spec(spec: str):
    """«1d8+1d4», «2d6 огнём», «1d6+1» → ([(кол-во, грани), ...], константа). Текст после формулы
    игнорируется. Пустая/непонятная формула → ([(1, 2)], 0) — голые руки."""
    head = re.match(r"\s*[\dкdд+\-\s]+", str(spec or ""), re.I)
    dice, const = [], 0
    for m in _TERM.finditer(head.group(0) if head else ""):
        if m.group(3):
            n = int(m.group(2) or 1)
            dice.append((max(1, min(n, 10)), max(2, min(int(m.group(3)), 20))))
        elif m.group(5):
            const += int(m.group(5)) * (-1 if m.group(4) == "-" else 1)
    return (dice or [(1, 2)]), const


def roll_spec(spec: str, reason: str = "", extra_dice: int = 0, bonus: int = 0) -> dict:
    """Бросок урона по формуле. extra_dice — лишние кубики первого типа (крит)."""
    dice, const = parse_spec(spec)
    if extra_dice:
        n, s = dice[0]
        dice = [(n + extra_dice, s)] + dice[1:]
    rolls = [secrets.randbelow(s) + 1 for n, s in dice for _ in range(n)]
    mod = const + int(bonus or 0)
    label = "+".join(f"{n}d{s}" for n, s in dice) + (f"{mod:+d}" if mod else "")
    return {"sides": dice[0][1], "count": len(rolls), "modifier": mod, "rolls": rolls,
            "total": max(0, sum(rolls) + mod), "reason": reason, "spec": label}


def weapon_spec(state: dict) -> str:
    return ((state.get("equipment") or {}).get("weapon") or {}).get("dmg") or "1d2"


def _queue(state: dict) -> dict:
    ctx = state.get(CTX)
    if not isinstance(ctx, dict) or "hits" not in ctx:
        ctx = {"hits": [], "last_miss": None}
        state[CTX] = ctx
    return ctx


def note_roll(state: dict, kind: str, args: dict, result: dict) -> None:
    """Очередь попаданий хода: мастер может бросить «атака, атака, урон, урон» — каждый урон
    берёт самое раннее неоплаченное попадание. Промах в очередь не встаёт."""
    ctx = _queue(state)
    ctx["hits"] = [h for h in ctx["hits"] if h["by"] != "hazard"]  # ловушка ждёт урона только сразу
    if kind == "enemy_attack":
        if result.get("success"):
            ctx["hits"].append({"by": "enemy", "foe": args.get("attacker")})
            ctx["last_miss"] = None
        else:
            ctx["last_miss"] = "enemy"
    elif kind == "player_attack":
        if result.get("success"):
            hit = {"by": "player", "target": args.get("target"), "crit": bool(result.get("crit")),
                   "fire": int(result.get("fire_bonus") or 0), "mod": int(result.get("stat_mod") or 0),
                   "sneak": result.get("sneak")}
            ctx["hits"].extend(dict(hit) for _ in range(int(result.get("targets") or 1)))
            ctx["last_miss"] = None
        else:
            ctx["last_miss"] = "player"
    elif kind in ("check", "ambush"):
        # провал проверки (ловушка, падение) — урон сразу за ним считается уроном по герою
        if result.get("success") is False:
            ctx["hits"].append({"by": "hazard"})


TRAP_SPEC, TRAP_DEEP = "2d6", "3d6"  # среда против врага: не меньше этого
_HEAL = re.compile(r"леч|зель|исцел|перевяз|восстан|снадоб|отвар|heal", re.I)


def _master_dice(args: dict, reason: str) -> dict:
    """Кубики мастера (ловушка, заклинание, лечение), но в разумных пределах."""
    try:
        sides = max(2, min(int(args.get("sides", 6) or 6), 12))
        count = max(1, min(int(args.get("count", 1) or 1), 4))
    except (TypeError, ValueError):
        sides, count = 6, 1
    return roll_spec(f"{count}d{sides}", reason)


def damage_roll(args: dict, state: dict) -> dict:
    """Бросок урона: формулу выбирает сервер по самому раннему неоплаченному попаданию.
    Лечение (зелье, перевязка, молитва) — отдельный бросок: попаданий не съедает, по герою
    засчитывается сервером, даже если мастер забыл написать hp."""
    ctx = _queue(state)
    reason = str(args.get("reason") or "Урон")
    if _HEAL.search(reason) or args.get("heal"):
        res = _master_dice(args, reason)
        res.update(kind="damage", by="heal", void=False)
        return res
    hit = ctx["hits"].pop(0) if ctx["hits"] else None
    by = (hit or {}).get("by")
    if by == "enemy":
        foe = _bestiary.get(hit.get("foe"))
        spec = (foe or {}).get("dmg") or "1d6"
        res = roll_spec(spec, f"{reason} [{(foe or {}).get('name', 'враг')}: {parse_label(spec)}]")
    elif by == "player":
        spec = parse_label(weapon_spec(state)) + (f"+{hit['sneak']}" if hit.get("sneak") else "")
        mod = int(hit.get("mod") or 0)
        res = roll_spec(spec, f"{reason} [{parse_label(spec)}" + (", крит: +кубик" if hit.get("crit") else "")
                        + (f", сила удара {mod:+d}" if mod else "") + "]",
                        extra_dice=1 if hit.get("crit") else 0, bonus=hit.get("fire", 0) + mod)
        res["total"] = max(1, res["total"])  # попал — хоть царапину, но оставил
        res["target"] = hit.get("target")
    elif hit is None and args.get("environment") and not ctx.get("last_miss"):
        # находчивость: кол, обвал, масло и факел, обращённые против врага, — бьют всерьёз
        spec = TRAP_DEEP if int(state.get("depth", 1) or 1) >= 3 else TRAP_SPEC
        res = _master_dice(args, reason)
        (n, s), = parse_spec(spec)[0]
        if res["count"] * res["sides"] < n * s:  # мастер поскупился — кубики находчивости
            res = roll_spec(spec, f"{reason} [находчивость: {spec}]")
        res["target"] = args.get("target")
    else:
        # ловушка, падение, заклинание: кубики мастера, но в разумных пределах
        res = _master_dice(args, reason)
    res["kind"] = "damage"
    res["by"] = by
    # урон сразу после промаха, когда платить нечем, — пустой
    res["void"] = bool(hit is None and ctx.get("last_miss"))
    if res["void"]:
        res["by"] = ctx["last_miss"]
        res["total"] = 0
        res["reason"] += " [промах — урона нет]"
        ctx["last_miss"] = None
    return res


def parse_label(spec: str) -> str:
    dice, const = parse_spec(spec)
    return "+".join(f"{n}d{s}" for n, s in dice) + (f"{const:+d}" if const else "")


# ---------- итог хода ----------

def _dmg(rolls, by):
    return sum(int(r.get("total", 0) or 0) for r in rolls or []
               if r.get("kind") == "damage" and r.get("by") in by and not r.get("void"))


def settle_hp(state: dict, delta: dict, rolls: list) -> dict:
    """HP героя — по броскам. Урон: ровно сумма бросков по нему. Лечение: брошенное лечение
    засчитывается целиком, даже если мастер забыл hp; без броска — до 4, «перевязал царапину»."""
    d = dict(delta or {})
    loss = _dmg(rolls, ("enemy", "hazard"))
    try:
        told = int(d.get("hp", 0) or 0)
    except (TypeError, ValueError):
        told = 0
    heal_rolled = _dmg(rolls, ("heal",))
    heal = heal_rolled if heal_rolled else (min(told, 4) if told > 0 else 0)
    hp = heal - loss
    if hp or "hp" in d:
        d["hp"] = hp
    return d


def settle_enemies(state: dict, delta: dict, rolls: list) -> dict:
    """Урон врагам — не больше брошенного игроком (+ до 1d6 за каждого живого соратника).
    Мастер не написал урон после попадания — сервер сам снимет его с цели."""
    d = dict(delta or {})
    combat = state.get("combat") or {}
    cd = dict(d.get("combat") or {}) if isinstance(d.get("combat"), dict) else {}
    told = {k: v for k, v in (cd.get("enemy_hp") or {}).items()} if isinstance(cd.get("enemy_hp"), dict) else {}
    dealt = _dmg(rolls, ("player",)) + _dmg(rolls, (None,))
    from .loyalty import allowance
    from .artifacts import horn_bonus
    cap = dealt + sum(allowance(m) + horn_bonus(state) for m in state.get("party") or []
                      if int(m.get("hp", 0) or 0) > 0)
    killed = {r.get("target") for r in rolls or [] if r.get("instant_kill")}
    order = list(combat.get("order") or []) + list(cd.get("start") or [])
    foes = {e.get("name"): e for e in order if e.get("side", "enemy") == "enemy"}

    hurt = {}
    for name, v in told.items():
        try:
            v = int(v)
        except (TypeError, ValueError):
            continue
        foe = foes.get(name) or {}
        if killed and foe.get("id") in killed and not (_bestiary.get(foe.get("id")) or {}).get("boss"):
            hurt[name] = -int(foe.get("hp") or 99)  # мгновенное убийство — без потолка
            continue
        if v < 0:
            hurt[name] = v
        else:
            hurt[name] = 0  # «лечить» врагов мастер не может
    neg = -sum(v for n, v in hurt.items() if v < 0 and not (killed and (foes.get(n) or {}).get("id") in killed))
    if neg > cap:
        # срезаем пропорционально, по порядку, пока не уложимся
        budget = cap
        for n in list(hurt):
            if hurt[n] >= 0 or (killed and (foes.get(n) or {}).get("id") in killed):
                continue
            take = min(-hurt[n], budget)
            hurt[n] = -take
            budget -= take
    elif neg == 0 and dealt > 0 and foes:
        # попал, бросил урон, а в enemy_hp пусто — снимаем с цели удара (или с первого врага)
        target = next((r.get("target") for r in rolls or [] if r.get("by") == "player" and not r.get("void")), None)
        name = next((n for n, e in foes.items() if target and e.get("id") == target), None) or next(iter(foes))
        hurt[name] = -dealt
    hurt = {n: v for n, v in hurt.items() if v}
    if hurt or "enemy_hp" in cd:
        cd["enemy_hp"] = hurt
        d["combat"] = cd
    return d


# ---------- золото ----------

GOLD_BY_DEPTH = {1: "1d6+2", 2: "2d6+2", 3: "3d6+3", 4: "4d6+4"}
GOLD_DEEP = "5d6+5"
GOLD_BOSS = "6d6+20"
SALE_CAP = 15  # продажа вещи торговцу: не дороже 15 + 5 за глубину
# кто носит кошель: люди, гоблины, нежить в родовом снаряжении. Звери и духи — нет.
COIN_CARRIERS = {"goblin", "cultist", "undead_guard", "ash_novice", "mad_novice", "white_cultist"}
FOUND = "found_gold"  # сколько золота добыто в этом забеге: при выходе — в казну


def gold_spec(depth) -> str:
    return GOLD_BY_DEPTH.get(int(depth or 1), GOLD_DEEP)


def kill_gold(killed: list, depth) -> int:
    """Монеты с павших: сервер сам обшаривает кошели, мастеру не нужно помнить про gold."""
    total = 0
    for k in killed or []:
        foe = _bestiary.get(k.get("id")) or {}
        if foe.get("boss"):
            total += roll_spec(GOLD_BOSS)["total"]
        elif k.get("id") in COIN_CARRIERS:
            total += roll_spec(gold_spec(depth))["total"]
    return total


def treasury_take(state: dict) -> int:
    """В казну — всё добытое в забеге, но не больше, чем донёс. Дорожные монеты тратятся первыми:
    купил у Хрома на дорожные — добыча цела."""
    gold = max(0, int(state.get("gold", 0) or 0))
    if FOUND in state:
        return min(gold, max(0, int(state.get(FOUND) or 0)))
    return max(0, gold - int(state.get("start_gold", 30) or 0))  # забеги, начатые до казны по добыче


def settle_gold(state: dict, delta: dict, boss_turn: bool = False) -> dict:
    d = dict(delta or {})
    try:
        told = int(d.get("gold", 0) or 0)
    except (TypeError, ValueError):
        told = 0
    if told <= 0:
        return d  # траты и «ничего» — как сказал мастер (apply_delta не даст уйти в минус)
    depth = int(state.get("depth", 1) or 1)
    if d.get("inventory_remove"):  # сбыл вещь — цена мастера, но с потолком
        d["gold"] = min(told, SALE_CAP + 5 * depth)
        return d
    from .campaign import scale_gold
    d["gold"] = scale_gold(state, roll_spec(gold_spec(depth))["total"])  # клад босса добавит kill_gold
    return d


# ---------- опыт ----------

XP_DESCENT = 15        # × номер новой глубины, один раз за забег
XP_HARD_CHECK = 5      # удачная проверка со СЛ 10+
XP_HARD_DC = 10
XP_CHECKS_PER_TURN = 10
XP_BOSS = 100


def kill_xp(foe_entry: dict) -> int:
    foe = _bestiary.get(foe_entry.get("id")) or {}
    if foe.get("boss"):
        return XP_BOSS
    return max(5, int(foe_entry.get("max_hp") or foe.get("hp") or 5))


def spared_xp(spared: list, rolls: list) -> int:
    """Пощада — тоже победа: враг сдался, бежал или ушёл договорившись. Опыт как за убитого,
    если его побили (HP ниже максимума) или уговорили (удачная проверка ХАР в этом ходу).
    Бегство самого героя (retreat) опыта не даёт."""
    if any(r.get("kind") == "retreat" for r in rolls or []):
        return 0
    recruited = {r.get("target") for r in rolls or [] if r.get("kind") == "recruit" and r.get("success") is True}
    spared = [e for e in spared or [] if e.get("id") not in recruited]  # переманенных считает turn_xp
    talked = any(r.get("kind") == "check" and r.get("success") is True
                 and "ХАР" in str(r.get("reason") or "") for r in rolls or [])
    return sum(kill_xp(e) for e in spared or []
               if talked or int(e.get("hp", 0) or 0) < int(e.get("max_hp", 0) or 0))


def turn_xp(before: dict, after: dict, rolls: list, killed: list, hauled: int = 0, extracted: bool = False,
            spared: list = None) -> int:
    xp = sum(kill_xp(k) for k in killed or []) + spared_xp(spared, rolls)
    recruited = [r.get("target") for r in rolls or [] if r.get("kind") == "recruit" and r.get("success") is True]
    xp += sum(kill_xp({"id": t}) for t in recruited if t)  # переманил — победил без крови
    seen = int(before.get("max_depth") or before.get("depth") or 1)
    depth = int(after.get("depth", 1) or 1)
    if depth > seen:
        xp += sum(XP_DESCENT * d for d in range(seen + 1, depth + 1))
    checks = sum(XP_HARD_CHECK for r in rolls or []
                 if r.get("kind") in ("check", "ambush", "recruit") and r.get("success") is True
                 and int(r.get("dc") or 0) >= XP_HARD_DC)
    xp += min(checks, XP_CHECKS_PER_TURN)
    if extracted:
        xp += 10 + 2 * int(hauled or 0)
    return xp


# ---------- сложность ----------

MIN_CHECK_DC = 8  # ниже — бросок ничего не решает; без риска мастер не бросает вовсе


def floor_dc(kind: str, dc):
    if dc is None or kind not in ("check", None, ""):
        return dc
    try:
        return max(MIN_CHECK_DC, min(int(dc), 25))
    except (TypeError, ValueError):
        return dc

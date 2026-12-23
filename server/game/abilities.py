"""Умения классов: что герой умеет, решает сервер, а не щедрость мастера.

Раньше «Магическая стрела» была обычным ударом посоха с броском, а «Сон» — проверкой ИНТ:
маг с 6 HP промахивался и умирал от первого волка. Теперь заклинание — отдельный бросок
kind "spell": сервер знает, есть ли оно у героя, сколько осталось зарядов и что оно делает.

Действия:
  damage  — урон без броска на попадание (стрела, кара): засчитывается по цели как удар игрока;
  heal    — лечение героя: засчитывается как бросок лечения (numbers.settle_hp);
  disable — враг (не босс, не крепче порога) выбывает: спит/опутан N раундов, не бьёт,
            удар по нему попадает сам и критом. «Сон» спадает от удара, «Опутывание» — нет.
Пассивные: плут бьёт исподтишка (+1d6, с 3-го уровня 2d6) по врагу без защиты — из засады,
спящему или занятому соратником; лучник критует с 14.
"""
import re

from . import bestiary as _bestiary

SPELLS = {
    "magic_missile": {"name": "Магическая стрела", "cls": {"mage"}, "charges": None, "act": "damage",
                      "spec": "1d4+1", "rule": "без промаха: 1d4+1 за каждый снаряд (2 снаряда, с 3-го уровня 3); "
                                               "без зарядов, сколько угодно"},
    "sleep": {"name": "Сон", "cls": {"mage"}, "charges": 2, "act": "disable", "turns": 3, "wake": True,
              "rule": "враг не крепче 10+3×уровень HP засыпает на 3 раунда: не бьёт, удар по нему — "
                      "попадание и крит (и будит). Боссы не спят. 2 заряда за поход"},
    "light": {"name": "Свет", "cls": {"mage", "cleric"}, "charges": None, "act": "utility",
              "rule": "ровный свет: снимает штрафы темноты; без зарядов"},
    "cure": {"name": "Лечение ран", "cls": {"cleric"}, "charges": 3, "act": "heal", "spec": "1d8", "stat": "WIS",
             "rule": "лечит 1d8 + МДР героя (или соратника); 3 заряда за поход"},
    "ward_evil": {"name": "Защита от зла", "cls": {"cleric"}, "charges": 2, "act": "utility",
                  "rule": "до конца боя нежить, культисты и духи бьют по тебе с помехой (мастер отыгрывает); 2 заряда"},
    "smite": {"name": "Кара света", "cls": {"templar"}, "charges": 2, "act": "damage", "spec": "2d6",
              "holy": "3d6", "rule": "удар светом без промаха: 2d6, по нежити, культистам и духам 3d6; 2 заряда"},
    "fortitude": {"name": "Стойкость", "cls": {"templar"}, "charges": 1, "act": "heal", "spec": "1d10",
                  "stat": "CON", "rule": "раз за поход: вернуть 1d10 + ВЫН здоровья"},
    "entangle": {"name": "Опутывание", "cls": {"druid"}, "charges": 2, "act": "disable", "turns": 2, "wake": False,
                 "rule": "корни держат врага (не босса, не крепче 10+3×уровень HP) 2 раунда: не бьёт, удары по "
                         "нему попадают критом; 2 заряда"},
    "nature_heal": {"name": "Лечение природой", "cls": {"druid"}, "charges": 2, "act": "heal", "spec": "1d8",
                    "stat": "WIS", "rule": "лечит 1d8 + МДР; 2 заряда"},
    "beast_form": {"name": "Звериный облик", "cls": {"druid"}, "charges": 1, "act": "utility",
                   "rule": "раз за поход: облик зверя до конца сцены (мастер отыгрывает)"},
    "second_wind": {"name": "Второе дыхание", "cls": {"fighter"}, "charges": 1, "act": "heal", "spec": "1d10",
                    "level": True, "rule": "раз за поход, мелочью среди боя: вернуть 1d10 + уровень здоровья"},
}
# у воина нет заклинаний, но «Второе дыхание» — его умение: выдаётся всем воинам
CLASS_GRANTS = {"fighter": ["Второе дыхание"]}
HOLY_FOES = {"ghost", "undead_guard", "cultist", "ash_novice", "white_cultist", "stitched", "mad_novice"}
PASSIVES = {
    "rogue": "Удар исподтишка: попадание по врагу без защиты (из засады, спящему, опутанному или "
             "занятому твоим соратником) — +1d6 урона (с 3-го уровня +2d6). Сервер добавит сам.",
    "archer": "Меткий глаз: крит с 14 на кубике, а не с 16. Сервер отметит сам.",
}
KEY = "charges"


def _norm(s) -> str:
    return re.sub(r"[^a-zа-яё]", "", str(s or "").lower().replace("ё", "е"))


def find(name):
    """Заклинание по имени или id: «Магическая стрела», «magic_missile», «стрела»."""
    n = _norm(name)
    if not n:
        return None, None
    for sid, sp in SPELLS.items():
        if n in (_norm(sid), _norm(sp["name"])):
            return sid, sp
    for sid, sp in SPELLS.items():
        if n in _norm(sp["name"]) or _norm(sp["name"]) in n:
            return sid, sp
    return None, None


def known(state: dict) -> list:
    """Заклинания и умения героя: из листа + выданные классу."""
    names = list(state.get("spells") or []) + CLASS_GRANTS.get(state.get("class"), [])
    out = []
    for n in names:
        sid, _ = find(n)
        if sid and sid not in out:
            out.append(sid)
    return out


def fresh_charges(state: dict) -> dict:
    """Заряды по названию заклинания — так их видит и клиент: {"Сон": 2}."""
    return {SPELLS[sid]["name"]: SPELLS[sid]["charges"] for sid in known(state) if SPELLS[sid]["charges"]}


def charges_left(state: dict, sid: str):
    sp = SPELLS[sid]
    if not sp["charges"]:
        return None
    ch = state.get(KEY)
    if not isinstance(ch, dict):
        ch = state[KEY] = fresh_charges(state)
    return int(ch.get(sp["name"], sp["charges"]) or 0)


def _spend(state: dict, sid: str, left) -> None:
    if left is not None:
        state[KEY][SPELLS[sid]["name"]] = left - 1


def brief(state: dict) -> list:
    out = []
    for sid in known(state):
        sp = SPELLS[sid]
        left = charges_left(state, sid)
        out.append({"название": sp["name"], "правило": sp["rule"],
                    "заряды": "без счёта" if left is None else f"{left} из {sp['charges']}"})
    return out


def _mod(score) -> int:
    return (int(score or 10) - 10) // 2


def disable_cap(state: dict) -> int:
    return 10 + 3 * int(state.get("level", 1) or 1)


def _foe_entries(state: dict, target):
    order = (state.get("combat") or {}).get("order") or []
    return [e for e in order if e.get("side") == "enemy" and int(e.get("hp", 0) or 0) > 0
            and (not target or e.get("id") == target or _norm(e.get("name")) == _norm(target))]


def disabled(entry: dict) -> bool:
    return int(entry.get("held", 0) or 0) > 0


def cast(args: dict, state: dict, roll_spec) -> dict:
    """Бросок kind "spell". roll_spec — numbers.roll_spec (чтобы не тянуть цикл импортов)."""
    sid, sp = find(args.get("spell") or args.get("reason"))
    reason = str(args.get("reason") or (sp or {}).get("name") or "Заклинание")
    base = {"kind": "spell", "sides": 20, "count": 0, "modifier": 0, "rolls": [], "total": 0, "reason": reason}
    if not sp or sid not in known(state):
        return {**base, "success": False, "reason": f"{reason} [герой не владеет этим — ничего не выходит]"}
    left = charges_left(state, sid)
    if left is not None and left <= 0:
        return {**base, "success": False, "spell": sp["name"],
                "reason": f"{sp['name']} [зарядов не осталось до конца похода]"}
    target = args.get("target")
    level = int(state.get("level", 1) or 1)
    act = sp["act"]
    if act == "disable":
        foes = _foe_entries(state, target)
        foe = next((e for e in foes if not disabled(e)), None)
        if not foe:
            return {**base, "success": False, "spell": sp["name"], "reason": f"{sp['name']} [некого]"}
        boss = (_bestiary.get(foe.get("id")) or {}).get("boss")
        cap = disable_cap(state)
        _spend(state, sid, left)
        if boss or int(foe.get("hp", 0) or 0) > cap:
            return {**base, "success": False, "spell": sp["name"], "target": foe.get("id"),
                    "reason": f"{sp['name']} → {foe['name']} [слишком крепок: HP {foe.get('hp')} > {cap}"
                              + (", босс" if boss else "") + " — заряд потрачен]"}
        foe["held"] = sp["turns"] + 1  # текущий ход + N следующих раундов (tick в конце хода)
        foe["wake"] = bool(sp.get("wake"))
        return {**base, "success": True, "spell": sp["name"], "target": foe.get("id"),
                "reason": f"{sp['name']} → {foe['name']} [выбыл на {sp['turns']} раунда: не бьёт, "
                          f"удар по нему — попадание и крит]"}
    _spend(state, sid, left)
    if act == "utility":
        return {**base, "success": True, "spell": sp["name"], "reason": f"{sp['name']} [действует]"}
    if act == "heal":
        stat_bonus = level if sp.get("level") else _mod((state.get("stats") or {}).get(sp.get("stat")))
        res = roll_spec(sp["spec"], f"{sp['name']} [{sp['spec']}{stat_bonus:+d}]", bonus=stat_bonus)
        res["total"] = max(1, res["total"])
        res.update(kind="damage", by="heal", void=False, spell=sp["name"])
        return res
    # damage: без броска на попадание
    foe = (_foe_entries(state, target) or [None])[0]
    tid = (foe or {}).get("id") or target
    if sid == "magic_missile":
        darts = 3 if level >= 3 else 2
        res = roll_spec("+".join(["1d4"] * darts), f"{sp['name']} [{darts}×(1d4+1), без промаха]", bonus=darts)
    else:
        spec = sp.get("holy") if tid in HOLY_FOES and sp.get("holy") else sp["spec"]
        res = roll_spec(spec, f"{sp['name']} [{spec}, без промаха]")
    res.update(kind="damage", by="player", void=False, target=tid, spell=sp["name"])
    if foe and foe.get("held") and foe.get("wake"):
        foe["held"] = 0  # удар будит спящего
    return res


def tick(combat: dict) -> None:
    """Новый раунд: усыплённые и опутанные приходят в себя."""
    for e in (combat or {}).get("order") or []:
        if int(e.get("held", 0) or 0) > 0:
            e["held"] = int(e["held"]) - 1


def attacker_held(state: dict, attacker) -> bool:
    """Все живые враги этого вида выведены из боя — атаковать некому."""
    foes = _foe_entries(state, attacker) if attacker else []
    return bool(foes) and all(disabled(e) for e in foes)


def on_player_attack(state: dict, target) -> dict:
    """Удар по выбывшему: попадание и крит. Возвращает {held: bool, wake: bool}."""
    foes = _foe_entries(state, target) if target else []
    held = next((e for e in foes if disabled(e)), None)
    if not held or (foes and any(not disabled(e) for e in foes)):
        return {}
    if held.get("wake"):
        held["held"] = 0
    return {"held": True}


def sneak_ready(state: dict, target, ambush: bool) -> bool:
    if state.get("class") != "rogue":
        return False
    if ambush:
        return True
    foes = _foe_entries(state, target) if target else []
    if foes and any(disabled(e) for e in foes):
        return True
    return any(int(m.get("hp", 0) or 0) > 0 for m in state.get("party") or [])


def sneak_dice(state: dict) -> str:
    return "2d6" if int(state.get("level", 1) or 1) >= 3 else "1d6"


def crit_from(state: dict) -> int:
    from .artifacts import black_coal
    return (14 if state.get("class") == "archer" else 16) - (2 if black_coal(state) else 0)

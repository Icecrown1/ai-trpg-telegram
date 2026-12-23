"""Личные квесты побратимов: у каждого соратника из таверны своё дело в одном из подземелий.

Квест просыпается, когда соратник стал побратимом (5 походов) и пошёл в нужное подземелье.
Мастер ведёт сцену на указанной глубине и отмечает исход флагом quest_done: "<имя>". Сервер
верит, только если соратник жив, глубина та и герой на ней уже бросал кубик (поле tried).
Проваленный бросок тоже годится: у нас провал берёт цену, а не закрывает дорогу.
Награда — когда оба вернутся живыми: +6 здоровья и урон до 14 за ход.
"""
from . import loyalty

FLAG = "quest_done"
KEY = "quests"

QUESTS = {
    "Борин": {"dungeon": "kar_mord", "depth": 3, "title": "Четвёртый обвал",
              "goal": "найти в затопленном забое тело брата, которого Борин не вытащил из-под камней, "
                      "и забрать его жетон"},
    "Тисса": {"dungeon": "monastery", "depth": 2, "title": "Чужое имя",
              "goal": "выкрасть из скриптория долговую книгу, где Тисса записана вещью монастыря"},
    "Олаф": {"dungeon": "forest", "depth": 3, "title": "Белая тварь",
             "goal": "выследить белого зверя, от которого Олаф однажды сбежал, бросив товарища"},
    "Мирна": {"dungeon": "monastery", "depth": 3, "title": "Последняя исповедь",
              "goal": "найти настоятельницу, из-за которой Мирна ушла, и решить её судьбу"},
    "Гримм": {"dungeon": "kar_mord", "depth": 2, "title": "Нарушенный обет",
              "goal": "вернуть на алтарь стражей меч, который Гримм унёс с поля Ночи пепла"},
    "Ива": {"dungeon": "forest", "depth": 4, "title": "Лес, которого нет",
            "goal": "посадить в сердце леса последнее живое семя её рощи"},
}


def for_member(m: dict):
    """Квест соратника, если он уже побратим: словарь или None."""
    q = QUESTS.get(m.get("name"))
    if not q or loyalty.rank(m.get("loyalty")) != "побратим":
        return None
    return q


def start(party: list, dungeon_id: str) -> list:
    return [{"name": m["name"], "title": q["title"], "goal": q["goal"], "depth": q["depth"], "done": False}
            for m in party or [] if (q := for_member(m)) and not m.get(FLAG) and q["dungeon"] == dungeon_id]


def _alive(state: dict) -> set:
    return {m.get("name") for m in state.get("party") or [] if int(m.get("hp", 0) or 0) > 0}


def brief(state: dict) -> list:
    alive, depth = _alive(state), int(state.get("depth", 1) or 1)
    out = []
    for q in state.get(KEY) or []:
        if q.get("done") or q["name"] not in alive:
            continue
        flag = f"flags {{\"{FLAG}\": \"{q['name']}\"}}"
        if depth < q["depth"]:
            how = f"сцена ждёт на глубине {q['depth']}; пока только намекай"
        elif q.get("tried"):
            how = f"ИСПЫТАНИЕ ПРОЙДЕНО: если цель в рассказе достигнута (сейчас или раньше), поставь {flag} в этом ходу"
        else:
            how = ("ВРЕМЯ НАСТАЛО: приведи к этой сцене в ближайшие ходы, в ней нужна проверка или бой. Провал берёт "
                   f"цену, но дело не срывает. Цель достигнута — в том же ходу поставь {flag}")
        out.append({"чей": q["name"], "название": q["title"], "цель": q["goal"], "как вести": how})
    return out


def _hero_rolled(rolls: list) -> bool:
    return any(r.get("kind") in ("check", "ambush", "recruit", "player_attack", "spell") or
               (r.get("kind") == "damage" and r.get("spell")) for r in rolls or [])


def _ripe(state: dict, q: dict) -> bool:
    return (not q.get("done") and q["name"] in _alive(state)
            and int(state.get("depth", 1) or 1) >= q["depth"])


def record(before: dict, after: dict, rolls: list) -> None:
    """Герой бросал кубик на глубине квеста — испытание было."""
    if _hero_rolled(rolls) and after.get(KEY):
        after[KEY] = [{**q, "tried": True} if _ripe(before, q) else q for q in after[KEY]]


def settle(before: dict, delta: dict, rolls: list) -> tuple:
    """(delta без служебного флага, имя соратника, чей квест засчитан, или None)."""
    d = dict(delta or {})
    flags = dict(d["flags"]) if isinstance(d.get("flags"), dict) else {}
    if FLAG not in flags:
        return d, None
    name = flags.pop(FLAG)
    d["flags"] = flags
    q = next((q for q in before.get(KEY) or [] if q["name"] == name and not q.get("done")), None)
    if not q or not _ripe(before, q) or not (q.get("tried") or _hero_rolled(rolls)):
        return d, None
    return d, name


def complete(state: dict, name: str) -> str:
    state[KEY] = [{**q, "done": True} if q["name"] == name else q for q in state.get(KEY) or []]
    title = next(q["title"] for q in state[KEY] if q["name"] == name)
    return f"🤝 «{title}» — дело закрыто. {name} этого не забудет. Осталось вернуться живыми."


def come_home(state: dict, member: dict) -> tuple:
    """Награда соратнику, вернувшемуся живым. (соратник, строка для рассказа)."""
    done = next((q for q in state.get(KEY) or [] if q["name"] == member.get("name") and q.get("done")), None)
    if not done or member.get(FLAG):
        return member, ""
    m = {**member, FLAG: True, "max_hp": int(member["max_hp"]) + loyalty.QUEST_HP}
    m["hp"] = m["max_hp"]
    return m, f"\n\n🤝 {m['name']}: старый счёт закрыт. Теперь {m['max_hp']} здоровья и бой за двоих."


def city_view(m: dict):
    from .dungeons import DUNGEONS
    q = for_member(m)
    if not q:
        return None
    return {"title": q["title"], "goal": q["goal"], "dungeon": q["dungeon"],
            "dungeon_name": DUNGEONS[q["dungeon"]]["name"], "depth": q["depth"], "done": bool(m.get(FLAG))}

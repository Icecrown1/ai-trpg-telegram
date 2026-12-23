"""Преданность соратников (Б-4): растёт за каждый вернувшийся поход и даёт настоящий эффект.

  0–2  наёмник  — дерётся за плату;
  3+   ветеран  — +4 к максимуму здоровья (один раз, при получении звания); в бою бьёт сильнее:
                  сервер пропускает до 10 урона врагам от него за ход вместо 6;
  5+   побратим — ещё +4 здоровья; раз за поход принимает на себя удар, который убил бы героя
                  (обыгрывает мастер, правило передаётся в брифе).
"""

RANKS = [(5, "побратим"), (3, "ветеран"), (0, "наёмник")]
HP_AT = {3: 4, 5: 4}
ALLY_ALLOWANCE = {"наёмник": 6, "ветеран": 10, "побратим": 10}
RULES = {
    "ветеран": "бьёт крепче наёмника",
    "побратим": "раз за поход закрывает героя от смертельного удара собой (опиши; hp героя не снимай, "
                "урон получает соратник)",
}


def rank(loyalty) -> str:
    n = int(loyalty or 0)
    return next(name for need, name in RANKS if n >= need)


QUEST_HP, QUEST_ALLOWANCE = 6, 14  # закрыт личный квест (quests.py)


def allowance(member: dict) -> int:
    if member.get("quest_done"):
        return QUEST_ALLOWANCE
    return ALLY_ALLOWANCE[rank(member.get("loyalty"))]


def come_home(member: dict) -> dict:
    """Соратник вернулся живым: +1 преданности, полное здоровье, прибавка на новом звании."""
    m = dict(member)
    before = int(m.get("loyalty", 0) or 0)
    m["loyalty"] = before + 1
    bonus = HP_AT.get(m["loyalty"], 0)
    m["max_hp"] = int(m.get("max_hp", m.get("hp", 8)) or 8) + bonus
    m["hp"] = m["max_hp"]
    m["rank"] = rank(m["loyalty"])
    return m

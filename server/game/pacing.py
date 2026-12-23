"""Режиссёр темпа: забег не зависит от того, щедрая модель-мастер или скупая.

Плейтесты на gpt-6.1-terra показали «музей»: 30 ходов на первом ярусе, ни боя, ни находки,
ни спуска, кнопки «осмотреть петлю», «осмотреть печать». Темп из промпта модель не держит,
поэтому его держит сервер.

После каждого хода сервер смотрит, случилось ли событие: находка, бой, спуск, встреча.
Тихие ходы копятся. Перед вызовом мастера режиссёр дописывает к заявке игрока пометку:
что ОБЯЗАНО случиться в этом ходе. Пометки не видит игрок, их видит только мастер.

state["pace"] = {"quiet": тихих ходов подряд, "depth_turns": ходов на этой глубине,
                 "since_fight": ходов без боя, "since_find": ходов без находки,
                 "demand": что требовали в прошлом ходе или None}
"""
import re
import secrets

# сколько тихих ходов терпит режиссёр: на первом ярусе дольше, глубже — плотнее
QUIET_LIMIT = {1: 3, 2: 3}
QUIET_LIMIT_DEEP = 2
# после стольких ходов на одной глубине в сцене обязан быть путь вниз
DESCENT_OFFER_TURNS = 7

_DOWN = re.compile(r"спуск|спуст|вниз|глубже|ниже|на следующ\w* (ярус|круг|уров)|в чащу|дальше в чащ", re.I)
_EXIT = re.compile(r"(к|на) выход|наружу|к врат|покинуть|уйти из|выбрат\w* наружу|эвакуац|к свету|"
                   r"подъ[её]мник", re.I)
_SNEAK = re.compile(r"тих|крад|прячусь|скрыт|незамет|переждать|отдых", re.I)


def _pace(state: dict) -> dict:
    p = state.get("pace")
    if not isinstance(p, dict):
        p = {}
    for k in ("quiet", "depth_turns", "since_fight", "since_find"):
        p[k] = int(p.get(k, 0) or 0)
    p.setdefault("demand", None)
    return p


def events(before: dict, after: dict, delta: dict, offered: dict) -> set:
    """Что произошло за ход. offered — ресурсы, которые мастер выдал (до учёта рюкзака)."""
    ev = set()
    delta = delta or {}
    if offered or delta.get("inventory_add") or delta.get("gear_add"):
        ev.add("find")
    try:
        if int(delta.get("gold", 0) or 0) > 0:
            ev.add("find")
    except (TypeError, ValueError):
        pass
    if after.get("combat") and not before.get("combat"):
        ev.add("fight")
    if int(after.get("depth", 1) or 1) > int(before.get("depth", 1) or 1):
        ev.add("descent")
    old_beings = set((before.get("scene") or {}).get("beings") or [])
    new_beings = set((after.get("scene") or {}).get("beings") or [])
    if new_beings - old_beings:
        ev.add("meet")
    return ev


def record(before: dict, after: dict, delta: dict, offered: dict) -> set:
    """Обновить счётчики в after["pace"] по итогам хода. Возвращает события хода."""
    p = _pace(before)
    ev = events(before, after, delta, offered)
    in_fight = bool(after.get("combat")) or bool(before.get("combat"))
    p["quiet"] = 0 if (ev or in_fight) else p["quiet"] + 1
    p["depth_turns"] = 0 if "descent" in ev else p["depth_turns"] + 1
    p["since_fight"] = 0 if ("fight" in ev or in_fight) else p["since_fight"] + 1
    p["since_find"] = 0 if "find" in ev else p["since_find"] + 1
    if p.get("demand") and p["demand"] in ev:
        p["demand"] = None  # требование выполнено; не выполнено — повторим то же самое
    if p["quiet"] == 0:
        p["demand"] = None
    after["pace"] = p
    return ev


def _pick(p: dict) -> str:
    """Чего не хватает дольше — то и случится. При равенстве — бросок."""
    if p["since_fight"] > p["since_find"] + 1:
        return "fight"
    if p["since_find"] > p["since_fight"] + 1:
        return "find"
    return "fight" if secrets.randbelow(2) else "find"


_WHAT = {
    "fight": ("ВСТРЕЧА С ВРАГОМ: на героя выходит существо из бестиария этой глубины (или засада). "
              "Начни бой через state_delta.combat.start, если герой не уходит от него в этом же ходе."),
    "find": ("НАХОДКА: в этой сцене есть добыча — сырьё по профилю подземелья (resources_add), "
             "полезная вещь или монеты. Выдай её в state_delta в этом же ходе, если герой берёт."),
}


def director_note(state: dict, player_text: str) -> str:
    """Пометка для мастера перед ходом (или пустая строка). Пишет в state['pace']['demand']."""
    p = _pace(state)
    state["pace"] = p
    if state.get("combat"):
        return ""
    depth = int(state.get("depth", 1) or 1)
    text = player_text or ""
    notes = []

    # спуск по первому слову не даём: хотя бы пара ходов на ярусе, чтобы он что-то значил
    wants_down = bool(_DOWN.search(text)) and not _EXIT.search(text) and p["depth_turns"] >= 2
    if wants_down:
        notes.append(
            f"игрок идёт ВГЛУБЬ. Если в сцене уже есть путь вниз — он проходит по нему в этом ходе. Если нет — "
            f"путь вниз (лестница, провал, шахта, тропа в чащу) находится за один ход и герой спускается. "
            f"Переход ставь через state_delta.depth = {depth + 1} и новую scene. Не отказывай и не тяни.")
    elif p["depth_turns"] >= DESCENT_OFFER_TURNS:
        notes.append("в сцене ОБЯЗАН быть видимый путь вниз (в scene.exits), и одна из suggested_actions — спуститься.")

    limit = QUIET_LIMIT.get(depth, QUIET_LIMIT_DEEP)
    leaving = bool(_EXIT.search(text))
    if p["quiet"] >= limit and not leaving and not wants_down:
        kind = p.get("demand") or _pick(p)
        if kind == "fight" and _SNEAK.search(text):
            kind = "find"  # крадётся — пусть найдёт, а не нарвётся
        urgent = p["quiet"] >= limit + 2
        notes.append(("ЭТО ОБЯЗАТЕЛЬНО, затишье затянулось: " if urgent else "") + _WHAT[kind])
        p["demand"] = kind

    if not notes:
        return ""
    return "\n\n[для мастера — режиссёр темпа: " + " ".join(notes) + "]"

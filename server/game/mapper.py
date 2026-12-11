"""Карта яруса: сервер сам запоминает, где игрок побывал и куда ходил.

Нейросеть ничего нового не делает — мастер и так каждым ходом пишет scene.place и scene.exits.
Сервер записывает места и переходы между ними; выходы, по которым ещё не ходили, клиент рисует
неизведанными «?». Геометрии нет — только связи: модель не держит план подземелья в клетках.

state["map"] = {
  "nodes": [{"id", "name", "depth", "exits": [...], "used": {выход: id места}, "marks": [...]}],
  "edges": [[id_from, id_to]],
  "cur": id,
}
marks: "fight" — здесь был бой, "boss" — здесь пал хозяин, "down" — отсюда спуск глубже,
"lift" — подъёмник/выход наверх.
"""
import re

MAX_NODES = 60
_WORD = re.compile(r"[а-яёa-z0-9]+", re.I)
_LIFT = re.compile(r"подъ[её]мник|клеть|лифт", re.I)


def _norm(name: str) -> str:
    return " ".join(_WORD.findall((name or "").lower().replace("ё", "е")))


def _stems(text: str) -> set:
    # грубая основа слова: первые 5 букв — «проход/проходу/проходом» совпадут
    return {w[:5] for w in _WORD.findall((text or "").lower().replace("ё", "е")) if len(w) >= 4}


def _find(m: dict, name: str, depth: int):
    key = _norm(name)
    for n in m["nodes"]:
        if n["depth"] == depth and _norm(n["name"]) == key:
            return n
    return None


def _add(m: dict, name: str, depth: int):
    if len(m["nodes"]) >= MAX_NODES:
        return None
    node = {"id": len(m["nodes"]), "name": name[:80], "depth": int(depth), "exits": [], "used": {}, "marks": []}
    m["nodes"].append(node)
    return node


def _mark(node: dict, mark: str):
    if node is not None and mark not in node["marks"]:
        node["marks"].append(mark)


def _which_exit(node: dict, player_input: str, dest_name: str):
    """По какому выходу ушли: тот, чьи слова есть в приказе игрока (или в названии нового места)."""
    best, score = None, 0
    said, dest = _stems(player_input), _stems(dest_name)
    for ex in node.get("exits") or []:
        if ex in node["used"]:
            continue
        st = _stems(ex)
        s = 2 * len(st & said) + len(st & dest)
        if (player_input or "").strip().lower().endswith(ex.strip().lower()):
            s += 10  # «Иду: левый проход» с кнопки сцены — точное попадание
        if s > score:
            best, score = ex, s
    return best


def _scene(st: dict):
    sc = st.get("scene") or {}
    return sc.get("place") or st.get("location"), list(sc.get("exits") or [])


def record(before: dict, after: dict, player_input: str = "", scene_art: str | None = None) -> None:
    """Записать ход на карту. before — состояние до хода, after — после (меняется на месте)."""
    m = after.get("map")
    if not isinstance(m, dict) or not isinstance(m.get("nodes"), list):
        m = {"nodes": [], "edges": [], "cur": None}
    p0, _ = _scene(before)
    p1, exits1 = _scene(after)
    d0, d1 = int(before.get("depth", 1) or 1), int(after.get("depth", 1) or 1)
    if not p1:
        after["map"] = m
        return

    prev = m["nodes"][m["cur"]] if isinstance(m.get("cur"), int) and m["cur"] < len(m["nodes"]) else None
    if prev is None and p0:  # первый ход забега: место старта
        prev = _find(m, p0, d0) or _add(m, p0, d0)
        if prev is not None and not prev["exits"]:
            prev["exits"] = list((before.get("scene") or {}).get("exits") or [])[:8]

    here = _find(m, p1, d1) or _add(m, p1, d1)
    if here is None:  # карта переполнена — дальше не пишем
        after["map"] = m
        return
    if exits1:
        here["exits"] = exits1[:8]

    if prev is not None and prev["id"] != here["id"]:
        edge = [prev["id"], here["id"]]
        if edge not in m["edges"] and edge[::-1] not in m["edges"]:
            m["edges"].append(edge)
        ex = _which_exit(prev, player_input, p1)
        if ex:
            prev["used"][ex] = here["id"]
        if d1 > prev["depth"]:
            _mark(prev, "down")
        # обратный путь: выход нового места, ведущий туда, откуда пришли
        back = _which_exit(here, "", prev["name"])
        if back and _stems(back) & _stems(prev["name"]):
            here["used"][back] = prev["id"]

    if after.get("combat") or (before.get("combat") and not after.get("combat")):
        _mark(here, "fight")
    if (after.get("flags") or {}).get("boss_killed") and not (before.get("flags") or {}).get("boss_killed"):
        _mark(here, "boss")
    if scene_art == "lift" or _LIFT.search(p1 or ""):
        _mark(here, "lift")
    m["cur"] = here["id"]
    after["map"] = m

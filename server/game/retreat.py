"""Честное отступление из боя.

С честными числами каждое «отступаю» давало врагам полный раунд по спине, и герой, решивший
уйти, умирал на бегу. Теперь бегство — одна проверка ЛОВ, её бросает сервер до мастера:
  успех — бой окончен, ни один враг не успевает ударить в этом ходу;
  провал — бой идёт, но вдогонку бьёт только один враг (одна атака), а не все.
Компас утопленника: бегство удаётся без броска (цену — потерю ресурса — обыгрывает мастер).
"""
import re

from ..dice import roll
from . import bestiary as _bestiary

KEY = "_retreat"  # служебное поле хода, перед сохранением снимается

_RUN = re.compile(r"отступ|убега|сбега|бегу\b|беж[иа]|бегство|удира|вырыва\w* из боя|выхожу из боя|"
                  r"спасаюсь|делаю ноги|ретиру", re.I)


def dc_for(state: dict) -> int:
    depth = int(state.get("depth", 1) or 1)
    dc = min(16, 10 + depth - 1)
    foes = [e for e in (state.get("combat") or {}).get("order", []) if e.get("side") == "enemy"]
    if any((_bestiary.get(e.get("id")) or {}).get("boss") for e in foes):
        dc += 3  # от хозяина подземелья так просто не уйти
    return dc


def attempt(state: dict, text: str):
    """Игрок бежит из боя? Бросок и пометка для мастера. Возвращает (пометка, бросок|None)."""
    state.pop(KEY, None)
    if not state.get("combat") or not _RUN.search(text or ""):
        return "", None
    from .artifacts import owned
    if "drowned_compass" in owned(state):
        state[KEY] = {"ok": True}
        return ("\n\n[для мастера — отступление: Компас утопленника выводит героя из боя без броска. "
                "Опиши бегство и плату компаса (resources_remove одного ресурса). combat.end: true. "
                "Атак врагов в этом ходу НЕ бросай.]"), None
    dex = int((state.get("stats") or {}).get("DEX", 10) or 10)
    mod = (dex - 10) // 2
    dc = dc_for(state)
    r = roll(sides=20, count=1, modifier=mod, reason=f"Вырваться из боя (ЛОВ {mod:+d})", dc=dc)
    r["kind"] = "retreat"
    ok = bool(r.get("success"))
    state[KEY] = {"ok": ok}
    if ok:
        note = ("\n\n[для мастера — отступление: сервер бросил ЛОВ, УСПЕХ. Герой вырывается из боя и уходит "
                "через выход сцены (какой — по смыслу заявки). Враги не успевают ударить: атак врагов в этом "
                "ходу НЕ бросай. Поставь combat.end: true. Враги могут остаться в той сцене.]")
    else:
        note = ("\n\n[для мастера — отступление: сервер бросил ЛОВ, ПРОВАЛ. Уйти не вышло, бой продолжается. "
                "Вдогонку бьёт только ОДИН враг — самый быстрый в очереди: ровно одна атака enemy_attack "
                "(и урон, если попал). Остальные враги в этом ходу не атакуют.]")
    return note, r


def settle(state: dict, delta: dict, rolls: list):
    """Применить исход бегства к броскам хода: при успехе урон врагов не проходит, при провале
    проходит только первый удар. Возвращает (delta, rolls, заметка)."""
    flag = state.get(KEY)
    if not flag:
        return delta, rolls, ""
    out, paid = [], False
    for r in rolls or []:
        if r.get("kind") == "damage" and r.get("by") == "enemy" and not r.get("void"):
            if flag.get("ok") or paid:
                r = dict(r, void=True, total=0, reason=str(r.get("reason", "")) + " [не успел — ты уже ушёл]"
                         if flag.get("ok") else str(r.get("reason", "")) + " [вдогонку бьёт только один]")
            else:
                paid = True
        out.append(r)
    d = dict(delta or {})
    note = ""
    if flag.get("ok"):
        cd = dict(d.get("combat") or {}) if isinstance(d.get("combat"), dict) else {}
        cd["end"] = True
        cd.pop("start", None)
        d["combat"] = cd
        note = "🏃 Ты вырываешься из боя."
    return d, out, note

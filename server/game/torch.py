"""Догорающий факел: предел длины забега.

Забег больше не обрывается дневным лимитом ходов: начатый всегда можно доиграть. Но у похода
есть время — факел. Когда он догорает, искатель выбирается наружу в темноте и бросает половину
ноши. Это и таймер экстракции (напряжение «ещё ярус или домой?»), и потолок цены забега
для нейросети. Число ходов считает сервер, мастер только предупреждает игрока.
"""
from ..config import MAX_TURNS_PER_RUN, TORCH_WARN_TURNS


def turns_left(turn_count: int) -> int:
    """Сколько ходов игрока осталось до темноты (вступительная сцена — тоже ход)."""
    return max(0, MAX_TURNS_PER_RUN - int(turn_count or 0))


def is_last_turn(turn_count: int) -> bool:
    """Ход, который сейчас делает игрок, — последний при свете."""
    return turns_left(turn_count) <= 1


def has_candle(state: dict | None) -> bool:
    """Огарок неугасимой свечи в инвентаре: выход во тьме без потерь."""
    from .artifacts import ARTIFACTS
    return ARTIFACTS["eternal_candle"]["name"] in ((state or {}).get("inventory") or [])


def master_note(turn_count: int, state: dict | None = None) -> str:
    """Подсказка мастеру в последние ходы: напомнить о факеле и ближайшем выходе."""
    left = turns_left(turn_count)
    if left > TORCH_WARN_TURNS:
        return ""
    if left <= 1:
        if has_candle(state):
            return ("\n\n[для мастера: факел гаснет В ЭТОМ ходу, но Огарок неугасимой свечи разгорается сам. "
                    "Опиши это; после хода сервер выведет искателя наружу со всей ношей. extracted не ставь.]")
        return ("\n\n[для мастера: факел гаснет В ЭТОМ ходу. Опиши, как свет умирает; после хода сервер "
                "сам выведет искателя наружу вслепую. extracted не ставь.]")
    return (f"\n\n[для мастера: факел догорает — осталось {left} ходов до темноты. Вплети это в сцену "
            f"(свет слабеет, тени ближе) и напомни о ближайшем споте эвакуации.]")


def force_exit(state: dict) -> str:
    """Тьма: половина рюкзака остаётся во мраке. Возвращает строку для повествования."""
    if has_candle(state):
        return ("\n\n🕯 Факел гаснет — и огарок в кармане разгорается сам, ровно и без копоти. "
                "По его свету ты выносишь наверх всё, что добыл.")
    bp = state.get("backpack") or {}
    res = bp.get("res") or {}
    lost = {}
    for rid, cnt in list(res.items()):
        keep = int(cnt) // 2
        if int(cnt) - keep:
            lost[rid] = int(cnt) - keep
        if keep:
            res[rid] = keep
        else:
            del res[rid]
    bp["res"] = res
    state["backpack"] = bp
    note = ("\n\n🔥 Факел гаснет. Дальше — на ощупь, по памяти и сквозняку. Ты выбираешься к свету, "
            "но в темноте часть ноши пришлось бросить")
    return note + (" — половина рюкзака осталась внизу." if lost else ".")

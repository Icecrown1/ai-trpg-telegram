"""Режиссёр темпа: затишье копится, мастер получает требование события, спуск не отказывают."""
from server.game import pacing


def _st(**kw):
    st = {"depth": 1, "scene": {"place": "Зал", "exits": ["вперёд"], "objects": [], "beings": []}}
    st.update(kw)
    return st


def _quiet_turns(st, n):
    for _ in range(n):
        after = dict(st)
        pacing.record(st, after, {}, {})
        st = after
    return st


def test_quiet_turns_accumulate_and_events_reset():
    st = _quiet_turns(_st(), 3)
    assert st["pace"]["quiet"] == 3 and st["pace"]["depth_turns"] == 3
    after = dict(st)
    ev = pacing.record(st, after, {"resources_add": {"stone": 1}}, {"stone": 1})
    assert ev == {"find"} and after["pace"]["quiet"] == 0 and after["pace"]["since_find"] == 0


def test_no_note_while_things_happen():
    assert pacing.director_note(_st(), "осматриваюсь") == ""
    st = _quiet_turns(_st(), 1)
    assert pacing.director_note(st, "осматриваюсь") == ""


def test_long_quiet_demands_an_event_and_repeats_it_until_done():
    st = _quiet_turns(_st(), 3)
    note = pacing.director_note(st, "осматриваю петли двери")
    assert "режиссёр темпа" in note
    kind = st["pace"]["demand"]
    assert kind in ("fight", "find")
    # мастер проигнорировал — следующий ход то же требование, уже с нажимом
    after = dict(st)
    pacing.record(st, after, {}, {})
    assert after["pace"]["demand"] == kind
    after = _quiet_turns(after, 1)
    note2 = pacing.director_note(after, "снова осматриваю")
    assert "ОБЯЗАТЕЛЬНО" in note2 and after["pace"]["demand"] == kind


def test_demand_cleared_when_delivered():
    st = _quiet_turns(_st(), 3)
    pacing.director_note(st, "иду дальше")
    st["pace"]["demand"] = "fight"
    after = dict(st, combat={"round": 1, "order": [{"name": "Гоблин", "side": "enemy", "hp": 5}]})
    ev = pacing.record(st, after, {}, {})
    assert "fight" in ev and after["pace"]["demand"] is None and after["pace"]["since_fight"] == 0


def test_longest_missing_event_is_chosen():
    st = _st(pace={"quiet": 3, "depth_turns": 3, "since_fight": 9, "since_find": 1, "demand": None})
    pacing.director_note(st, "иду по коридору")
    assert st["pace"]["demand"] == "fight"
    st = _st(pace={"quiet": 3, "depth_turns": 3, "since_fight": 1, "since_find": 9, "demand": None})
    pacing.director_note(st, "иду по коридору")
    assert st["pace"]["demand"] == "find"


def test_sneaking_player_gets_a_find_not_an_ambush():
    st = _st(pace={"quiet": 3, "depth_turns": 3, "since_fight": 9, "since_find": 1, "demand": None})
    pacing.director_note(st, "тихо крадусь вдоль стены")
    assert st["pace"]["demand"] == "find"


def test_descent_request_is_honoured_after_a_couple_of_turns():
    st = _quiet_turns(_st(), 2)
    note = pacing.director_note(st, "Спускаюсь глубже")
    assert "ВГЛУБЬ" in note and "depth = 2" in note
    assert "ВГЛУБЬ" not in pacing.director_note(_st(), "Спускаюсь глубже")  # сразу у входа — нет


def test_long_stay_on_depth_requires_a_way_down():
    st = _st(pace={"quiet": 0, "depth_turns": pacing.DESCENT_OFFER_TURNS, "since_fight": 0,
                   "since_find": 0, "demand": None})
    assert "путь вниз" in pacing.director_note(st, "осматриваюсь")


def test_leaving_player_is_not_ambushed_and_combat_is_left_alone():
    st = _quiet_turns(_st(), 5)
    assert pacing.director_note(st, "Иду к вратам, наружу") == ""
    st = _quiet_turns(_st(), 5)
    st["combat"] = {"round": 2, "order": []}
    assert pacing.director_note(st, "бью гоблина") == ""


def test_descent_resets_depth_counter():
    st = _quiet_turns(_st(), 6)
    after = dict(st, depth=2)
    ev = pacing.record(st, after, {"depth": 2}, {})
    assert "descent" in ev and after["pace"]["depth_turns"] == 0 and after["pace"]["quiet"] == 0

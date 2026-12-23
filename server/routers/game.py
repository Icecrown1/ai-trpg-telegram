import copy

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, Run, Turn, City, Seeker
from ..auth import get_player
from ..config import (MAX_TURNS_PER_RUN, CONTEXT_RECENT_TURNS, SUMMARIZE_EVERY,
                      RUNS_PER_WINDOW, RUN_WINDOW_HOURS)
from ..game import rules, state as state_mod, master, torch, bosses, campaign, quests
from ..game.dungeons import DUNGEONS, get_dungeon, DEFAULT_DUNGEON

router = APIRouter(prefix="/api", tags=["game"])


def _server_version() -> str:
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent.parent
    import os
    sha = os.getenv("RAILWAY_GIT_COMMIT_SHA") or os.getenv("SOURCE_COMMIT")  # хостинг без .git
    if sha:
        return sha[:7]
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True,
            stderr=subprocess.DEVNULL, cwd=root,
        ).strip()
    except Exception:
        pass
    try:  # git-бинаря нет в PATH (так бывает у workflow) — читаем .git руками
        head = (root / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref:"):
            ref = head.split(" ", 1)[1]
            return (root / ".git" / ref).read_text().strip()[:7]
        return head[:7]
    except Exception:
        return "unknown"


SERVER_VERSION = _server_version()


# ---------- helpers ----------

def _get_or_create_user(db: Session, player: dict) -> User:
    from sqlalchemy.exc import IntegrityError
    user = db.query(User).filter(User.tg_id == player["id"]).first()
    if not user:
        user = User(tg_id=player["id"], username=player.get("username"), first_name=player.get("first_name"))
        db.add(user)
        try:
            db.commit()
            db.refresh(user)
        except IntegrityError:
            db.rollback()
            user = db.query(User).filter(User.tg_id == player["id"]).first()
    return user


from .city import get_or_create_city as _get_or_create_city, city_payload as _full_city_payload
from ..game.buildings import seeker_slots


def _city_payload(city: City) -> dict:
    from ..game.resources import res_brief
    return {"buildings": city.buildings, "gold": city.gold,
            "resources": city.resources, "resources_named": res_brief(city.resources)}


def _finish_seeker(db: Session, run: Run, died: bool, final_state: dict):
    """Синхронизировать персистентного искателя с исходом забега."""
    if not run.seeker_id:
        return
    s = db.query(Seeker).filter(Seeker.id == run.seeker_id).first()
    if not s:
        return
    if died:
        s.status = "dead"
    else:
        s.status = "idle"
        s.level = final_state.get("level", s.level)
        s.xp = final_state.get("xp", s.xp)
        s.max_hp = final_state.get("max_hp", s.max_hp)
        s.runs_survived += 1
        s.equipment = final_state.get("equipment", s.equipment) or {}  # износ/поломки сохраняются
        s.gear_bag = list(final_state.get("bag") or [])
        s.inventory = state_mod.dedupe_items(final_state.get("inventory", s.inventory) or [])  # без дублей
        s.stats = final_state.get("stats", s.stats)
        s.talents = final_state.get("talents", s.talents) or []
        s.stat_points = int(final_state.get("stat_points", 0))
        s.talent_points = int(final_state.get("talent_points", 0))


import re as _re
_EXIT_INTENT = _re.compile(r"(к|на) выход|наружу|назад к врат|обратно к врат|вернуться к врат|"
                           r"покинуть|уйти из|выбрат\w* наружу|эвакуац|обратно на поверхност|к свету", _re.I)
EARLY_EXIT_TURNS = 6
EARLY_EXIT_CHANCE = 75  # %


def _early_exit_note(st: dict, turn_count: int, text: str) -> str:
    """Игрок на первой глубине едва вошёл и уже бежит к выходу — чаще всего путь перекрыт.
    Событие разыгрывается один раз за забег; флаг ставится в st и сохранится с ходом."""
    flags = st.setdefault("flags", {})
    if (int(st.get("depth", 1)) != 1 or turn_count > EARLY_EXIT_TURNS or flags.get("early_exit_rolled")
            or not _EXIT_INTENT.search(text or "")):
        return ""
    import secrets
    flags["early_exit_rolled"] = True
    if secrets.randbelow(100) >= EARLY_EXIT_CHANCE:
        return ""
    what = "вход завален свежим обвалом — нужен обход" if secrets.randbelow(2) else \
        "у выхода сильный патруль (тяжелее обычных врагов яруса) — пройти можно только боем или хитростью"
    return f"\n\n[для мастера — ранний отход: {what}. Выйти в этот ход нельзя.]"


_RESTART = _re.compile(r"заново|нов(ый|ого) (путь|искател)|начать сначала|restart", _re.I)


def _deepest(state: dict) -> int:
    """Рекорд глубины — по самому глубокому ярусу забега, а не по тому, где он кончился."""
    return max(int(state.get("max_depth") or 0), int(state.get("depth", 1) or 1))


class _TurnView:
    """Отвязанная от базы копия хода — чтобы мастер не держал соединение, пока думает."""
    def __init__(self, t):
        self.player_input, self.narration = t.player_input, t.narration


def _release(db: Session):
    """Закрыть транзакцию и вернуть соединение в пул перед долгим вызовом нейросети.
    Иначе Postgres на Replit рвёт простаивающее SSL-соединение и запись хода падает.
    commit() в SQLAlchemy отдаёт соединение пулу; объекты остаются в сессии и при первом
    обращении перечитаются через новое (проверенное pre_ping) соединение."""
    db.commit()


def _active_run(db: Session, user: User) -> Run | None:
    return (
        db.query(Run)
        .filter(Run.user_id == user.id, Run.status == "active")
        .order_by(Run.id.desc())
        .first()
    )


def _run_payload(run: Run, last: dict | None = None) -> dict:
    return {
        "run_id": run.id,
        "dungeon": run.dungeon or DEFAULT_DUNGEON,
        "status": run.status,
        "death_cause": run.death_cause,
        "state": run.state,
        "turn_count": run.turn_count,
        "last": last,
    }


def _apply_gm_result(db: Session, run: Run, player_input: str, result: dict,
                     forced_exit: bool = False) -> dict:
    # deepcopy обязателен: изменение только вложенных структур (рюкзак/сцена/инвентарь)
    # при shallow-копии не считалось изменением атрибута и не попадало в базу
    from ..game import artifacts as art
    level_before = int(run.state.get("level", 1))
    from ..game.resources import reroute_materials
    from ..game import loot
    delta = reroute_materials(result.get("state_delta") or {})
    delta, quest_name = quests.settle(run.state, delta, result.get("rolls") or [])
    # честные числа: урон по броскам, золото по таблице глубины, опыт за исходы — всё сервер
    from ..game import numbers
    rolls = result.get("rolls") or []
    from ..game import retreat
    delta, rolls, retreat_note = retreat.settle(run.state, delta, rolls)
    result["rolls"] = rolls
    delta = numbers.settle_hp(run.state, delta, rolls)
    delta = numbers.settle_enemies(run.state, delta, rolls)
    delta = numbers.settle_gold(run.state, delta, boss_turn=bosses.killed_in_delta(run.state, delta))
    delta.pop("xp", None)
    # спуск — на один ярус за ход: мастер не уводит героя глубже, чем тот шагнул сам
    try:
        if "depth" in delta and int(delta["depth"]) > int(run.state.get("depth", 1) or 1) + 1:
            delta["depth"] = int(run.state.get("depth", 1) or 1) + 1
    except (TypeError, ValueError):
        delta.pop("depth", None)
    delta = art.adjust_delta(run.state, delta)
    from ..game import combat as combat_mod
    base = copy.deepcopy(run.state)
    base.pop(numbers.CTX, None)
    base.pop(retreat.KEY, None)
    # сколько сырья нашлось — решает сервер по таблице глубин (мастер называет только тип)
    delta = loot.roll_loot(base, delta, boss_turn=bosses.killed_in_delta(base, delta))
    offered = dict(delta.get("resources_add") or {})
    pack_before = dict((base.get("backpack") or {}).get("res") or {})
    delta, ward_note = combat_mod.absorb_with_ward(base, delta, result.get("rolls") or [])
    new_state = state_mod.apply_delta(base, delta)
    new_state = art.apply_transitions(run.state, new_state)
    combat_note = combat_mod.apply(new_state, delta.get("combat"), new_state.get("depth", 1))
    # режиссёр темпа: было ли в ходе событие (находка, бой, спуск, встреча) — копим затишье
    from ..game import pacing
    pacing.record(run.state, new_state, delta, offered)
    killed = new_state.pop("_killed", None) or []
    spared = new_state.pop("_spared", None) or []
    # добыча забега: найденное мастером (gold > 0) и кошели павших — всё это при выходе уйдёт в казну
    try:
        found = max(0, int(delta.get("gold", 0) or 0))
    except (TypeError, ValueError):
        found = 0
    coins = campaign.scale_gold(new_state, numbers.kill_gold(killed, new_state.get("depth", 1)))
    if coins:
        new_state["gold"] = int(new_state.get("gold", 0) or 0) + coins
        found += coins
    if numbers.FOUND in new_state or found:
        new_state[numbers.FOUND] = int(new_state.get(numbers.FOUND) or 0) + found
    gained = numbers.turn_xp(run.state, new_state, rolls, killed, spared=spared)
    new_state["max_depth"] = max(int(run.state.get("max_depth") or run.state.get("depth") or 1),
                                 int(new_state.get("depth", 1) or 1))
    if gained:
        new_state = state_mod.apply_delta(new_state, {"xp": gained})
    # карта яруса: где побывал и куда ходил — пишет сервер, мастер ничего нового не делает
    from ..game import mapper
    mapper.record(run.state, new_state, player_input, result.get("scene_art"))
    loot_note = ""
    if offered:
        pack_after = (new_state.get("backpack") or {}).get("res") or {}
        loot_note = loot.pack_note(pack_before, pack_after, offered)
        loot.leave_on_floor(new_state, pack_before, pack_after, offered)
    coin_note = f"🪙 С павших: +{coins} зол." if coins else ""
    quests.record(run.state, new_state, rolls)
    quest_note = quests.complete(new_state, quest_name) if quest_name else ""
    for note in (retreat_note, loot_note, ward_note, combat_note, coin_note, quest_note):
        if note:
            result["narration"] = result.get("narration", "").rstrip() + "\n\n" + note
    if new_state.get("level", 1) > level_before:
        note = f"\n\n⬆ УРОВЕНЬ {new_state['level']}! Раны затягиваются. +1 очко характеристик"
        if new_state["level"] % 2 == 0:
            note += " и выбор таланта"
        note += " — раскрой лист персонажа."
        result["narration"] = result.get("narration", "").rstrip() + note
    extracted = bool(result.get("extracted")) and new_state["hp"] > 0
    game_over = (bool(result.get("game_over")) or new_state["hp"] <= 0) and not extracted

    # Очко судьбы: один раз за забег смертельный исход превращается в чудом-выжил с 1 HP
    if game_over and new_state.get("fate", 0) > 0:
        new_state["fate"] = int(new_state["fate"]) - 1
        new_state["hp"] = 1
        game_over = False
        result["narration"] = (result.get("narration", "").rstrip() +
            "\n\nТьма уже тянет к тебе пальцы — но судьба вцепляется в ворот и выдёргивает "
            "обратно. Ты жив. Едва. " + ("Зубец короны ещё холоден: одно чудо осталось." if new_state["fate"] > 0
                                          else "Второго чуда не будет."))
        # мастер мог уже предложить «начать заново» — герой жив, такие кнопки неуместны
        result["suggested_actions"] = [a for a in result.get("suggested_actions") or []
                                       if not _RESTART.search(str(a))] or [
            "Отползти в укрытие и перевести дух", "Выпить зелье, если есть", "Отступать к выходу"]

    # Свиток последнего вздоха: серверная гарантия, срабатывает после судьбы
    from ..game.magic import LASTBREATH_NAME
    if game_over and LASTBREATH_NAME in (new_state.get("inventory") or []):
        new_state["inventory"] = [i for i in new_state["inventory"] if i != LASTBREATH_NAME]
        new_state["hp"] = 1
        game_over = False
        result["narration"] = (result.get("narration", "").rstrip() +
            "\n\nСвиток на поясе вспыхивает сам собой. Мир возвращается со вкусом пепла во рту: "
            "работа Финеуса выдернула тебя за миг до конца. Пергамент осыпался золой.")

    # Факел догорел: живой искатель выходит наружу вслепую, половина рюкзака остаётся внизу
    if forced_exit and not extracted and not game_over:
        result["narration"] = result.get("narration", "").rstrip() + torch.force_exit(new_state)
        extracted = True

    # Каменная кожа тикает: минус ход каждый ход
    ss = int((new_state.get("flags") or {}).get("stone_skin", 0) or 0)
    if ss > 0:
        new_state["flags"]["stone_skin"] = ss - 1

    from ..game.art_tags import COMMON as _ART_COMMON
    _COMMON_TAGS = set(_ART_COMMON)
    _dungeon_tags = set(get_dungeon(run.dungeon or DEFAULT_DUNGEON).get("art_tags") or [])
    from ..game.art_tags import normalize as _art_norm
    art = _art_norm(result.get("scene_art"))
    # жёсткое правило «свой/чужой»: чужая метка данжа глушится сервером
    art = art if art in (_COMMON_TAGS | _dungeon_tags) else None
    if art:
        # не повторять арт, который уже был в последних 8 ходах
        recent_art = {
            t[0] for t in db.query(Turn.scene_art)
            .filter(Turn.run_id == run.id, Turn.scene_art != None)  # noqa: E711
            .order_by(Turn.id.desc()).limit(4).all()
        }
        if art in recent_art:
            art = None
    turn = Turn(
        run_id=run.id,
        player_input=player_input,
        narration=result["narration"],
        rolls=result.get("rolls", []),
        suggested_actions=result.get("suggested_actions", []),
        state_delta=result.get("state_delta", {}),
        scene_art=art,
    )
    db.add(turn)
    run.state = new_state
    run.turn_count += 1

    trophy = None  # имя хозяина подземелья, чья голова сегодня встала на площади
    if extracted:
        run.status = "extracted"
        user = run.user
        user.total_runs += 1
        user.deepest_level = max(user.deepest_level or 0, _deepest(new_state))
        user.best_gold = max(user.best_gold, new_state.get("gold", 0))
        # лут уезжает в вечный город
        city = _get_or_create_city(db, user)
        cres = dict(city.resources or {})
        hauled = (new_state.get("backpack") or {}).get("res", {}) or {}
        # опыт за вынесенное: живым дойти до света с добычей — главное умение искателя
        new_state = state_mod.apply_delta(new_state, {"xp": numbers.turn_xp(
            new_state, new_state, [], [], hauled=sum(int(v) for v in hauled.values()), extracted=True)})
        for rid, cnt in hauled.items():
            cres[rid] = cres.get(rid, 0) + int(cnt)
        city.resources = cres
        # в казну — всё добытое в забеге (сколько донёс); дорожные монеты выдаются на каждый забег
        profit = numbers.treasury_take(new_state)
        city.gold = (city.gold or 0) + profit
        result["narration"] = (result.get("narration", "").rstrip() +
            f"\n\n💰 В казну: +{profit} зол. (добыча забега; дорожные остаются в дорогу)")
        # выжившие соратники возвращаются в таверну с +1 преданности (и званием — loyalty.py)
        from ..game import loyalty
        back = []
        for m in new_state.get("party", []):
            m = loyalty.come_home(m)
            if m["rank"] != loyalty.rank(m["loyalty"] - 1):
                result["narration"] = (result.get("narration", "").rstrip() +
                    f"\n\n🤝 {m.get('name')} теперь {m['rank']}: {m['max_hp']} здоровья"
                    + (" и прикроет тебя собой от смертельного удара." if m["rank"] == "побратим" else ", бьёт крепче."))
            m, quest_reward = quests.come_home(new_state, m)
            result["narration"] = result.get("narration", "").rstrip() + quest_reward
            back.append(m)
        city.companions = (list(city.companions or []) + back)
        # сюжетные флаги, пережившие подземелье
        cflags = dict(city.flags or {})
        for f in ("dwarf_saved", "mage_saved"):
            if (new_state.get("flags") or {}).get(f):
                cflags[f] = True
        # хозяин подземелья пал, и искатель вернулся рассказать — голова на площади навсегда
        dungeon_id = run.dungeon or DEFAULT_DUNGEON
        if bosses.credited(new_state, dungeon_id) and not cflags.get(bosses.city_flag(dungeon_id)):
            cflags[bosses.city_flag(dungeon_id)] = True
            trophy = bosses.boss_name(dungeon_id)
            heads = len(bosses.defeated(cflags))
            result["narration"] = (result.get("narration", "").rstrip() +
                f"\n\n☠ Голова хозяина {get_dungeon(dungeon_id)['name']} выставлена на площади. "
                f"Город помнит: {heads} из {len(bosses.BOSSES)}.")
            boon = campaign.BOONS[dungeon_id]
            if not campaign.cycle(cflags):  # в Новой ночи дары уже есть
                result["narration"] += f" Дар городу — «{boon['name']}»: {boon['desc']}."
            if heads == len(bosses.BOSSES):
                result["narration"] += "\n\n♛ Все три пастыря тьмы мертвы. Город ждёт коронации в Тронном зале."
        if user.total_runs >= 2 and not cflags.get("barman_dead"):
            # Б-9: смерть Одо — сцена, а не скрытый таймер; таверна переходит к подмастерью
            cflags["barman_dead"] = True
            result["narration"] = (result.get("narration", "").rstrip() +
                "\n\n🕯 В таверне тихо. Старый Одо не дождался тебя: умер за стойкой, с тряпкой в руке. "
                "Подмастерье Пип теперь хозяин — и хочет расширить зал (Таверна ур. 2 открыта).")
        city.flags = cflags
        _finish_seeker(db, run, died=False, final_state=new_state)

    if game_over:
        run.status = "dead"
        run.death_cause = result.get("death_cause") or "Погиб в глубинах Кар-Морда"
        user = run.user
        user.total_runs += 1
        user.deepest_level = max(user.deepest_level or 0, _deepest(new_state))
        user.best_gold = max(user.best_gold, new_state.get("gold", 0))
        _finish_seeker(db, run, died=True, final_state=new_state)
        # соратники, бывшие с искателем, сгинули вместе с ним

    db.commit()

    # rolling summary: fold old turns so context (and cost) stays flat
    if run.status == "active" and run.turn_count % SUMMARIZE_EVERY == 0:
        to_fold = (
            db.query(Turn)
            .filter(Turn.run_id == run.id, Turn.summarized == False)  # noqa: E712
            .order_by(Turn.id)
            .all()
        )[:-CONTEXT_RECENT_TURNS or None]
        if to_fold:
            fold_ids = [t.id for t in to_fold]
            views, old_summary, rid = [_TurnView(t) for t in to_fold], run.summary or "", run.id
            _release(db)
            try:
                new_summary = master.summarize(old_summary, views)
                run = db.query(Run).filter(Run.id == rid).first()
                run.summary = new_summary
                db.query(Turn).filter(Turn.id.in_(fold_ids)).update({"summarized": True},
                                                                    synchronize_session=False)
                db.commit()
            except Exception:
                db.rollback()  # summary failure must never kill the game
                run = db.query(Run).filter(Run.id == rid).first()

    payload = _run_payload(run, last={
        "narration": result["narration"],
        "suggested_actions": result.get("suggested_actions", []),
        "rolls": result.get("rolls", []),
        "scene_art": art,
    })
    if extracted:
        payload["hauled"] = (new_state.get("backpack") or {}).get("res", {})
        payload["gold_profit"] = numbers.treasury_take(new_state)
        payload["trophy"] = trophy
        payload["city"] = _city_payload(_get_or_create_city(db, run.user))
    return payload


# ---------- schemas ----------

class NewRunIn(BaseModel):
    # либо seeker_id существующего, либо параметры нового искателя
    dungeon: str = DEFAULT_DUNGEON
    seeker_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=24)
    race: str | None = None
    cls: str | None = Field(default=None, alias="class")
    companions: list[str] | None = None  # имена соратников из таверны; None — идут все

    class Config:
        populate_by_name = True


class TurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


# ---------- endpoints ----------

@router.get("/meta")
def meta():
    return {
        "races": {k: v["name"] for k, v in rules.RACES.items()},
        "race_desc": {k: v.get("desc", "") for k, v in rules.RACES.items()},
        "artifacts": {a["name"]: a["desc"] for a in
                      __import__("server.game.artifacts", fromlist=["ARTIFACTS"]).ARTIFACTS.values()},
        "classes": {k: {"name": v["name"], "desc": v["desc"]} for k, v in rules.CLASSES.items()},
        "resources": {k: v["name"] for k, v in
                      __import__("server.game.resources", fromlist=["RESOURCES"]).RESOURCES.items()},
        "max_turns_per_run": MAX_TURNS_PER_RUN,
        "server_version": SERVER_VERSION,
        "talents": {
            tid: {"name": t["name"], "desc": t["desc"]}
            for tid, t in __import__("server.game.talents", fromlist=["TALENTS"]).TALENTS.items()
        },
        "dungeons": [
            {"id": did, "name": d["name"], "desc": d["desc"], "danger": d["danger"],
             "entry_art": d["entry_art"], "depth_label": d.get("depth_label", "ЯРУС")}
            for did, d in DUNGEONS.items()
        ],
    }


@router.get("/me")
def me(player=Depends(get_player), db: Session = Depends(get_db)):
    user = _get_or_create_user(db, player)
    run = _active_run(db, user)
    payload = None
    if run:
        turns = db.query(Turn).filter(Turn.run_id == run.id).order_by(Turn.id).all()
        payload = _run_payload(run)
        payload["log"] = [
            {
                "player_input": t.player_input,
                "narration": t.narration,
                "rolls": t.rolls,
                "suggested_actions": t.suggested_actions,
                "scene_art": t.scene_art,
            }
            for t in turns[-20:]
        ]
    return {
        "city": _city_payload(_get_or_create_city(db, user)),
        "user": {
            "first_name": user.first_name,
            "total_runs": user.total_runs,
            "deepest_level": user.deepest_level,
            "best_gold": user.best_gold,
        },
        "run": payload,
    }


@router.post("/run/new")
def new_run(body: NewRunIn, player=Depends(get_player), db: Session = Depends(get_db)):
    user = _get_or_create_user(db, player)
    if _active_run(db, user):
        raise HTTPException(409, "У тебя уже есть активный забег. Заверши его или погибни с честью.")

    city = _get_or_create_city(db, user)
    # кулдаун попыток: RUNS_PER_WINDOW за окно; трон сокращает окно на час за уровень (мин. 2ч)
    from datetime import datetime, timedelta
    window_h = max(2, RUN_WINDOW_HOURS - int((city.buildings or {}).get("throne", 0)))
    now = datetime.utcnow()
    stamps = [s for s in (user.run_stamps or [])
              if now - datetime.fromisoformat(s) < timedelta(hours=window_h)]
    if len(stamps) >= RUNS_PER_WINDOW:
        oldest = min(datetime.fromisoformat(s) for s in stamps)
        wait = oldest + timedelta(hours=window_h) - now
        h, m = int(wait.total_seconds() // 3600), int(wait.total_seconds() % 3600 // 60)
        raise HTTPException(429, f"Подземелья закрыты: попытки исчерпаны. Следующая через {h}ч {m:02d}м.")
    stamp = now.isoformat()
    user.run_stamps = stamps + [stamp]
    if body.dungeon not in DUNGEONS:
        raise HTTPException(422, "Неизвестное подземелье")
    dungeon = get_dungeon(body.dungeon)
    fresh_seeker = not body.seeker_id
    if body.seeker_id:
        seeker = db.query(Seeker).filter(
            Seeker.id == body.seeker_id, Seeker.user_id == user.id, Seeker.status == "idle"
        ).first()
        if not seeker:
            raise HTTPException(404, "Искатель не найден или занят")
        char = rules.seeker_to_state(seeker, dungeon)
    else:
        if not (body.name and body.race and body.cls):
            raise HTTPException(422, "Для нового искателя нужны имя, раса и класс")
        living = db.query(Seeker).filter(
            Seeker.user_id == user.id, Seeker.status != "dead"
        ).count()
        if living >= seeker_slots(city.buildings):
            raise HTTPException(409, "Все слоты искателей заняты. Отправь живого или улучши Тронный зал.")
        try:
            char = rules.new_character(body.name, body.race, body.cls, dungeon)
        except ValueError:
            raise HTTPException(422, "Неизвестная раса или класс")
        seeker = Seeker(user_id=user.id, name=char["name"], race=char["race"], cls=char["class"],
                        level=1, xp=0, stats=char["stats"], max_hp=char["max_hp"],
                        inventory=list(char["inventory"]), equipment=dict(char["equipment"]),
                        gear_bag=list(char.get("bag") or []))
        db.add(seeker)
        db.flush()
    cflags = city.flags or {}
    char["world"] = {"dwarf_saved": bool(cflags.get("dwarf_saved")),
                     "mage_saved": bool(cflags.get("mage_saved")),
                     "bosses_defeated": bosses.defeated(cflags)}
    campaign.apply_start(char, cflags)
    seeker.status = "in_run"
    # с искателем идут выбранные соратники (по умолчанию — все); остальные ждут в таверне
    pool = list(city.companions or [])
    if body.companions is None:
        going = pool
    else:
        want = set(body.companions)
        going = [c for c in pool if c.get("name") in want]
    char["party"] = [dict(c) for c in going]
    char[quests.KEY] = quests.start(char["party"], body.dungeon)
    city.companions = [c for c in pool if c not in going]

    run = Run(user_id=user.id, seeker_id=seeker.id, state=char, dungeon=body.dungeon)
    db.add(run)
    db.commit()
    db.refresh(run)

    run_id = run.id
    _release(db)
    try:
        result = master.opening_scene(char, dungeon_id=body.dungeon)
    except Exception:
        import traceback
        traceback.print_exc()
        user.run_stamps = [s for s in (user.run_stamps or []) if s != stamp]  # попытка не сгорает
        run.status = "abandoned"
        if fresh_seeker:  # новичок не сделал ни шага — не занимает слот, игрок создаст заново
            run.seeker_id = None
            db.flush()
            db.delete(seeker)
        elif seeker.status == "in_run":
            seeker.status = "idle"
        city.companions = list(city.companions or []) + [dict(c) for c in going]  # соратники назад в таверну
        db.commit()
        raise HTTPException(502, "Подземелье не отозвалось — сбой связи. Попытка не списана, попробуй ещё раз.")
    run = db.query(Run).filter(Run.id == run_id).first()
    run.state = char
    return _apply_gm_result(db, run, "[начало забега]", result)


@router.post("/run/{run_id}/turn")
def make_turn(run_id: int, body: TurnIn, player=Depends(get_player), db: Session = Depends(get_db)):
    user = _get_or_create_user(db, player)
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == user.id).first()
    if not run:
        raise HTTPException(404, "Забег не найден")
    if run.status != "active":
        raise HTTPException(409, "Этот забег окончен. Пермасмерть — это навсегда.")
    last_light = torch.is_last_turn(run.turn_count)

    recent = (
        db.query(Turn)
        .filter(Turn.run_id == run.id, Turn.summarized == False)  # noqa: E712
        .order_by(Turn.id.desc())
        .limit(CONTEXT_RECENT_TURNS)
        .all()
    )[::-1]

    st = copy.deepcopy(run.state)
    summary, dungeon_id = run.summary or "", run.dungeon or DEFAULT_DUNGEON
    st["turn_no"] = run.turn_count
    player_text = body.text.strip()
    early = _early_exit_note(st, run.turn_count, player_text)
    if early:
        player_text = player_text + early
    player_text += torch.master_note(run.turn_count, st)
    from ..game import pacing, retreat
    player_text += pacing.director_note(st, body.text.strip())
    # бегство из боя: проверку ЛОВ бросает сервер до мастера, исход обязателен для него
    retreat_note, retreat_roll = retreat.attempt(st, body.text.strip())
    player_text += retreat_note
    recent = [_TurnView(t) for t in recent]
    _release(db)
    try:
        result = master.run_turn(st, summary, recent, player_text, dungeon_id=dungeon_id)
    except Exception:
        import traceback
        traceback.print_exc()  # причина сбоя — в консоль Replit
        raise HTTPException(502, "Мастер подземелья на миг потерял нить — сбой связи. Ход не списан, повтори.")
    run = db.query(Run).filter(Run.id == run_id).first()
    if run.status != "active":
        raise HTTPException(409, "Этот забег уже окончен.")
    if early:
        result["extracted"] = False  # путь перекрыт — уйти в этот ход нельзя
    if retreat_roll:
        result["rolls"] = [retreat_roll] + list(result.get("rolls") or [])
    run.state = st  # броски могли пометить флаги (эхо-раковина, засада) — они часть хода
    return _apply_gm_result(db, run, body.text.strip(), result, forced_exit=last_light)


@router.get("/classes_meta")
def classes_meta():
    return {"classes": {k: {"name": v["name"], "desc": v["desc"]} for k, v in rules.CLASSES.items()}}


class LevelupIn(BaseModel):
    stat: str


@router.post("/run/{run_id}/levelup")
def spend_stat(run_id: int, body: LevelupIn, player=Depends(get_player), db: Session = Depends(get_db)):
    user = _get_or_create_user(db, player)
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == user.id, Run.status == "active").first()
    if not run:
        raise HTTPException(404, "Активный забег не найден")
    st = copy.deepcopy(run.state)
    if int(st.get("stat_points", 0)) <= 0:
        raise HTTPException(409, "Нет свободных очков характеристик")
    if body.stat not in rules.STATS:
        raise HTTPException(422, "Нет такой характеристики")
    if int(st["stats"].get(body.stat, 10)) >= 20:
        raise HTTPException(409, "Характеристика на пределе смертного (20)")
    st["stats"][body.stat] = int(st["stats"].get(body.stat, 10)) + 1
    st["stat_points"] = int(st["stat_points"]) - 1
    run.state = st
    db.commit()
    return {"state": run.state}


class TalentIn(BaseModel):
    talent_id: str


@router.post("/run/{run_id}/talent")
def pick_talent(run_id: int, body: TalentIn, player=Depends(get_player), db: Session = Depends(get_db)):
    from ..game.talents import TALENTS, capacity_bonus
    user = _get_or_create_user(db, player)
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == user.id, Run.status == "active").first()
    if not run:
        raise HTTPException(404, "Активный забег не найден")
    st = copy.deepcopy(run.state)
    if int(st.get("talent_points", 0)) <= 0:
        raise HTTPException(409, "Выбор таланта пока не заслужен")
    if body.talent_id not in TALENTS:
        raise HTTPException(422, "Нет такого таланта")
    if body.talent_id in (st.get("talents") or []):
        raise HTTPException(409, "Этот талант уже освоен")
    st["talents"] = list(st.get("talents") or []) + [body.talent_id]
    st["talent_points"] = int(st["talent_points"]) - 1
    if TALENTS[body.talent_id]["kind"] == "capacity_bonus":
        st["backpack"]["capacity"] = int(st["backpack"]["capacity"]) + TALENTS[body.talent_id]["bonus"]
    run.state = st
    db.commit()
    return {"state": run.state}


class PackIn(BaseModel):
    action: str             # drop | take
    res: str | None = None  # id ресурса
    item: str | None = None # или предмет инвентаря


@router.post("/run/{run_id}/pack")
def pack(run_id: int, body: PackIn, player=Depends(get_player), db: Session = Depends(get_db)):
    """Разбор рюкзака без хода мастера: выбросить на пол текущего места или подобрать обратно.
    Пол помнит только текущее место — ушёл дальше, брошенное осталось там."""
    from ..game.resources import RESOURCES, room_for, BACKPACK_CAPACITY_DEFAULT
    user = _get_or_create_user(db, player)
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == user.id, Run.status == "active").first()
    if not run:
        raise HTTPException(404, "Активный забег не найден")
    st = copy.deepcopy(run.state)
    place = (st.get("scene") or {}).get("place") or st.get("location")
    floor = st.get("floor") or {}
    if floor.get("place") != place:
        floor = {"place": place, "res": {}, "items": []}
    bp = st.setdefault("backpack", {"capacity": BACKPACK_CAPACITY_DEFAULT, "res": {}})
    inv = st.setdefault("inventory", [])
    if body.action == "drop":
        if body.res:
            if int(bp["res"].get(body.res, 0)) <= 0:
                raise HTTPException(409, "Этого нет в рюкзаке")
            bp["res"][body.res] -= 1
            if bp["res"][body.res] <= 0:
                del bp["res"][body.res]
            floor["res"][body.res] = int(floor["res"].get(body.res, 0)) + 1
        elif body.item:
            if body.item not in inv:
                raise HTTPException(409, "Этого нет при тебе")
            inv.remove(body.item)
            floor["items"].append(body.item)
        else:
            raise HTTPException(422, "Что выбросить?")
    elif body.action == "take":
        if body.res:
            if int(floor["res"].get(body.res, 0)) <= 0:
                raise HTTPException(409, "Здесь этого нет")
            if room_for(bp, body.res) <= 0:
                raise HTTPException(409, "Рюкзак полон — сначала выброси что-нибудь")
            if body.res not in RESOURCES:
                raise HTTPException(422, "Неизвестный ресурс")
            floor["res"][body.res] -= 1
            if floor["res"][body.res] <= 0:
                del floor["res"][body.res]
            bp["res"][body.res] = int(bp["res"].get(body.res, 0)) + 1
        elif body.item:
            if body.item not in floor["items"]:
                raise HTTPException(409, "Здесь этого нет")
            if len(inv) >= 16:
                raise HTTPException(409, "Руки заняты — больше не унести")
            floor["items"].remove(body.item)
            inv.append(body.item)
        else:
            raise HTTPException(422, "Что подобрать?")
    else:
        raise HTTPException(422, "Неизвестное действие")
    st["floor"] = floor
    st["inventory"] = state_mod.dedupe_items(inv)
    run.state = st
    db.commit()
    return {"state": run.state}


class GearIn(BaseModel):
    action: str             # equip | unequip | drop | take
    uid: str | None = None  # вещь из сумки / с пола
    slot: str | None = None # для unequip


@router.post("/run/{run_id}/gear")
def run_gear(run_id: int, body: GearIn, player=Depends(get_player), db: Session = Depends(get_db)):
    """Сменить снаряжение посреди забега: надеть, снять в сумку, бросить на пол, подобрать. Без хода мастера."""
    from ..game import gear as G
    user = _get_or_create_user(db, player)
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == user.id, Run.status == "active").first()
    if not run:
        raise HTTPException(404, "Активный забег не найден")
    st = copy.deepcopy(run.state)
    eq = st.setdefault("equipment", {})
    bag = st.setdefault("bag", [])
    place = (st.get("scene") or {}).get("place") or st.get("location")
    floor = st.get("floor") or {}
    if floor.get("place") != place:
        floor = {"place": place, "res": {}, "items": [], "gear": []}
    floor.setdefault("gear", [])
    try:
        if body.action == "equip":
            G.equip(eq, bag, body.uid)
        elif body.action == "unequip":
            G.unequip(eq, bag, body.slot)
        elif body.action == "drop":
            it = next((b for b in bag if b.get("uid") == body.uid), None)
            if not it:
                raise G.GearError("Этой вещи нет в сумке")
            bag.remove(it)
            floor["gear"].append(it)
        elif body.action == "take":
            it = next((b for b in floor["gear"] if b.get("uid") == body.uid), None)
            if not it:
                raise G.GearError("Здесь этого нет")
            if len(bag) >= G.BAG_LIMIT:
                raise G.GearError(f"Сумка полна ({G.BAG_LIMIT} вещей)")
            floor["gear"].remove(it)
            bag.append(it)
        else:
            raise G.GearError("Неизвестное действие")
    except G.GearError as e:
        raise HTTPException(409, str(e))
    st["floor"] = floor
    run.state = st
    db.commit()
    return {"state": run.state}


@router.post("/run/{run_id}/abandon")
def abandon(run_id: int, player=Depends(get_player), db: Session = Depends(get_db)):
    user = _get_or_create_user(db, player)
    run = db.query(Run).filter(Run.id == run_id, Run.user_id == user.id).first()
    if not run or run.status != "active":
        raise HTTPException(404, "Активный забег не найден")
    run.status = "abandoned"
    user.total_runs += 1
    _finish_seeker(db, run, died=True, final_state=run.state)  # бросить забег = бросить искателя тьме
    db.commit()
    return {"ok": True}

"""The AI game master: Claude with an honest server-side dice tool,
prompt caching and a rolling summary of older turns."""
import json
import os
import re
import sys
import time

import anthropic

from ..config import (ANTHROPIC_API_KEY, OPENAI_API_KEY, GM_PROVIDER,
                      GM_MODEL, SUMMARY_MODEL, MAX_TOKENS_TURN,
                      GM_PROOFREAD, OPENAI_REASONING)
from ..dice import roll
from . import loyalty as _loyalty
from .prompts import SYSTEM_PROMPT, SUMMARY_PROMPT
from .dungeons import get_dungeon, DEFAULT_DUNGEON
from .resources import res_brief, backpack_load, stack_of
from .gear import defense, describe as _describe, SLOTS as _GEAR_SLOTS
from .combat import brief as _combat_brief
from .talents import TALENTS, stat_check_bonus, attack_bonus as talent_attack_bonus
from .artifacts import ARTIFACTS as _ART, owned as _owned_art, black_coal as _black_coal, night_catalog
from . import campaign as _campaign, quests as _quests
from . import bestiary as _bestiary
from . import art_tags as _art_tags

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

_openai = None


def _openai_client():
    global _openai
    if _openai is None:
        import openai
        _openai = openai.OpenAI(api_key=OPENAI_API_KEY)
    return _openai

_TRANSIENT = (429, 500, 502, 503, 529)


def _new_openai_family(model: str) -> bool:
    """Модели нового поколения (gpt-6-*, gpt-5.6-*): размышления по умолчанию включены."""
    return bool(re.match(r"^gpt-(6|5\.\d)", model or ""))


def _takes_reasoning(model: str) -> bool:
    """reasoning_effort передаём только моделям, где он точно поддерживается (gpt-5, gpt-5-mini/nano, o-серия)."""
    return bool(re.match(r"^(gpt-5(-mini|-nano)?(-\d{4}-\d{2}-\d{2})?|o\d)", model or "")) and "." not in model


def _create(**kwargs):
    """Вызов API с автоповтором на временных сбоях (перегрузка, сеть)."""
    last = None
    for attempt in range(3):
        try:
            return client.messages.create(**kwargs)
        except anthropic.APIConnectionError as e:
            last = e
        except anthropic.APIStatusError as e:
            if e.status_code not in _TRANSIENT:
                raise
            last = e
        wait = 1.5 * (attempt + 1)
        print(f"[GM RETRY] attempt={attempt+1} err={type(last).__name__}: {last}", file=sys.stderr)
        time.sleep(wait)
    raise last

ROLL_DICE_TOOL = {
    "name": "roll_dice",
    "description": (
        "Честный бросок кубиков на сервере. Вызывай для любого действия с "
        "неопределённым исходом. Результат обязателен к использованию как есть."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sides": {"type": "integer", "description": "Граней у кубика (например 20, 6)"},
            "count": {"type": "integer", "description": "Сколько кубиков, по умолчанию 1"},
            "kind": {
                "type": "string",
                "enum": ["check", "player_attack", "enemy_attack", "damage", "ambush", "recruit", "spell"],
                "description": "Тип броска: player_attack (атака игрока, сервер добавит бонус оружия), "
                               "enemy_attack (по игроку, сервер подставит СЛ=защите), damage (урон), check, "
                               "ambush (подкрасться для засады — СЛ ставит сервер по глубине), "
                               "recruit (переманить врага на службу — укажи target, СЛ для культистов ставит сервер), "
                               "spell (заклинание или умение класса из листа героя — укажи spell и target; "
                               "попадание, урон, лечение и заряды считает сервер, отдельный бросок урона не нужен).",
            },
            "environment": {"type": "boolean", "description": "Для damage: урон врагу от обстановки, которую "
                            "герой обратил против него (кол, обвал, масло и факел, пропасть). Укажи и target. "
                            "Сервер бросит не меньше 2d6 (с 3-й глубины 3d6)."},
            "spell": {"type": "string", "description": "Для kind spell: название заклинания или умения из листа "
                      "героя, например «Магическая стрела», «Сон», «Второе дыхание»."},
            "stat": {
                "type": "string", "enum": ["STR", "DEX", "CON", "INT", "WIS", "CHA"],
                "description": "Какая характеристика персонажа проверяется. Сервер САМ добавит "
                               "модификатор из листа персонажа. Обязательно для d20-проверок.",
            },
            "modifier": {"type": "integer", "description": "ТОЛЬКО ситуативный бонус/штраф от -3 до +3 "
                               "(подходящий предмет, выгодная позиция). Не дублируй характеристику."},
            "modifier_reason": {"type": "string", "description": "Если modifier не 0 — коротко за что, "
                               "2-4 слова: «клин и рычаг», «скользкий пол». Игрок видит это рядом с броском."},
            "targets": {"type": "integer", "description": "Для player_attack по нескольким целям: сколько "
                               "врагов накрывает удар (1-3). Сервер сам поднимет СЛ за каждую цель сверх первой."},
            "target": {"type": "string", "description": "Для player_attack: id существа из бестиария, "
                       "по которому бьёт игрок (при ударе по нескольким — самое защищённое). Сервер сам поставит КД."},
            "attacker": {"type": "string", "description": "Для enemy_attack: id атакующего существа из бестиария. "
                         "Сервер сам добавит его бонус атаки."},
            "advantage_die": {"type": "integer", "enum": [3, 6],
                              "description": "РЕАЛЬНОЕ преимущество (засада, подготовленная позиция, "
                               "слабость врага использована): сервер бросит дополнительный d3 или d6 и "
                               "прибавит к результату. Не для смутных заявок."},
            "reason": {"type": "string", "description": "Что проверяется, по-русски, коротко"},
            "dc": {
                "type": "integer",
                "description": "Сложность проверки (DC) для d20-проверок. Обязательно для проверок "
                               "успех/провал — игрок видит её. Не указывай для бросков урона.",
            },
        },
        "required": ["sides", "reason"],
    },
}

_STAT_RU = {"STR": "СИЛ", "DEX": "ЛОВ", "CON": "ВЫН", "INT": "ИНТ", "WIS": "МДР", "CHA": "ХАР"}


def ambush_dc(depth) -> int:
    """СЛ засады: 8 на первой глубине, +2 за глубину до 4-й (14), дальше +1 за глубину."""
    d = max(1, int(depth or 1))
    return 8 + 2 * (min(d, 4) - 1) + max(0, d - 4)


_RECRUIT_HARD = {"cultist", "white_cultist", "ash_novice"}
_FAITH_CLASSES = {"cleric", "templar"}

# если мастер забыл stat — угадываем по сути действия, проверка без характеристики нечестна
_STAT_HINTS = [
    ("DEX", r"отмычк|взлом\w* замк|скрыт|красться|подкрад|уклон|увернут|ловкост|прыжок|прыгн|балансир|карман|стрел|метн"),
    ("STR", r"выломат|вышиб|сломат|подня|поднят|удерж|толкн|сдвин|плечом|рычаг|лом\b|взобрат|карабк|тащ"),
    ("WIS", r"замет|внимател|осмотр|услыш|почуя|чутьё|чутье|интуиц|выслеж|след|воля|страх"),
    ("INT", r"вспомн|руны|рун\b|знани|загадк|механизм|прочест|прочита|расшифр|истори|магическ"),
    ("CHA", r"убед|уговор|обман|солгат|соврат|запуг|торг|договор|очаров|переман|вербов|блеф"),
    ("CON", r"выдерж|яд|холод|устал|бег\b|задержат\w* дыхан|боль|стойк"),
]


def _infer_stat(reason: str):
    low = (reason or "").lower()
    for stat, pat in _STAT_HINTS:
        if re.search(pat, low):
            return stat
    return None


def _exec_roll(args: dict, state: dict) -> dict:
    """Выполнение броска: модификатор характеристики берётся из листа персонажа,
    модель может добавить лишь ситуативные ±3. Сервер сам считает: цели (СЛ+3 за
    каждую сверх первой), преимущество (доп. кубик d3/d6), криты 16-20 и мгновенное
    убийство (чистая 20 против СЛ 20)."""
    sides = args.get("sides", 20)
    count = args.get("count", 1)
    dc = args.get("dc")
    if dc is None and sides == 20 and count == 1:
        dc = 12
    situational = 0
    try:
        situational = max(-3, min(3, int(args.get("modifier", 0) or 0)))
    except (TypeError, ValueError):
        pass
    kind = args.get("kind") or "check"
    from . import numbers as _numbers
    if kind == "damage":  # формулу урона выбирает сервер по последней атаке хода
        return _numbers.damage_roll(args, state)
    from . import abilities as _abilities
    if kind == "spell":  # заклинание: есть ли оно, заряды, попадание и эффект — всё сервер
        return _abilities.cast(args, state, _numbers.roll_spec)
    if kind == "enemy_attack" and _abilities.attacker_held(state, args.get("attacker")):
        foe = _bestiary.get(args.get("attacker")) or {}
        res = {"kind": "enemy_attack", "sides": 20, "count": 0, "modifier": 0, "rolls": [], "total": 0,
               "success": False, "reason": f"{args.get('reason') or 'Удар'} [{foe.get('name', 'враг')} "
                                           f"выведен из боя заклинанием — не бьёт]"}
        _numbers.note_roll(state, "enemy_attack", args, res)
        return res
    stat = args.get("stat")
    reason = args.get("reason", "")
    if kind == "ambush":
        stat = stat or "DEX"
        dc = ambush_dc(state.get("depth", 1))
        reason = reason or "Подкрасться для засады"
    elif kind == "recruit":
        stat = "CHA"
        if args.get("target") in _RECRUIT_HARD:
            dc = 14 if state.get("class") in _FAITH_CLASSES else 18
            reason = f"{reason or 'Переманить на службу'} [культ держит крепко, СЛ {dc}]"
    if kind == "check":
        dc = _numbers.floor_dc(kind, dc)  # СЛ ниже 8 ничего не решает
    if stat not in _STAT_RU and sides == 20 and count == 1 and kind in ("check", "ambush", "recruit"):
        stat = _infer_stat(reason)
    stat_mod = 0
    if stat in _STAT_RU and kind != "enemy_attack":  # бьёт враг — характеристики героя ни при чём
        score = int((state.get("stats") or {}).get(stat, 10))
        stat_mod = (score - 10) // 2 + stat_check_bonus(state.get("talents"), stat)
        label = f"{_STAT_RU[stat]} {stat_mod:+d}"
        reason = f"{reason} ({label})" if reason else f"Проверка {label}"
    if situational:
        # ситуативный бонус мастера показываем отдельно: игрок видит, откуда каждая единица
        why = str(args.get("modifier_reason") or "обстановка").strip()[:60]
        reason = f"{reason} [{why} {situational:+d}]"

    weapon_mod = 0
    targets = 1
    if kind == "enemy_attack":
        dc = defense(state)  # СЛ атак по игроку диктует сервер: броня работает всегда
        stat_mod = 0          # характеристики игрока не помогают врагу попасть
        foe = _bestiary.get(args.get("attacker"))
        if foe:
            # бонус из бестиария + Новая ночь + уголь чёрного кадила
            weapon_mod = int(foe["atk"]) + _campaign.foe_atk_bonus(state) + (1 if _black_coal(state) else 0)
            reason = f"{reason} [{foe['name']}, атака +{weapon_mod}]"
    elif kind == "player_attack":
        foe = _bestiary.get(args.get("target"))
        if foe:
            dc = (int(foe["ac"]) + _bestiary.depth_bonus(state.get("depth", 1), foe)
                  + _campaign.foe_ac_bonus(state))
            reason = f"{reason} [{foe['name']}, КД {dc}]"
        weapon = (state.get("equipment") or {}).get("weapon") or {}
        weapon_mod = int(weapon.get("atk", 0)) + talent_attack_bonus(state.get("talents"))
        if weapon_mod:
            reason = f"{reason} [{weapon.get('name', 'оружие')} +{weapon_mod}]"
        try:
            targets = max(1, min(3, int(args.get("targets", 1) or 1)))
        except (TypeError, ValueError):
            targets = 1
        if targets > 1 and dc is not None:
            dc = int(dc) + 3 * (targets - 1)  # размашистый удар: одна проверка, СЛ выше
            reason = f"{reason} [по {targets} целям, СЛ +{3 * (targets - 1)}]"
    elif kind == "damage":
        dc = None

    adv_bonus = 0
    adv_die = args.get("advantage_die")
    flags = state.setdefault("flags", {})
    held = {}
    if kind == "player_attack":
        sneak = _abilities.sneak_ready(state, args.get("target"), bool(flags.get("ambush_ready")))
        held = _abilities.on_player_attack(state, args.get("target"))
        if held:
            reason = f"{reason} [враг беспомощен: попадание и крит]"
    if kind == "player_attack" and flags.get("ambush_ready"):
        adv_die = 6  # засада подготовлена проверкой — первый удар сервер усиливает сам
        flags["ambush_ready"] = False
        reason = f"{reason} [из засады]"
    if adv_die in (3, 6) and kind != "damage":
        import secrets as _s
        adv_bonus = _s.randbelow(int(adv_die)) + 1
        reason = f"{reason} [преимущество 1d{adv_die}: +{adv_bonus}]"

    result = roll(sides=sides, count=count,
                  modifier=stat_mod + situational + weapon_mod + adv_bonus,
                  reason=reason, dc=dc)

    # «пустяковая» проверка (СЛ 2 и ниже) проваливается только чистой единицей
    if result.get("dc") is not None and int(result["dc"]) <= 2 and sides == 20 and count == 1:
        result["success"] = result["rolls"][0] != 1

    from .artifacts import owned as _owned
    have = _owned(state)
    # Эхо-раковина: раз за забег перебрасывает первый проваленный бросок игрока
    if ("echo_shell" in have and kind in ("check", "player_attack") and sides == 20
            and result.get("success") is False
            and not (state.get("flags") or {}).get("echo_used")):
        first = result["rolls"][0]
        result = roll(sides=sides, count=count,
                      modifier=stat_mod + situational + weapon_mod + adv_bonus,
                      reason=f"{reason} [эхо-раковина: переброс, было {first}]", dc=dc)
        result["echo_reroll"] = True
        state.setdefault("flags", {})["echo_used"] = True  # сохранится с состоянием хода

    if kind == "player_attack":
        result["stat_mod"] = stat_mod  # сила (или ловкость) удара добавится к урону
        if held:
            result["success"] = True
        if sneak and result.get("success"):
            result["sneak"] = _abilities.sneak_dice(state)
            result["reason"] = f"{result['reason']} [исподтишка: +{result['sneak']}]"

    # Клык из глубин: при попадании сервер сам бросает огненный 1d4
    if "depth_fang" in have and kind == "player_attack" and result.get("success"):
        import secrets as _s2
        fire = _s2.randbelow(4) + 1
        result["fire_bonus"] = fire
        result["reason"] = f"{result['reason']} [клык: +{fire} огнём к урону]"

    # Криты: сервер помечает, мастер обязан отыграть
    if kind == "player_attack" and sides == 20 and result.get("count", 1) == 1:
        natural = result["rolls"][0]
        hit = result.get("success", result.get("dc") is None)
        if natural == 20 and result.get("dc") is not None and int(result["dc"]) >= 20 and hit:
            result["instant_kill"] = True
        elif (natural >= _abilities.crit_from(state) or held) and hit:
            result["crit"] = True
    if targets > 1:
        result["targets"] = targets
    if kind == "ambush" and result.get("success"):
        flags["ambush_ready"] = True
        result["ambush_ready"] = True
    result["kind"] = kind  # для протоколов и разбора
    if kind in ("player_attack", "recruit"):
        result["target"] = args.get("target")
    _numbers.note_roll(state, kind, args, result)
    return result


_TURN_REMINDER = ("\n\n[для мастера: пиши во втором лице — «ты…», не по имени героя; "
                  "добычу — в state_delta; сырьё — resources_add]")

_JUNK_ROLL = re.compile(r"служебн|игнорир|^\s*пусто|тестов|проверочн", re.I)


def _visible_rolls(rolls: list) -> list:
    """Прячем «служебные» броски, которые модель иногда делает впустую."""
    return [r for r in rolls if not (_JUNK_ROLL.search(str(r.get("reason", ""))) and "dc" not in r)]


def _world_block(dungeon_id: str) -> str:
    """Всё, что зависит от подземелья: библия, бестиарий, метки артов. Кэшируется целиком."""
    d = get_dungeon(dungeon_id)
    return (d["bible"] + "\n\n" + _bestiary.prompt_block(dungeon_id) + "\n\n"
            + _art_tags.guide(d.get("art_tags")))


FINISH_TURN_TOOL = {
    "name": "finish_turn",
    "description": (
        "ОБЯЗАТЕЛЬНО завершает КАЖДЫЙ ход — других способов закончить ход нет. Вызывай после всех "
        "бросков roll_dice. narration — ВЕСЬ рассказ хода целиком, от заявки игрока до ситуации выбора: "
        "между бросками прозу не пиши, всё пиши один раз здесь. Поля — как в разделе ФОРМАТ ОТВЕТА."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "narration": {"type": "string", "description": "Полный текст хода, 2-4 абзаца"},
            "suggested_actions": {"type": "array", "items": {"type": "string"},
                                  "description": "3-4 законченные фразы с глаголом, до 32 символов"},
            "state_delta": {"type": "object", "description": "Изменения состояния: hp, gold, xp, "
                            "inventory_add/remove, resources_add/remove, location, depth, flags, scene, "
                            "party_hp, party_remove, party_add, equipment_damage, gear_add, combat"},
            "scene_art": {"type": ["string", "null"]},
            "game_over": {"type": "boolean"},
            "death_cause": {"type": ["string", "null"]},
            "extracted": {"type": "boolean"},
        },
        "required": ["narration", "suggested_actions", "state_delta"],
    },
}

_ANTHROPIC_FORMAT_NOTE = (
    "ФОРМАТ ДЛЯ ЭТОГО ПОДКЛЮЧЕНИЯ: ход завершается ТОЛЬКО вызовом инструмента finish_turn с полями "
    "из раздела ФОРМАТ ОТВЕТА. Не пиши JSON текстом и не пиши прозу между бросками — весь рассказ "
    "хода один раз в finish_turn.narration."
)


def _system_blocks(dungeon_id: str) -> list:
    bible = _world_block(dungeon_id)
    return [
        {"type": "text", "text": SYSTEM_PROMPT},
        {"type": "text", "text": bible, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": _ANTHROPIC_FORMAT_NOTE},
    ]


def _floor_brief(state: dict):
    """Что игрок сам выложил на пол текущего места — мастер должен это видеть (можно подобрать)."""
    f = state.get("floor") or {}
    here = (state.get("scene") or {}).get("place") or state.get("location")
    if f.get("place") != here or not (f.get("res") or f.get("items") or f.get("gear")):
        return None
    return {"ресурсы": res_brief(f.get("res")), "вещи": f.get("items") or [],
            "снаряжение": [g.get("name") for g in f.get("gear") or []]}


def _bosses_brief(state: dict) -> dict:
    """Хозяева подземелий, павшие в прошлых забегах: повторной схватки с ними нет."""
    from .bosses import BOSSES
    from .bestiary import get as _creature
    gone = set((state.get("world") or {}).get("bosses_defeated") or [])
    return {f"{_creature(b)['name']} (хозяин: {d})":
            "ПОВЕРЖЕН прежним искателем — логово пустует, не выводи его снова; добыча логова уже вынесена"
            for d, b in BOSSES.items() if d in gone}


from .abilities import brief as _abilities_brief, PASSIVES as _PASSIVE


def _state_brief(state: dict) -> str:
    return json.dumps(
        {
            "имя": state["name"], "раса": state["race"], "класс": state["class"],
            "уровень": state["level"], "xp": state["xp"],
            "hp": f'{state["hp"]}/{state["max_hp"]}', "золото": state["gold"],
            "очко судьбы": ("есть: смертельный удар оставит героя на 1 HP — не описывай гибель и не "
                            "ставь game_over, опиши, как он чудом удержался" if int(state.get("fate", 0) or 0) > 0
                            else "потрачено: следующий смертельный удар убьёт"),
            "характеристики": state["stats"], "инвентарь": state["inventory"],
            "заклинания и умения (бросай kind spell)": _abilities_brief(state),
            "умение класса": _PASSIVE.get(state.get("class"), "—"),
            "таланты": [
                {"название": TALENTS[t]["name"], "суть": TALENTS[t]["desc"]}
                for t in state.get("talents", []) if t in TALENTS
            ],
            "артефакты": [
                {"название": _ART[a]["name"], "правило": _ART[a]["rule"]}
                for a in sorted(_owned_art(state))
            ],
            **({"правление": _campaign.master_brief(state), "артефакты Новой ночи": night_catalog(state)}
               if _campaign.cycle(state) else {}),
            "личные квесты": _quests.brief(state),
            "локация": state["location"], "ярус": state["depth"],
            "сцена": state.get("scene", {}),
            "партия": [
                {"имя": m.get("name"), "класс": m.get("cls"),
                 "hp": f'{m.get("hp")}/{m.get("max_hp")}', "преданность": m.get("loyalty", 0),
                 "звание": _loyalty.rank(m.get("loyalty")),
                 **({"правило": _loyalty.RULES[_loyalty.rank(m.get("loyalty"))]}
                    if _loyalty.rank(m.get("loyalty")) in _loyalty.RULES else {})}
                for m in state.get("party", [])
            ],
            "защита": defense(state),
            "снаряжение": {
                _GEAR_SLOTS[sl]: f'{it["name"]} ({_describe(it)})'
                for sl, it in (state.get("equipment") or {}).items()
                if it and sl in _GEAR_SLOTS and sl != "pack"
            },
            "оружие": ((state.get("equipment") or {}).get("weapon") or {}).get("name") or "голые руки (1d2)",
            "урон_оружия": ((state.get("equipment") or {}).get("weapon") or {}).get("dmg") or "1d2",
            "сумка_снаряжения": [f'{b["name"]} ({_describe(b)})' for b in (state.get("bag") or [])],
            "синие_сердца": int(state.get("ward", 0) or 0),
            "бой": _combat_brief(state),
            "рюкзак": {
                "слотов_занято": backpack_load((state.get("backpack") or {}).get("res"),
                                               stack_of(state.get("backpack"))),
                "слотов_всего": (state.get("backpack") or {}).get("capacity", 12),
                "стопка": stack_of(state.get("backpack")),
                "ресурсы": res_brief((state.get("backpack") or {}).get("res")),
            },
            "флаги": state.get("flags", {}),
            "брошено_здесь": _floor_brief(state),
            "мир": {
                "Торин (кузнец, ярус 2 Кар-Морда)": "спасён, живёт в городе"
                if (state.get("world") or {}).get("dwarf_saved") else "НЕ спасён — ждёт в цепях у горна",
                "Финеус (маг, Обитель)": "спасён, живёт в городе"
                if (state.get("world") or {}).get("mage_saved") else "НЕ спасён — ждёт в клетке",
                **_bosses_brief(state),
            },
            "ход_забега": state.get("turn_no"),
        },
        ensure_ascii=False,
    )


def _build_messages(state: dict, summary: str, recent_turns: list, player_input: str) -> list:
    messages = []
    intro = []
    if summary:
        intro.append(f"[СВОДКА ПРОШЛЫХ СОБЫТИЙ]\n{summary}")
    intro.append(f"[СОСТОЯНИЕ ПЕРСОНАЖА]\n{_state_brief(state)}")
    messages.append({"role": "user", "content": "\n\n".join(intro)})
    messages.append({"role": "assistant", "content": "Принято. Жду действий игрока."})

    for t in recent_turns:
        messages.append({"role": "user", "content": t.player_input})
        messages.append({"role": "assistant", "content": t.narration})

    messages.append({"role": "user", "content": player_input + _TURN_REMINDER})
    return messages


def _clean_narration(text: str) -> str:
    """Страховка от markdown и мусора в тексте хода."""
    text = re.sub(r"```[a-z]*\n?", "", text)          # code fences
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)     # **жирный**
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)    # заголовки
    return text.strip()


_RU_KEYS = {
    "повествование": "narration", "рассказ": "narration", "текст": "narration", "описание": "narration",
    "действия": "suggested_actions", "кнопки": "suggested_actions", "варианты": "suggested_actions",
    "предложенные_действия": "suggested_actions",
    "изменения": "state_delta", "состояние": "state_delta", "изменения_состояния": "state_delta",
    "арт": "scene_art", "картинка": "scene_art", "конец_игры": "game_over", "смерть": "death_cause",
    "выход": "extracted",
}
_TURN_KEYS = {"narration", "suggested_actions", "state_delta", "scene_art", "game_over", "extracted"}


def _norm_keys(obj: dict) -> dict:
    return {_RU_KEYS.get(str(k).strip().lower().replace(" ", "_"), k): v for k, v in obj.items()}


def _extract_json(text: str) -> dict:
    """Модель обязана вернуть JSON хода, но страхуемся от любого мусора вокруг.
    1) последний валидный объект с narration — берём его;
    2) «утечка»: проза, а после неё объект без narration, но с suggested_actions/state_delta
       (так пишут GPT-6) — проза становится рассказом, объект — данными хода, JSON из показа убираем;
    3) совсем не JSON — отдаём вычищенный текст как повествование."""
    stripped = re.sub(r"```(?:json)?", "", text)
    # strict=False: модели (Sonnet 5) пишут абзацы с настоящими переносами внутри строк
    decoder = json.JSONDecoder(strict=False)
    found, leaked = None, None
    i = 0
    while i < len(stripped):
        if stripped[i] != "{":
            i += 1
            continue
        try:
            obj, end = decoder.raw_decode(stripped[i:])
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            obj = _norm_keys(obj)
            if "narration" in obj:
                found = obj  # последний валидный побеждает
            elif _TURN_KEYS & set(obj):
                leaked = (i, i + end, obj)
        i += end
    if found is not None:
        found["narration"] = _clean_narration(str(found.get("narration", "")))
        return found
    if leaked is not None:
        a, b, obj = leaked
        prose = _clean_narration(stripped[:a] + "\n" + stripped[b:])
        obj["narration"] = prose
        print("[GM LEAK] JSON в тексте — спасён, данные хода применены", file=sys.stderr)
        return obj
    return {"narration": _clean_narration(stripped) or "…Тьма молчит. Попробуй ещё раз.",
            "suggested_actions": []}


def _award_xp(parsed: dict, rolls: list) -> None:
    """Опыт не должен зависеть от забывчивости модели: если мастер не дал XP, а в ходе были
    удачные значимые броски (проверки с СЛ, попадания) — сервер начисляет 5 за каждый, до 15."""
    delta = parsed.get("state_delta")
    if not isinstance(delta, dict):
        delta = parsed["state_delta"] = {}
    try:
        given = int(delta.get("xp") or 0)
    except (TypeError, ValueError):
        given = 0
    if given > 0:
        return
    wins = sum(1 for r in rolls or []
               if r.get("kind") in ("check", "player_attack", "ambush", "recruit") and r.get("success") is True)
    if wins:
        delta["xp"] = min(15, 5 * wins)


_PROOFREAD_PROMPT = (
    "Ты — корректор русского художественного текста. Исправь ТОЛЬКО язык:\n"
    "- несуществующие и исковерканные слова замени существующими по смыслу\n"
    "- почини согласование рода, числа, падежа и лица («ты пятишься», не «ты пятится»)\n"
    "- слова латиницей переведи на русский (кроме обозначений кубиков вроде d20, 1d6)\n"
    "- обрубленные идиомы допиши или замени простыми словами\n"
    "ЗАПРЕЩЕНО: менять события, имена, названия, числа, реплики по смыслу, добавлять или "
    "убирать предложения, менять стиль. Если текст уже чист — верни его без изменений.\n"
    "Верни ТОЛЬКО исправленный текст, без комментариев и кавычек."
)


def _proofread(narration: str) -> str:
    """Быстрый второй проход: чинит язык, не трогая содержание. Ошибся — вернём оригинал."""
    try:
        kwargs = dict(
            model=GM_MODEL,
            max_completion_tokens=MAX_TOKENS_TURN,
            messages=[{"role": "system", "content": _PROOFREAD_PROMPT},
                      {"role": "user", "content": narration}],
        )
        if _takes_reasoning(GM_MODEL):
            kwargs["reasoning_effort"] = "minimal"
        resp = _openai_create(**kwargs)
        fixed = (resp.choices[0].message.content or "").strip()
        # страховка: корректор не должен ни съесть текст, ни раздуть его
        if len(fixed) >= len(narration) * 0.6 and len(fixed) <= len(narration) * 1.5:
            return fixed
    except Exception as e:
        print(f"[PROOFREAD SKIP] {type(e).__name__}: {e}", file=sys.stderr)
    return narration


# Страж языка для Claude: латиница (кроме кубиков и КД) и CJK-иероглифы в русском тексте
_FOREIGN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]"
                      r"|[A-Za-z][А-Яа-яЁё]|[А-Яа-яЁё][A-Za-z]"
                      r"|\b(?!(?:\d*d\d+|КД|HP|XP)\b)[A-Za-z]{2,}\b")
REPAIR_MODEL = "claude-haiku-4-5"


def _needs_repair(text: str) -> bool:
    return bool(_FOREIGN.search(text or ""))


def _repair_anthropic(narration: str) -> str:
    """Точечная правка, только если в тексте мусор: дешёвая модель, строгий мандат корректора."""
    try:
        resp = _create(
            model=REPAIR_MODEL,
            max_tokens=MAX_TOKENS_TURN,
            system=_PROOFREAD_PROMPT + " Иероглифы и чужие слова внутри русских слов замени правильным русским словом по смыслу.",
            messages=[{"role": "user", "content": narration}],
        )
        fixed = "".join(b.text for b in resp.content if b.type == "text").strip()
        if 0.6 * len(narration) <= len(fixed) <= 1.5 * len(narration) and not _needs_repair(fixed):
            print("[REPAIR] язык починен", file=sys.stderr)
            return fixed
    except Exception as e:
        print(f"[REPAIR SKIP] {type(e).__name__}: {e}", file=sys.stderr)
    return narration


_BUTTONS_PROMPT = ("По сцене текстовой RPG предложи игроку 4 разных действия. Каждое — законченная фраза "
                   "с глаголом, до 32 символов, по-русски. Ответ — только 4 строки, без нумерации.")


def _buttons_from_scene(narration: str) -> list:
    """Мастер забыл кнопки — дешёвая модель достраивает 3-4 действия по тексту сцены."""
    try:
        if GM_PROVIDER == "openai":
            small = os.getenv("OPENAI_SMALL_MODEL", "gpt-6-luna")
            extra = {"reasoning_effort": "minimal"} if small.startswith("gpt-5") and not small.startswith("gpt-5.6") else {}
            resp = _openai_create(
                model=small, max_completion_tokens=600, **extra,
                messages=[{"role": "system", "content": _BUTTONS_PROMPT},
                          {"role": "user", "content": narration[-1500:]}])
            text = resp.choices[0].message.content or ""
        else:
            resp = _create(
                model=REPAIR_MODEL, max_tokens=200, system=_BUTTONS_PROMPT,
                messages=[{"role": "user", "content": narration[-1500:]}],
            )
            text = "".join(b.text for b in resp.content if b.type == "text")
        acts = [re.sub(r"^[\s\-•\d.)]+", "", l).strip() for l in text.splitlines()]
        return [a[:40] for a in acts if a][:4]
    except Exception as e:
        print(f"[BUTTONS SKIP] {type(e).__name__}: {e}", file=sys.stderr)
        return []


OPENAI_TOOL = {
    "type": "function",
    "function": {
        "name": "roll_dice",
        "description": ROLL_DICE_TOOL["description"],
        "parameters": ROLL_DICE_TOOL["input_schema"],
    },
}


OPENAI_FINISH_TOOL = {
    "type": "function",
    "function": {
        "name": "finish_turn",
        "description": FINISH_TURN_TOOL["description"],
        "parameters": FINISH_TURN_TOOL["input_schema"],
    },
}

_OPENAI_FORMAT_NOTE = (
    "\n\nФОРМАТ ДЛЯ ЭТОГО ПОДКЛЮЧЕНИЯ: каждый твой ответ — вызов инструмента. Сначала нужные броски "
    "roll_dice, затем ход завершается ТОЛЬКО вызовом finish_turn (поля как в разделе ФОРМАТ ОТВЕТА, "
    "ключи строго по-английски). Никогда не пиши JSON или прозу обычным текстом. scene_art — только "
    "метка из списка МЕТКИ АРТОВ латиницей."
)


def _finalize_openai(parsed: dict, all_rolls: list) -> dict:
    parsed = _norm_keys(dict(parsed or {}))
    parsed["narration"] = _clean_narration(str(parsed.get("narration", "")).strip())
    parsed.setdefault("suggested_actions", [])
    if not isinstance(parsed.get("state_delta"), dict):
        parsed["state_delta"] = {}
    parsed.setdefault("scene_art", None)
    parsed.setdefault("game_over", False)
    parsed.setdefault("death_cause", None)
    parsed.setdefault("extracted", False)
    parsed["rolls"] = _visible_rolls(all_rolls)
    _award_xp(parsed, all_rolls)
    if GM_PROOFREAD:
        parsed["narration"] = _proofread(str(parsed["narration"]))
    if not [a for a in (parsed.get("suggested_actions") or []) if str(a).strip()]:
        parsed["suggested_actions"] = _buttons_from_scene(parsed["narration"])
    return parsed


def _openai_create(**kwargs):
    import openai
    last = None
    for attempt in range(3):
        try:
            return _openai_client().chat.completions.create(**kwargs)
        except openai.APIConnectionError as e:
            last = e
        except openai.APIStatusError as e:
            if e.status_code not in _TRANSIENT:
                raise
            last = e
        print(f"[GM RETRY openai] attempt={attempt+1} err={type(last).__name__}: {last}", file=sys.stderr)
        time.sleep(1.5 * (attempt + 1))
    raise last


def _run_turn_openai(state: dict, summary: str, recent_turns: list, player_input: str,
                     dungeon_id: str = DEFAULT_DUNGEON) -> dict:
    intro = []
    if summary:
        intro.append(f"[СВОДКА ПРОШЛЫХ СОБЫТИЙ]\n{summary}")
    intro.append(f"[СОСТОЯНИЕ ПЕРСОНАЖА]\n{_state_brief(state)}")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT + "\n\n" + _world_block(dungeon_id) + _OPENAI_FORMAT_NOTE},
        {"role": "user", "content": "\n\n".join(intro)},
        {"role": "assistant", "content": "Принято. Жду действий игрока."},
    ]
    for t in recent_turns:
        messages.append({"role": "user", "content": t.player_input})
        messages.append({"role": "assistant", "content": t.narration})
    messages.append({"role": "user", "content": player_input + _TURN_REMINDER})

    all_rolls = []
    prose = []
    for step in range(7):
        kwargs = dict(
            model=GM_MODEL,
            # у reasoning-моделей токены размышлений едят тот же лимит — даём запас
            max_completion_tokens=max(MAX_TOKENS_TURN * 2, 6000),
            tools=[OPENAI_TOOL, OPENAI_FINISH_TOOL],
            # каждый ответ — вызов инструмента: текст с JSON-утечкой физически невозможен
            tool_choice="required" if step < 6 else {"type": "function", "function": {"name": "finish_turn"}},
            messages=messages,
        )
        if _takes_reasoning(GM_MODEL):
            kwargs["reasoning_effort"] = OPENAI_REASONING
        elif _new_openai_family(GM_MODEL):
            # gpt-6 / gpt-5.6 думают по умолчанию, а в chat/completions это несовместимо с инструментами
            kwargs["reasoning_effort"] = "none"
        resp = _openai_create(**kwargs)
        msg = resp.choices[0].message

        finish = next((tc for tc in (msg.tool_calls or []) if tc.function.name == "finish_turn"), None)
        if finish is not None:
            for tc in msg.tool_calls:  # броски в том же ответе тоже честно исполняем
                if tc.function.name == "roll_dice":
                    try:
                        all_rolls.append(_exec_roll(json.loads(tc.function.arguments or "{}"), state))
                    except json.JSONDecodeError:
                        pass
            try:
                parsed = json.JSONDecoder(strict=False).decode(finish.function.arguments or "{}")
            except json.JSONDecodeError:
                parsed = _extract_json(finish.function.arguments or "")
            if not isinstance(parsed, dict):
                parsed = {}
            parsed = _norm_keys(parsed)
            if len(str(parsed.get("narration", "")).strip()) < 15:
                parsed["narration"] = "\n\n".join(prose + [msg.content or ""]).strip() \
                    or "…Тьма молчит. Попробуй ещё раз."
            return _finalize_openai(parsed, all_rolls)

        if msg.tool_calls:
            if (msg.content or "").strip():
                prose.append(msg.content.strip())
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                    for tc in msg.tool_calls
                ],
            })
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                outcome = _exec_roll(args, state)
                all_rolls.append(outcome)
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps(outcome, ensure_ascii=False)})
            continue

        text = msg.content or ""
        if not text.strip():
            print(f"[GM RAW EMPTY openai] finish={resp.choices[0].finish_reason} (no content)",
                  file=sys.stderr)
            messages.append({"role": "user", "content":
                "[СБОЙ ФОРМАТА] Ответ пришёл пустым. Заверши ход ЗАНОВО: полный JSON, "
                "narration с исходом всех уже брошенных кубиков, state_delta с уроном, "
                "3-4 suggested_actions. Только вызовом finish_turn."})
            continue
        parsed = _extract_json(text)
        narration = str(parsed.get("narration", "")).strip()
        if len(narration) < 15:
            print(f"[GM RAW EMPTY openai] finish={resp.choices[0].finish_reason} text={text[:400]!r}",
                  file=sys.stderr)
            messages.append({"role": "assistant", "content": text or "…"})
            messages.append({"role": "user", "content":
                "[СБОЙ ФОРМАТА] Твой прошлый ответ был пуст или оборван. Повтори ход ЗАНОВО: "
                "полный JSON, narration 2-4 абзаца, 3-4 suggested_actions. Только вызовом finish_turn."})
            continue
        return _finalize_openai(parsed, all_rolls)

    return {"narration": "Подземелье замерло в нерешительности. Повтори действие.",
            "suggested_actions": [], "state_delta": {}, "scene_art": None,
            "game_over": False, "death_cause": None, "rolls": all_rolls}


def run_turn(state: dict, summary: str, recent_turns: list, player_input: str,
             dungeon_id: str = DEFAULT_DUNGEON) -> dict:
    """One GM turn. Returns dict: narration, suggested_actions, state_delta,
    game_over, death_cause, rolls (list of dice results)."""
    if GM_PROVIDER == "openai":
        return _run_turn_openai(state, summary, recent_turns, player_input, dungeon_id)
    messages = _build_messages(state, summary, recent_turns, player_input)
    all_rolls = []

    prose = []  # проза между бросками — запасной рассказ, если модель забудет его в finish_turn
    for _ in range(8):  # tool-use loop, hard-capped
        resp = _create(
            model=GM_MODEL,
            # модели с размышлениями тратят бюджет до ответа; платим только за написанное
            max_tokens=max(MAX_TOKENS_TURN, 6000),
            system=_system_blocks(dungeon_id),
            tools=[ROLL_DICE_TOOL, FINISH_TURN_TOOL],
            messages=messages,
        )
        between = "".join(b.text for b in resp.content if b.type == "text").strip()

        if resp.stop_reason == "max_tokens":
            # ответ оборван на середине — оборванный вызов в историю не кладём, просим заново и короче
            print("[GM MAX_TOKENS] ход оборван по длине, повтор", file=sys.stderr)
            messages.append({"role": "user", "content":
                "[ОБРЫВ] Твой прошлый ответ оборвался по длине. Сдай ход заново одним вызовом "
                "finish_turn: narration не длиннее 3 абзацев, броски уже сделаны — используй их итог."})
            continue

        finish = next((b for b in resp.content if b.type == "tool_use" and b.name == "finish_turn"), None)
        if finish is not None:
            for block in resp.content:  # броски в том же ответе тоже честно исполняем
                if block.type == "tool_use" and block.name == "roll_dice":
                    all_rolls.append(_exec_roll(block.input, state))
            parsed = dict(finish.input or {})
            narration = _clean_narration(str(parsed.get("narration", "")).strip())
            if len(narration) < 15:
                narration = _clean_narration("\n\n".join(prose + [between]))
            parsed["narration"] = narration or "…Тьма молчит. Попробуй ещё раз."
            if _needs_repair(parsed["narration"]):
                parsed["narration"] = _repair_anthropic(parsed["narration"])
            if (not [a for a in (parsed.get("suggested_actions") or []) if str(a).strip()]
                    and not parsed["narration"].startswith("…Тьма")):
                parsed["suggested_actions"] = _buttons_from_scene(parsed["narration"])
            parsed.setdefault("suggested_actions", [])
            parsed.setdefault("state_delta", {})
            parsed.setdefault("scene_art", None)
            parsed.setdefault("game_over", False)
            parsed.setdefault("death_cause", None)
            parsed.setdefault("extracted", False)
            if not isinstance(parsed["state_delta"], dict):
                parsed["state_delta"] = {}
            parsed["rolls"] = _visible_rolls(all_rolls)
            _award_xp(parsed, all_rolls)
            return parsed

        if resp.stop_reason == "tool_use":
            if between:
                prose.append(between)
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for block in resp.content:
                if block.type == "tool_use" and block.name == "roll_dice":
                    outcome = _exec_roll(block.input, state)
                    all_rolls.append(outcome)
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(outcome, ensure_ascii=False),
                    })
            messages.append({"role": "user", "content": results})
            continue

        text = between
        # модель закончила текстом без finish_turn: если это валидный JSON хода — принимаем,
        # если голая проза — просим сдать ход инструментом (без повторных бросков)
        if text and not re.search(r'"narration"\s*:', text):
            if text:
                prose.append(text)
            messages.append({"role": "assistant", "content": resp.content})
            messages.append({"role": "user", "content":
                "[ФОРМАТ] Заверши ход вызовом finish_turn: весь рассказ этого хода целиком в narration "
                "(включая написанное выше), state_delta со всеми изменениями (находки, урон, опыт), "
                "3-4 suggested_actions. Новых бросков не делай."})
            continue
        if not text.strip():
            print(f"[GM RAW EMPTY] stop={resp.stop_reason} (no content)", file=sys.stderr)
            messages.append({"role": "assistant", "content": "…"})
            messages.append({"role": "user", "content":
                "[СБОЙ ФОРМАТА] Ответ пришёл пустым. Заверши ход ЗАНОВО: полный JSON, "
                "narration с исходом всех уже брошенных кубиков, state_delta с уроном, "
                "3-4 suggested_actions. Только JSON."})
            continue
        parsed = _extract_json(text)
        narration = str(parsed.get("narration", "")).strip()

        # пустой/оборванный ответ (лимит токенов, сбой формата) — один повтор с пинком
        if len(narration) < 15:
            print(f"[GM RAW EMPTY] stop={resp.stop_reason} text={text[:400]!r}", file=sys.stderr)
            messages.append({"role": "assistant", "content": text or "…"})
            messages.append({"role": "user", "content":
                "[СБОЙ ФОРМАТА] Твой прошлый ответ был пуст или оборван. Повтори ход ЗАНОВО: "
                "полный JSON, narration 2-4 абзаца, 3-4 suggested_actions. Только JSON."})
            continue

        parsed.setdefault("suggested_actions", [])
        parsed.setdefault("state_delta", {})
        parsed.setdefault("scene_art", None)
        parsed.setdefault("game_over", False)
        parsed.setdefault("death_cause", None)
        parsed.setdefault("extracted", False)
        parsed["rolls"] = all_rolls
        return parsed

    return {
        "narration": "Подземелье замерло в нерешительности. Повтори действие.",
        "suggested_actions": [], "state_delta": {}, "game_over": False,
        "death_cause": None, "rolls": all_rolls,
    }


def opening_scene(state: dict, dungeon_id: str = DEFAULT_DUNGEON) -> dict:
    """First narration of a fresh run."""
    return run_turn(
        state, "", [],
        "[СТАРТ ЗАБЕГА] Открывающая сцена, три части: "
        "1) Почему герой здесь — одна цепкая фраза о цели (золотая жила, долг, изгнание — сообразно классу). "
        "2) Снаряжение: перечисли предметы из инвентаря и заклинания (если есть) в тексте, "
        "чтобы игрок знал свой арсенал с первого хода. "
        "3) Вход в подземелье и первая развилка или деталь, требующая решения. "
        "Кубик не бросай — угроз в первой сцене нет.",
        dungeon_id=dungeon_id,
    )


def summarize(old_summary: str, turns: list) -> str:
    """Fold older turns into the rolling summary."""
    lines = []
    if old_summary:
        lines.append(f"[ПРЕДЫДУЩАЯ СВОДКА]\n{old_summary}")
    for t in turns:
        lines.append(f"Игрок: {t.player_input}\nМастер: {t.narration}")
    if GM_PROVIDER == "openai":
        resp = _openai_create(
            model=SUMMARY_MODEL, max_completion_tokens=600,
            messages=[{"role": "system", "content": SUMMARY_PROMPT},
                      {"role": "user", "content": "\n\n".join(lines)}],
        )
        return (resp.choices[0].message.content or "").strip()
    resp = _create(
        model=SUMMARY_MODEL,
        max_tokens=600,
        system=SUMMARY_PROMPT,
        messages=[{"role": "user", "content": "\n\n".join(lines)}],
    )
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def ping() -> str:
    """Короткий живой вызов текущего провайдера — для /api/gm-check."""
    if GM_PROVIDER == "openai":
        resp = _openai_create(model=GM_MODEL, max_completion_tokens=16,
                              messages=[{"role": "user", "content": "Ответь одним словом: жив"}])
        return (resp.choices[0].message.content or "").strip()
    resp = _create(model=GM_MODEL, max_tokens=16,
                   messages=[{"role": "user", "content": "Ответь одним словом: жив"}])
    return "".join(b.text for b in resp.content if b.type == "text").strip()

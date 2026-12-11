"""Тестовая админка: сбросы для отладки. Доступ: dev-режим или ADMIN_TG_IDS."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, City, Seeker, Run, Turn
from ..auth import get_player
from ..config import ADMIN_TG_IDS, ALLOW_DEV_AUTH

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _require_admin(player) -> None:
    if ALLOW_DEV_AUTH or int(player["id"]) in ADMIN_TG_IDS:
        return
    raise HTTPException(403, "Не для смертных")


def _user(db: Session, player) -> User:
    user = db.query(User).filter(User.tg_id == player["id"]).first()
    if not user:
        raise HTTPException(404, "Сначала зайди в игру")
    return user


@router.get("/check")
def check(player=Depends(get_player)):
    return {"admin": ALLOW_DEV_AUTH or int(player["id"]) in ADMIN_TG_IDS}


@router.post("/reset_cooldown")
def reset_cooldown(player=Depends(get_player), db: Session = Depends(get_db)):
    _require_admin(player)
    user = _user(db, player)
    user.run_stamps = []
    db.commit()
    return {"ok": True}


@router.post("/reset_prologue")
def reset_prologue(player=Depends(get_player), db: Session = Depends(get_db)):
    """Полный повтор пролога: сцены + туториал. Возвращает руины и таверну-развалину."""
    _require_admin(player)
    user = _user(db, player)
    city = db.query(City).filter(City.user_id == user.id).first()
    if city:
        flags = dict(city.flags or {})
        flags.pop("prologue_done", None)
        flags.pop("ruins_cleared", None)
        city.flags = flags
        # таверна снова руина, чтобы туториал прошёлся целиком
        city.buildings = {**(city.buildings or {}), "tavern": 0}
        db.commit()
    return {"ok": True}


@router.post("/reset_account")
def reset_account(player=Depends(get_player), db: Session = Depends(get_db)):
    """Полный сброс: город, искатели, забеги, кулдауны. Для чистого прогона онбординга."""
    _require_admin(player)
    user = _user(db, player)
    run_ids = [r.id for r in db.query(Run.id).filter(Run.user_id == user.id).all()]
    if run_ids:
        db.query(Turn).filter(Turn.run_id.in_(run_ids)).delete(synchronize_session=False)
        db.query(Run).filter(Run.id.in_(run_ids)).delete(synchronize_session=False)
    db.query(Seeker).filter(Seeker.user_id == user.id).delete(synchronize_session=False)
    db.query(City).filter(City.user_id == user.id).delete(synchronize_session=False)
    user.run_stamps = []
    user.total_runs = 0
    user.deepest_level = 1
    user.best_gold = 0
    db.commit()
    return {"ok": True}


@router.post("/grant_artifact")
def grant_artifact(player=Depends(get_player), db: Session = Depends(get_db)):
    """Тест: каждому свободному искателю — случайный артефакт, которого у него ещё нет."""
    import secrets
    from ..game.artifacts import ARTIFACTS, STONE_HEART_HP
    _require_admin(player)
    user = _user(db, player)
    given = []
    for s in db.query(Seeker).filter(Seeker.user_id == user.id, Seeker.status == "idle").all():
        inv = list(s.inventory or [])
        pool = [a for a in ARTIFACTS.values() if a["name"] not in inv]
        if not pool:
            continue
        a = pool[secrets.randbelow(len(pool))]
        s.inventory = inv + [a["name"]]
        if a["name"] == ARTIFACTS["stone_heart"]["name"]:
            s.max_hp = int(s.max_hp or 0) + STONE_HEART_HP
        given.append(f"{s.name}: {a['name']}")
    db.commit()
    return {"ok": True, "given": given}

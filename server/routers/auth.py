"""Вход вне Telegram: гостевой аккаунт и привязка Google.

POST /api/auth/guest   → новый гостевой аккаунт, {"token"}. Клиент хранит токен у себя.
POST /api/auth/google  → {"id_token"} от Google Sign-In:
    * этот Google уже привязан к аккаунту → токен того аккаунта (вход на новом устройстве);
    * не привязан, и запрос пришёл от игрока → привязать к нему;
    * не привязан, игрока нет → создать новый аккаунт с этим Google.
GET  /api/auth/account → вид входа и привязан ли Google (для экрана настроек).
"""
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import get_player, issue_token, new_guest_id
from ..config import GOOGLE_CLIENT_IDS, GUESTS_PER_IP_HOUR
from ..db import get_db
from ..models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])

GUEST_NAME = "Странник"

# гостевые аккаунты с одного IP за последний час (в памяти процесса — для одного сервера хватает)
_guest_stamps: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else "") or (request.client.host if request.client else "?")


def _guest_rate_ok(ip: str) -> bool:
    now = time.time()
    q = _guest_stamps[ip]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= GUESTS_PER_IP_HOUR:
        return False
    q.append(now)
    return True


def _create_user(db: Session, **fields) -> User:
    for _ in range(3):  # коллизия случайного ID почти невозможна, но не роняем вход
        user = User(tg_id=new_guest_id(), first_name=GUEST_NAME, **fields)
        db.add(user)
        try:
            db.commit()
            db.refresh(user)
            return user
        except IntegrityError:
            db.rollback()
    raise HTTPException(500, "Не удалось создать аккаунт, попробуй ещё раз")


@router.post("/guest")
def guest(request: Request, db: Session = Depends(get_db)):
    issue_token(1)  # 503, если AUTH_SECRET не задан — до создания аккаунта
    if not _guest_rate_ok(_client_ip(request)):
        raise HTTPException(429, "Слишком много новых аккаунтов с этого адреса. Попробуй через час.")
    user = _create_user(db)
    return {"token": issue_token(user.tg_id)}


class GoogleIn(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096)


def verify_google(id_token: str) -> dict:
    """Проверить ID-токен Google (подпись, срок, издатель, наш client id). Вернуть claims."""
    if not GOOGLE_CLIENT_IDS:
        raise HTTPException(503, "Вход через Google не настроен: задай GOOGLE_CLIENT_IDS")
    try:
        from google.oauth2 import id_token as g_id_token
        from google.auth.transport import requests as g_requests
    except ImportError:
        raise HTTPException(503, "На сервере не установлен google-auth")
    try:
        claims = g_id_token.verify_oauth2_token(id_token, g_requests.Request())
    except ValueError:
        raise HTTPException(401, "Google не подтвердил вход")
    if claims.get("aud") not in GOOGLE_CLIENT_IDS:
        raise HTTPException(401, "Токен Google выписан не для этой игры")
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(401, "Неверный издатель токена Google")
    return claims


def _optional_player(x_telegram_init_data: str = Header(default=""),
                     authorization: str = Header(default="")):
    """Игрок, если запрос пришёл с входом; иначе None (вход Google с чистого устройства)."""
    if not x_telegram_init_data and not authorization:
        return None
    return get_player(x_telegram_init_data=x_telegram_init_data, authorization=authorization)


@router.post("/google")
def google(body: GoogleIn, player=Depends(_optional_player), db: Session = Depends(get_db)):
    sub = str(verify_google(body.id_token)["sub"])
    owner = db.query(User).filter(User.google_sub == sub).first()
    if owner:
        switched = not player or int(player["id"]) != int(owner.tg_id)
        return {"token": issue_token(owner.tg_id), "switched": switched, "linked": True}
    if player:
        user = db.query(User).filter(User.tg_id == player["id"]).first()
        if not user:
            user = User(tg_id=player["id"], username=player.get("username"),
                        first_name=player.get("first_name") or GUEST_NAME)
            db.add(user)
        elif user.google_sub and user.google_sub != sub:
            raise HTTPException(409, "К этому аккаунту уже привязан другой Google")
        user.google_sub = sub
        try:
            db.commit()
        except IntegrityError:  # параллельная привязка того же Google
            db.rollback()
            raise HTTPException(409, "Этот Google только что привязан к другому аккаунту")
        return {"token": issue_token(user.tg_id), "switched": False, "linked": True}
    user = _create_user(db, google_sub=sub)
    return {"token": issue_token(user.tg_id), "switched": True, "linked": True}


@router.get("/account")
def account(player=Depends(get_player), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.tg_id == player["id"]).first()
    return {"kind": player["kind"], "player_id": player["id"],
            "google_linked": bool(user and user.google_sub),
            "google_available": bool(GOOGLE_CLIENT_IDS)}

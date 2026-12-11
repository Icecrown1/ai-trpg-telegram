from datetime import datetime, date
from sqlalchemy import (
    Column, Integer, BigInteger, String, Text, Boolean, DateTime, Date,
    ForeignKey, JSON,
)
from sqlalchemy.orm import relationship
from .db import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    # ID игрока: > 0 — Telegram ID, < 0 — аккаунт вне Telegram (гость), см. server/auth.py
    tg_id = Column(BigInteger, unique=True, index=True, nullable=False)
    # привязанный аккаунт Google (claim "sub"): вход тем же аккаунтом на другом устройстве
    google_sub = Column(String(64), unique=True, index=True, nullable=True)
    username = Column(String(128))
    first_name = Column(String(128))
    created_at = Column(DateTime, default=datetime.utcnow)

    # daily free-tier turn counter
    turns_today = Column(Integer, default=0)
    turns_date = Column(Date, default=date.today)

    # meta-progression between runs
    total_runs = Column(Integer, default=0)
    run_stamps = Column(JSON, nullable=False, default=list)  # timestamps последних стартов забегов
    deepest_level = Column(Integer, default=0)
    best_gold = Column(Integer, default=0)

    runs = relationship("Run", back_populates="user")


class City(Base):
    """Вечный мета-слой игрока: город-замок. Переживает смерти искателей."""
    __tablename__ = "cities"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    buildings = Column(JSON, nullable=False, default=dict)  # {"tavern": 1, "forge": 0, ...}
    resources = Column(JSON, nullable=False, default=dict)  # {"wood": 12, "iron": 3}
    gold = Column(Integer, default=0)
    # нанятые соратники, ждущие в таверне: [{name, cls, hp, max_hp, loyalty}]
    companions = Column(JSON, nullable=False, default=list)
    # сюжетные флаги города: {"dwarf_saved": true, "barman_dead": true}
    flags = Column(JSON, nullable=False, default=dict)
    # королевский сундук: снятое с искателей снаряжение и вещи [{kind: gear|item, ...}]
    chest = Column(JSON, nullable=True, default=list)


class Seeker(Base):
    """Персистентный искатель приключений: живёт между забегами, умирает навсегда."""
    __tablename__ = "seekers"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    name = Column(String(32), nullable=False)
    race = Column(String(16), nullable=False)
    cls = Column(String(16), nullable=False)
    level = Column(Integer, default=1)
    xp = Column(Integer, default=0)
    stats = Column(JSON, nullable=False, default=dict)
    max_hp = Column(Integer, default=8)
    runs_survived = Column(Integer, default=0)
    status = Column(String(12), default="idle")  # idle | in_run | dead
    equipment = Column(JSON, nullable=False, default=dict)  # {"weapon": {...}, "armor": {...}, "pack": {...}}
    inventory = Column(JSON, nullable=False, default=list)  # найденное в забегах: верёвки, ключи, зелья
    gear_bag = Column(JSON, nullable=True, default=list)  # запасное снаряжение: вещи-словари из gear.py
    talents = Column(JSON, nullable=False, default=list)
    stat_points = Column(Integer, default=0)
    talent_points = Column(Integer, default=0)


class Run(Base):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    status = Column(String(16), default="active")  # active | dead | won | abandoned | extracted
    seeker_id = Column(Integer, ForeignKey("seekers.id"), index=True)
    dungeon = Column(String(32), default="kar_mord")
    death_cause = Column(Text)

    # character + world state — backend is the source of truth
    state = Column(JSON, nullable=False, default=dict)

    # rolling summary of older events (AI Dungeon model)
    summary = Column(Text, default="")
    turn_count = Column(Integer, default=0)

    user = relationship("User", back_populates="runs")
    turns = relationship("Turn", back_populates="run", order_by="Turn.id")


class Turn(Base):
    __tablename__ = "turns"

    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("runs.id"), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    player_input = Column(Text, nullable=False)
    narration = Column(Text, nullable=False)
    rolls = Column(JSON, default=list)          # dice results shown to the player
    suggested_actions = Column(JSON, default=list)
    state_delta = Column(JSON, default=dict)
    scene_art = Column(String(32))  # метка ASCII-арта для клиента
    summarized = Column(Boolean, default=False)  # already folded into run.summary

    run = relationship("Run", back_populates="turns")

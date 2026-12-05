"""Postgres: модели (SQLAlchemy 2.0) + тонкий Store + инициализация.

Схема:
  groups       — паблики ВК (candidate/verified/alive_readonly/dead/no_access/skipped)
  posts        — найденные посты с ключевиками (new/analyzed/approved/rejected)
  keywords     — kind: group|include|exclude
  templates    — шаблоны сообщений (kind=ad)
  posting_log  — журнал публикаций
  ai_cache     — кэш ответов DeepSeek (экономия денег)
  ai_usage     — расход токенов/денег
  kv           — настройки рантайма
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, Float, Index, Integer, String, Text, UniqueConstraint, func, select,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import settings

log = logging.getLogger("db")

ts = lambda: int(time.time())


class Base(DeclarativeBase):
    pass


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    screen_name: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    members: Mapped[int] = mapped_column(Integer, default=0)
    city: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(50), default="candidate", index=True)
    source_keyword: Mapped[str | None] = mapped_column(String(255))
    alive: Mapped[str] = mapped_column(String(20), default="unknown")
    last_post_date: Mapped[int] = mapped_column(BigInteger, default=0)
    posts_3d: Mapped[int] = mapped_column(Integer, default=0)
    is_admin: Mapped[int] = mapped_column(Integer, default=0)
    can_post: Mapped[int] = mapped_column(Integer, default=0)
    admin_level: Mapped[int | None] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    joined: Mapped[int] = mapped_column(Integer, default=0)
    posted_at: Mapped[int] = mapped_column(BigInteger, default=0)
    note: Mapped[str | None] = mapped_column(Text)
    discovered_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))
    updated_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class Post(Base):
    __tablename__ = "posts"
    __table_args__ = (Index("idx_posts_status_date", "status", "date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    group_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    date: Mapped[int] = mapped_column(BigInteger, index=True)
    text: Mapped[str | None] = mapped_column(Text)
    author_id: Mapped[int | None] = mapped_column(BigInteger)
    likes: Mapped[int] = mapped_column(Integer, default=0)
    comments: Mapped[int] = mapped_column(Integer, default=0)
    reposts: Mapped[int] = mapped_column(Integer, default=0)
    marked_as_ads: Mapped[int] = mapped_column(Integer, default=0)
    post_type: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="new")
    category: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[float | None] = mapped_column(Float)
    ai_note: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="wall")
    discovered_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))
    updated_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class Keyword(Base):
    __tablename__ = "keywords"
    __table_args__ = (UniqueConstraint("kind", "text", name="uq_keyword_kind_text"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class Template(Base):
    __tablename__ = "templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20), default="ad")
    text: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class PostingLog(Base):
    __tablename__ = "posting_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(50))
    target_key: Mapped[str] = mapped_column(String(255))
    group_id: Mapped[int | None] = mapped_column(BigInteger)
    template_id: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text)
    ext_post_id: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class AiCache(Base):
    __tablename__ = "ai_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class AiUsage(Base):
    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model: Mapped[str | None] = mapped_column(String(50))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[int] = mapped_column(Integer, server_default=func.extract("epoch", func.now()))


class KV(Base):
    __tablename__ = "kv"

    k: Mapped[str] = mapped_column(String(100), primary_key=True)
    v: Mapped[str] = mapped_column(Text)


DEFAULT_GROUP_KEYWORDS = [
    "хакасия", "тува", "подработка", "халтура", "разнорабочий", "смена", "смены",
    "работа", "рабочие", "вакансии", "вахта", "стройка", "абакан", "черногорск",
    "саяногорск", "минусинск", "кызыл", "шарыпово", "горно-алтайск", "услуги",
    "дачные работы", "уборка", "грузчик", "срочно", "переезд", "грузоперевозки",
]

DEFAULT_INCLUDE_KEYWORDS = [
    "ищу работу", "ищу подработку", "ищу подработка", "ищу вахту", "нужна работа",
    "требуется", "требуются", "нужен", "нужна", "нужны", "ищем", "ищем человек",
    "ищем рабочих", "подработка", "разнорабочий", "грузчик", "комплектовщик",
    "дворник", "уборщица", "уборка", "вакансия", "вакансии", "смена", "смены",
    "выезд", "выеду", "готов выйти", "зарплата", "оплата дня", "оплата сразу",
    "сдельно", "резюме", "ищет исполнителя", "ищу исполнителя", "срочно",
    "бригада", "бригадир", "мастер", "стройка", "строители", "отделка",
    "ремонт квартир", "помощь по дому", "дачные работы", "прораб", "монтажник",
    "электрик", "сантехник", "маляр", "штукатур", "звоните", "тел.", "+7",
    "кто чем занимается", "своими руками", "переезд", "грузоперевозки",
]

DEFAULT_EXCLUDE_KEYWORDS = [
    "розыгрыш", "подпишись", "подписаться", "казино", "ставки на спорт",
    "букмекер", "криптовалюта", "инвестиции", "сетевой маркетинг",
    "финансовая пирамида", "курсы за деньги", "обучение профессиям",
]

DEFAULT_TEMPLATES = [
    "Актуальные вакансии и подработка теперь в чат-боте MAX — ищи работу рядом без лишних вопросов. Публикация объявлений бесплатно. Переходи и пользуйся: {link}",
    "Ищешь работу или подработку? Заходи в чат-бот MAX: {link} — объявления публикуются бесплатно, всё просто и быстро.",
    "Размещение вакансий и поиск работы в одном чат-боте MAX — бесплатно, без комиссий. {link}",
]

_engine = None
_Session: sessionmaker | None = None


def engine():
    global _engine
    if _engine is None:
        _engine = __import__("sqlalchemy").create_engine(
            settings.database_url, pool_pre_ping=True, future=True)
    return _engine


def session_factory() -> sessionmaker:
    global _Session
    if _Session is None:
        _Session = sessionmaker(bind=engine(), expire_on_commit=False, future=True)
    return _Session


def init_db(seed: bool = True) -> None:
    """Создаёт таблицы и первичные данные (ключевики, шаблоны). Идемпотентно."""
    Base.metadata.create_all(engine())
    if not seed:
        return
    with session_factory()() as s:
        existing = {r[0] for r in s.execute(select(Keyword.text)).all()}
        for kind, words in (
            ("group", DEFAULT_GROUP_KEYWORDS),
            ("include", DEFAULT_INCLUDE_KEYWORDS),
            ("exclude", DEFAULT_EXCLUDE_KEYWORDS),
        ):
            for w in words:
                w = w.lower()
                if w in existing:
                    continue
                s.add(Keyword(kind=kind, text=w, active=True))
                existing.add(w)
        have_t = s.scalar(select(func.count()).select_from(Template))
        if not have_t:
            for t in DEFAULT_TEMPLATES:
                s.add(Template(kind="ad", text=t, active=True))
        s.commit()


class Store:
    """Обёртка над Session: все обращения к БД — через неё."""

    def __init__(self, session: Session | None = None):
        self.session = session or session_factory()()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.session.close()

    def commit(self):
        self.session.commit()

    def rollback(self):
        self.session.rollback()

    # ---------------- groups ----------------
    def upsert_group(self, gid: int, **fields) -> None:
        fields = {k: v for k, v in fields.items() if v is not None}
        if not fields:
            return
        stmt = pg_insert(Group).values(id=gid, **fields)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Group.id],
            set_={k: getattr(stmt.excluded, k) for k in fields},
        )
        self.session.execute(stmt)

    def get_group(self, gid: int) -> Group | None:
        return self.session.get(Group, gid)

    def group_by_screen(self, screen_name: str) -> Group | None:
        return self.session.scalar(
            select(Group).where(Group.screen_name == screen_name.lower()))

    def groups_by_status(self, statuses, limit: int | None = None) -> list[Group]:
        if isinstance(statuses, str):
            statuses = [statuses]
        q = select(Group).where(Group.status.in_(statuses))
        q = q.order_by(Group.priority.desc(), Group.members.desc())
        if limit:
            q = q.limit(limit)
        return list(self.session.scalars(q))

    def group_counts(self) -> dict:
        rows = self.session.execute(
            select(Group.status, func.count()).group_by(Group.status)).all()
        return {r[0]: r[1] for r in rows}

    def set_group(self, gid: int, **fields) -> None:
        fields = {k: v for k, v in fields.items() if v is not None}
        if not fields:
            return
        g = self.get_group(gid)
        if not g:
            return
        for k, v in fields.items():
            setattr(g, k, v)
        g.updated_at = ts()

    def bump_priority(self, gid: int, n: int = 1) -> None:
        g = self.get_group(gid)
        if g:
            g.priority = (g.priority or 0) + n
            g.updated_at = ts()

    # ---------------- posts ----------------
    def save_post(self, p: dict) -> bool:
        stmt = pg_insert(Post).values(
            id=p["id"], owner_id=p["owner_id"], group_id=p.get("group_id"),
            date=p["date"], text=p.get("text"), author_id=p.get("author_id", 0),
            likes=p.get("likes", 0), comments=p.get("comments", 0),
            reposts=p.get("reposts", 0), marked_as_ads=int(bool(p.get("marked_as_ads"))),
            post_type=p.get("post_type"), source="wall",
        ).on_conflict_do_nothing(index_elements=[Post.owner_id, Post.id])
        res = self.session.execute(stmt)
        return (res.rowcount or 0) > 0

    def set_post_result(self, owner_id: int, post_id: int, *, category=None,
                        confidence=None, status=None, note=None) -> None:
        post = self.session.get(Post, (post_id, owner_id))
        if not post:
            return
        if category is not None:
            post.category = category
        if confidence is not None:
            post.confidence = confidence
        if status is not None:
            post.status = status
        if note is not None:
            post.ai_note = note
        post.updated_at = ts()

    def posts(self, statuses=None, limit: int = 50, since: int = 0) -> list[Post]:
        q = select(Post)
        if statuses:
            if isinstance(statuses, str):
                statuses = [statuses]
            q = q.where(Post.status.in_(statuses))
        if since:
            q = q.where(Post.date >= since)
        q = q.order_by(Post.confidence.desc().nullslast(), Post.date.desc()).limit(limit)
        return list(self.session.scalars(q))

    def post_counts(self) -> dict:
        rows = self.session.execute(
            select(Post.status, func.count()).group_by(Post.status)).all()
        return {r[0]: r[1] for r in rows}

    def posts_total(self) -> int:
        return self.session.scalar(select(func.count()).select_from(Post)) or 0

    # ---------------- keywords ----------------
    def keywords(self, kind: str | None = None, active: bool = True) -> list[Keyword]:
        q = select(Keyword)
        if kind:
            q = q.where(Keyword.kind == kind)
        if active:
            q = q.where(Keyword.active.is_(True))
        return list(self.session.scalars(q.order_by(Keyword.id)))

    def add_keyword(self, text: str, kind: str = "include") -> None:
        self.session.merge(Keyword(kind=kind, text=text.strip().lower(), active=True))

    def del_keyword(self, kid: int) -> None:
        kw = self.session.get(Keyword, kid)
        if kw:
            self.session.delete(kw)

    # ---------------- templates ----------------
    def templates(self, kind: str = "ad", active: bool = True) -> list[Template]:
        q = select(Template).where(Template.kind == kind)
        if active:
            q = q.where(Template.active.is_(True))
        return list(self.session.scalars(q.order_by(Template.uses, Template.id)))

    def add_template(self, text: str, kind: str = "ad") -> None:
        self.session.add(Template(kind=kind, text=text, active=True))

    def del_template(self, tid: int) -> None:
        t = self.session.get(Template, tid)
        if t:
            self.session.delete(t)

    def bump_template_uses(self, tid: int) -> None:
        t = self.session.get(Template, tid)
        if t:
            t.uses = (t.uses or 0) + 1

    # ---------------- posting_log ----------------
    def log_posting(self, *, channel, target_key, group_id=None, template_id=None,
                    text=None, status, error=None, ext_post_id=None) -> None:
        self.session.add(PostingLog(
            channel=channel, target_key=str(target_key), group_id=group_id,
            template_id=template_id, text=text, status=status, error=error,
            ext_post_id=str(ext_post_id) if ext_post_id is not None else None))

    def postings(self, limit: int = 50) -> list[PostingLog]:
        return list(self.session.scalars(
            select(PostingLog).order_by(PostingLog.id.desc()).limit(limit)))

    def log_posting_counts(self, since: int = 0) -> dict:
        q = (select(PostingLog.status, func.count())
             .where(PostingLog.created_at >= since)
             .group_by(PostingLog.status))
        return {r[0]: r[1] for r in self.session.execute(q).all()}

    # ---------------- ai cache / usage ----------------
    @staticmethod
    def cache_key(text: str) -> str:
        import hashlib
        return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()

    def cache_get(self, key: str, max_age_days: int = 30):
        row = self.session.get(AiCache, key)
        if not row:
            return None
        if ts() - (row.created_at or 0) > max_age_days * 86400:
            return None
        try:
            return json.loads(row.json)
        except Exception:
            return None

    def cache_put(self, key: str, obj: dict) -> None:
        self.session.merge(AiCache(key=key, json=json.dumps(obj, ensure_ascii=False)))

    def log_ai(self, model: str, prompt_tokens: int, completion_tokens: int, cost: float) -> None:
        self.session.add(AiUsage(model=model, prompt_tokens=prompt_tokens,
                                 completion_tokens=completion_tokens, cost=cost))

    def ai_usage_summary(self) -> dict:
        row = self.session.execute(
            select(func.count(AiUsage.id),
                   func.coalesce(func.sum(AiUsage.prompt_tokens), 0),
                   func.coalesce(func.sum(AiUsage.completion_tokens), 0),
                   func.coalesce(func.sum(AiUsage.cost), 0.0)).select_from(AiUsage)
        ).one()
        return {"n": row[0], "pt": row[1], "ct": row[2], "cost": round(row[3], 4)}

    # ---------------- kv ----------------
    def get_kv(self, key: str, default=None):
        row = self.session.get(KV, key)
        return row.v if row else default

    def get_kv_int(self, key: str, default: int = 0) -> int:
        try:
            return int(self.get_kv(key, default))
        except (TypeError, ValueError):
            return default

    def set_kv(self, key: str, value) -> None:
        row = self.session.get(KV, key)
        if row:
            row.v = str(value)
        else:
            self.session.add(KV(k=key, v=str(value)))
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

TOKEN_TTL = 7 * 24 * 3600
API = "/api"


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return salt, digest


def verify_password(password: str, salt: str, digest: str) -> bool:
    _, candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, digest)


def sign_token(user_id: int, secret: str) -> str:
    expires = int(time.time()) + TOKEN_TTL
    body = f"{user_id}.{expires}"
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def verify_token(token: str, secret: str) -> int | None:
    try:
        user_id, expires, signature = token.split(".", 2)
    except ValueError:
        return None
    body = f"{user_id}.{expires}"
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    if int(expires) < int(time.time()):
        return None
    return int(user_id)


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  email TEXT DEFAULT '',
  password_salt TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  author_id INTEGER NOT NULL,
  category_id INTEGER DEFAULT 0,
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  tags TEXT DEFAULT '',
  pinned INTEGER DEFAULT 0,
  featured INTEGER DEFAULT 0,
  locked INTEGER DEFAULT 0,
  deleted INTEGER DEFAULT 0,
  likes INTEGER DEFAULT 0,
  views INTEGER DEFAULT 0,
  accepted_reply_id INTEGER DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS replies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_id INTEGER NOT NULL,
  author_id INTEGER NOT NULL,
  content TEXT NOT NULL,
  deleted INTEGER DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS likes (
  user_id INTEGER NOT NULL,
  post_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (user_id, post_id)
);
CREATE TABLE IF NOT EXISTS favorites (
  user_id INTEGER NOT NULL,
  post_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (user_id, post_id)
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  actor_id INTEGER DEFAULT 0,
  kind TEXT NOT NULL,
  post_id INTEGER DEFAULT 0,
  reply_id INTEGER DEFAULT 0,
  content TEXT DEFAULT '',
  read INTEGER DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_posts_category ON posts(category_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_posts_author ON posts(author_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_replies_post ON replies(post_id, id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, read, id DESC);
"""


class RegisterBody(BaseModel):
    username: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_\-\u4e00-\u9fff]+$")
    password: str = Field(min_length=6, max_length=128)
    email: str = ""


class LoginBody(BaseModel):
    username: str
    password: str


class PostBody(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    content: str = Field(min_length=1, max_length=50000)
    category_id: int | str = 0
    category_slug: str = ""
    tags: list[str] = Field(default_factory=list)


class ReplyBody(BaseModel):
    content: str = Field(min_length=1, max_length=10000)


class ModerateBody(BaseModel):
    action: str


def create_app(db_path: str | None = None, secret: str | None = None) -> FastAPI:
    db_file = db_path or os.getenv("COMMUNITY_DB", "community.db")
    signing_secret = secret or os.getenv("COMMUNITY_SECRET", "change-me-in-production-community-kit")
    app = FastAPI(title="HaoYuan Community Kit")
    app.add_middleware(GZipMiddleware, minimum_size=500)
    app.state.db_path = db_file
    app.state.secret = signing_secret

    app.add_exception_handler(
        ApiError,
        lambda _request, exc: JSONResponse(
            {"code": exc.status, "data": None, "message": exc.message}, status_code=exc.status
        ),
    )

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            {"code": 422, "data": None, "message": "validation error", "errors": exc.errors()},
            status_code=422,
        )

    @contextmanager
    def db():
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_db() -> None:
        with db() as conn:
            conn.executescript(SCHEMA)
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
                salt, digest = hash_password("admin123")
                conn.execute(
                    "INSERT INTO users(username,email,password_salt,password_hash,role,created_at)"
                    " VALUES(?,?,?,?,?,?)",
                    ("admin", "admin@example.com", salt, digest, "admin", now()),
                )
                for slug, name in [
                    ("general", "综合讨论"), ("help", "求助问答"), ("showcase", "作品展示"),
                    ("feedback", "产品反馈"), ("dev", "开发技术"), ("announce", "官方公告"),
                ]:
                    conn.execute("INSERT OR IGNORE INTO categories(slug,name) VALUES(?,?)", (slug, name))
                conn.execute(
                    "INSERT INTO posts(author_id,title,content,category_id,tags,created_at,updated_at)"
                    " VALUES(1,?,?,1,?,?,?)",
                    ("欢迎来到豪源社区", "这是一个可运行的完整社区模板：支持账号、发帖、回复、收藏、通知、采纳与审核。", "公告,模板", now(), now()),
                )

    init_db()

    def public_user(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {"id": row["id"], "username": row["username"], "role": row["role"], "created_at": row["created_at"]}

    def current_user(authorization: str = Header(default="")) -> dict[str, Any]:
        token = authorization.removeprefix("Bearer ").strip() if authorization.startswith("Bearer ") else ""
        user_id = verify_token(token, signing_secret) if token else None
        if not user_id:
            raise ApiError(401, "login required")
        with db() as conn:
            row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise ApiError(401, "invalid user")
        return dict(row)

    def optional_user(authorization: str = Header(default="")) -> dict[str, Any] | None:
        if not authorization:
            return None
        try:
            return current_user(authorization)
        except ApiError:
            return None

    def post_row(conn: sqlite3.Connection, post_id: int) -> dict[str, Any]:
        row = conn.execute(
            "SELECT p.*, u.username AS author_name, c.name AS category_name FROM posts p"
            " LEFT JOIN users u ON u.id=p.author_id LEFT JOIN categories c ON c.id=p.category_id"
            " WHERE p.id=? AND p.deleted=0",
            (post_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "post not found")
        data = dict(row)
        data["tags"] = [item for item in str(data.get("tags") or "").split(",") if item]
        data["reply_count"] = conn.execute(
            "SELECT COUNT(*) FROM replies WHERE post_id=? AND deleted=0", (post_id,)
        ).fetchone()[0]
        data["favorite_count"] = conn.execute(
            "SELECT COUNT(*) FROM favorites WHERE post_id=?", (post_id,)
        ).fetchone()[0]
        return data

    def notify(conn: sqlite3.Connection, user_id: int, actor_id: int, kind: str, post_id: int = 0, reply_id: int = 0, content: str = "") -> None:
        if not user_id or user_id == actor_id:
            return
        conn.execute(
            "INSERT INTO notifications(user_id,actor_id,kind,post_id,reply_id,content,created_at) VALUES(?,?,?,?,?,?,?)",
            (user_id, actor_id, kind, post_id, reply_id, content[:300], now()),
        )

    @app.get(API + "/health")
    def health():
        return {"code": 200, "data": {"status": "ok", "service": "community-kit"}, "message": "ok"}

    @app.post(API + "/auth/register")
    def register(body: RegisterBody):
        salt, digest = hash_password(body.password)
        try:
            with db() as conn:
                cur = conn.execute(
                    "INSERT INTO users(username,email,password_salt,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                    (body.username, body.email, salt, digest, "user", now()),
                )
                user_id = cur.lastrowid
        except sqlite3.IntegrityError:
            raise ApiError(409, "username already exists")
        token = sign_token(int(user_id), signing_secret)
        return {"code": 200, "data": {"token": token, "user": {"id": user_id, "username": body.username, "role": "user"}}, "message": "registered"}

    @app.post(API + "/auth/login")
    def login(body: LoginBody):
        with db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (body.username,)).fetchone()
        if row is None or not verify_password(body.password, row["password_salt"], row["password_hash"]):
            raise ApiError(401, "invalid username or password")
        token = sign_token(int(row["id"]), signing_secret)
        return {"code": 200, "data": {"token": token, "user": public_user(row)}, "message": "ok"}

    @app.get(API + "/auth/me")
    def me(user: dict[str, Any] = Depends(current_user)):
        return {"code": 200, "data": public_user(user), "message": "ok"}

    @app.get(API + "/meta")
    def meta():
        with db() as conn:
            categories = [dict(row) for row in conn.execute("SELECT * FROM categories ORDER BY id")]
            stats = {
                "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                "posts": conn.execute("SELECT COUNT(*) FROM posts WHERE deleted=0").fetchone()[0],
                "replies": conn.execute("SELECT COUNT(*) FROM replies WHERE deleted=0").fetchone()[0],
                "likes": conn.execute("SELECT COUNT(*) FROM likes").fetchone()[0],
            }
            tags: dict[str, int] = {}
            for row in conn.execute("SELECT tags FROM posts WHERE deleted=0"):
                for tag in str(row["tags"] or "").split(","):
                    if tag:
                        tags[tag] = tags.get(tag, 0) + 1
        return {"code": 200, "data": {"categories": categories, "stats": stats, "hot_tags": sorted(tags.items(), key=lambda kv: -kv[1])[:12]}, "message": "ok"}

    @app.get(API + "/posts")
    def list_posts(
        q: str = "",
        category: str = "",
        tag: str = "",
        sort: str = "latest",
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ):
        clauses = ["p.deleted=0"]
        params: list[Any] = []
        if q.strip():
            clauses.append("(p.title LIKE ? OR p.content LIKE ? OR p.tags LIKE ?)")
            like = f"%{q.strip()}%"
            params += [like, like, like]
        if category.strip():
            if category.isdigit():
                clauses.append("p.category_id=?")
                params.append(int(category))
            else:
                clauses.append("c.slug=?")
                params.append(category.strip())
        if tag.strip():
            clauses.append("(',' || p.tags || ',') LIKE ?")
            params.append(f"%,{tag.strip()},%")
        order = {
            "likes": "p.pinned DESC, p.likes DESC, p.id DESC",
            "replies": "p.pinned DESC, reply_count DESC, p.id DESC",
            "hot": "p.pinned DESC, (p.likes * 2 + reply_count * 3 + p.views) DESC, p.id DESC",
        }.get(sort, "p.pinned DESC, p.featured DESC, p.id DESC")
        where = " AND ".join(clauses)
        with db() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM posts p LEFT JOIN categories c ON c.id=p.category_id WHERE {where}", params
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT p.*, u.username AS author_name, c.name AS category_name,"
                " (SELECT COUNT(*) FROM replies r WHERE r.post_id=p.id AND r.deleted=0) AS reply_count"
                f" FROM posts p LEFT JOIN users u ON u.id=p.author_id LEFT JOIN categories c ON c.id=p.category_id"
                f" WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                [*params, page_size, (page - 1) * page_size],
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["tags"] = [tag for tag in str(item.get("tags") or "").split(",") if tag]
            items.append(item)
        return {"code": 200, "data": {"items": items, "total": total, "page": page, "page_size": page_size}, "message": "ok"}

    @app.get(API + "/posts/{post_id}")
    def get_post(post_id: int):
        with db() as conn:
            conn.execute("UPDATE posts SET views=views+1 WHERE id=?", (post_id,))
            data = post_row(conn, post_id)
            replies = [
                dict(row)
                for row in conn.execute(
                    "SELECT r.*, u.username AS author_name FROM replies r LEFT JOIN users u ON u.id=r.author_id"
                    " WHERE r.post_id=? AND r.deleted=0 ORDER BY r.id",
                    (post_id,),
                )
            ]
        data["replies"] = replies
        return {"code": 200, "data": data, "message": "ok"}

    def resolve_category_id(conn: sqlite3.Connection, body: PostBody, fallback: int = 0) -> int:
        raw_id = body.category_id
        if isinstance(raw_id, str):
            text = raw_id.strip()
            if text:
                if text.isdigit():
                    row = conn.execute("SELECT id FROM categories WHERE id=?", (int(text),)).fetchone()
                else:
                    row = conn.execute("SELECT id FROM categories WHERE slug=?", (text,)).fetchone()
                if row:
                    return int(row["id"])
        elif raw_id:
            row = conn.execute("SELECT id FROM categories WHERE id=?", (raw_id,)).fetchone()
            if row:
                return int(row["id"])
        slug = (body.category_slug or "").strip()
        if slug:
            row = conn.execute("SELECT id FROM categories WHERE slug=?", (slug,)).fetchone()
            if row:
                return int(row["id"])
        row = conn.execute("SELECT id FROM categories WHERE slug='general'").fetchone()
        if row:
            return int(row["id"])
        row = conn.execute("SELECT id FROM categories ORDER BY id LIMIT 1").fetchone()
        if row:
            return int(row["id"])
        return fallback

    @app.post(API + "/posts")
    def create_post(body: PostBody, user: dict[str, Any] = Depends(current_user)):
        tags = ",".join(dict.fromkeys(tag.strip() for tag in body.tags if tag.strip()))[:200]
        with db() as conn:
            category_id = resolve_category_id(conn, body)
            cur = conn.execute(
                "INSERT INTO posts(author_id,category_id,title,content,tags,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (user["id"], category_id, body.title, body.content, tags, now(), now()),
            )
            data = post_row(conn, int(cur.lastrowid))
        return {"code": 200, "data": data, "message": "created"}

    @app.patch(API + "/posts/{post_id}")
    def update_post(post_id: int, body: PostBody, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            row = conn.execute("SELECT author_id, category_id FROM posts WHERE id=? AND deleted=0", (post_id,)).fetchone()
            if row is None:
                raise ApiError(404, "post not found")
            if row["author_id"] != user["id"] and user["role"] != "admin":
                raise ApiError(403, "not allowed")
            tags = ",".join(dict.fromkeys(tag.strip() for tag in body.tags if tag.strip()))[:200]
            category_id = (
                resolve_category_id(conn, body, int(row["category_id"]))
                if (body.category_slug.strip() or body.category_id)
                else int(row["category_id"])
            )
            conn.execute(
                "UPDATE posts SET title=?, content=?, category_id=?, tags=?, updated_at=? WHERE id=?",
                (body.title, body.content, category_id, tags, now(), post_id),
            )
            data = post_row(conn, post_id)
        return {"code": 200, "data": data, "message": "updated"}

    @app.delete(API + "/posts/{post_id}")
    def delete_post(post_id: int, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            row = conn.execute("SELECT author_id FROM posts WHERE id=? AND deleted=0", (post_id,)).fetchone()
            if row is None:
                raise ApiError(404, "post not found")
            if row["author_id"] != user["id"] and user["role"] != "admin":
                raise ApiError(403, "not allowed")
            conn.execute("UPDATE posts SET deleted=1, updated_at=? WHERE id=?", (now(), post_id))
        return {"code": 200, "data": {"deleted": post_id}, "message": "deleted"}

    @app.post(API + "/posts/{post_id}/replies")
    def create_reply(post_id: int, body: ReplyBody, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            post = post_row(conn, post_id)
            if post["locked"]:
                raise ApiError(403, "post is locked")
            cur = conn.execute(
                "INSERT INTO replies(post_id,author_id,content,created_at) VALUES(?,?,?,?)",
                (post_id, user["id"], body.content, now()),
            )
            reply_id = int(cur.lastrowid)
            notify(conn, int(post["author_id"]), int(user["id"]), "reply", post_id, reply_id, body.content)
            row = conn.execute(
                "SELECT r.*, u.username AS author_name FROM replies r LEFT JOIN users u ON u.id=r.author_id WHERE r.id=?",
                (reply_id,),
            ).fetchone()
        return {"code": 200, "data": dict(row), "message": "replied"}

    @app.delete(API + "/replies/{reply_id}")
    def delete_reply(reply_id: int, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            row = conn.execute("SELECT * FROM replies WHERE id=? AND deleted=0", (reply_id,)).fetchone()
            if row is None:
                raise ApiError(404, "reply not found")
            if row["author_id"] != user["id"] and user["role"] != "admin":
                raise ApiError(403, "not allowed")
            conn.execute("UPDATE replies SET deleted=1 WHERE id=?", (reply_id,))
            conn.execute("UPDATE posts SET accepted_reply_id=0 WHERE id=? AND accepted_reply_id=?", (row["post_id"], reply_id))
        return {"code": 200, "data": {"deleted": reply_id}, "message": "deleted"}

    @app.post(API + "/posts/{post_id}/like")
    def toggle_like(post_id: int, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            post = post_row(conn, post_id)
            existing = conn.execute("SELECT 1 FROM likes WHERE user_id=? AND post_id=?", (user["id"], post_id)).fetchone()
            if existing:
                conn.execute("DELETE FROM likes WHERE user_id=? AND post_id=?", (user["id"], post_id))
                liked = False
            else:
                conn.execute("INSERT INTO likes(user_id,post_id,created_at) VALUES(?,?,?)", (user["id"], post_id, now()))
                liked = True
                notify(conn, int(post["author_id"]), int(user["id"]), "like", post_id)
            likes = conn.execute("SELECT COUNT(*) FROM likes WHERE post_id=?", (post_id,)).fetchone()[0]
            conn.execute("UPDATE posts SET likes=? WHERE id=?", (likes, post_id))
        return {"code": 200, "data": {"liked": liked, "likes": likes}, "message": "ok"}

    @app.post(API + "/posts/{post_id}/favorite")
    def toggle_favorite(post_id: int, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            post_row(conn, post_id)
            existing = conn.execute("SELECT 1 FROM favorites WHERE user_id=? AND post_id=?", (user["id"], post_id)).fetchone()
            if existing:
                conn.execute("DELETE FROM favorites WHERE user_id=? AND post_id=?", (user["id"], post_id))
                favorited = False
            else:
                conn.execute("INSERT INTO favorites(user_id,post_id,created_at) VALUES(?,?,?)", (user["id"], post_id, now()))
                favorited = True
            count = conn.execute("SELECT COUNT(*) FROM favorites WHERE post_id=?", (post_id,)).fetchone()[0]
        return {"code": 200, "data": {"favorited": favorited, "favorites": count}, "message": "ok"}

    @app.post(API + "/posts/{post_id}/accept/{reply_id}")
    def accept_reply(post_id: int, reply_id: int, user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            post = post_row(conn, post_id)
            if post["author_id"] != user["id"] and user["role"] != "admin":
                raise ApiError(403, "only the author can accept a reply")
            reply = conn.execute("SELECT * FROM replies WHERE id=? AND post_id=? AND deleted=0", (reply_id, post_id)).fetchone()
            if reply is None:
                raise ApiError(404, "reply not found")
            conn.execute("UPDATE posts SET accepted_reply_id=?, updated_at=? WHERE id=?", (reply_id, now(), post_id))
            notify(conn, int(reply["author_id"]), int(user["id"]), "accepted", post_id, reply_id)
        return {"code": 200, "data": {"accepted_reply_id": reply_id}, "message": "accepted"}

    @app.get(API + "/notifications")
    def notifications(user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            rows = conn.execute(
                "SELECT n.*, u.username AS actor_name FROM notifications n LEFT JOIN users u ON u.id=n.actor_id"
                " WHERE n.user_id=? ORDER BY n.id DESC LIMIT 100",
                (user["id"],),
            ).fetchall()
            unread = conn.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", (user["id"],)).fetchone()[0]
        return {"code": 200, "data": {"items": [dict(row) for row in rows], "unread": unread}, "message": "ok"}

    @app.post(API + "/notifications/read")
    def read_notifications(user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            conn.execute("UPDATE notifications SET read=1 WHERE user_id=?", (user["id"],))
        return {"code": 200, "data": {"unread": 0}, "message": "ok"}

    @app.get(API + "/me/favorites")
    def my_favorites(user: dict[str, Any] = Depends(current_user)):
        with db() as conn:
            rows = conn.execute(
                "SELECT p.* FROM favorites f JOIN posts p ON p.id=f.post_id WHERE f.user_id=? AND p.deleted=0 ORDER BY f.created_at DESC",
                (user["id"],),
            ).fetchall()
        return {"code": 200, "data": [dict(row) for row in rows], "message": "ok"}

    @app.get(API + "/users/{username}")
    def user_profile(username: str):
        with db() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if row is None:
                raise ApiError(404, "user not found")
            posts = conn.execute(
                "SELECT id,title,likes,created_at FROM posts WHERE author_id=? AND deleted=0 ORDER BY id DESC LIMIT 50",
                (row["id"],),
            ).fetchall()
        return {"code": 200, "data": {"user": public_user(row), "posts": [dict(item) for item in posts]}, "message": "ok"}

    @app.get(API + "/leaderboard")
    def leaderboard():
        with db() as conn:
            rows = conn.execute(
                "SELECT u.id,u.username,u.role,"
                " (SELECT COUNT(*) FROM posts p WHERE p.author_id=u.id AND p.deleted=0) AS posts,"
                " (SELECT COALESCE(SUM(p.likes),0) FROM posts p WHERE p.author_id=u.id AND p.deleted=0) AS likes"
                " FROM users u ORDER BY likes DESC, posts DESC LIMIT 20"
            ).fetchall()
        return {"code": 200, "data": [dict(row) for row in rows], "message": "ok"}

    @app.post(API + "/admin/posts/{post_id}/moderate")
    def moderate(post_id: int, body: ModerateBody, user: dict[str, Any] = Depends(current_user)):
        if user["role"] != "admin":
            raise ApiError(403, "admin required")
        action = body.action.strip().lower()
        if action not in {"pin", "unpin", "feature", "unfeature", "lock", "unlock", "delete"}:
            raise ApiError(422, "unsupported moderation action")
        with db() as conn:
            post_row(conn, post_id)
            if action == "delete":
                conn.execute("UPDATE posts SET deleted=1, updated_at=? WHERE id=?", (now(), post_id))
            else:
                column = {"pin": "pinned", "unpin": "pinned", "feature": "featured", "unfeature": "featured", "lock": "locked", "unlock": "locked"}[action]
                value = 1 if action in {"pin", "feature", "lock"} else 0
                conn.execute(f"UPDATE posts SET {column}=?, updated_at=? WHERE id=?", (value, now(), post_id))
            data = {"action": action, "post_id": post_id}
        return {"code": 200, "data": data, "message": "moderated"}

    return app


app = create_app()

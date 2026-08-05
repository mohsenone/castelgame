#!/usr/bin/env python3
"""CastelGame — browser MMORTS (no Telegram)."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

DB_PATH = os.getenv("GAME_DB", "game.db")
TOKEN_TTL = 60 * 60 * 24 * 30  # 30 days

# ---------- Catalog ----------
BUILDINGS = {
    "castle": {
        "cost": {"gold": 250, "wood": 200, "food": 150, "stone": 200},
        "prod": {},
        "name": "قلعه",
        "icon": "🏰",
    },
    "gold_mine": {
        "cost": {"gold": 100, "wood": 50, "stone": 30},
        "prod": {"gold": 10},
        "name": "معدن طلا",
        "icon": "⛏️",
    },
    "lumber_camp": {
        "cost": {"gold": 50, "wood": 100, "stone": 20},
        "prod": {"wood": 15},
        "name": "چوب‌کشی",
        "icon": "🪵",
    },
    "farm": {
        "cost": {"gold": 80, "wood": 60, "food": 40, "stone": 20},
        "prod": {"food": 20},
        "name": "مزرعه",
        "icon": "🌾",
    },
    "quarry": {
        "cost": {"gold": 80, "wood": 40, "stone": 100},
        "prod": {"stone": 12},
        "name": "سنگ‌کشی",
        "icon": "🪨",
    },
    "barracks": {
        "cost": {"gold": 200, "wood": 150, "food": 100, "stone": 100},
        "prod": {},
        "name": "لشکرگاه",
        "icon": "⛺",
    },
}

UNITS = {
    "spearman": {"gold": 20, "wood": 10, "food": 10, "atk": 5, "def": 8, "speed": 1, "name": "نیزه‌دار", "icon": "🪓"},
    "archer": {"gold": 30, "wood": 20, "food": 15, "atk": 12, "def": 4, "speed": 2, "name": "کماندار", "icon": "🏹"},
    "knight": {"gold": 80, "wood": 40, "food": 50, "atk": 25, "def": 20, "speed": 3, "name": "سواره‌نظام", "icon": "🐎"},
    "catapult": {"gold": 200, "wood": 150, "food": 80, "atk": 40, "def": 5, "speed": 1, "name": "منجنیق", "icon": "🎯"},
}

CASTLE_UPGRADE = {
    2: {"gold": 500, "wood": 400, "food": 300, "stone": 300},
    3: {"gold": 1500, "wood": 1200, "food": 800, "stone": 800},
    4: {"gold": 4000, "wood": 3000, "food": 2000, "stone": 2000},
    5: {"gold": 10000, "wood": 8000, "food": 5000, "stone": 5000},
}

# Buildable plots on the continuous map (each slot = one selectable site).
# All start empty — player spends resources to build, then can upgrade.
#
#   mountain mountain forest  forest  farm
#   mountain mine     citadel forest  farm
#   mine     mine     citadel drill   farm
#   mine     forest   citadel drill   farm
#   forest   forest   farm    farm    farm
#
TERRAIN = {
    (0, 0): "mountain",
    (1, 0): "mountain",
    (2, 0): "forest",
    (3, 0): "forest",
    (4, 0): "farm",
    (0, 1): "mountain",
    (1, 1): "mine",
    (2, 1): "citadel",
    (3, 1): "forest",
    (4, 1): "farm",
    (0, 2): "mine",
    (1, 2): "mine",
    (2, 2): "citadel",
    (3, 2): "drill",
    (4, 2): "farm",
    (0, 3): "mine",
    (1, 3): "forest",
    (2, 3): "citadel",
    (3, 3): "drill",
    (4, 3): "farm",
    (0, 4): "forest",
    (1, 4): "forest",
    (2, 4): "farm",
    (3, 4): "farm",
    (4, 4): "farm",
}

TERRAIN_META = {
    "mountain": {
        "name": "کوهستان",
        "icon": "⛰️",
        "blurb": "زمین سنگی — اینجا می‌توانی سنگ‌کشی بسازی",
        "allowed": ["quarry"],
    },
    "mine": {
        "name": "رگهٔ معدن",
        "icon": "⛏️",
        "blurb": "رگهٔ طلا — اینجا می‌توانی معدن بسازی",
        "allowed": ["gold_mine"],
    },
    "forest": {
        "name": "جنگل",
        "icon": "🌲",
        "blurb": "درختان انبوه — اینجا می‌توانی چوب‌کشی بسازی",
        "allowed": ["lumber_camp"],
    },
    "farm": {
        "name": "زمین کشاورزی",
        "icon": "🌾",
        "blurb": "خاک حاصلخیز — اینجا می‌توانی مزرعه بسازی",
        "allowed": ["farm"],
    },
    "citadel": {
        "name": "تپهٔ قلعه",
        "icon": "🏰",
        "blurb": "جای قلعه — مرکز قلمرو را اینجا بنا کن",
        "allowed": ["castle"],
    },
    "drill": {
        "name": "اردوگاه",
        "icon": "⛺",
        "blurb": "زمین نظامی — اینجا می‌توانی لشکرگاه بسازی",
        "allowed": ["barracks"],
    },
}

# Pixel-perfect pin positions on the scenic map (percent of map box)
PLOT_POS = {
    # tuned for isometric crusader map art
    (0, 0): {"left": 12, "top": 16},
    (1, 0): {"left": 24, "top": 14},
    (2, 0): {"left": 46, "top": 12},
    (3, 0): {"left": 66, "top": 15},
    (4, 0): {"left": 82, "top": 18},
    (0, 1): {"left": 14, "top": 30},
    (1, 1): {"left": 30, "top": 28},
    (2, 1): {"left": 48, "top": 30},
    (3, 1): {"left": 68, "top": 30},
    (4, 1): {"left": 84, "top": 34},
    (0, 2): {"left": 16, "top": 46},
    (1, 2): {"left": 32, "top": 48},
    (2, 2): {"left": 50, "top": 46},  # castle heart
    (3, 2): {"left": 68, "top": 48},
    (4, 2): {"left": 84, "top": 50},
    (0, 3): {"left": 14, "top": 62},
    (1, 3): {"left": 32, "top": 64},
    (2, 3): {"left": 50, "top": 62},
    (3, 3): {"left": 70, "top": 64},
    (4, 3): {"left": 86, "top": 66},
    (0, 4): {"left": 16, "top": 78},
    (1, 4): {"left": 34, "top": 80},
    (2, 4): {"left": 52, "top": 82},
    (3, 4): {"left": 70, "top": 82},
    (4, 4): {"left": 86, "top": 80},
}

# Nothing pre-built — player chooses each plot and pays to construct
STARTER: list = []

GRID_SIZE = 5


def terrain_at(x: int, y: int) -> str:
    return TERRAIN.get((x, y), "village")


def allowed_buildings(x: int, y: int) -> List[str]:
    t = terrain_at(x, y)
    return list(TERRAIN_META.get(t, {}).get("allowed", []))


def map_catalog() -> dict:
    plots = []
    for y in range(GRID_SIZE):
        for x in range(GRID_SIZE):
            t = terrain_at(x, y)
            meta = TERRAIN_META[t]
            pos = PLOT_POS.get((x, y), {"left": 50, "top": 50})
            plots.append(
                {
                    "x": x,
                    "y": y,
                    "terrain": t,
                    "terrain_name": meta["name"],
                    "terrain_icon": meta["icon"],
                    "blurb": meta["blurb"],
                    "allowed": meta["allowed"],
                    "left": pos["left"],
                    "top": pos["top"],
                }
            )
    return {
        "grid_size": GRID_SIZE,
        "plots": plots,
        "terrains": {
            k: {"name": v["name"], "icon": v["icon"], "blurb": v["blurb"], "allowed": v["allowed"]}
            for k, v in TERRAIN_META.items()
        },
    }


# ---------- DB ----------
def get_con() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    con.row_factory = sqlite3.Row
    return con


def init_db():
    con = get_con()
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            display_name TEXT,
            gold INTEGER DEFAULT 800,
            wood INTEGER DEFAULT 600,
            food INTEGER DEFAULT 500,
            stone INTEGER DEFAULT 400,
            castle_level INTEGER DEFAULT 1,
            map_x INTEGER DEFAULT 0,
            map_y INTEGER DEFAULT 0,
            last_tick INTEGER DEFAULT 0,
            created_at INTEGER DEFAULT (strftime('%s','now'))
        );
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS buildings(
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL,
            level INTEGER DEFAULT 1,
            x INTEGER NOT NULL,
            y INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id),
            UNIQUE(user_id, x, y)
        );
        CREATE TABLE IF NOT EXISTS units(
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL,
            count INTEGER DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES users(id),
            UNIQUE(user_id, type)
        );
        CREATE TABLE IF NOT EXISTS battles(
            id INTEGER PRIMARY KEY,
            attacker_id INTEGER,
            defender_id INTEGER,
            result TEXT,
            log TEXT,
            created_at INTEGER DEFAULT (strftime('%s','now'))
        );
        CREATE TABLE IF NOT EXISTS missions(
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            mission_type TEXT NOT NULL,
            status TEXT DEFAULT 'available',
            reward_gold INTEGER DEFAULT 0,
            reward_wood INTEGER DEFAULT 0,
            reward_food INTEGER DEFAULT 0,
            reward_stone INTEGER DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        """
    )
    # Migrate old Telegram schema if present
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)").fetchall()}
    if "password_hash" not in cols and "tg_id" in cols:
        # old schema — recreate users carefully not destructive: add columns
        try:
            con.execute("ALTER TABLE users ADD COLUMN username TEXT")
            con.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
            con.execute("ALTER TABLE users ADD COLUMN display_name TEXT")
            con.execute("ALTER TABLE users ADD COLUMN map_x INTEGER DEFAULT 0")
            con.execute("ALTER TABLE users ADD COLUMN map_y INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass
    con.close()


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(password, salt), stored)


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    exp = int(time.time()) + TOKEN_TTL
    con = get_con()
    con.execute("INSERT INTO sessions(token, user_id, expires_at) VALUES(?,?,?)", (token, user_id, exp))
    con.close()
    return token


def user_from_token(token: Optional[str]) -> Optional[int]:
    if not token:
        return None
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    con = get_con()
    row = con.execute(
        "SELECT user_id, expires_at FROM sessions WHERE token=?", (token,)
    ).fetchone()
    if not row:
        con.close()
        return None
    if row["expires_at"] < int(time.time()):
        con.execute("DELETE FROM sessions WHERE token=?", (token,))
        con.close()
        return None
    con.close()
    return row["user_id"]


def require_user(authorization: Optional[str] = Header(None), x_token: Optional[str] = Header(None)) -> int:
    token = authorization or x_token
    uid = user_from_token(token)
    if not uid:
        raise HTTPException(401, "Unauthorized — login required")
    return uid


# ---------- Game logic ----------
def tick_resources(user_id: int):
    con = get_con()
    u = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not u:
        con.close()
        return
    now = int(time.time())
    last = u["last_tick"] or now
    dt = max(0, now - last)
    if dt < 5:
        con.close()
        return
    builds = con.execute("SELECT type, level FROM buildings WHERE user_id=?", (user_id,)).fetchall()
    dg = dw = df = ds = 0
    hours = dt / 3600.0
    for b in builds:
        info = BUILDINGS.get(b["type"])
        if not info or not info["prod"]:
            continue
        mult = b["level"]
        dg += int(info["prod"].get("gold", 0) * mult * hours)
        dw += int(info["prod"].get("wood", 0) * mult * hours)
        df += int(info["prod"].get("food", 0) * mult * hours)
        ds += int(info["prod"].get("stone", 0) * mult * hours)
    # Offline bonus cap: max 8 hours
    # already proportional to hours; clamp resources gain if needed
    con.execute(
        """UPDATE users SET gold=gold+?, wood=wood+?, food=food+?, stone=stone+?, last_tick=?
           WHERE id=?""",
        (dg, dw, df, ds, now, user_id),
    )
    con.close()


def can_afford(res: dict, cost: dict) -> bool:
    return all(res.get(k, 0) >= v for k, v in cost.items())


def spend(con: sqlite3.Connection, user_id: int, cost: dict):
    if not cost:
        return
    for k, v in cost.items():
        con.execute(f"UPDATE users SET {k}={k}-? WHERE id=?", (v, user_id))


def building_cost(btype: str, level: int) -> dict:
    if btype == "castle":
        return dict(CASTLE_UPGRADE.get(level, {}))
    base = BUILDINGS[btype]["cost"]
    return {k: v * level for k, v in base.items()}


def ensure_missions(con: sqlite3.Connection, user_id: int):
    n = con.execute(
        "SELECT COUNT(*) c FROM missions WHERE user_id=? AND status='available'", (user_id,)
    ).fetchone()["c"]
    if n >= 3:
        return
    catalog = [
        ("scout", 80, 40, 20, 20),
        ("hunt", 50, 20, 100, 10),
        ("mine", 120, 30, 30, 80),
        ("raid_bandits", 200, 50, 50, 50),
        ("diplomacy", 150, 80, 40, 40),
    ]
    import random

    while n < 3:
        m = random.choice(catalog)
        con.execute(
            """INSERT INTO missions(user_id, mission_type, status, reward_gold, reward_wood, reward_food, reward_stone)
               VALUES(?,?, 'available',?,?,?,?)""",
            (user_id, m[0], m[1], m[2], m[3], m[4]),
        )
        n += 1


def get_state(user_id: int) -> dict:
    tick_resources(user_id)
    con = get_con()
    u = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not u:
        con.close()
        return {"user": None, "buildings": [], "units": [], "missions": [], "players": []}
    ensure_missions(con, user_id)
    builds = con.execute(
        "SELECT id, type, level, x, y FROM buildings WHERE user_id=? ORDER BY id", (user_id,)
    ).fetchall()
    units = con.execute(
        "SELECT type, count FROM units WHERE user_id=? AND count>0", (user_id,)
    ).fetchall()
    missions = con.execute(
        """SELECT id, mission_type, status, reward_gold, reward_wood, reward_food, reward_stone
           FROM missions WHERE user_id=? AND status!='done' ORDER BY id DESC LIMIT 10""",
        (user_id,),
    ).fetchall()
    players = con.execute(
        """SELECT id, username, display_name, castle_level, gold, map_x, map_y
           FROM users WHERE id!=? ORDER BY castle_level DESC, gold DESC LIMIT 50""",
        (user_id,),
    ).fetchall()
    battles = con.execute(
        """SELECT id, attacker_id, defender_id, result, log, created_at
           FROM battles WHERE attacker_id=? OR defender_id=? ORDER BY id DESC LIMIT 20""",
        (user_id, user_id),
    ).fetchall()
    user = dict(u)
    user.pop("password_hash", None)
    con.close()
    return {
        "user": user,
        "buildings": [dict(b) for b in builds],
        "units": [dict(x) for x in units],
        "missions": [dict(m) for m in missions],
        "players": [dict(p) for p in players],
        "battles": [dict(b) for b in battles],
        "catalog": {
            "buildings": {
                k: {"cost": v["cost"], "prod": v["prod"], "name": v["name"], "icon": v["icon"]}
                for k, v in BUILDINGS.items()
            },
            "units": {
                k: {
                    "cost": {kk: vv for kk, vv in v.items() if kk in ("gold", "wood", "food")},
                    "atk": v["atk"],
                    "def": v["def"],
                    "name": v["name"],
                    "icon": v["icon"],
                }
                for k, v in UNITS.items()
            },
            "map": map_catalog(),
            "grid_size": GRID_SIZE,
        },
    }


def create_user(username: str, password: str, display_name: str) -> int:
    con = get_con()
    now = int(time.time())
    # scatter on world map
    import random

    mx, my = random.randint(0, 40), random.randint(0, 40)
    try:
        cur = con.execute(
            """INSERT INTO users(username, password_hash, display_name, last_tick, map_x, map_y,
               gold, wood, food, stone)
               VALUES(?,?,?,?,?,?, 800, 600, 500, 400)""",
            (username.lower(), hash_password(password), display_name or username, now, mx, my),
        )
        uid = cur.lastrowid
    except sqlite3.IntegrityError:
        con.close()
        raise HTTPException(400, "این نام کاربری قبلاً ثبت شده")
    for btype, x, y in STARTER:
        con.execute(
            "INSERT INTO buildings(user_id, type, level, x, y) VALUES(?,?,1,?,?)",
            (uid, btype, x, y),
        )
    ensure_missions(con, uid)
    con.close()
    return uid


# ---------- WS ----------
class WSManager:
    def __init__(self):
        self.conns: Dict[int, List[WebSocket]] = {}

    async def connect(self, user_id: int, ws: WebSocket):
        await ws.accept()
        self.conns.setdefault(user_id, []).append(ws)

    def disconnect(self, user_id: int, ws: WebSocket):
        lst = self.conns.get(user_id, [])
        if ws in lst:
            lst.remove(ws)

    async def send_state(self, user_id: int):
        state = get_state(user_id)
        msg = json.dumps({"type": "state", "payload": state}, ensure_ascii=False)
        for ws in list(self.conns.get(user_id, [])):
            try:
                await ws.send_text(msg)
            except Exception:
                pass


ws_mgr = WSManager()


# ---------- API models ----------
class AuthBody(BaseModel):
    username: str = Field(min_length=3, max_length=24)
    password: str = Field(min_length=4, max_length=64)
    display_name: Optional[str] = None


class BuildBody(BaseModel):
    btype: str
    x: int
    y: int


class UpgradeBody(BaseModel):
    bid: int


class TrainBody(BaseModel):
    utype: str
    count: int = Field(default=1, ge=1, le=100)


class AttackBody(BaseModel):
    target_id: int
    units: Dict[str, int]


class MissionBody(BaseModel):
    mission_id: int


# ---------- App ----------
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="CastelGame Web", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")


@app.get("/api/health")
async def health():
    return {"ok": True, "mode": "web"}


@app.post("/api/register")
async def register(body: AuthBody):
    username = body.username.strip().lower()
    if not username or not all(c.isalnum() or c == "_" for c in username):
        raise HTTPException(400, "نام کاربری فقط حروف، عدد و _")
    uid = create_user(username, body.password, body.display_name or username)
    token = create_session(uid)
    return {"token": token, "user_id": uid, "state": get_state(uid)}


@app.post("/api/login")
async def login(body: AuthBody):
    con = get_con()
    row = con.execute(
        "SELECT id, password_hash FROM users WHERE username=?", (body.username.strip().lower(),)
    ).fetchone()
    con.close()
    if not row or not row["password_hash"] or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "نام کاربری یا رمز اشتباه است")
    token = create_session(row["id"])
    return {"token": token, "user_id": row["id"], "state": get_state(row["id"])}


@app.get("/api/state")
async def state(authorization: Optional[str] = Header(None), x_token: Optional[str] = Header(None)):
    uid = require_user(authorization, x_token)
    return get_state(uid)


@app.post("/api/build")
async def build(
    body: BuildBody,
    authorization: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None),
):
    uid = require_user(authorization, x_token)
    if body.btype not in BUILDINGS:
        raise HTTPException(400, "ساختمان نامعتبر")
    if not (0 <= body.x < GRID_SIZE and 0 <= body.y < GRID_SIZE):
        raise HTTPException(400, "مختصات خارج از نقشه")
    allowed = allowed_buildings(body.x, body.y)
    if body.btype not in allowed:
        t = terrain_at(body.x, body.y)
        tname = TERRAIN_META.get(t, {}).get("name", t)
        raise HTTPException(
            400,
            f"اینجا فقط می‌توانی این‌ها را بسازی: "
            + ("، ".join(BUILDINGS[a]["name"] for a in allowed) if allowed else "—")
            + f" (زمین: {tname})",
        )
    info = BUILDINGS[body.btype]
    tick_resources(uid)
    con = get_con()
    u = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    occ = con.execute(
        "SELECT id FROM buildings WHERE user_id=? AND x=? AND y=?", (uid, body.x, body.y)
    ).fetchone()
    if occ:
        con.close()
        raise HTTPException(400, "این نقطه از نقشه پر است — برای ارتقا روی ساختمان بزن")
    if body.btype == "castle":
        already = con.execute(
            "SELECT id FROM buildings WHERE user_id=? AND type='castle'", (uid,)
        ).fetchone()
        if already:
            con.close()
            raise HTTPException(400, "فقط یک قلعه می‌توانی داشته باشی")
    # barracks needs a castle first
    if body.btype == "barracks":
        has_castle = con.execute(
            "SELECT id FROM buildings WHERE user_id=? AND type='castle'", (uid,)
        ).fetchone()
        if not has_castle:
            con.close()
            raise HTTPException(400, "اول قلعه را بساز، بعد لشکرگاه")
    castle = con.execute(
        "SELECT level FROM buildings WHERE user_id=? AND type='castle'", (uid,)
    ).fetchone()
    castle_lv = castle["level"] if castle else 0
    count = con.execute("SELECT COUNT(*) c FROM buildings WHERE user_id=?", (uid,)).fetchone()["c"]
    max_builds = 6 + max(castle_lv, 1) * 4
    if count >= max_builds:
        con.close()
        raise HTTPException(400, f"حداکثر {max_builds} ساختمان — قلعه را ارتقا دهید")
    cost = dict(info["cost"])
    if not can_afford(dict(u), cost):
        con.close()
        raise HTTPException(400, "منابع کافی نیست")
    spend(con, uid, cost)
    con.execute(
        "INSERT INTO buildings(user_id, type, level, x, y) VALUES(?,?,1,?,?)",
        (uid, body.btype, body.x, body.y),
    )
    if body.btype == "castle":
        con.execute("UPDATE users SET castle_level=1 WHERE id=?", (uid,))
    con.close()
    await ws_mgr.send_state(uid)
    return {"ok": True, "state": get_state(uid)}


@app.post("/api/upgrade")
async def upgrade(
    body: UpgradeBody,
    authorization: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None),
):
    uid = require_user(authorization, x_token)
    tick_resources(uid)
    con = get_con()
    b = con.execute(
        "SELECT * FROM buildings WHERE id=? AND user_id=?", (body.bid, uid)
    ).fetchone()
    if not b:
        con.close()
        raise HTTPException(404, "ساختمان پیدا نشد")
    nxt = b["level"] + 1
    if b["type"] == "castle" and nxt > 5:
        con.close()
        raise HTTPException(400, "حداکثر سطح قلعه ۵ است")
    if b["type"] != "castle" and nxt > 10:
        con.close()
        raise HTTPException(400, "حداکثر سطح ۱۰ است")
    cost = building_cost(b["type"], nxt if b["type"] == "castle" else nxt)
    # for non-castle, cost scales with next level
    if b["type"] != "castle":
        cost = building_cost(b["type"], nxt)
    u = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not can_afford(dict(u), cost):
        con.close()
        raise HTTPException(400, "منابع کافی نیست")
    spend(con, uid, cost)
    con.execute("UPDATE buildings SET level=? WHERE id=?", (nxt, body.bid))
    if b["type"] == "castle":
        con.execute("UPDATE users SET castle_level=? WHERE id=?", (nxt, uid))
    con.close()
    await ws_mgr.send_state(uid)
    return {"ok": True, "level": nxt, "state": get_state(uid)}


@app.post("/api/train")
async def train(
    body: TrainBody,
    authorization: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None),
):
    uid = require_user(authorization, x_token)
    info = UNITS.get(body.utype)
    if not info:
        raise HTTPException(400, "واحد نامعتبر")
    tick_resources(uid)
    con = get_con()
    bar = con.execute(
        "SELECT level FROM buildings WHERE user_id=? AND type='barracks'", (uid,)
    ).fetchone()
    if not bar:
        con.close()
        raise HTTPException(400, "ابتدا لشکرگاه بسازید")
    if body.utype == "catapult" and bar["level"] < 3:
        con.close()
        raise HTTPException(400, "منجنیق نیاز به لشکرگاه سطح ۳ دارد")
    if body.utype == "knight" and bar["level"] < 2:
        con.close()
        raise HTTPException(400, "سواره نیاز به لشکرگاه سطح ۲ دارد")
    cost = {k: info[k] * body.count for k in ("gold", "wood", "food")}
    u = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not can_afford(dict(u), cost):
        con.close()
        raise HTTPException(400, "منابع کافی نیست")
    spend(con, uid, cost)
    con.execute(
        """INSERT INTO units(user_id, type, count) VALUES(?,?,?)
           ON CONFLICT(user_id, type) DO UPDATE SET count=count+?""",
        (uid, body.utype, body.count, body.count),
    )
    con.close()
    await ws_mgr.send_state(uid)
    return {"ok": True, "state": get_state(uid)}


@app.post("/api/attack")
async def attack(
    body: AttackBody,
    authorization: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None),
):
    aid = require_user(authorization, x_token)
    if aid == body.target_id:
        raise HTTPException(400, "نمی‌توانید به خودتان حمله کنید")
    if not body.units or sum(body.units.values()) <= 0:
        raise HTTPException(400, "حداقل یک واحد بفرستید")
    tick_resources(aid)
    tick_resources(body.target_id)
    con = get_con()
    defender = con.execute("SELECT * FROM users WHERE id=?", (body.target_id,)).fetchone()
    if not defender:
        con.close()
        raise HTTPException(404, "بازیکن پیدا نشد")
    # validate attacker has units
    for utype, cnt in body.units.items():
        if cnt <= 0:
            continue
        if utype not in UNITS:
            con.close()
            raise HTTPException(400, f"واحد نامعتبر: {utype}")
        have = con.execute(
            "SELECT count FROM units WHERE user_id=? AND type=?", (aid, utype)
        ).fetchone()
        if not have or have["count"] < cnt:
            con.close()
            raise HTTPException(400, f"تعداد {utype} کافی نیست")

    def_units = con.execute(
        "SELECT type, count FROM units WHERE user_id=? AND count>0", (body.target_id,)
    ).fetchall()
    atk_power = sum(UNITS[t]["atk"] * c for t, c in body.units.items() if t in UNITS and c > 0)
    def_power = sum(
        UNITS[u["type"]]["def"] * u["count"] for u in def_units if u["type"] in UNITS
    )
    # castle level gives light defense bonus
    def_castle = con.execute(
        "SELECT level FROM buildings WHERE user_id=? AND type='castle'", (body.target_id,)
    ).fetchone()
    wall_bonus = (def_castle["level"] * 10) if def_castle else 0
    def_power += wall_bonus

    winner = "attacker" if atk_power > def_power else "defender"
    # casualties ~ proportional
    atk_sent = sum(body.units.values())
    atk_loss_ratio = min(0.6, def_power / max(atk_power, 1) * 0.4)
    def_loss_ratio = min(0.6, atk_power / max(def_power, 1) * 0.4)

    for utype, cnt in body.units.items():
        if cnt <= 0:
            continue
        lost = max(0, int(cnt * atk_loss_ratio))
        if lost:
            con.execute(
                "UPDATE units SET count=MAX(0, count-?) WHERE user_id=? AND type=?",
                (lost, aid, utype),
            )

    for u in def_units:
        lost = max(0, int(u["count"] * def_loss_ratio))
        if lost:
            con.execute(
                "UPDATE units SET count=MAX(0, count-?) WHERE user_id=? AND type=?",
                (lost, body.target_id, u["type"]),
            )

    loot = {"gold": 0, "wood": 0, "food": 0, "stone": 0}
    if winner == "attacker":
        for r in ("gold", "wood", "food", "stone"):
            loot[r] = min(max(0, defender[r] // 8), 2000)
            con.execute(f"UPDATE users SET {r}=MAX(0,{r}-?) WHERE id=?", (loot[r], body.target_id))
            con.execute(f"UPDATE users SET {r}={r}+? WHERE id=?", (loot[r], aid))

    log = (
        f"حمله {atk_power} در برابر دفاع {def_power} (دیوار+{wall_bonus}). "
        f"برنده: {'مهاجم' if winner=='attacker' else 'مدافع'}. "
        f"غنیمت: 💰{loot['gold']} 🪵{loot['wood']} 🌾{loot['food']} 🪨{loot['stone']}"
    )
    con.execute(
        "INSERT INTO battles(attacker_id, defender_id, result, log) VALUES(?,?,?,?)",
        (aid, body.target_id, winner, log),
    )
    con.close()
    await ws_mgr.send_state(aid)
    await ws_mgr.send_state(body.target_id)
    return {"ok": True, "winner": winner, "loot": loot, "log": log, "state": get_state(aid)}


@app.post("/api/mission")
async def complete_mission(
    body: MissionBody,
    authorization: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None),
):
    uid = require_user(authorization, x_token)
    con = get_con()
    m = con.execute(
        "SELECT * FROM missions WHERE id=? AND user_id=? AND status='available'",
        (body.mission_id, uid),
    ).fetchone()
    if not m:
        con.close()
        raise HTTPException(404, "ماموریت در دسترس نیست")
    # need some units for combat missions
    total_units = con.execute(
        "SELECT COALESCE(SUM(count),0) c FROM units WHERE user_id=?", (uid,)
    ).fetchone()["c"]
    if m["mission_type"] in ("raid_bandits", "scout") and total_units < 1:
        con.close()
        raise HTTPException(400, "برای این ماموریت حداقل یک سرباز لازم است")
    con.execute("UPDATE missions SET status='done' WHERE id=?", (body.mission_id,))
    con.execute(
        """UPDATE users SET gold=gold+?, wood=wood+?, food=food+?, stone=stone+? WHERE id=?""",
        (m["reward_gold"], m["reward_wood"], m["reward_food"], m["reward_stone"], uid),
    )
    ensure_missions(con, uid)
    con.close()
    await ws_mgr.send_state(uid)
    return {"ok": True, "state": get_state(uid)}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    # token via query: /ws?token=...
    token = ws.query_params.get("token")
    uid = user_from_token(token)
    if not uid:
        await ws.close(code=4001)
        return
    await ws_mgr.connect(uid, ws)
    await ws_mgr.send_state(uid)
    try:
        while True:
            data = await ws.receive_text()
            if data == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
            elif data == "refresh":
                await ws_mgr.send_state(uid)
    except WebSocketDisconnect:
        ws_mgr.disconnect(uid, ws)


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)

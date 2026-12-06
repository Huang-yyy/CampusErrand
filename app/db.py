"""Shared SQLite helpers for CampusErrand."""

import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(__file__), "campus_errand.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    student_id  TEXT NOT NULL UNIQUE,
    balance     REAL NOT NULL DEFAULT 100.0,   -- virtual escrow balance
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS errands (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT 'parcel',  -- parcel | meal | print | shopping
    size          TEXT NOT NULL DEFAULT 'medium',  -- small | medium | large(物件大中小)
    pickup        TEXT NOT NULL,           -- where to collect (e.g. campus parcel station)
    delivery      TEXT NOT NULL DEFAULT 'Dormitory',  -- fixed: on-campus dorm (mainland scenario)
    bounty        REAL NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending',  -- pending审核 | open | accepted | delivered | rejected | cancelled
    requester_id  INTEGER NOT NULL REFERENCES users(id),
    runner_id     INTEGER REFERENCES users(id),
    pickup_code   TEXT,                    -- revealed to runner only after accept
    -- 内容申报 + 平台审核(审核详情:仅发布方与平台可见)
    content       TEXT,                    -- 发布方申报的包裹内容(仅发布方/平台可见)
    audit_status  TEXT NOT NULL DEFAULT 'pending',  -- pending审核 | approved | rejected
    audit_note    TEXT,                    -- 平台审核备注(拒绝原因等,仅发布方/平台可见)
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    accepted_at   TEXT,
    delivered_at  TEXT,
    audited_at    TEXT,
    tags          TEXT NOT NULL DEFAULT '',  -- 任务标签,逗号分隔(如:急单,易碎,生鲜)
    pickup_valid_minutes  INTEGER NOT NULL DEFAULT 1440,  -- 取件码有效期(接单后分钟数)
    pickup_code_expires_at TEXT                            -- 取件码到期时间(UTC)
);

-- 平台内私聊(全程留痕:只新增、不修改不删除)
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    errand_id   INTEGER NOT NULL REFERENCES errands(id),
    from_id     INTEGER NOT NULL REFERENCES users(id),
    to_id       INTEGER NOT NULL REFERENCES users(id),
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 接单者常跑取件路线(用于顺路程度匹配)
CREATE TABLE IF NOT EXISTS user_routes (
    user_id    INTEGER NOT NULL REFERENCES users(id),
    route_tag  TEXT NOT NULL,
    PRIMARY KEY (user_id, route_tag)
);

-- 送达满意度双向评分:发布方评接单者、接单者也评发布方
CREATE TABLE IF NOT EXISTS ratings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    errand_id   INTEGER NOT NULL REFERENCES errands(id),
    from_id     INTEGER NOT NULL REFERENCES users(id),
    to_id       INTEGER NOT NULL REFERENCES users(id),
    from_role   TEXT NOT NULL,               -- requester(发布方评接单者) | runner(接单者评发布方)
    score       INTEGER NOT NULL,            -- 1 ~ 5 星
    comment     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (errand_id, from_id)              -- 同一订单每人只能评一次
);
CREATE INDEX IF NOT EXISTS idx_ratings_to ON ratings(to_id);

-- 迁移:为已存在的旧库补充新列(幂等)
"""


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _migrate(conn):
    """Add columns for the content-declaration + review flow to already-created DBs (idempotent)."""
    cols = {
        "status": "ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'",
        "size": "ADD COLUMN size TEXT NOT NULL DEFAULT 'medium'",
        "content": "ADD COLUMN content TEXT",
        "audit_status": "ADD COLUMN audit_status TEXT NOT NULL DEFAULT 'pending'",
        "audit_note": "ADD COLUMN audit_note TEXT",
        "audited_at": "ADD COLUMN audited_at TEXT",
        "tags": "ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
        "pickup_valid_minutes": "ADD COLUMN pickup_valid_minutes INTEGER NOT NULL DEFAULT 1440",
        "pickup_code_expires_at": "ADD COLUMN pickup_code_expires_at TEXT",
    }
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(errands)").fetchall()}
    for name, ddl in cols.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE errands {ddl}")
    conn.commit()


def init_db():
    conn = get_conn()
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        # 王琛模块的课程功能表与异常订单列(延迟导入避免循环依赖,幂等)
        from .course_features import migrate as _migrate_course
        from .exception_orders import migrate as _migrate_exceptions
        _migrate_course(conn)
        _migrate_exceptions(conn)
        conn.commit()
    finally:
        conn.close()

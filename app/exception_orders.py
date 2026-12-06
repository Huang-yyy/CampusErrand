"""Course demo: timed unaccepted orders, verified no-show tracking and safe relisting.

Requires the previously installed four-tasks package. Virtual money only.
Personal identity still uses legacy user_id; do not expose as an Internet service.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import sqlite3

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import db, audit_rules, course_features as cf

router = APIRouter()
DEFAULT_OPEN_HOURS = 24
MAX_OPEN_HOURS = 168


def now_utc():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def due_in(hours: int):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')


def check_hours(hours: int):
    if not 1 <= hours <= MAX_OPEN_HOURS:
        cf.fail(400, '等待接单的时长需为 1 至 168 小时')


def migrate(conn: sqlite3.Connection):
    columns = {r['name'] for r in conn.execute('PRAGMA table_info(errands)')}
    for name, ddl in {
        'open_expires_at': 'TEXT',
        'relisted_from': 'INTEGER',
        'exception_reason': 'TEXT',
    }.items():
        if name not in columns:
            conn.execute(f'ALTER TABLE errands ADD COLUMN {name} {ddl}')
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS course_exception_events(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      errand_id INTEGER NOT NULL REFERENCES errands(id),
      kind TEXT NOT NULL,
      detail TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      UNIQUE(errand_id,kind)
    );
    CREATE UNIQUE INDEX IF NOT EXISTS course_one_relist_per_order
      ON errands(relisted_from) WHERE relisted_from IS NOT NULL;
    ''')
    # Existing OPEN orders are given a *new* grace period starting at upgrade,
    # not retroactively expired according to their original publication date.
    conn.execute("UPDATE errands SET open_expires_at=? WHERE status='open' AND open_expires_at IS NULL",
                 (due_in(DEFAULT_OPEN_HOURS),))
    conn.commit()


def initialize_post(eid: int, hours: int = DEFAULT_OPEN_HOURS):
    check_hours(hours)
    conn = db.get_conn()
    try:
        cf.begin(conn)
        e = cf.require_errand(conn, eid)
        if e['status'] == 'open':
            conn.execute('UPDATE errands SET open_expires_at=? WHERE id=?', (due_in(hours), eid))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def expire_due():
    """Idempotent expiry + refund in one SQLite write transaction.

    Tasks already accepted, including pending_review, are never expired here.
    """
    conn = db.get_conn()
    try:
        cf.begin(conn)
        rows = conn.execute('''SELECT id,requester_id FROM errands
            WHERE status='open' AND open_expires_at IS NOT NULL
              AND open_expires_at <= ? ORDER BY id LIMIT 200''', (now_utc(),)).fetchall()
        changed = []
        for e in rows:
            esc = conn.execute('SELECT * FROM course_escrows WHERE errand_id=?', (e['id'],)).fetchone()
            if esc is None:
                # Old demo orders get a none escrow, which should not be refunded.
                original = cf.require_errand(conn, e['id'])
                esc = cf.get_or_make_escrow(conn, original)
            if esc['bounty_state'] == 'held':
                cf.update_balance(conn, e['requester_id'], esc['bounty_cents'])
                conn.execute("UPDATE course_escrows SET bounty_state='refunded' WHERE errand_id=?", (e['id'],))
            elif esc['bounty_state'] != 'none':
                # For unexpected ledger state, never silently cancel and hide mismatch.
                raise RuntimeError(f'Unexpected escrow state for open task #{e["id"]}: {esc["bounty_state"]}')
            conn.execute("UPDATE errands SET status='cancelled',exception_reason='unaccepted_expiry' WHERE id=? AND status='open'", (e['id'],))
            conn.execute('INSERT OR IGNORE INTO course_exception_events(errand_id,kind,detail) VALUES(?,?,?)',
                         (e['id'], 'unaccepted_expiry', '超过等待接单期限，无人接单；已退还冻结赏金（如有）'))
            changed.append(e['id'])
        conn.commit()
        return changed
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def note_verified_no_show(conn, eid: int):
    """Call only inside the *existing* admin decision transaction, after verified no-show."""
    conn.execute("UPDATE errands SET exception_reason='verified_no_show' WHERE id=? AND status='cancelled'", (eid,))
    conn.execute('INSERT OR IGNORE INTO course_exception_events(errand_id,kind,detail) VALUES(?,?,?)',
                 (eid, 'verified_no_show', '管理员确认跑腿员未履约；原订单已取消并完成赏金退款与信用处理'))


class RelistInput(BaseModel):
    user_id: int
    pickup_code: str = Field(min_length=1, max_length=100)
    open_hours: int = Field(default=DEFAULT_OPEN_HOURS, ge=1, le=MAX_OPEN_HOURS)


@router.post('/api/course/errands/{eid}/relist')
def relist(eid: int, data: RelistInput):
    """Explicit requester action. No automatic charge or reuse of stale pickup code."""
    check_hours(data.open_hours)
    code = data.pickup_code.strip()
    if not code:
        cf.fail(400, '重新发布必须填写新的有效取件码')
    conn = db.get_conn()
    try:
        cf.begin(conn)
        old = cf.require_errand(conn, eid)
        cf.require_user(conn, data.user_id)
        if old['requester_id'] != data.user_id:
            cf.fail(403, '只能重新发布自己的任务')
        if old['status'] != 'cancelled' or old['exception_reason'] not in ('unaccepted_expiry', 'verified_no_show'):
            cf.fail(409, '只有无人接单超时或已核实爽约的订单可以重新发布')
        already = conn.execute('SELECT id FROM errands WHERE relisted_from=?', (eid,)).fetchone()
        if already:
            cf.fail(409, f'此订单已经重新发布为 #{already["id"]}，不可重复发布')
        if old['exception_reason'] == 'verified_no_show':
            verified = conn.execute("SELECT 1 FROM course_cases WHERE errand_id=? AND kind='no_show' AND status='confirmed'", (eid,)).fetchone()
            if not verified:
                cf.fail(409, '该爽约尚未经管理员核实')
        result = audit_rules.review(old['content'] or '')
        if result['status'] != 'approved':
            cf.fail(409, '物品申报未通过审核，请创建新任务修改申报内容')
        bc = cf.cents(old['bounty'])
        if not 100 <= bc <= 100000:
            cf.fail(400, '重新发布的赏金不在允许范围')
        cf.update_balance(conn, data.user_id, -bc)
        cur = conn.execute('''INSERT INTO errands(
            title,description,category,size,pickup,delivery,bounty,requester_id,
            pickup_code,content,audit_status,audit_note,status,tags,item_number,
            open_expires_at,relisted_from)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
            old['title'],old['description'],old['category'],old['size'],old['pickup'],old['delivery'],
            cf.money(bc),data.user_id,code,old['content'],result['status'],result['note'],'open',
            old['tags'],old['item_number'],due_in(data.open_hours),eid))
        new_id = cur.lastrowid
        conn.execute("INSERT INTO course_escrows(errand_id,bounty_cents,bounty_state) VALUES(?,?,'held')", (new_id,bc))
        conn.execute('INSERT INTO course_exception_events(errand_id,kind,detail) VALUES(?,?,?)',
                     (new_id, 'relisted', f'从异常订单 #{eid} 重新发布；重新冻结赏金'))
        conn.commit()
        return {'id':new_id,'status':'open','relisted_from':eid,
                'open_expires_at':due_in(data.open_hours),
                'message':'已生成新订单，旧订单保留用于追溯；新赏金已冻结'}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@router.get('/api/course/errands/{eid}/exceptions')
def get_exception(eid: int, user_id: int):
    conn = db.get_conn()
    try:
        e = cf.require_errand(conn, eid)
        if user_id not in (e['requester_id'],e['runner_id']):
            cf.fail(403,'仅订单当事人可查看异常记录')
        events = [dict(r) for r in conn.execute('''SELECT kind,detail,created_at
            FROM course_exception_events WHERE errand_id=? ORDER BY id''', (eid,))]
        return {'id':eid,'status':e['status'],'exception_reason':e['exception_reason'],
                'open_expires_at':e['open_expires_at'],'events':events}
    finally:
        conn.close()


async def _watch_loop():
    while True:
        try:
            expire_due()
        except Exception as exc:
            # Scanner remains alive; errors should be visible in local dev console.
            print(f'[exception_orders] expiry scan failed: {exc}')
        await asyncio.sleep(60)


def start_watcher():
    asyncio.create_task(_watch_loop())

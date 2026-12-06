"""CampusErrand course tasks (REQ-3.7, REQ-3.14, REQ-3.13).

Four logically separated features:
  1. Handover: item_number + pickup_code + photograph + requester review
  2. Virtual escrow & runner deposit, with verified-case-only forfeiture
  3. Credit score, bilateral rating hook, human appeals
  4. Rule-based warning, temporary suspension and blocking

DEMO LIMITATION: The upstream application uses self-asserted user IDs and a demo admin
password. These checks enforce business relations but are NOT production authentication.
Do not expose this application to the public Internet or use real money.
"""
from __future__ import annotations

import hmac
import io
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from . import db, audit_rules

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_PHOTOS = ROOT / "private_handover_uploads"
MAX_PHOTO = 5 * 1024 * 1024
ADMIN_KEY = os.getenv("CAMPUS_PLATFORM_KEY", "campus-platform")
# This is a classroom-only example policy. The slides intentionally do not specify an amount.
DEPOSIT_CENTS = int(Decimal(os.getenv("CAMPUS_RUNNER_DEPOSIT_RMB", "5.00")) * 100)
SUSPEND_DAYS = 7
router = APIRouter()


def cents(amount) -> int:
    try:
        d = Decimal(str(amount))
        if not d.is_finite():
            raise ValueError()
        value = int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return value
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(400, "金额格式错误")


def money(c: int) -> float:
    return round(c / 100, 2)


def fail(status: int, message: str):
    raise HTTPException(status, message)


def require_admin(key: str):
    if not key or not hmac.compare_digest(key, ADMIN_KEY):
        fail(403, "需要有效的平台管理员口令")


def require_user(conn, uid):
    u = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if u is None:
        fail(404, "用户不存在")
    return u


def require_errand(conn, eid):
    e = conn.execute("SELECT * FROM errands WHERE id=?", (eid,)).fetchone()
    if e is None:
        fail(404, "任务不存在")
    return e


def begin(conn):
    conn.execute("BEGIN IMMEDIATE")


def get_or_make_escrow(conn, e):
    """Import pre-extension errands lazily without taking money on application startup."""
    row = conn.execute("SELECT * FROM course_escrows WHERE errand_id=?", (e["id"],)).fetchone()
    if row is None:
        conn.execute("INSERT INTO course_escrows(errand_id,bounty_cents,bounty_state) VALUES(?,?,'none')",
                     (e["id"], cents(e["bounty"])))
        row = conn.execute("SELECT * FROM course_escrows WHERE errand_id=?", (e["id"],)).fetchone()
    return row


def update_balance(conn, uid: int, amount_cents: int):
    """Existing upstream uses REAL; use cents for calculations and rounded updates."""
    u = require_user(conn, uid)
    original = cents(u["balance"])
    new = original + amount_cents
    if new < 0:
        fail(409, "模拟余额不足，请充值后重试")
    conn.execute("UPDATE users SET balance=? WHERE id=?", (money(new), uid))


def migrate(conn: sqlite3.Connection):
    """Idempotent additive migration, also works with an existing user database."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(errands)")}
    for name, ddl in {
        "item_number": "TEXT",
        "handover_photo": "TEXT",
        "handover_note": "TEXT",
        "handover_at": "TEXT",
        "confirmed_at": "TEXT",
        "rejection_reason": "TEXT",
    }.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE errands ADD COLUMN {name} {ddl}")
    # Existing records get stable demo identifiers; new parcels must explicitly supply one.
    conn.execute("UPDATE errands SET item_number='CE-' || id WHERE item_number IS NULL OR TRIM(item_number)=''")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS course_escrows(
      errand_id INTEGER PRIMARY KEY REFERENCES errands(id),
      bounty_cents INTEGER NOT NULL CHECK(bounty_cents>=0),
      bounty_state TEXT NOT NULL CHECK(bounty_state IN ('none','held','released','refunded')),
      runner_deposit_cents INTEGER NOT NULL DEFAULT 0,
      runner_deposit_state TEXT NOT NULL DEFAULT 'none'
        CHECK(runner_deposit_state IN ('none','held','returned','forfeited','restored'))
    );
    CREATE TABLE IF NOT EXISTS course_photos(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      errand_id INTEGER NOT NULL REFERENCES errands(id),
      runner_id INTEGER NOT NULL REFERENCES users(id),
      filename TEXT NOT NULL,
      note TEXT,
      review TEXT NOT NULL DEFAULT 'pending',
      review_reason TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      reviewed_at TEXT
    );
    CREATE TABLE IF NOT EXISTS course_cases(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      errand_id INTEGER NOT NULL REFERENCES errands(id),
      claimant_id INTEGER NOT NULL REFERENCES users(id),
      runner_id INTEGER NOT NULL REFERENCES users(id),
      kind TEXT NOT NULL CHECK(kind IN ('no_show','damage')),
      evidence_note TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','confirmed','dismissed')),
      admin_note TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      decided_at TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS course_one_open_case ON course_cases(errand_id) WHERE status='open';
    CREATE TABLE IF NOT EXISTS course_platform_funds(
      id INTEGER PRIMARY KEY CHECK(id=1), cents INTEGER NOT NULL DEFAULT 0
    );
    INSERT OR IGNORE INTO course_platform_funds(id,cents) VALUES(1,0);
    CREATE TABLE IF NOT EXISTS course_credit_events(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL REFERENCES users(id),
      errand_id INTEGER REFERENCES errands(id),
      delta INTEGER NOT NULL,
      reason TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS course_ratings(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      errand_id INTEGER NOT NULL REFERENCES errands(id),
      from_id INTEGER NOT NULL REFERENCES users(id),
      to_id INTEGER NOT NULL REFERENCES users(id),
      score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5),
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      UNIQUE(errand_id,from_id)
    );
    CREATE TABLE IF NOT EXISTS course_sanctions(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL REFERENCES users(id),
      kind TEXT NOT NULL CHECK(kind IN ('warning','suspend','block','deposit_forfeit','rating_penalty')),
      reason TEXT NOT NULL,
      credit_delta INTEGER NOT NULL DEFAULT 0,
      related_case_id INTEGER REFERENCES course_cases(id),
      expires_at TEXT,
      status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','reversed')),
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS course_appeals(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      sanction_id INTEGER NOT NULL REFERENCES course_sanctions(id),
      user_id INTEGER NOT NULL REFERENCES users(id),
      reason TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
      admin_note TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      decided_at TEXT,
      UNIQUE(sanction_id,user_id)
    );
    """)
    conn.commit()


def score(conn, uid: int):
    points = conn.execute("SELECT COALESCE(SUM(delta),0) FROM course_credit_events WHERE user_id=?", (uid,)).fetchone()[0]
    return min(100, max(0, 100 + int(points)))


def credit_event(conn, uid, delta, reason, eid=None):
    conn.execute("INSERT INTO course_credit_events(user_id,errand_id,delta,reason) VALUES(?,?,?,?)",
                 (uid, eid, delta, reason))
    ensure_escalation(conn, uid)


def ensure_escalation(conn, uid):
    """Policy for demo: first threshold crossing triggers one documented action.
    Avoid renewed suspensions after expiry unless a new sanction is imposed.
    """
    s = score(conn, uid)
    rules = (("warning", 80, None), ("suspend", 60, SUSPEND_DAYS), ("block", 40, None))
    for kind, threshold, days in rules:
        if s >= threshold:
            # Any automatic restriction whose score threshold has recovered is lifted.
            conn.execute("UPDATE course_sanctions SET status='reversed' WHERE user_id=? AND kind=? "
                         "AND reason LIKE '自动规则:%' AND status='active'", (uid, kind))
            continue
        exists = conn.execute("SELECT 1 FROM course_sanctions WHERE user_id=? AND kind=? AND reason LIKE '自动规则:%' AND status='active'",
                              (uid, kind)).fetchone()
        if exists:
            continue
        expires = (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S") if days else None
        conn.execute("INSERT INTO course_sanctions(user_id,kind,reason,expires_at) VALUES(?,?,?,?)",
                     (uid, kind, f"自动规则:信用分低于{threshold}分", expires))


def risk_status(conn, uid):
    s = score(conn, uid)
    active = [dict(r) for r in conn.execute(
        "SELECT kind,expires_at FROM course_sanctions WHERE user_id=? AND status='active'", (uid,))]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if any(r["kind"] == "block" for r in active):
        return "blocked", s
    if any(r["kind"] == "suspend" and (not r["expires_at"] or r["expires_at"] > now) for r in active):
        return "suspended", s
    if any(r["kind"] == "warning" for r in active):
        return "warning", s
    return "normal", s


def can_accept(conn, uid):
    return risk_status(conn, uid)[0] not in ("blocked", "suspended")


def profile(conn, uid):
    require_user(conn, uid)
    state, pts = risk_status(conn, uid)
    held = conn.execute(
        "SELECT COALESCE(SUM(runner_deposit_cents),0) FROM course_escrows ce JOIN errands e ON e.id=ce.errand_id "
        "WHERE e.runner_id=? AND ce.runner_deposit_state='held'", (uid,)).fetchone()[0]
    rewards_held = conn.execute(
        "SELECT COALESCE(SUM(bounty_cents),0) FROM course_escrows ce JOIN errands e ON e.id=ce.errand_id "
        "WHERE e.requester_id=? AND ce.bounty_state='held'", (uid,)).fetchone()[0]
    rows = conn.execute("SELECT id,kind,reason,status,expires_at,created_at FROM course_sanctions WHERE user_id=? ORDER BY id DESC LIMIT 30",(uid,))
    return {"user_id":uid,"score":pts,"risk_status":state,"runner_deposit_held":money(held),
            "requester_reward_held":money(rewards_held),"sanctions":[dict(x) for x in rows]}


# ----------------- task 2: reward escrow at posting, deposit at acceptance -----------------
def post_errand(e):
    if e.category == 'parcel' and not e.item_number.strip():
        fail(400, "包裹任务必须填写物品编号")
    if e.category == 'parcel' and not e.pickup_code.strip():
        fail(400, "包裹任务必须填写快递站提供的取件码")
    code = e.pickup_code.strip() or ('DEMO-'+secrets.token_hex(4).upper())
    bc = cents(e.bounty)
    if not 100 <= bc <= 100000:
        fail(400, "悬赏需在1到1000模拟元之间")
    conn = db.get_conn()
    try:
        begin(conn)
        require_user(conn, e.requester_id)
        result = audit_rules.review(e.content)
        status = "open" if result["status"] == "approved" else "rejected"
        if status == 'open':
            update_balance(conn, e.requester_id, -bc)
        tags = ",".join(list(dict.fromkeys(t.strip() for t in (e.tags or []) if t.strip()))[:8])
        cur = conn.execute(
            "INSERT INTO errands(title,description,category,size,pickup,delivery,bounty,requester_id,pickup_code,content,audit_status,audit_note,status,tags,item_number) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (e.title.strip(), e.description, e.category, e.size, e.pickup, e.delivery, money(bc),
             e.requester_id, code, e.content, result["status"], result["note"],
             status, tags, e.item_number.strip() or 'N/A'))
        eid = cur.lastrowid
        conn.execute("INSERT INTO course_escrows(errand_id,bounty_cents,bounty_state) VALUES(?,?,?)",
                     (eid, bc, 'held' if status == 'open' else 'none'))
        conn.commit()
        return {"id":eid,"status":status,"audit_status":result["status"],"audit_note":result["note"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def accept_errand(eid, a):
    conn=db.get_conn()
    try:
        begin(conn)
        e=require_errand(conn,eid)
        require_user(conn,a.user_id)
        if e['status']!='open':fail(409,"任务不能被接单")
        if e['requester_id']==a.user_id:fail(400,"不能接自己发布的单")
        if not can_accept(conn,a.user_id):fail(403,"你的账号目前暂停接单或已封禁，可在信用中心申诉")
        escrow=get_or_make_escrow(conn,e)
        if escrow['bounty_state']=='none':
            # Existing pre-installation errands did not yet lock their reward.
            update_balance(conn,e['requester_id'],-escrow['bounty_cents'])
            conn.execute("UPDATE course_escrows SET bounty_state='held' WHERE errand_id=?",(eid,))
        elif escrow['bounty_state']!='held':
            fail(409,"发布者的悬赏尚未冻结，不能接单")
        if DEPOSIT_CENTS <= 0:fail(500,"押金配置错误")
        update_balance(conn,a.user_id,-DEPOSIT_CENTS)
        conn.execute("UPDATE course_escrows SET runner_deposit_cents=?,runner_deposit_state='held' WHERE errand_id=?",
                     (DEPOSIT_CENTS,eid))
        conn.execute("UPDATE errands SET status='accepted',runner_id=?,accepted_at=datetime('now') WHERE id=?",
                     (a.user_id,eid))
        conn.commit()
        # Only the bound runner may see pickup_code, never declaration or audit notes.
        return {"id":eid,"status":"accepted","runner_id":a.user_id,"deposit_held":money(DEPOSIT_CENTS)}
    except Exception:
        conn.rollback()
        raise
    finally:conn.close()


def deny_old_deliver(eid,d):
    fail(409,"旧送达接口已停用：需要核对物品编号、取件码并上传照片，由发布者确认后结算")


def audit_decide(eid,d):
    require_admin(d.key)
    if d.decision not in ("approve","reject"):fail(400,"decision 必须为 approve 或 reject")
    conn=db.get_conn()
    try:
        begin(conn)
        e=require_errand(conn,eid)
        esc=get_or_make_escrow(conn,e)
        if e['status'] not in ('open','rejected'):
            fail(409,"已被接单或已经结束的任务不能改变发布审核结果")
        if d.decision=='approve':
            if esc['bounty_state']=='none' or esc['bounty_state']=='refunded':
                update_balance(conn,e['requester_id'],-esc['bounty_cents'])
                conn.execute("UPDATE course_escrows SET bounty_state='held' WHERE errand_id=?",(eid,))
            conn.execute("UPDATE errands SET audit_status='approved',audit_note=?,audited_at=datetime('now'),status='open' WHERE id=?",
                         (d.note.strip() or '人工审核通过',eid))
        else:
            if esc['bounty_state']=='held':
                update_balance(conn,e['requester_id'],esc['bounty_cents'])
                conn.execute("UPDATE course_escrows SET bounty_state='refunded' WHERE errand_id=?",(eid,))
            conn.execute("UPDATE errands SET audit_status='rejected',audit_note=?,audited_at=datetime('now'),status='rejected' WHERE id=?",
                         (d.note.strip() or '人工审核未通过',eid))
        conn.commit()
        return dict(conn.execute("SELECT id,status,audit_status,audit_note,audited_at FROM errands WHERE id=?",(eid,)).fetchone())
    except Exception:
        conn.rollback();raise
    finally:conn.close()


# ----------------- task 1: photo, two checks, requester review -----------------
class Review(BaseModel):
    user_id: int
    approved: bool
    reason: str = ""


def _photo_extension(upload: UploadFile, data: bytes) -> bytes:
    if len(data) > MAX_PHOTO:
        fail(413,"图片超过5MB")
    if upload.content_type not in {'image/jpeg','image/png','image/webp'}:
        fail(415,"只允许 JPG、PNG、WEBP 图片")
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ('JPEG','PNG','WEBP'):
                fail(415,"图片实际格式不支持")
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            if im.width*im.height > 16_000_000:
                fail(413,"图片像素过大")
            clean = ImageOps.exif_transpose(im).convert('RGB')
            buf=io.BytesIO()
            clean.save(buf,format='JPEG',quality=86,optimize=True)
            return buf.getvalue()
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError):
        fail(415,"文件并非有效图片")


@router.post('/api/errands/{eid}/handover')
async def submit_handover(eid:int, user_id:int=Form(...), item_number:str=Form(...),
                          pickup_code:str=Form(...), note:str=Form(''), photo:UploadFile=File(...)):
    raw=await photo.read(MAX_PHOTO+1)
    cleaned=_photo_extension(photo,raw)
    conn=db.get_conn()
    filename=None
    try:
        begin(conn)
        e=require_errand(conn,eid)
        if e['runner_id']!=user_id:fail(403,"只有该任务绑定的接单者可以提交核对")
        if e['status']!='accepted':fail(409,"任务当前不允许提交核对")
        if item_number.strip()!=e['item_number'] or not hmac.compare_digest(pickup_code.strip(),e['pickup_code'] or ''):
            fail(400,"物品编号或取件码不匹配，请核对实际包裹")
        if conn.execute("SELECT 1 FROM course_cases WHERE errand_id=? AND status='open'",(eid,)).fetchone():
            fail(409,"此任务有未处理的争议，请联系平台管理员")
        escrow=get_or_make_escrow(conn,e)
        if escrow['bounty_state']=='none':
            # Previously accepted legacy task: lock reward and runner deposit now.
            update_balance(conn,e['requester_id'],-escrow['bounty_cents'])
            conn.execute("UPDATE course_escrows SET bounty_state='held' WHERE errand_id=?",(eid,))
        elif escrow['bounty_state']!='held':
            fail(409,"托管赏金状态异常")
        if escrow['runner_deposit_state']=='none':
            update_balance(conn,user_id,-DEPOSIT_CENTS)
            conn.execute("UPDATE course_escrows SET runner_deposit_cents=?,runner_deposit_state='held' WHERE errand_id=?",
                         (DEPOSIT_CENTS,eid))
        elif escrow['runner_deposit_state']!='held':
            fail(409,"接单押金状态异常")
        PRIVATE_PHOTOS.mkdir(parents=True,exist_ok=True)
        filename=secrets.token_hex(20)+'.jpg'
        (PRIVATE_PHOTOS/filename).write_bytes(cleaned)
        c=conn.execute("INSERT INTO course_photos(errand_id,runner_id,filename,note) VALUES(?,?,?,?)",
                       (eid,user_id,filename,note[:500]))
        conn.execute("UPDATE errands SET status='pending_review',handover_photo=?,handover_note=?,"
                     "handover_at=datetime('now'),rejection_reason=NULL WHERE id=?",
                     (filename,note[:500],eid))
        conn.commit()
        return {"ok":True,"status":"pending_review","proof_id":c.lastrowid,"message":"双重核对成功，照片已留证，等待发布者确认"}
    except Exception:
        conn.rollback()
        if filename:
            (PRIVATE_PHOTOS/filename).unlink(missing_ok=True)
        raise
    finally:
        conn.close()


@router.get('/api/errands/{eid}/handover/photo')
def view_photo(eid:int, user_id:int, proof_id:int|None=None):
    conn=db.get_conn()
    try:
        e=require_errand(conn,eid)
        if user_id not in (e['requester_id'],e['runner_id']):fail(403,"只有任务双方可查看照片")
        if proof_id is None:
            row=conn.execute("SELECT filename FROM course_photos WHERE errand_id=? ORDER BY id DESC LIMIT 1",(eid,)).fetchone()
        else:
            row=conn.execute("SELECT filename FROM course_photos WHERE id=? AND errand_id=?",(proof_id,eid)).fetchone()
        if not row:fail(404,"交接照片不存在")
        path=PRIVATE_PHOTOS/Path(row['filename']).name
        if not path.exists():fail(404,"图片文件已丢失")
        return FileResponse(path,media_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
    finally:conn.close()


@router.post('/api/errands/{eid}/handover/review')
def review_handover(eid:int, r:Review):
    conn=db.get_conn()
    try:
        begin(conn)
        e=require_errand(conn,eid)
        if e['requester_id'] != r.user_id:fail(403,"只有发布者可以确认交接")
        if e['status']!='pending_review':fail(409,"该任务当前不是待核对状态")
        proof=conn.execute("SELECT id FROM course_photos WHERE errand_id=? AND review='pending' ORDER BY id DESC LIMIT 1",(eid,)).fetchone()
        if not proof:fail(409,"没有待核对的交接照片")
        if conn.execute("SELECT 1 FROM course_cases WHERE errand_id=? AND status='open'",(eid,)).fetchone():
            fail(409,"已有待裁定的争议，请先由管理员核实")
        esc=conn.execute("SELECT * FROM course_escrows WHERE errand_id=?",(eid,)).fetchone()
        if not esc or esc['bounty_state']!='held' or esc['runner_deposit_state']!='held':
            fail(409,"托管资金状态异常，不允许结算")
        if r.approved:
            update_balance(conn,e['runner_id'],esc['bounty_cents']+esc['runner_deposit_cents'])
            conn.execute("UPDATE course_escrows SET bounty_state='released',runner_deposit_state='returned' WHERE errand_id=?",(eid,))
            conn.execute("UPDATE errands SET status='delivered',delivered_at=datetime('now'),confirmed_at=datetime('now') WHERE id=?",(eid,))
            credit_event(conn,e['runner_id'],5,'交接核对完成',eid)
            message='交接已确认：悬赏发给接单者，接单押金已退还'
            state='delivered'
        else:
            if len(r.reason.strip())<3:fail(400,"请填写至少3个字的拒绝原因")
            conn.execute("UPDATE errands SET status='accepted',rejection_reason=? WHERE id=?",(r.reason.strip()[:500],eid))
            message='已拒绝交接：请接单者检查包裹并重新提交'
            state='accepted'
        conn.execute("UPDATE course_photos SET review=?,review_reason=?,reviewed_at=datetime('now') WHERE id=?",
                     ('approved' if r.approved else 'rejected',r.reason.strip()[:500],proof['id']))
        conn.commit()
        return {"ok":True,"status":state,"message":message}
    except Exception:
        conn.rollback();raise
    finally:conn.close()


# ----------------- task 2: disputes, only verified harm triggers forfeiture -----------------
class CaseInput(BaseModel):
    user_id:int
    errand_id:int
    kind:str
    evidence_note:str=Field(min_length=12,max_length=2000)

class CaseDecision(BaseModel):
    key:str
    confirmed:bool
    note:str=Field(min_length=8,max_length=2000)

@router.post('/api/course/cases')
def report_case(d:CaseInput):
    if d.kind not in ('no_show','damage'):fail(400,"争议类型只支持 no_show / damage")
    conn=db.get_conn()
    try:
        begin(conn)
        e=require_errand(conn,d.errand_id)
        if d.user_id!=e['requester_id']:fail(403,"仅发布者能提交跑腿员失约或物品损坏争议")
        expected='accepted' if d.kind=='no_show' else 'pending_review'
        if e['status']!=expected:fail(409,f"该类争议仅允许在 {expected} 状态提出")
        if conn.execute("SELECT 1 FROM course_cases WHERE errand_id=? AND status='open'",(d.errand_id,)).fetchone():
            fail(409,"该任务已有未裁定争议")
        cur=conn.execute("INSERT INTO course_cases(errand_id,claimant_id,runner_id,kind,evidence_note) VALUES(?,?,?,?,?)",
                         (d.errand_id,d.user_id,e['runner_id'],d.kind,d.evidence_note.strip()))
        conn.commit()
        return {"id":cur.lastrowid,"status":"open","message":"争议已登记，等待管理员核查；未自动扣除押金"}
    except Exception:
        conn.rollback();raise
    finally:conn.close()

@router.get('/api/course/admin/cases')
def admin_cases(key:str):
    require_admin(key)
    conn=db.get_conn()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM course_cases ORDER BY id DESC LIMIT 100")]
    finally:conn.close()

@router.post('/api/course/admin/cases/{case_id}/decision')
def decide_case(case_id:int,d:CaseDecision):
    require_admin(d.key)
    conn=db.get_conn()
    try:
        begin(conn)
        c=conn.execute("SELECT * FROM course_cases WHERE id=?",(case_id,)).fetchone()
        if not c:fail(404,"争议不存在")
        if c['status']!='open':fail(409,"争议已经裁定，禁止重复操作")
        e=require_errand(conn,c['errand_id'])
        esc=conn.execute("SELECT * FROM course_escrows WHERE errand_id=?",(e['id'],)).fetchone()
        if d.confirmed:
            if esc['bounty_state']!='held' or esc['runner_deposit_state']!='held':fail(409,"托管账目异常")
            update_balance(conn,e['requester_id'],esc['bounty_cents'])
            conn.execute("UPDATE course_platform_funds SET cents=cents+? WHERE id=1",(esc['runner_deposit_cents'],))
            conn.execute("UPDATE course_escrows SET bounty_state='refunded',runner_deposit_state='forfeited' WHERE errand_id=?",(e['id'],))
            conn.execute("UPDATE errands SET status='cancelled' WHERE id=?",(e['id'],))
            if c["kind"] == "no_show":
                from . import exception_orders
                exception_orders.note_verified_no_show(conn, e["id"])
            kindlabel='确认未履约' if c['kind']=='no_show' else '确认交接损坏'
            conn.execute("INSERT INTO course_sanctions(user_id,kind,reason,credit_delta,related_case_id) VALUES(?,'deposit_forfeit',?,-30,?)",
                         (c['runner_id'],kindlabel+'：'+d.note.strip(),case_id))
            credit_event(conn,c['runner_id'],-30,kindlabel,e['id'])
        conn.execute("UPDATE course_cases SET status=?,admin_note=?,decided_at=datetime('now') WHERE id=?",
                     ('confirmed' if d.confirmed else 'dismissed',d.note.strip(),case_id))
        conn.commit()
        return {"id":case_id,"status":"confirmed" if d.confirmed else "dismissed", "message":"裁定已记录"}
    except Exception:
        conn.rollback();raise
    finally:conn.close()


# ----------------- task 3: credit, bilateral rating integration & appeals -----------------
class RatingInput(BaseModel):
    user_id:int
    errand_id:int
    score:int=Field(ge=1,le=5)

@router.post('/api/course/ratings')
def submit_rating(r:RatingInput):
    conn=db.get_conn()
    try:
        begin(conn)
        e=require_errand(conn,r.errand_id)
        if e['status']!='delivered':fail(409,"任务完成后才能评价")
        if r.user_id==e['requester_id']:target=e['runner_id']
        elif r.user_id==e['runner_id']:target=e['requester_id']
        else:fail(403,"只有任务双方可互评")
        if conn.execute("SELECT 1 FROM course_ratings WHERE errand_id=? AND from_id=?",(r.errand_id,r.user_id)).fetchone():
            fail(409,"本任务你已经评价过")
        conn.execute("INSERT INTO course_ratings(errand_id,from_id,to_id,score) VALUES(?,?,?,?)",
                     (r.errand_id,r.user_id,target,r.score))
        delta={1:-6,2:-3,3:0,4:1,5:2}[r.score]
        credit_event(conn,target,delta,f"收到任务互评：{r.score}星",r.errand_id)
        if delta < 0:
            conn.execute("INSERT INTO course_sanctions(user_id,kind,reason,credit_delta) VALUES(?,'rating_penalty',?,?)",
                         (target,f'低星评价扣分：任务 #{r.errand_id} · {r.score} 星',delta))
        conn.commit()
        return {"ok":True,"credit_change":delta}
    except Exception:
        conn.rollback();raise
    finally:conn.close()

class AppealInput(BaseModel):
    user_id:int
    sanction_id:int
    reason:str=Field(min_length=8,max_length=2000)

class AppealDecision(BaseModel):
    key:str
    approved:bool
    note:str=Field(min_length=8,max_length=2000)

@router.post('/api/course/appeals')
def file_appeal(a:AppealInput):
    conn=db.get_conn()
    try:
        begin(conn)
        require_user(conn,a.user_id)
        sanction=conn.execute("SELECT * FROM course_sanctions WHERE id=?",(a.sanction_id,)).fetchone()
        if not sanction:fail(404,"处罚记录不存在")
        if sanction['user_id']!=a.user_id:fail(403,"不能代他人申诉")
        if sanction['status']!='active':fail(409,"该处罚已撤销")
        if conn.execute("SELECT 1 FROM course_appeals WHERE sanction_id=? AND user_id=?",(a.sanction_id,a.user_id)).fetchone():
            fail(409,"该处罚已经申诉过")
        cur=conn.execute("INSERT INTO course_appeals(sanction_id,user_id,reason) VALUES(?,?,?)",
                         (a.sanction_id,a.user_id,a.reason.strip()))
        conn.commit();return {"id":cur.lastrowid,"status":"pending"}
    except Exception:
        conn.rollback();raise
    finally:conn.close()

@router.get('/api/course/appeals')
def my_appeals(user_id:int):
    conn=db.get_conn()
    try:
        require_user(conn,user_id)
        return [dict(r) for r in conn.execute("SELECT * FROM course_appeals WHERE user_id=? ORDER BY id DESC",(user_id,))]
    finally:conn.close()

@router.get('/api/course/admin/appeals')
def admin_appeals(key:str):
    require_admin(key)
    conn=db.get_conn()
    try:return [dict(r) for r in conn.execute(
            "SELECT a.*,s.kind,s.reason AS penalty_reason FROM course_appeals a JOIN course_sanctions s ON s.id=a.sanction_id ORDER BY a.id DESC LIMIT 100")]
    finally:conn.close()

@router.post('/api/course/admin/appeals/{appeal_id}/decision')
def decide_appeal(appeal_id:int,d:AppealDecision):
    require_admin(d.key)
    conn=db.get_conn()
    try:
        begin(conn)
        a=conn.execute("SELECT * FROM course_appeals WHERE id=?",(appeal_id,)).fetchone()
        if not a:fail(404,"申诉不存在")
        if a['status']!='pending':fail(409,"申诉已经处理过")
        s=conn.execute("SELECT * FROM course_sanctions WHERE id=?",(a['sanction_id'],)).fetchone()
        if d.approved:
            if s['status']!='active':fail(409,"处罚已经撤销")
            conn.execute("UPDATE course_sanctions SET status='reversed' WHERE id=?",(s['id'],))
            # Reverse original credit penalty; do not erase the audit trail.
            if s['credit_delta']:
                credit_event(conn,s['user_id'],-s['credit_delta'],f"申诉成功：撤销处罚 #{s['id']}")
            if s['kind']=='deposit_forfeit' and s['related_case_id']:
                c=conn.execute("SELECT * FROM course_cases WHERE id=?",(s['related_case_id'],)).fetchone()
                esc=conn.execute("SELECT * FROM course_escrows WHERE errand_id=?",(c['errand_id'],)).fetchone()
                if esc['runner_deposit_state']=='forfeited':
                    pool=conn.execute("SELECT cents FROM course_platform_funds WHERE id=1").fetchone()['cents']
                    if pool<esc['runner_deposit_cents']:fail(409,"平台模拟资金池不足，需管理员人工处理")
                    conn.execute("UPDATE course_platform_funds SET cents=cents-? WHERE id=1",(esc['runner_deposit_cents'],))
                    update_balance(conn,s['user_id'],esc['runner_deposit_cents'])
                    conn.execute("UPDATE course_escrows SET runner_deposit_state='restored' WHERE errand_id=?",(c['errand_id'],))
        conn.execute("UPDATE course_appeals SET status=?,admin_note=?,decided_at=datetime('now') WHERE id=?",
                     ('approved' if d.approved else 'rejected',d.note.strip(),appeal_id))
        conn.commit()
        return {"id":appeal_id,"status":"approved" if d.approved else 'rejected'}
    except Exception:
        conn.rollback();raise
    finally:conn.close()


# ----------------- task 4: explicit warning, suspend, block -----------------
class AdminSanction(BaseModel):
    key:str
    user_id:int
    kind:str
    reason:str=Field(min_length=8,max_length=2000)

@router.post('/api/course/admin/sanctions')
def admin_sanction(d:AdminSanction):
    require_admin(d.key)
    if d.kind not in ('warning','suspend','block'):fail(400,"仅支持 warning/suspend/block")
    conn=db.get_conn()
    try:
        begin(conn)
        require_user(conn,d.user_id)
        expires=(datetime.now(timezone.utc)+timedelta(days=SUSPEND_DAYS)).strftime('%Y-%m-%d %H:%M:%S') if d.kind=='suspend' else None
        cur=conn.execute("INSERT INTO course_sanctions(user_id,kind,reason,expires_at) VALUES(?,?,?,?)",
                         (d.user_id,d.kind,d.reason.strip(),expires))
        conn.commit();return {"id":cur.lastrowid,"risk_status":d.kind}
    except Exception:
        conn.rollback();raise
    finally:conn.close()

@router.get('/api/course/credit/{uid}')
def user_credit(uid:int):
    conn=db.get_conn()
    try:return profile(conn,uid)
    finally:conn.close()

@router.get('/api/course/admin/overview')
def overview(key:str):
    require_admin(key)
    conn=db.get_conn()
    try:
        users=[dict(r) for r in conn.execute('SELECT id,name FROM users ORDER BY id DESC LIMIT 100')]
        for user in users:
            state,s=risk_status(conn,user['id'])
            user.update(score=s,risk_status=state)
        pool=conn.execute('SELECT cents FROM course_platform_funds WHERE id=1').fetchone()[0]
        return {'users':users,'platform_pool_rmb':money(pool)}
    finally:conn.close()

@router.get('/course-admin')
def course_admin_page():
    return FileResponse(ROOT/'static'/'course_admin.html',media_type='text/html')

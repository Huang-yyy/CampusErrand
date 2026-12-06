"""Run after installing dependencies: python -m pytest -q tests/test_course_features.py
Uses an isolated temporary SQLite database. Never touches real campus_errand.db.
"""
from __future__ import annotations
import io
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import course_features as cf


def connect(path):
    con=sqlite3.connect(str(path))
    con.row_factory=sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    return con

@pytest.fixture
def env(monkeypatch,tmp_path):
    file=tmp_path/'test.db'
    con=connect(file)
    con.executescript('''
      CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, balance REAL NOT NULL DEFAULT 100.0);
      CREATE TABLE errands (
        id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT,description TEXT,category TEXT,size TEXT,pickup TEXT,
        delivery TEXT,bounty REAL,status TEXT,requester_id INTEGER,runner_id INTEGER,pickup_code TEXT,
        content TEXT,audit_status TEXT,audit_note TEXT,tags TEXT,accepted_at TEXT,delivered_at TEXT,audited_at TEXT
      );
      INSERT INTO users(id,name,balance) VALUES(1,'Requester',100.00),(2,'Runner',100.00),(3,'Other',100.00);
    ''')
    cf.migrate(con)
    from app import exception_orders as eo
    eo.migrate(con)
    con.close()
    monkeypatch.setattr(cf.db,'get_conn',lambda:connect(file))
    monkeypatch.setattr(cf.audit_rules,'review',lambda x:{'status':'approved','note':'OK'})
    monkeypatch.setattr(cf,'PRIVATE_PHOTOS',tmp_path/'photos')
    monkeypatch.setattr(cf,'DEPOSIT_CENTS',500)
    monkeypatch.setattr(cf,'ADMIN_KEY','testsecret')
    app=FastAPI();app.include_router(cf.router)
    client=TestClient(app)
    return file,client


def post_task():
    return cf.post_errand(SimpleNamespace(title='Pick up parcel',description='',category='parcel',size='small',
        pickup='Courier outlet',delivery='Dorm',bounty=8.0,requester_id=1,pickup_code='CODE777',
        content='Clothes',tags=['fragile'],item_number='ITEM-0007'))['id']

def accept(eid):
    return cf.accept_errand(eid,SimpleNamespace(user_id=2))

def balance(file,uid):
    con=connect(file)
    try:return con.execute('SELECT balance FROM users WHERE id=?',(uid,)).fetchone()[0]
    finally:con.close()

def photo():
    im=Image.new('RGB',(25,25),color='green')
    buf=io.BytesIO();im.save(buf,format='PNG');return buf.getvalue()

def handover(client,eid,number='ITEM-0007',code='CODE777',uid=2):
    return client.post(f'/api/errands/{eid}/handover',
                       data={'user_id':str(uid),'item_number':number,'pickup_code':code,'note':'照片测试'},
                       files={'photo':('parcel.png',photo(),'image/png')})


def test_handover_requires_both_codes_and_photo(env):
    file,c=env;eid=post_task();accept(eid)
    assert balance(file,1)==92
    assert balance(file,2)==95
    assert handover(c,eid,number='WRONG').status_code==400
    assert handover(c,eid,code='WRONG').status_code==400
    assert handover(c,eid,uid=3).status_code==403
    r=handover(c,eid)
    assert r.status_code==200, r.text
    assert r.json()['status']=='pending_review'
    assert handover(c,eid).status_code==409
    assert c.get(f'/api/errands/{eid}/handover/photo?user_id=3').status_code==403
    assert c.get(f'/api/errands/{eid}/handover/photo?user_id=1').status_code==200
    assert c.post(f'/api/errands/{eid}/handover/review',json={'user_id':2,'approved':True}).status_code==403
    yes=c.post(f'/api/errands/{eid}/handover/review',json={'user_id':1,'approved':True})
    assert yes.status_code==200,yes.text
    assert balance(file,1)==92  # bounty was frozen on post, never charged twice
    assert balance(file,2)==108 # receives 8 bounty + 5 returned deposit
    assert c.post(f'/api/errands/{eid}/handover/review',json={'user_id':1,'approved':True}).status_code==409
    con=connect(file)
    try:
        esc=con.execute('SELECT * FROM course_escrows WHERE errand_id=?',(eid,)).fetchone()
        assert esc['bounty_state']=='released' and esc['runner_deposit_state']=='returned'
    finally:con.close()


def test_reject_and_resubmit_keeps_both_photos(env):
    file,c=env;eid=post_task();accept(eid)
    assert handover(c,eid).status_code==200
    rejected=c.post(f'/api/errands/{eid}/handover/review',json={'user_id':1,'approved':False,'reason':'物品照片模糊'})
    assert rejected.status_code==200
    assert handover(c,eid).status_code==200
    con=connect(file)
    try:assert con.execute('SELECT COUNT(*) FROM course_photos WHERE errand_id=?',(eid,)).fetchone()[0]==2
    finally:con.close()
    assert balance(file,2)==95 # still held, no premature settlement


def test_verified_no_show_and_successful_appeal(env):
    file,c=env;eid=post_task();accept(eid)
    case=c.post('/api/course/cases',json={'user_id':1,'errand_id':eid,'kind':'no_show',
        'evidence_note':'约定交接日期未出现并且聊天记录中承认没有到场。'})
    assert case.status_code==200,case.text
    assert balance(file,2)==95
    id=case.json()['id']
    assert c.post(f'/api/course/admin/cases/{id}/decision',json={'key':'wrong','confirmed':True,'note':'证据已经充分核对'}).status_code==403
    good=c.post(f'/api/course/admin/cases/{id}/decision',json={'key':'testsecret','confirmed':True,
        'note':'核查聊天记录与时间证明未按约交接'})
    assert good.status_code==200,good.text
    assert balance(file,1)==100 # refund frozen reward
    assert balance(file,2)==95 # forfeited 5
    assert c.post(f'/api/course/admin/cases/{id}/decision',json={'key':'testsecret','confirmed':True,'note':'重复试验防护的证据说明'}).status_code==409
    prof=c.get('/api/course/credit/2').json()
    assert prof['score']==70
    sanction=[s for s in prof['sanctions'] if s['kind']=='deposit_forfeit'][0]
    appeal=c.post('/api/course/appeals',json={'user_id':2,'sanction_id':sanction['id'],
        'reason':'本人已经按时到达，确有在场证据，恳请重审'}).json()
    decided=c.post(f"/api/course/admin/appeals/{appeal['id']}/decision",json={
        'key':'testsecret','approved':True,'note':'复核后视频证明已到场，原处罚撤销'})
    assert decided.status_code==200,decided.text
    assert balance(file,2)==100
    assert c.get('/api/course/admin/overview?key=testsecret').json()['platform_pool_rmb']==0
    assert c.get('/api/course/credit/2').json()['score']==100
    assert c.get('/api/course/credit/2').json()['risk_status']=='normal'
    assert c.post(f"/api/course/admin/appeals/{appeal['id']}/decision",json={
        'key':'testsecret','approved':True,'note':'重复请求需要失败'}).status_code==409


def test_warning_suspend_block_and_appeal(env):
    file,c=env;eid=post_task()
    sanction=c.post('/api/course/admin/sanctions',json={'key':'testsecret','user_id':2,
        'kind':'suspend','reason':'七日暂停以便平台查验近期多项投诉'})
    assert sanction.status_code==200
    try:
        accept(eid)
        assert False,'Suspended runner must not accept'
    except Exception as exc:
        from fastapi import HTTPException
        assert isinstance(exc,HTTPException) and exc.status_code==403
    appeal=c.post('/api/course/appeals',json={'user_id':2,'sanction_id':sanction.json()['id'],
        'reason':'相关事实已经澄清，申请撤销临时停单处罚'}).json()
    assert c.post(f"/api/course/admin/appeals/{appeal['id']}/decision",json={
        'key':'testsecret','approved':True,'note':'审查记录后发现证据错误，撤销暂停'}).status_code==200
    assert accept(eid)['status']=='accepted'


def test_bilateral_ratings_score_credit(env):
    file,c=env;eid=post_task();accept(eid);handover(c,eid)
    c.post(f'/api/errands/{eid}/handover/review',json={'user_id':1,'approved':True})
    r=c.post('/api/course/ratings',json={'user_id':1,'errand_id':eid,'score':5})
    assert r.status_code==200
    assert c.post('/api/course/ratings',json={'user_id':2,'errand_id':eid,'score':2}).status_code==200
    assert c.get('/api/course/credit/1').json()['score']==97
    assert c.get('/api/course/credit/2').json()['score']==100
    assert c.post('/api/course/ratings',json={'user_id':1,'errand_id':eid,'score':1}).status_code==409


def test_reward_refund_on_manual_rejection_and_reapproval(env):
    file,c=env;eid=post_task()
    assert balance(file,1)==92
    rejected=cf.audit_decide(eid,SimpleNamespace(key='testsecret',decision='reject',note='申报材料需要进一步核对'))
    assert rejected['status']=='rejected' and balance(file,1)==100
    approved=cf.audit_decide(eid,SimpleNamespace(key='testsecret',decision='approve',note='人工复核材料已通过'))
    assert approved['status']=='open' and balance(file,1)==92
    # second approval must not freeze the bounty twice
    cf.audit_decide(eid,SimpleNamespace(key='testsecret',decision='approve',note='不应重复扣冻结款'))
    assert balance(file,1)==92


def test_old_preinstallation_order_locks_on_accept(env):
    file,c=env
    con=connect(file)
    try:
        cur=con.execute("INSERT INTO errands(title,description,category,size,pickup,delivery,bounty,requester_id,pickup_code,content,audit_status,status,item_number) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ('Old parcel','','parcel','small','Outlet','Dorm',9.0,1,'OLD9','Clothes','approved','open','OLD-ITEM'))
        eid=cur.lastrowid
        con.commit()
    finally:con.close()
    assert cf.accept_errand(eid,SimpleNamespace(user_id=2))['status']=='accepted'
    assert balance(file,1)==91
    assert balance(file,2)==95


def test_low_rating_is_appealable(env):
    file,c=env;eid=post_task();accept(eid)
    assert handover(c,eid).status_code==200
    assert c.post(f'/api/errands/{eid}/handover/review',json={'user_id':1,'approved':True}).status_code==200
    assert c.post('/api/course/ratings',json={'user_id':1,'errand_id':eid,'score':1}).status_code==200
    penalties=[x for x in c.get('/api/course/credit/2').json()['sanctions'] if x['kind']=='rating_penalty']
    assert len(penalties)==1
    appeal=c.post('/api/course/appeals',json={'user_id':2,'sanction_id':penalties[0]['id'],
        'reason':'实际服务符合要求，评分可能误操作请审核'}).json()
    result=c.post(f"/api/course/admin/appeals/{appeal['id']}/decision",json={'key':'testsecret',
        'approved':True,'note':'确认原用户评分为误操作，恢复被扣信用分'})
    assert result.status_code==200
    assert c.get('/api/course/credit/2').json()['score']==100

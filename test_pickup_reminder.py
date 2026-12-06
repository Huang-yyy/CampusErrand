# -*- coding: utf-8 -*-
"""取件码有效期 + 到期前提醒端到端测试。"""
import json
import os
import sqlite3
import time
import urllib.request
import urllib.error

BASE = 'http://127.0.0.1:8000'
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app', 'campus_errand.db')


def call(method, path, data=None):
    kw = {'method': method}
    if data is not None:
        kw['data'] = json.dumps(data).encode('utf-8')
        kw['headers'] = {'Content-Type': 'application/json'}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, **kw)) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def find_errand(viewer_id, eid):
    s, lst = call('GET', '/api/errands?viewer_id=%d' % viewer_id)
    assert s == 200, (s, lst)
    return next((x for x in lst if x['id'] == eid), None)


UNIQ = str(int(time.time() * 1000))[-9:]
print('=' * 60)
print('取件码有效期到期提醒测试')
print('=' * 60)

# 1) 有效期参数校验
_, pub = call('POST', '/api/register', {'name': '提醒发布方', 'student_id': 'exp-pub-' + UNIQ})
_, run = call('POST', '/api/register', {'name': '提醒接单者', 'student_id': 'exp-run-' + UNIQ})
_, other = call('POST', '/api/register', {'name': '提醒路人', 'student_id': 'exp-other-' + UNIQ})

base_errand = {
    'title': '取件码有效期测试', 'content': '书本一袋', 'category': 'parcel',
    'size': 'medium', 'bounty': 8, 'requester_id': pub['id'], 'pickup': '横琴菜鸟驿站',
}
s, r = call('POST', '/api/errands', dict(base_errand, pickup_valid_minutes=0))
print('有效期 0 分钟 ->', s, r.get('detail'))
assert s == 400
s, r = call('POST', '/api/errands', dict(base_errand, pickup_valid_minutes=10081))
print('有效期 10081 分钟 ->', s, r.get('detail'))
assert s == 400

# 2) 正常发单:120 分钟有效期;接单后生成到期时间
s, e = call('POST', '/api/errands', dict(base_errand, pickup_valid_minutes=120))
assert s == 200 and e['pickup_valid_minutes'] == 120, e
eid = e['id']
s, e = call('POST', '/api/errands/%d/accept' % eid, {'user_id': run['id']})
assert s == 200 and e['status'] == 'accepted'
print('订单 %d 已接单,有效期字段=%s 分钟' % (eid, e['pickup_valid_minutes']))

# 3) 接单者可见到期时间与倒计时;120 分钟有效期正好进入 2 小时提醒阈值
row = find_errand(run['id'], eid)
print('接单者视角: 到期=%s | 剩余=%s 秒 | 提醒=%s'
      % (row['pickup_code_expires_at'], row['pickup_code_remaining_seconds'],
         row['pickup_code_reminder']))
assert row['pickup_code'] and row['pickup_code_expires_at']
assert 7000 <= row['pickup_code_remaining_seconds'] <= 7200
assert row['pickup_code_reminder'] == 'expiring'

# 4) 剩余 6 小时:尚未进入提醒窗口
conn = sqlite3.connect(DB)
conn.execute("UPDATE errands SET pickup_code_expires_at=datetime('now','+6 hours') WHERE id=?",
             (eid,))
conn.commit()
row = find_errand(run['id'], eid)
print('剩余约 6 小时: 提醒状态=%s (应为 None)' % row['pickup_code_reminder'])
assert row['pickup_code_reminder'] is None

# 5) 剩余 30 分钟:显示到期前提醒
conn.execute("UPDATE errands SET pickup_code_expires_at=datetime('now','+30 minutes') WHERE id=?",
             (eid,))
conn.commit()
row = find_errand(run['id'], eid)
print('剩余约 30 分钟: 提醒状态=%s 剩余=%s 秒'
      % (row['pickup_code_reminder'], row['pickup_code_remaining_seconds']))
assert row['pickup_code_reminder'] == 'expiring'
assert 1700 <= row['pickup_code_remaining_seconds'] <= 1800

# 6) 已过期:显示 expired
conn.execute("UPDATE errands SET pickup_code_expires_at=datetime('now','-1 minutes') WHERE id=?",
             (eid,))
conn.commit()
row = find_errand(run['id'], eid)
print('已过期: 提醒状态=%s 剩余=%s 秒' % (row['pickup_code_reminder'],
                                         row['pickup_code_remaining_seconds']))
assert row['pickup_code_reminder'] == 'expired'
assert row['pickup_code_remaining_seconds'] < 0
conn.close()

# 7) 发布方同样能看到有效期与提醒
row = find_errand(pub['id'], eid)
print('发布方视角: 到期=%s | 提醒=%s' % (row['pickup_code_expires_at'],
                                         row['pickup_code_reminder']))
assert row['pickup_code_expires_at'] and row['pickup_code_reminder'] == 'expired'

# 8) 非参与者:取件码、到期时间、提醒状态全部脱敏
row = find_errand(other['id'], eid)
print('路人视角: 取件码=%s 到期=%s 剩余=%s 提醒=%s'
      % (row['pickup_code'], row['pickup_code_expires_at'],
         row['pickup_code_remaining_seconds'], row['pickup_code_reminder']))
assert row['pickup_code'] is None
assert row['pickup_code_expires_at'] is None
assert row['pickup_code_remaining_seconds'] is None
assert row['pickup_code_reminder'] is None

print('=' * 60)
print('✅ 取件码有效期与到期前提醒测试全部通过')

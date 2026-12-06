# -*- coding: utf-8 -*-
"""送达满意度双向评分端到端接口测试。"""
import json
import time
import urllib.request
import urllib.error

BASE = 'http://127.0.0.1:8000'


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


UNIQ = str(int(time.time() * 1000))[-9:]
print('=' * 60)
print('送达满意度双向评分测试')
print('=' * 60)

# 1) 两个参与者 + 一个无关用户
_, pub = call('POST', '/api/register', {'name': '评分发布方', 'student_id': 'rate-pub-' + UNIQ})
_, run = call('POST', '/api/register', {'name': '评分接单者', 'student_id': 'rate-run-' + UNIQ})
_, other = call('POST', '/api/register', {'name': '无关用户', 'student_id': 'rate-other-' + UNIQ})
print('用户:', pub['id'], run['id'], other['id'])

# 2) 发单 -> 接单 -> 送达
_, e = call('POST', '/api/errands', {
    'title': '双向评分测试单', 'content': '书本一袋', 'category': 'parcel',
    'size': 'medium', 'bounty': 8, 'requester_id': pub['id'],
    'pickup': '横琴菜鸟驿站', 'tags': ['测试'],
})
assert e['status'] == 'open', e
_, e = call('POST', '/api/errands/%d/accept' % e['id'], {'user_id': run['id']})
assert e['status'] == 'accepted', e
_, e = call('POST', '/api/errands/%d/deliver' % e['id'], {'user_id': run['id']})
assert e['status'] == 'delivered', e
eid = e['id']
print('订单 %d 已送达' % eid)

# 3) 送达前不可评分(另建一单)
_, e2 = call('POST', '/api/errands', {
    'title': '未送达评分拦截', 'content': '文件', 'category': 'print',
    'size': 'small', 'bounty': 5, 'requester_id': pub['id'], 'pickup': '打印店',
})
s, r = call('POST', '/api/errands/%d/ratings' % e2['id'],
            {'from_id': pub['id'], 'score': 5, 'comment': ''})
print('未送达评分 ->', s, r.get('detail'))
assert s == 400

# 4) 非参与者不能评分
s, r = call('POST', '/api/errands/%d/ratings' % eid,
            {'from_id': other['id'], 'score': 5, 'comment': '路人评价'})
print('非参与者评分 ->', s, r.get('detail'))
assert s == 403

# 5) 分值越界
s, r = call('POST', '/api/errands/%d/ratings' % eid,
            {'from_id': pub['id'], 'score': 6, 'comment': ''})
print('6 星评分 ->', s, r.get('detail'))
assert s == 400

# 6) 双向评分
s, r1 = call('POST', '/api/errands/%d/ratings' % eid,
             {'from_id': pub['id'], 'score': 5, 'comment': '送达很快，态度好'})
print('发布方评接单者 ->', s, r1.get('score'), '星 /', r1.get('to_name'))
assert s == 200 and r1['score'] == 5 and r1['to_id'] == run['id']

s, r2 = call('POST', '/api/errands/%d/ratings' % eid,
             {'from_id': run['id'], 'score': 4, 'comment': '取件码清楚，沟通顺畅'})
print('接单者评发布方 ->', s, r2.get('score'), '星 /', r2.get('to_name'))
assert s == 200 and r2['score'] == 4 and r2['to_id'] == pub['id']

# 7) 重复评分拦截
s, r = call('POST', '/api/errands/%d/ratings' % eid,
            {'from_id': pub['id'], 'score': 3, 'comment': '再评一次'})
print('重复评分 ->', s, r.get('detail'))
assert s == 400

# 8) 参与者可查看双向结果
s, view = call('GET', '/api/errands/%d/ratings?viewer_id=%d' % (eid, pub['id']))
print('发布方查看 ->', s, '| 我给 TA', view['my_rating']['score'],
      '星 | TA 给我', view['other_rating']['score'], '星')
assert s == 200 and view['my_rating']['score'] == 5 and view['other_rating']['score'] == 4

# 9) 非参与者不可查看
s, r = call('GET', '/api/errands/%d/ratings?viewer_id=%d' % (eid, other['id']))
print('非参与者查看 ->', s)
assert s == 403

# 10) 用户信誉汇总
s, u1 = call('GET', '/api/user/%d' % run['id'])
s, u2 = call('GET', '/api/user/%d' % pub['id'])
print('接单者信誉: %s星 / %d次 | 发布方信誉: %s星 / %d次'
      % (u1['rating_avg'], u1['rating_count'], u2['rating_avg'], u2['rating_count']))
assert u1['rating_avg'] == 5.0 and u1['rating_count'] == 1
assert u2['rating_avg'] == 4.0 and u2['rating_count'] == 1

# 11) 列表接口带出双方评分状态
s, lst = call('GET', '/api/errands?viewer_id=%d' % pub['id'])
row = next(x for x in lst if x['id'] == eid)
print('列表评分状态: my_rating=%s, other_rating=%s'
      % (row['my_rating']['score'], row['other_rating']['score']))
assert row['my_rating']['score'] == 5 and row['other_rating']['score'] == 4

print('=' * 60)
print('✅ 双向评分全部测试通过')

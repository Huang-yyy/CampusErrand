# -*- coding: utf-8 -*-
"""取件点导航端到端测试。"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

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
PICKUP = '横琴菜鸟驿站（口岸店）A区'
print('=' * 60)
print('取件点导航测试')
print('=' * 60)

# 1) 创建带中文/括号/空格的取件地址订单
s, user = call('POST', '/api/register', {'name': '导航测试用户', 'student_id': 'nav-' + UNIQ})
assert s == 200
s, e = call('POST', '/api/errands', {
    'title': '导航测试单', 'content': '书本一袋', 'category': 'parcel',
    'size': 'medium', 'bounty': 8, 'requester_id': user['id'], 'pickup': PICKUP,
})
assert s == 200, e
eid = e['id']
print('订单 %d 取件点: %s' % (eid, PICKUP))

# 2) 获取导航信息
s, nav = call('GET', '/api/errands/%d/navigation' % eid)
print('导航接口状态:', s)
assert s == 200
assert nav['pickup'] == PICKUP and nav['errand_id'] == eid
print('返回取件点:', nav['pickup'])

# 3) 校验三家地图链接与地址编码
encoded = urllib.parse.quote(PICKUP)
for key in ('amap', 'baidu', 'tencent', 'amap_web'):
    link = nav['links'].get(key)
    assert link and encoded in link, (key, link)
    decoded = urllib.parse.unquote(link)
    assert PICKUP in decoded, (key, decoded)
    print('  %-8s -> %s' % (key, link))

# 4) 不存在的订单返回 404
s, r = call('GET', '/api/errands/999999/navigation')
print('不存在订单 ->', s, r.get('detail'))
assert s == 404

# 5) 页面包含导航入口与弹窗代码
html = urllib.request.urlopen(BASE + '/').read().decode('utf-8')
for token in ('导航到取件点', 'function openNav', 'map-btn', 'copyPickup'):
    print('页面包含 %s: %s' % (token, token in html))
    assert token in html

print('=' * 60)
print('✅ 取件点导航测试全部通过')

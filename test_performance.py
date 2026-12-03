# -*- coding: utf-8 -*-
"""性能测试:300 条开放订单下,任务大厅列表接口的响应时间。

做法:临时数据库 + TestClient(服务端处理耗时,不含网络与浏览器渲染),
造 20 个用户、300 条已审核通过的开放订单,对 GET /api/errands 多轮计时。
验收线(实施方案):平均处理耗时 < 3 秒。

运行:  python test_performance.py
"""

import os
import sys
import time
import tempfile
import statistics

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from app import db as dbmod  # noqa: E402

TMP = tempfile.mkdtemp()
dbmod.DB_PATH = os.path.join(TMP, "perf.db")
dbmod.init_db()

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

c = TestClient(app)

N_USERS = 20
N_ORDERS = 300
THRESHOLD_S = 3.0
ROUNDS = 5

PICKUPS = ["校内菜鸟驿站（生活区店）", "西门菜鸟驿站", "第三食堂", "图书馆打印店", "近邻宝快递柜"]
CATEGORIES = ["parcel", "meal", "print", "shopping"]
SIZES = ["small", "medium", "large"]
TAGS = ["急单", "易碎", "生鲜", "重物", ""]

# ---- 造数据 ----
t0 = time.perf_counter()
uids = []
for i in range(N_USERS):
    r = c.post("/api/register", json={"name": f"同学{i:02d}", "student_id": f"1240{ i:06d}"})
    uids.append(r.json()["id"])

for i in range(N_ORDERS):
    uid = uids[i % N_USERS]
    c.post("/api/errands", json={
        "title": f"代取任务{i+1:03d}",
        "description": "性能测试种子订单",
        "category": CATEGORIES[i % len(CATEGORIES)],
        "size": SIZES[i % len(SIZES)],
        "pickup": PICKUPS[i % len(PICKUPS)],
        "delivery": "宿舍（生活区）",
        "bounty": 5 + (i % 10),
        "pickup_code": f"P{i:05d}",
        "requester_id": uid,
        "content": "文具和书本,包装完好",
        "tags": [TAGS[i % len(TAGS)]] if TAGS[i % len(TAGS)] else [],
    })
seed_s = time.perf_counter() - t0

# 确认库里开放订单数
open_count = len(c.get("/api/errands").json())

# ---- 计时:全量列表 ----
full_times = []
for _ in range(ROUNDS):
    t = time.perf_counter()
    resp = c.get("/api/errands")
    full_times.append(time.perf_counter() - t)
    assert resp.status_code == 200

# ---- 计时:带筛选(品类 + 标签 + 关键词)----
filter_times = []
for qs in ["?category=parcel", "?tag=%E6%80%A5%E5%8D%95", "?q=%E4%BB%A3%E5%8F%96"]:
    t = time.perf_counter()
    resp = c.get("/api/errands" + qs)
    filter_times.append((qs, time.perf_counter() - t, len(resp.json())))

avg = statistics.mean(full_times)
pmax = max(full_times)
ok = avg < THRESHOLD_S

print("=" * 78)
print("性能测试:任务大厅列表在 300 单规模下的服务端处理耗时")
print("=" * 78)
print(f"种子数据:{N_USERS} 个用户 / {N_ORDERS} 条订单,造数耗时 {seed_s:.2f}s")
print(f"接口返回开放订单数:{open_count}")
print("-" * 78)
print(f"全量列表 GET /api/errands,{ROUNDS} 轮:")
for i, t in enumerate(full_times, 1):
    print(f"  第{i}轮: {t*1000:8.1f} ms")
print(f"  平均: {avg*1000:.1f} ms   最慢: {pmax*1000:.1f} ms   验收线: {THRESHOLD_S*1000:.0f} ms")
print("-" * 78)
print("带筛选条件的查询:")
for qs, t, n in filter_times:
    print(f"  {qs:<28} {t*1000:8.1f} ms  返回 {n} 条")
print("-" * 78)
print(f"结论:平均 {avg*1000:.0f} ms < {THRESHOLD_S*1000:.0f} ms,{'达标 ✅' if ok else '不达标 ❌'}")
print("=" * 78)
sys.exit(0 if ok else 1)

# -*- coding: utf-8 -*-
"""权限矩阵测试(SEC-1.4 / SEC-1.5)。

两层:
  1) 单元层:直接测 VisibilityService 的角色 × 字段矩阵(不碰数据库);
  2) 集成层:用临时数据库 + TestClient 走真实接口,验证
     "同一条订单,三个不同的人看到的内容不一样",并且公开视角绝不泄露私有字段。

运行:  python test_visibility.py
输出:  矩阵表 + 断言统计 + 全绿/失败明细
"""

import os
import sys
import tempfile

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from app import visibility as V   # noqa: E402

PASS = FAIL = 0
FAILURES = []


def check(desc, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(desc)
        print(f"  ✗ FAIL: {desc}")


# ============ 1) 单元层:角色 × 私有字段矩阵 ============
ORDER = {
    "id": 1, "title": "帮取快递", "category": "parcel", "size": "medium",
    "pickup": "校内菜鸟驿站", "delivery": "宿舍（生活区）", "bounty": 8.0,
    "status": "open", "tags": "急单", "created_at": "2026-11-29 10:00",
    "requester_id": 100, "runner_id": None,
    "content": "玻璃水杯一个", "pickup_code": "A1B2C3", "audit_note": "已通过平台审核。",
    "requester": "陈同学",
}

expected = {
    # field: {role: 是否应可见}
    "content":      {V.ROLE_REQUESTER: True,  V.ROLE_ADMIN: True,  V.ROLE_BOUND_RUNNER: True,  V.ROLE_PUBLIC: False},
    "pickup_code":  {V.ROLE_REQUESTER: False, V.ROLE_ADMIN: False, V.ROLE_BOUND_RUNNER: True,  V.ROLE_PUBLIC: False},
    "audit_note":   {V.ROLE_REQUESTER: True,  V.ROLE_ADMIN: True,  V.ROLE_BOUND_RUNNER: False, V.ROLE_PUBLIC: False},
    "requester":    {V.ROLE_REQUESTER: True,  V.ROLE_ADMIN: True,  V.ROLE_BOUND_RUNNER: True,  V.ROLE_PUBLIC: False},
}

print("=" * 78)
print("权限矩阵(SEC-1.4 / 1.5)   ✓=可见  ·=不可见(值为 None)")
print("=" * 78)
print(f"{'字段':<14}{'下单人':<10}{'管理员':<10}{'接单跑腿员':<14}{'其他人':<10}")
print("-" * 78)

scenarios = {
    V.ROLE_REQUESTER:    (dict(ORDER), 100, False),
    V.ROLE_ADMIN:        (dict(ORDER), None, True),
    V.ROLE_BOUND_RUNNER: (dict(ORDER, status="accepted", runner_id=200), 200, False),
    V.ROLE_PUBLIC:       (dict(ORDER), 999, False),
}

views = {}
for role, (row, viewer, is_admin) in scenarios.items():
    views[role] = V.to_public(row, viewer_id=viewer, is_admin=is_admin)

for field in ("content", "pickup_code", "audit_note", "requester"):
    cells = []
    for role in (V.ROLE_REQUESTER, V.ROLE_ADMIN, V.ROLE_BOUND_RUNNER, V.ROLE_PUBLIC):
        got = views[role].get(field)
        visible = got is not None if field != "requester" else (got not in (None, V.MASK_NAME))
        cells.append("✓" if visible else "·")
        check(f"{field} 对 {role} 的可见性应为 {expected[field][role]},实际 {visible}",
              visible == expected[field][role])
    print(f"{field:<14}{cells[0]:<10}{cells[1]:<10}{cells[2]:<14}{cells[3]:<10}")

print()
print("公开字段(所有人可见):", ", ".join(V.PUBLIC_FIELDS))
for role, (row, viewer, is_admin) in scenarios.items():
    for f in V.PUBLIC_FIELDS:
        if f in row:
            check(f"公开字段 {f} 不应被裁剪({role})", views[role].get(f) == row[f])

# 公开视角绝不能带任何私有值
try:
    V.assert_no_private_leak(views[V.ROLE_PUBLIC])
    PASS += 1
except AssertionError as e:
    FAIL += 1
    FAILURES.append(str(e))
    print("  ✗ FAIL:", e)

# open 状态下,接单者(还没接)不能算作 bound_runner
open_view = V.to_public(dict(ORDER, runner_id=None), viewer_id=200)
check("open 状态下旁人不得看到取件码", open_view.get("pickup_code") is None)
check("open 状态下旁人不得看到申报内容", open_view.get("content") is None)
check("open 状态下旁人只能看到脱敏姓名", open_view.get("requester") == V.MASK_NAME)

# 未登记的新字段默认不输出(白名单 + 默认拒绝)
leak_probe = V.to_public(dict(ORDER, secret_note="内部备注"), viewer_id=999)
check("未登记字段不会自动出现在输出里", "secret_note" not in leak_probe)

# ============ 2) 集成层:真实接口 ============
print()
print("=" * 78)
print("集成测试(临时库 + TestClient):同一条订单,三个视角")
print("=" * 78)
try:
    from fastapi.testclient import TestClient
    tmpdir = tempfile.mkdtemp()
    from app import db as dbmod
    dbmod.DB_PATH = os.path.join(tmpdir, "test.db")
    dbmod.init_db()
    from app.main import app as fastapi_app

    c = TestClient(fastapi_app)

    def mk(name, sid):
        r = c.post("/api/register", json={"name": name, "student_id": sid})
        assert r.status_code in (200, 400), r.text
        return r.json()["id"] if r.status_code == 200 else \
            c.get("/api/errands").json()[0]["requester_id"]

    requester = c.post("/api/register", json={"name": "陈同学", "student_id": "1240002001"}).json()["id"]
    runner = c.post("/api/register", json={"name": "李同学", "student_id": "1240002002"}).json()["id"]
    stranger = c.post("/api/register", json={"name": "王同学", "student_id": "1240002003"}).json()["id"]

    er = c.post("/api/errands", json={
        "title": "帮取快递", "description": "晚上七点前", "category": "parcel",
        "size": "medium", "pickup": "校内菜鸟驿站（生活区店）", "delivery": "宿舍（生活区）",
        "bounty": 8, "pickup_code": "A1B2C3", "requester_id": requester,
        "content": "玻璃水杯一个", "tags": ["急单"],
    }).json()
    eid = er["id"]
    print(f"已建单 eid={eid}  audit={er['audit_status']}  status={er['status']}")

    # (a) 公开列表:陌生人视角
    lst = c.get(f"/api/errands?viewer_id={stranger}").json()
    row = [x for x in lst if x["id"] == eid][0]
    check("陌生人列表中不可见申报内容", row.get("content") is None)
    check("陌生人列表中不可见取件码", row.get("pickup_code") is None)
    check("陌生人看到的下单人姓名已脱敏", row.get("requester") == V.MASK_NAME)

    # (b) 下单人本人
    mine = c.get(f"/api/errand/{eid}?viewer_id={requester}").json()
    check("下单人能看到自己的申报内容", mine.get("content") == "玻璃水杯一个")
    check("下单人看不到取件码(write-once)", mine.get("pickup_code") is None)

    # (c) 接单后的跑腿员
    acc = c.post(f"/api/errands/{eid}/accept", json={"user_id": runner}).json()
    check("接单后跑腿员能看到取件码", acc.get("pickup_code") == "A1B2C3")
    check("接单后跑腿员能看到申报内容", acc.get("content") == "玻璃水杯一个")

    # (d) 管理员视角
    items = c.get("/api/audit/items?key=campus-platform").json()
    arow = [x for x in items if x["id"] == eid][0]
    check("管理员能看到申报内容", arow.get("content") == "玻璃水杯一个")
    check("管理员也看不到取件码", arow.get("pickup_code") is None)

except Exception as e:
    FAIL += 1
    FAILURES.append("集成测试异常: " + repr(e))
    print("  ✗ 集成测试异常:", repr(e))

# ============ 汇总 ============
print()
print("=" * 78)
print(f"断言统计:通过 {PASS} · 失败 {FAIL}")
if FAIL:
    print("失败明细:")
    for f in FAILURES:
        print("  -", f)
else:
    print("全部通过 ✅  —— 这张矩阵可以直接作为测试章节与隐私设计的证据")
print("=" * 78)
sys.exit(1 if FAIL else 0)

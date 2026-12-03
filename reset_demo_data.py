# -*- coding: utf-8 -*-
"""第二次 Pre 演示数据重置脚本。

作用:把演示库恢复成一套干净、可信、内地校园场景的演示数据:
  - 清掉历史测试垃圾(测试账号、横琴旧场景单、乱学号);
  - 5 个演示用户(假名假学号)+ 常跑路线;
  - 覆盖完整生命周期的订单:已结算 / 进行中(含取件码、私聊留痕)/
    待接大厅(多品类多标签)/ 审核驳回(违禁品、未申报)。

pre 前跑一次:  python reset_demo_data.py
重复运行安全:每次先整库备份,再清空重建。
"""

import os
import shutil
import sqlite3
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "app", "campus_errand.db")

# 1) 备份
bak = DB + ".bak_demo_reset_" + datetime.now().strftime("%Y%m%d_%H%M%S")
shutil.copy2(DB, bak)
print("已备份:", bak)

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA foreign_keys = OFF")

# 2) 清空(顺序无所谓,FK 已关)
for t in ("messages", "user_routes", "errands", "users"):
    conn.execute(f"DELETE FROM {t}")
# 重置自增
conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('messages','user_routes','errands','users')")

# 3) 演示用户(假名假学号,不上真实信息)
users = [
    # name, student_id, balance
    ("林同学", "2024010001", 94.0),    # 下单人
    ("陈同学", "2024010002", 106.0),   # 主力跑腿员
    ("周同学", "2024010003", 100.0),   # 跑腿员2
    ("吴同学", "2024010004", 100.0),   # 食堂路线
    ("郑同学", "2024010005", 100.0),   # 不顺路对照
]
for name, sid, bal in users:
    conn.execute("INSERT INTO users(name, student_id, balance) VALUES (?,?,?)",
                 (name, sid, bal))
uid = {name: i + 1 for i, (name, _, _) in enumerate(users)}

# 4) 常跑路线(内地校园取件点)
routes = {
    "陈同学": ["菜鸟驿站", "近邻宝", "第三食堂"],
    "周同学": ["菜鸟驿站", "快递柜"],
    "吴同学": ["第三食堂"],
    "郑同学": ["市区"],
}
for name, tags in routes.items():
    for tag in tags:
        conn.execute("INSERT OR IGNORE INTO user_routes(user_id, route_tag) VALUES (?,?)",
                     (uid[name], tag))

# 5) 订单。created_at 错开,大厅按时间倒序更自然
now = datetime.utcnow()


def ts(minutes_ago):
    return (now - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")


# (title, desc, category, size, pickup, delivery, bounty, status, requester, runner,
#  pickup_code, content, audit_status, audit_note, tags, created_min_ago, accepted_min_ago, delivered_min_ago)
errands = [
    ("帮取菜鸟驿站的包裹", "下午六点前取就行", "parcel", "medium",
     "校内菜鸟驿站（生活区店）", "宿舍（生活区）", 6, "delivered", "林同学", "陈同学",
     "A10238", "一箱矿泉水", "approved", "已通过平台审核。", "", 180, 170, 120),
    ("西门菜鸟急单-易碎", "麻烦轻拿轻放", "parcel", "small",
     "西门菜鸟驿站", "宿舍（生活区）", 8, "accepted", "林同学", "陈同学",
     "B77210", "玻璃水杯一个", "approved", "已通过平台审核。注意:易碎品请注明包装加固。",
     "急单,易碎", 90, 60, None),
    ("第三食堂代取外卖", "密封盒饭,到了电话联系", "meal", "small",
     "第三食堂", "宿舍（生活区）", 5, "open", "林同学", None,
     "C33091", "密封盒饭一份", "approved", "已通过平台审核。", "急单", 45, None, None),
    ("图书馆打印店代取资料", "A4 讲义约 20 页", "print", "small",
     "图书馆打印店", "宿舍（教学区）", 4, "open", "林同学", None,
     "D11820", "打印讲义一叠", "approved", "已通过平台审核。", "", 35, None, None),
    ("近邻宝快递柜代取", "小件,取件码接单后可见", "parcel", "small",
     "近邻宝快递柜", "宿舍（东区）", 5, "open", "林同学", None,
     "E90517", "文具一袋", "approved", "已通过平台审核。", "", 25, None, None),
    ("生活区驿站代取书本", "两本教材,不重", "parcel", "medium",
     "校内菜鸟驿站（生活区店）", "宿舍（生活区）", 7, "open", "周同学", None,
     "F44602", "专业教材两本", "approved", "已通过平台审核。", "", 15, None, None),
    # 审核驳回案例(只在审核后台可见,不进大厅)
    ("驿站代取", "", "parcel", "medium",
     "校内菜鸟驿站（生活区店）", "宿舍（生活区）", 6, "rejected", "林同学", None,
     "", "帮带两条香烟", "rejected",
     "申报内容命中平台审核规则,发布未通过(涉及物品:香烟、烟)。平台将不公开该信息。",
     "", 10, None, None),
    ("驿站代取包裹", "", "parcel", "medium",
     "西门菜鸟驿站", "宿舍（生活区）", 6, "rejected", "林同学", None,
     "", "", "rejected",
     "未填写包裹内容申报,发布未通过(请补充后再提交)", "", 8, None, None),
]

for (title, desc, cat, size, pickup, delivery, bounty, status, req, runner,
     code, content, audit, note, tags, ago, acc_ago, del_ago) in errands:
    conn.execute(
        "INSERT INTO errands(title, description, category, size, pickup, delivery, bounty, "
        "status, requester_id, runner_id, pickup_code, content, audit_status, audit_note, "
        "tags, created_at, accepted_at, delivered_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (title, desc, cat, size, pickup, delivery, bounty, status,
         uid[req], uid[runner] if runner else None, code or None, content,
         audit, note, tags, ts(ago),
         ts(acc_ago) if acc_ago else None,
         ts(del_ago) if del_ago else None))

# 6) 进行中订单的平台私聊(全程留痕)
accepted_eid = 2
conn.execute(
    "INSERT INTO messages(errand_id, from_id, to_id, body, created_at) VALUES (?,?,?,?,?)",
    (accepted_eid, uid["林同学"], uid["陈同学"], "你好,包裹在西门驿站货架第二层,取件码接单后能看到。", ts(55)))
conn.execute(
    "INSERT INTO messages(errand_id, from_id, to_id, body, created_at) VALUES (?,?,?,?,?)",
    (accepted_eid, uid["陈同学"], uid["林同学"], "收到,我顺路经过西门,大概二十分钟后到。", ts(50)))

conn.commit()

# 7) 验证
print("\n=== 重置结果 ===")
print("用户:", conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
print("订单:", conn.execute("SELECT COUNT(*) FROM errands").fetchone()[0])
for row in conn.execute("SELECT status, COUNT(*) n FROM errands GROUP BY status"):
    print(" ", row["status"], row["n"])
leftover = conn.execute(
    "SELECT COUNT(*) FROM errands WHERE pickup LIKE '%横琴%' OR title LIKE '%横琴%' "
    "OR delivery LIKE '%Qingtian%'").fetchone()[0]
print("旧场景(横琴)残留:", leftover)
print("私聊消息:", conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
conn.close()
print("\n完成。服务无需重启,刷新页面即可看到干净数据。")

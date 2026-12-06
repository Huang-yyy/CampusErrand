"""VisibilityService —— 项目里**唯一**被允许读取私有字段的地方。

设计原则:
1. **白名单 + 默认拒绝**:只有 PUBLIC_FIELDS 里的字段无条件输出;私有字段必须
   在 POLICY 里显式声明"哪个角色可读",没声明的一律不出现。
2. **单一决策点**:所有返回订单数据的接口都必须经过 `to_public()`,
   新增页面/新接口无法绕过它 —— 想泄露字段必须改这个文件,一目了然、可审计。
3. **角色由数据本身决定**:不用前端传"我是谁",而是用 viewer_id 与订单的
   requester_id / runner_id / status 现算,避免客户端伪造角色。

对应需求:SEC-1.4 / SEC-1.5(隐私与三方可见)+ REQ-3.3(先审后发)。
"""

from __future__ import annotations

# ---------------- 角色 ----------------
ROLE_REQUESTER = "requester"        # 下单人本人
ROLE_ADMIN = "admin"                # 平台审核管理员
ROLE_BOUND_RUNNER = "bound_runner"  # 接单后的绑定跑腿员
ROLE_PUBLIC = "public"              # 其他所有人(含未接单的跑腿员)

ROLES = (ROLE_REQUESTER, ROLE_ADMIN, ROLE_BOUND_RUNNER, ROLE_PUBLIC)

# ---------------- 私有字段策略表 ----------------
# True = 该角色可读;未列出的角色 = 不可读。
POLICY: dict[str, dict[str, bool]] = {
    # 包裹申报内容:下单人、管理员、接单后的跑腿员可见(他要知道自己带的是什么)
    "content": {
        ROLE_REQUESTER: True,
        ROLE_ADMIN: True,
        ROLE_BOUND_RUNNER: True,
        ROLE_PUBLIC: False,
    },
    # 取件码:write-once。连下单人自己都不回显(他本来就有),
    # 管理员也读不到,只有接单后的绑定跑腿员能拿到。
    "pickup_code": {
        ROLE_REQUESTER: False,
        ROLE_ADMIN: False,
        ROLE_BOUND_RUNNER: True,
        ROLE_PUBLIC: False,
    },
    # 审核备注(含驳回原因):给下单人一个解释,给管理员留痕;跑腿员无需知道
    "audit_note": {
        ROLE_REQUESTER: True,
        ROLE_ADMIN: True,
        ROLE_BOUND_RUNNER: False,
        ROLE_PUBLIC: False,
    },
    # 下单人真实姓名:仅参与者(下单人本人、接单后的跑腿员)与管理员可见
    "requester": {
        ROLE_REQUESTER: True,
        ROLE_ADMIN: True,
        ROLE_BOUND_RUNNER: True,
        ROLE_PUBLIC: False,
    },
    # 取件码到期时间与有效期:与取件码同级别,仅参与者可见,路人一律 None
    "pickup_code_expires_at": {
        ROLE_REQUESTER: True,
        ROLE_ADMIN: False,
        ROLE_BOUND_RUNNER: True,
        ROLE_PUBLIC: False,
    },
    "pickup_valid_minutes": {
        ROLE_REQUESTER: True,
        ROLE_ADMIN: False,
        ROLE_BOUND_RUNNER: True,
        ROLE_PUBLIC: False,
    },
}

# ---------------- 公开字段白名单 ----------------
# 公开快照:任何人在任务大厅都能看到,不含任何申报/凭据信息。
PUBLIC_FIELDS = (
    "id",
    "title",
    "description",
    "category",
    "size",
    "pickup",
    "delivery",
    "bounty",
    "status",
    "tags",
    "created_at",
    "accepted_at",
    "delivered_at",
    "audit_status",
    "requester_id",
    "runner_id",
)

# 需要脱敏展示的占位值
MASK_NAME = "某同学"


def role_of(errand: dict, viewer_id: int | None, is_admin: bool = False) -> str:
    """根据订单数据与访问者现算角色 —— 不接受客户端自报角色。"""
    if is_admin:
        return ROLE_ADMIN
    if viewer_id is None:
        return ROLE_PUBLIC
    if errand.get("requester_id") == viewer_id:
        return ROLE_REQUESTER
    # 只有"已接单"才算绑定跑腿员;open 状态下 runner_id 为空
    if errand.get("runner_id") is not None and errand.get("runner_id") == viewer_id \
            and errand.get("status") != "open":
        return ROLE_BOUND_RUNNER
    return ROLE_PUBLIC


def can_read(field: str, role: str) -> bool:
    """某个角色能否读取某个私有字段。未在策略表登记的字段一律 False。"""
    return bool(POLICY.get(field, {}).get(role, False))


def to_public(errand: dict, viewer_id: int | None = None,
              is_admin: bool = False) -> dict:
    """把一行订单数据裁剪成"这个访问者该看到的样子"。

    - 公开字段:原样输出;
    - 私有字段:按 POLICY 决定是否输出,不可读的统一置 None(保持字段存在,
      前端不用改判断逻辑);
    - 管理员视角额外带上 student_id(审核需要核对身份)。
    """
    role = role_of(errand, viewer_id, is_admin=is_admin)
    out: dict = {}

    for f in PUBLIC_FIELDS:
        if f in errand:
            out[f] = errand[f]

    for f in POLICY:
        if f in errand:
            out[f] = errand[f] if can_read(f, role) else None

    # 下单人姓名脱敏(不在公开快照里出现真名)
    if "requester" in errand:
        out["requester"] = errand["requester"] if can_read("requester", role) else MASK_NAME

    if is_admin and "student_id" in errand:
        out["student_id"] = errand["student_id"]

    out["_role"] = role   # 便于前端与测试断言,不含敏感信息
    return out


def assert_no_private_leak(payload: dict) -> None:
    """给测试用的自检:确认 PUBLIC 视角下没有任何私有字段带值。"""
    for f in POLICY:
        v = payload.get(f)
        if f == "requester":
            if v not in (None, MASK_NAME):
                raise AssertionError(f"公开视角泄露了下单人真名: {v!r}")
        elif v is not None:
            raise AssertionError(f"公开视角泄露了私有字段 {f}: {v!r}")

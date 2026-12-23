"""确定性策略护栏：模型只提议，代码裁决。

参考 SentinelOps 的声明式策略引擎与 Incident Copilot 的风险分级审批：
- 破坏性动作无条件拒绝（DENY），不进入工具执行；
- 只读调查动作自动放行（ALLOW）；
- 其余变更类或未知动作一律要求人工审批（REQUIRE_APPROVAL，fail closed）。

这样即使 LLM 把高危动作错标为 high_risk=False，也无法绕过审批闸门。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from graph.state import Decision

PolicyEffect = Literal["allow", "require_approval", "deny"]

DENY_ACTIONS: frozenset[str] = frozenset(
    {"delete_resource", "execute_command", "run_shell", "modify_database"}
)
READONLY_ACTIONS: frozenset[str] = frozenset({"search_logs", "search_code", "finish"})


@dataclass(frozen=True)
class PolicyVerdict:
    effect: PolicyEffect
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"effect": self.effect, "reason": self.reason}


def evaluate_policy(decision: Decision) -> PolicyVerdict:
    """根据动作类型与模型自报风险给出确定性裁决，优先级高于 LLM 的 high_risk 字段。"""
    action = decision.action
    if action in DENY_ACTIONS:
        return PolicyVerdict("deny", f"策略禁止破坏性动作: {action}")
    if action in READONLY_ACTIONS:
        return PolicyVerdict("allow", f"只读/终止动作自动放行: {action}")
    # 变更类动作与未知动作一律 fail closed，强制人工审批
    return PolicyVerdict(
        "require_approval",
        f"{'变更类' if decision.high_risk else '未知/高危'}动作需人工审批: {action}",
    )

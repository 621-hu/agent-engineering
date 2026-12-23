from dataclasses import dataclass, field
from typing import Literal, TypedDict

from pydantic import BaseModel, Field

ActionType = Literal[
    "search_logs",
    "search_code",
    "propose_fix",
    "finish",
    # 变更/破坏性动作：由 policy.py 的确定性策略裁决，绝不直接交由工具执行
    "rollback_deploy",
    "restart_service",
    "delete_resource",
    "execute_command",
]


class Decision(BaseModel):
    action: ActionType
    reason: str = Field(min_length=3)
    target: str
    high_risk: bool = False


class IncidentState(TypedDict):
    incident_id: str
    query: str
    step: int
    max_steps: int
    evidence: list[str]
    hypotheses: list[str]
    pending_approval: dict | None
    approved: bool | None
    status: Literal["running", "waiting_approval", "finished", "failed"]
    final_report: str | None
    audit: list[str]


@dataclass
class TraceEvent:
    event: str
    data: dict = field(default_factory=dict)

from dataclasses import dataclass, field
from typing import Literal, TypedDict

from pydantic import BaseModel, Field

ActionType = Literal["search_logs", "search_code", "propose_fix", "finish"]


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


@dataclass
class TraceEvent:
    event: str
    data: dict = field(default_factory=dict)

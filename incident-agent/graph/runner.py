import uuid
from collections.abc import Iterator

from graph.llm import LLMClient, build_llm
from graph.state import IncidentState, TraceEvent
from graph.tools import run_tool


class IncidentRunner:
    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or build_llm()
        self.sessions: dict[str, IncidentState] = {}

    def create_session(self, query: str, max_steps: int = 5) -> IncidentState:
        incident_id = f"inc_{uuid.uuid4().hex[:8]}"
        state: IncidentState = {
            "incident_id": incident_id,
            "query": query,
            "step": 0,
            "max_steps": max_steps,
            "evidence": [],
            "hypotheses": [],
            "pending_approval": None,
            "approved": None,
            "status": "running",
            "final_report": None,
        }
        self.sessions[incident_id] = state
        return state

    def approve_session(self, incident_id: str, approved: bool) -> IncidentState:
        state = self.sessions[incident_id]
        state["approved"] = approved
        state["pending_approval"] = None
        state["status"] = "running"
        if not approved:
            state["evidence"].append("[HITL] 人工拒绝高危变更，切换为只读降级方案")
        return state

    def stream_run(self, incident_id: str) -> Iterator[TraceEvent]:
        state = self.sessions[incident_id]
        yield TraceEvent("start", {"incident_id": incident_id, "step": state["step"]})

        while state["status"] == "running":
            if state["step"] >= state["max_steps"]:
                state["status"] = "finished"
                state["final_report"] = self._build_report(state, forced=True)
                yield TraceEvent("done", {"status": "finished", "forced": True, "report": state["final_report"]})
                return

            decision = self.llm.decide(state)
            yield TraceEvent("decision", decision.model_dump())

            if decision.action == "finish":
                state["status"] = "finished"
                state["final_report"] = self._build_report(state, forced=False)
                yield TraceEvent("done", {"status": "finished", "report": state["final_report"]})
                return

            if decision.high_risk and state["approved"] is None:
                state["status"] = "waiting_approval"
                state["pending_approval"] = decision.model_dump()
                yield TraceEvent("approval_required", {
                    "incident_id": incident_id,
                    "proposal": state["pending_approval"],
                })
                return

            obs = run_tool(decision.action, decision.target)
            state["evidence"].append(obs)
            state["step"] += 1
            # 重置单次审批标记，避免后续步骤误复用
            if decision.high_risk:
                state["approved"] = None

            yield TraceEvent("tool_result", {"step": state["step"], "observation": obs})

    @staticmethod
    def _build_report(state: IncidentState, forced: bool) -> str:
        ev = "\n".join(f"- {item}" for item in state["evidence"]) or "- 无证据"
        tag = "（触发最大步数熔断输出）" if forced else ""
        return (
            f"故障单 {state['incident_id']} 排障总结{tag}\n"
            f"问题: {state['query']}\n"
            f"迭代步数: {state['step']}/{state['max_steps']}\n"
            f"关键证据:\n{ev}"
        )

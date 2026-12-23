import uuid
from collections.abc import Iterator

from graph.checkpointer import SQLiteCheckpointer
from graph.llm import LLMClient, build_llm
from graph.policy import evaluate_policy
from graph.state import IncidentState, TraceEvent
from graph.tools import run_tool


class InvalidStateTransition(RuntimeError):
    """在非 waiting_approval 状态下尝试审批时抛出。"""


class IncidentRunner:
    def __init__(
        self,
        llm: LLMClient | None = None,
        checkpointer: SQLiteCheckpointer | None = None,
    ) -> None:
        self.llm = llm or build_llm()
        self.checkpointer = checkpointer
        self.sessions: dict[str, IncidentState] = {}

    def _persist(self, state: IncidentState) -> None:
        self.sessions[state["incident_id"]] = state
        if self.checkpointer:
            self.checkpointer.save_session(state)

    def _emit(self, incident_id: str, ev: TraceEvent) -> TraceEvent:
        if self.checkpointer:
            self.checkpointer.append_event(incident_id, ev.event, ev.data)
        return ev

    def get_session(self, incident_id: str) -> IncidentState | None:
        if incident_id in self.sessions:
            return self.sessions[incident_id]
        if self.checkpointer:
            state = self.checkpointer.load_session(incident_id)
            if state is not None:
                state.setdefault("audit", [])
                self.sessions[incident_id] = state
                return state
        return None

    def get_events(self, incident_id: str) -> list[dict]:
        if self.checkpointer:
            return self.checkpointer.get_events(incident_id)
        return []

    def create_session(self, query: str, max_steps: int = 5) -> IncidentState:
        if not query or not query.strip():
            raise ValueError("query must not be empty")
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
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
            "audit": [],
        }
        self._persist(state)
        self._emit(incident_id, TraceEvent("session_created", {"incident_id": incident_id, "max_steps": max_steps}))
        return state

    def approve_session(self, incident_id: str, approved: bool) -> IncidentState:
        state = self.get_session(incident_id)
        if state is None:
            raise KeyError(incident_id)
        if state["status"] != "waiting_approval":
            raise InvalidStateTransition(
                f"session {incident_id} is {state['status']}, expected waiting_approval"
            )

        proposal = state["pending_approval"] or {}
        if approved:
            state["approved"] = True
            state["status"] = "running"
            state["pending_approval"] = None
            state["audit"].append(f"[HITL] 人工批准高危变更: {proposal.get('action')} -> {proposal.get('target')}")
        else:
            # 拒绝即收敛到终态，不再执行高危工具，避免报告中出现矛盾的处置建议
            state["approved"] = False
            state["status"] = "finished"
            state["pending_approval"] = None
            state["evidence"].append("[HITL] 人工拒绝高危变更，切换为只读降级方案")
            state["audit"].append(f"[HITL] 人工拒绝高危变更: {proposal.get('action')}")
            state["final_report"] = self._build_report(state, forced=False, rejected=True)

        self._persist(state)
        self._emit(incident_id, TraceEvent("approval", {"incident_id": incident_id, "approved": approved}))
        return state

    def stream_run(self, incident_id: str) -> Iterator[TraceEvent]:
        state = self.get_session(incident_id)
        if state is None:
            raise KeyError(incident_id)
        yield self._emit(incident_id, TraceEvent("start", {"incident_id": incident_id, "step": state["step"]}))

        # SSE 重连 / 状态重放：挂起或结束态不重跑状态机，也不重复写审计事件
        if state["status"] == "waiting_approval":
            yield TraceEvent("approval_required", {
                "incident_id": incident_id,
                "proposal": state["pending_approval"],
            })
            return
        if state["status"] == "finished":
            yield TraceEvent("done", {
                "status": "finished",
                "report": state["final_report"],
            })
            return

        while state["status"] == "running":
            if state["step"] >= state["max_steps"]:
                state["status"] = "finished"
                state["final_report"] = self._build_report(state, forced=True)
                self._persist(state)
                yield self._emit(incident_id, TraceEvent("done", {
                    "status": "finished", "forced": True, "report": state["final_report"]
                }))
                return

            decision = self.llm.decide(state)
            yield self._emit(incident_id, TraceEvent("decision", decision.model_dump()))

            verdict = evaluate_policy(decision)
            yield self._emit(incident_id, TraceEvent("policy", verdict.to_dict()))

            if verdict.effect == "deny":
                msg = f"[POLICY] {verdict.reason}，未执行任何工具"
                state["evidence"].append(msg)
                state["audit"].append(msg)
                state["status"] = "finished"
                state["final_report"] = self._build_report(state, forced=False, denied=True)
                self._persist(state)
                yield self._emit(incident_id, TraceEvent("done", {
                    "status": "finished", "denied": True, "report": state["final_report"]
                }))
                return

            if decision.action == "finish":
                state["status"] = "finished"
                state["final_report"] = self._build_report(state, forced=False)
                self._persist(state)
                yield self._emit(incident_id, TraceEvent("done", {
                    "status": "finished", "report": state["final_report"]
                }))
                return

            if verdict.effect == "require_approval" and state["approved"] is None:
                state["status"] = "waiting_approval"
                state["pending_approval"] = {**decision.model_dump(), "policy_reason": verdict.reason}
                state["audit"].append(f"[POLICY] 挂起等待人工审批: {decision.action}")
                self._persist(state)
                yield self._emit(incident_id, TraceEvent("approval_required", {
                    "incident_id": incident_id,
                    "proposal": state["pending_approval"],
                }))
                return

            obs = run_tool(decision.action, decision.target)
            state["evidence"].append(obs)
            state["step"] += 1
            # 重置单次审批标记，避免后续步骤误复用
            if verdict.effect != "allow":
                state["approved"] = None

            self._persist(state)
            yield self._emit(incident_id, TraceEvent("tool_result", {
                "step": state["step"], "observation": obs
            }))

    @staticmethod
    def _build_report(
        state: IncidentState,
        forced: bool = False,
        rejected: bool = False,
        denied: bool = False,
    ) -> str:
        ev = "\n".join(f"- {item}" for item in state["evidence"]) or "- 无证据"
        tags = []
        if forced:
            tags.append("触发最大步数熔断输出")
        if rejected:
            tags.append("人工拒绝高危变更，仅保留只读证据")
        if denied:
            tags.append("策略拦截破坏性动作")
        tag = f"（{'；'.join(tags)}）" if tags else ""
        return (
            f"故障单 {state['incident_id']} 排障总结{tag}\n"
            f"问题: {state['query']}\n"
            f"迭代步数: {state['step']}/{state['max_steps']}\n"
            f"关键证据:\n{ev}"
        )

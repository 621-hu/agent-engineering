import json
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from graph.checkpointer import SQLiteCheckpointer
from graph.runner import IncidentRunner, InvalidStateTransition

app = FastAPI(title="Incident Agent API")


def build_runner() -> IncidentRunner:
    db_path = os.getenv("INCIDENT_DB")
    checkpointer = SQLiteCheckpointer(db_path) if db_path else None
    return IncidentRunner(checkpointer=checkpointer)


runner = build_runner()


class CreateIncidentRequest(BaseModel):
    query: str = Field(min_length=1)
    max_steps: int = Field(default=5, ge=1, le=50)


class ApprovalRequest(BaseModel):
    approved: bool


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _stream_response(incident_id: str) -> StreamingResponse:
    def event_generator():
        for ev in runner.stream_run(incident_id):
            yield _sse(ev.event, ev.data)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/incidents")
def create_incident(req: CreateIncidentRequest):
    state = runner.create_session(req.query, req.max_steps)
    return {"incident_id": state["incident_id"], "status": state["status"]}


@app.get("/incidents/{incident_id}")
def get_incident(incident_id: str):
    """审批状态查询：SSE 断线重连前可先确认是否处于 waiting_approval。"""
    state = runner.get_session(incident_id)
    if state is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return {
        "incident_id": state["incident_id"],
        "status": state["status"],
        "step": state["step"],
        "max_steps": state["max_steps"],
        "pending_approval": state["pending_approval"],
        "evidence_count": len(state["evidence"]),
        "final_report": state["final_report"],
        "audit": state.get("audit", []),
    }


@app.get("/incidents/{incident_id}/events")
def get_incident_events(incident_id: str):
    """审计事件流；启用 INCIDENT_DB 时返回跨进程持久化的完整事件记录。"""
    state = runner.get_session(incident_id)
    if state is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return {"incident_id": incident_id, "events": runner.get_events(incident_id)}


@app.get("/incidents/{incident_id}/stream")
def stream_incident(incident_id: str):
    if runner.get_session(incident_id) is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return _stream_response(incident_id)


@app.post("/incidents/{incident_id}/approve")
def approve_incident(incident_id: str, req: ApprovalRequest):
    if runner.get_session(incident_id) is None:
        raise HTTPException(status_code=404, detail="incident not found")
    try:
        runner.approve_session(incident_id, req.approved)
    except InvalidStateTransition as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _stream_response(incident_id)

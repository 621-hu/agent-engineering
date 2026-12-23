import json

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from graph.runner import IncidentRunner

app = FastAPI(title="Incident Agent API")
runner = IncidentRunner()


class CreateIncidentRequest(BaseModel):
    query: str
    max_steps: int = 5


class ApprovalRequest(BaseModel):
    approved: bool


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@app.post("/incidents")
def create_incident(req: CreateIncidentRequest):
    state = runner.create_session(req.query, req.max_steps)
    return {"incident_id": state["incident_id"], "status": state["status"]}


@app.get("/incidents/{incident_id}/stream")
def stream_incident(incident_id: str):
    if incident_id not in runner.sessions:
        raise HTTPException(status_code=404, detail="incident not found")

    def event_generator():
        for ev in runner.stream_run(incident_id):
            yield _sse(ev.event, ev.data)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/incidents/{incident_id}/approve")
def approve_incident(incident_id: str, req: ApprovalRequest):
    if incident_id not in runner.sessions:
        raise HTTPException(status_code=404, detail="incident not found")
    runner.approve_session(incident_id, req.approved)

    def event_generator():
        for ev in runner.stream_run(incident_id):
            yield _sse(ev.event, ev.data)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

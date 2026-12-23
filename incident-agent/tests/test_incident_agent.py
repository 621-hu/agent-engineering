"""核心状态机、策略护栏、API 与 SQLite 检查点的回归测试。"""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from graph.checkpointer import SQLiteCheckpointer
from graph.llm import load_dotenv
from graph.policy import evaluate_policy
from graph.runner import IncidentRunner, InvalidStateTransition
from graph.state import Decision


def event_names(response):
    return [line[len("event: "):] for line in response.text.splitlines() if line.startswith("event: ")]


@pytest.fixture
def client():
    return TestClient(app)


def test_policy_allow_readonly():
    d = Decision(action="search_logs", reason="检索日志", target="service=checkout")
    assert evaluate_policy(d).effect == "allow"


def test_policy_fail_closed_on_unreported_high_risk():
    """模型漏报 high_risk 时，策略仍强制审批，不能绕过闸门。"""
    d = Decision(action="propose_fix", reason="调整连接池", target="config/db.yaml", high_risk=False)
    assert evaluate_policy(d).effect == "require_approval"


def test_policy_deny_destructive_action():
    d = Decision(action="delete_resource", reason="删除生产数据库", target="prod/db", high_risk=True)
    verdict = evaluate_policy(d)
    assert verdict.effect == "deny"
    assert "策略禁止" in verdict.reason


def test_runner_max_steps_circuit_breaker():
    r = IncidentRunner()
    s = r.create_session("边界测试", max_steps=1)
    events = list(r.stream_run(s["incident_id"]))
    assert any(e.event == "done" and e.data.get("forced") for e in events)
    assert r.sessions[s["incident_id"]]["status"] == "finished"


def test_runner_reject_approval_has_no_fix_plan():
    r = IncidentRunner()
    s = r.create_session("拒绝测试")
    list(r.stream_run(s["incident_id"]))
    r.approve_session(s["incident_id"], approved=False)
    events = list(r.stream_run(s["incident_id"]))
    report = r.sessions[s["incident_id"]]["final_report"]
    assert any(e.event == "done" for e in events)
    assert "[FIX_PLAN]" not in report
    assert "人工拒绝高危变更" in report


def test_runner_invalid_state_transition():
    r = IncidentRunner()
    s = r.create_session("状态校验")
    with pytest.raises(InvalidStateTransition):
        r.approve_session(s["incident_id"], approved=True)


def test_api_full_hitl_flow(client):
    iid = client.post("/incidents", json={"query": "结账接口 504 且连接池超时"}).json()["incident_id"]
    assert event_names(client.get(f"/incidents/{iid}/stream"))[-1] == "approval_required"
    assert client.get(f"/incidents/{iid}").json()["status"] == "waiting_approval"
    # 重连不重复写审计、不重跑工具
    assert event_names(client.get(f"/incidents/{iid}/stream")) == ["start", "approval_required"]
    assert client.post(f"/incidents/{iid}/approve", json={"approved": True}).status_code == 200
    assert client.get(f"/incidents/{iid}").json()["status"] == "finished"
    assert client.post(f"/incidents/{iid}/approve", json={"approved": True}).status_code == 409


def test_api_validation_and_404(client):
    assert client.post("/incidents", json={"query": ""}).status_code == 422
    assert client.post("/incidents", json={"query": "x", "max_steps": 0}).status_code == 422
    assert client.get("/incidents/not-exist").status_code == 404
    assert client.post("/incidents/not-exist/approve", json={"approved": True}).status_code == 404


def test_sqlite_checkpointer_recovery(tmp_path):
    """模拟进程重启：新 Runner 从同一 SQLite 文件恢复 waiting_approval 会话。"""
    db = tmp_path / "runs.sqlite"
    c1 = SQLiteCheckpointer(db)
    r1 = IncidentRunner(checkpointer=c1)
    s = r1.create_session("重启恢复")
    list(r1.stream_run(s["incident_id"]))
    assert r1.get_session(s["incident_id"])["status"] == "waiting_approval"
    c1.close()

    c2 = SQLiteCheckpointer(db)
    r2 = IncidentRunner(checkpointer=c2)
    restored = r2.get_session(s["incident_id"])
    assert restored is not None and restored["status"] == "waiting_approval"
    assert restored["pending_approval"]["action"] == "propose_fix"
    r2.approve_session(s["incident_id"], approved=True)
    list(r2.stream_run(s["incident_id"]))
    assert r2.get_session(s["incident_id"])["status"] == "finished"
    assert any(e["event"] == "approval" for e in r2.get_events(s["incident_id"]))
    c2.close()


def test_load_dotenv_reads_file_and_preserves_process_env(tmp_path, monkeypatch):
    """验证 .env 模板可被自动加载，且进程环境变量优先。"""
    (tmp_path / ".env").write_text(
        "# comment\nUSE_MOCK_LLM=0\nLLM_API_KEY=sk-from-file\nLLM_MODEL=demo-model\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for key in ("USE_MOCK_LLM", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_MODEL", "from-process")

    load_dotenv()
    assert __import__("os").environ["USE_MOCK_LLM"] == "0"
    assert __import__("os").environ["LLM_API_KEY"] == "sk-from-file"
    assert __import__("os").environ["LLM_MODEL"] == "from-process"

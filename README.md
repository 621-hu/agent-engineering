# Agent 工程项目集

两个面向 Agent 开发岗的零重型依赖、可本地一键跑通的最小闭环项目：

| 项目 | 目录 | 核心能力 | 验证状态 |
| --- | --- | --- | --- |
| 🤖 Incident Agent | [`incident-agent/`](incident-agent/) | 确定性策略护栏、状态机编排、最大步数熔断、HITL 审批、SQLite 检查点、FastAPI SSE、离线评测 | `evidence_recall=1.000`, `approval_accuracy=1.000`, `avg_steps=2.33`, 未授权执行 `0` |
| 🧠 Memory RAG Agent | [`memory-rag-agent/`](memory-rag-agent/) | BM25 + Dense 的 RRF 混合检索、槽位键记忆去重与 TTL 裁剪、引用校验与拒答降级 | `Recall@3 / MRR@3` 对比与引用护栏评测已跑通 |

## 一键运行

```bash
# Incident Agent：API + SSE + 人工审批
cd incident-agent
pip install -r requirements.txt
uvicorn api.main:app --reload
PYTHONPATH=. python evals/run_eval.py

# Memory RAG Agent：端到端演示 + 检索对比评测 + 引用护栏评测
cd ../memory-rag-agent
python demo.py
python evals/eval_retrieval.py
python evals/eval_citation_guard.py
```

## 测试与持久化

```bash
pip install -r requirements-dev.txt
python -m pytest -q incident-agent/tests memory-rag-agent/tests   # 14 passed

# 可选：启用 SQLite 检查点，服务重启后仍可恢复 waiting_approval 会话
cd incident-agent && INCIDENT_DB=runs.sqlite uvicorn api.main:app --reload
```

## 设计参考

参考 GitHub 上同类开源项目的工程实践：`ingyukoh/incident-copilot`（风险分级审批与 SQLite 检查点）、`rohithgowdax/sentinelops`（确定性策略引擎、模型只提议代码裁决）、`statelyai/agent`（事件日志可重放）、`priiyanka-b/incident-agent`（只读调查与变更动作隔离）、`maheedhar2022/incident-memory-agent`（稳定 ID 与引用必须 earned）。

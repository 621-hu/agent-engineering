# Agent 工程项目集

两个面向 Agent 开发岗的零重型依赖、可本地一键跑通的最小闭环项目：

| 项目 | 目录 | 核心能力 | 验证状态 |
| --- | --- | --- | --- |
| 🤖 Incident Agent | [`incident-agent/`](incident-agent/) | 状态机编排、最大步数熔断、HITL 人工审批、FastAPI SSE 流式输出、离线评测 | `evidence_recall=1.000`, `approval_accuracy=1.000`, `avg_steps=2.33` |
| 🧠 Memory RAG Agent | [`memory-rag-agent/`](memory-rag-agent/) | BM25 + Dense 的 RRF 混合检索、槽位键记忆去重与 TTL 裁剪、引用校验与拒答降级 | `Recall@3 / MRR@3` 对比评测已跑通 |

## 一键运行

```bash
# Incident Agent：API + SSE + 人工审批
cd incident-agent
pip install -r requirements.txt
uvicorn api.main:app --reload
PYTHONPATH=. python evals/run_eval.py

# Memory RAG Agent：端到端演示 + 检索对比评测
cd ../memory-rag-agent
python demo.py
python evals/eval_retrieval.py
```

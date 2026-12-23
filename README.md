# Agent 工程项目集

两个面向 Agent 开发岗的零重型依赖、可本地一键跑通的最小闭环项目。重点不是调通一次 Demo，而是把**循环控制、人工兜底、记忆一致性与输出可信度**这些生产环境绕不开的问题做成可验证的代码。

## 项目总览

| 项目 | 目录 | 解决什么问题 | 核心能力 | 验证状态 |
| --- | --- | --- | --- | --- |
| 🤖 Incident Agent | [`incident-agent/`](incident-agent/) | 排障 Agent 的死循环、幻觉执行高危操作、过程不可观测 | 确定性策略护栏、状态机编排、最大步数熔断、HITL 审批、SQLite 检查点、FastAPI SSE、离线评测 | `evidence_recall=1.000`, `approval_accuracy=1.000`, `avg_steps=2.33`, 未授权执行 `0` |
| 🧠 Memory RAG Agent | [`memory-rag-agent/`](memory-rag-agent/) | 检索召回不全、长期记忆重复/冲突、回答编造引用 | BM25 + Dense 的 RRF 混合检索、槽位键记忆去重与 TTL 裁剪、引用校验与拒答降级 | `Recall@3 / MRR@3` 对比与引用护栏评测已跑通 |

- **环境要求**：Python 3.10+（已在 Python 3.11 CI 与本地 3.13 验证）；无需 GPU、数据库或任何外部 API Key 即可跑通全部演示、评测与测试。
- **依赖策略**：根目录 `requirements.txt` 为统一入口，版本均设置了上下界；需要逐字节复现验证环境时可用 `requirements.lock.txt`。

## 快速开始（clone 后直接执行）

```bash
# 1. 在仓库根目录安装依赖（覆盖两个项目 + pytest）
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt   # 含运行依赖 + pytest；只需跑演示时可用 requirements.txt

# 2. 运行全部单元测试与两个项目的评测（在根目录执行）
python -m pytest -q incident-agent/tests memory-rag-agent/tests   # 14 passed
(cd incident-agent && PYTHONPATH=. python evals/run_eval.py)
(cd memory-rag-agent && python demo.py && python evals/eval_retrieval.py && python evals/eval_citation_guard.py)
```

启动 Incident Agent 的 API 服务（默认 Mock 模式，无需密钥）：

```bash
cd incident-agent
uvicorn api.main:app --reload
# 可选：启用 SQLite 检查点，服务重启后仍可恢复 waiting_approval 会话
INCIDENT_DB=runs.sqlite uvicorn api.main:app --reload
```

## 环境变量与模型密钥配置

两个项目**默认都不需要任何环境变量或 API Key**；只有 Incident Agent 切换真实模型或启用持久化时才需要配置。

- 模板：[`incident-agent/.env.example`](incident-agent/.env.example)，复制为 `incident-agent/.env`（或仓库根目录 `.env`）后填入自己的 Key，代码会自动读取，无需手动 `export`。
- `.env` 已在 `.gitignore` 中，**切勿把含真实密钥的 `.env` 提交到仓库**；系统环境变量优先级高于 `.env`。

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `USE_MOCK_LLM` | `1` | `1` 使用内置规则决策器（离线可复现）；`0` 调用真实 OpenAI 兼容模型 |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容接口地址，支持 OpenAI / DeepSeek / 通义 / 智谱 / 本地 Ollama |
| `LLM_API_KEY` | 空 | 模型密钥；为空时自动降级为 Mock 决策器，不会报错 |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名，需与所选服务商匹配 |
| `INCIDENT_DB` | 未设置 | SQLite 文件路径（如 `runs.sqlite`）；设置后会话与审计事件跨进程持久化 |

详细配置步骤、各服务商示例与验证方法见 [`incident-agent/README.md`](incident-agent/README.md#环境变量与模型密钥配置)。Memory RAG Agent 不需要任何环境变量或密钥；如接真实 Embedding 模型，再自行扩展配置。

## 设计参考

参考 GitHub 上同类开源项目的工程实践：`ingyukoh/incident-copilot`（风险分级审批与 SQLite 检查点）、`rohithgowdax/sentinelops`（确定性策略引擎、模型只提议代码裁决）、`statelyai/agent`（事件日志可重放）、`priiyanka-b/incident-agent`（只读调查与变更动作隔离）、`maheedhar2022/incident-memory-agent`（稳定 ID 与引用必须 earned）。

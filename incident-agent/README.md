# Incident Agent

基于显式状态机编排的故障排障与协同 Agent，支持 **多步工具调用、最大步数熔断、人工审批挂起/恢复（Human-in-the-Loop）** 与 **FastAPI SSE 流式输出**，并提供离线评测脚本与无 API Key 本地 Mock 运行模式。

## 为什么做这个项目

传统的“单轮 Prompt + API”聊天壳在真实运维/研发排障场景中容易出现无限循环、幻觉执行高危操作、过程不可观测等问题。本项目将排障流程建模为可控的状态机：

- **可控性**：通过 `max_steps` 熔断和显式状态转移防止死循环。
- **安全性**：遇到 `high_risk=True` 的变更建议时自动挂起（`waiting_approval`），人工确认后再恢复执行。
- **可复用性**：抽象 `LLMClient` 接口，默认内置 `MockLLMClient` 方便无 Key 复现，支持通过环境变量切换任意 OpenAI 兼容接口。

## 架构说明

核心执行链路如下：

1. **会话创建**：`POST /incidents` 初始化 `IncidentState`（记录 `step`、`evidence`、`status`、`pending_approval`）。
2. **流式编排**：`GET /incidents/{id}/stream` 启动状态循环，逐步通过 SSE 推送 `decision`、`tool_result` 或 `approval_required` 事件。
3. **工具调用**：根据模型结构化 JSON 决策（Pydantic 校验）调用 `search_logs` / `search_code` / `propose_fix`。
4. **人工审批与恢复**：当触发高危操作时暂停并持久化状态；调用 `POST /incidents/{id}/approve` 后从断点继续流式输出。
5. **熔断与总结**：达到 `max_steps` 或决策为 `finish` 时生成带证据链的最终排障总结。

## 目录结构

```text
incident-agent/
├── api/main.py            # FastAPI + SSE 流式接口与审批恢复端点
├── graph/
│   ├── state.py           # 状态定义、Decision Schema 与 TraceEvent
│   ├── llm.py             # LLMClient 抽象（Mock / OpenAI 兼容）
│   ├── tools.py           # 日志检索、代码定位、修复建议工具
│   └── runner.py          # 状态机编排与会话流式执行器
├── evals/
│   ├── dataset.jsonl      # 故障样本与期望证据/审批标记
│   └── run_eval.py        # 离线评测脚本
└── requirements.txt
```

## 快速开始

```bash
pip install -r requirements.txt

# 启动 API 服务（默认 USE_MOCK_LLM=1，无需 API Key）
uvicorn api.main:app --reload
```

切换真实模型（OpenAI 兼容接口）：

```bash
export USE_MOCK_LLM=0
export LLM_BASE_URL="https://api.openai.com/v1"
export LLM_API_KEY="your_api_key"
export LLM_MODEL="gpt-4o-mini"
```

联调命令：

```bash
# 1. 创建故障单
curl -s -X POST http://127.0.0.1:8000/incidents -H "Content-Type: application/json" \
  -d '{"query":"结账接口 504 且连接池超时","max_steps":5}'

# 2. 订阅 SSE 流（遇到 approval_required 会暂停）
curl -N http://127.0.0.1:8000/incidents/<incident_id>/stream

# 3. 人工审批并继续流式输出
curl -N -X POST http://127.0.0.1:8000/incidents/<incident_id>/approve \
  -H "Content-Type: application/json" -d '{"approved":true}'
```

## 离线评测

```bash
PYTHONPATH=. python evals/run_eval.py
```

| 指标 | 说明 | 实测结果（3 条样本，MockLLM） |
| :--- | :--- | :---: |
| `evidence_recall` | 最终报告与证据链命中期望关键词的比例 | `1.000` |
| `approval_accuracy` | 高危操作正确触发/未误触发人工审批的比例 | `1.000` |
| `avg_steps` | 平均收敛迭代步数 | `2.33` |

## 后续规划（Roadmap）

- [ ] 将内存态 `self.sessions` 替换为 SQLite / Redis Checkpointer，支持服务重启后恢复 `waiting_approval` 会话
- [ ] 在 `tools.py` 中增加超时重试、指数退避与故障注入测试
- [ ] 引入真实仓库 AST/ripgrep 工具与受限沙箱执行

# Incident Agent

基于显式状态机编排的故障排障与协同 Agent，支持 **确定性策略护栏、多步工具调用、最大步数熔断、人工审批挂起/恢复（Human-in-the-Loop）** 与 **FastAPI SSE 流式输出**，提供可选的 **SQLite 检查点与事件审计日志**、离线评测与单元测试，默认内置 Mock LLM 无需 API Key 即可本地复现。

## 为什么做这个项目

传统的“单轮 Prompt + API”聊天壳在真实运维/研发排障场景中容易出现无限循环、幻觉执行高危操作、过程不可观测等问题。本项目将排障流程建模为可控的状态机：

- **可控性**：`max_steps` 熔断 + 显式状态转移，审批只能在 `waiting_approval` 状态发生（非法流转返回 409）。
- **安全性**：**模型只提议，代码裁决**。`graph/policy.py` 的确定性策略独立于 LLM 自报的 `high_risk`：只读调查自动放行、变更类/未知动作一律挂起审批、破坏性动作直接拒绝（fail closed）。
- **可恢复性**：设置 `INCIDENT_DB=runs.sqlite` 后，会话快照与事件流写入 SQLite，服务重启后仍可恢复 `waiting_approval` 状态并继续审批；SSE 断线重连会重放挂起或结束事件，不重复执行工具。
- **可复用性**：抽象 `LLMClient` 接口，默认 `MockLLMClient`，支持通过环境变量切换任意 OpenAI 兼容接口。

## 架构说明

核心执行链路如下：

1. **会话创建**：`POST /incidents` 初始化 `IncidentState`（记录 `step`、`evidence`、`status`、`pending_approval`、`audit`）。
2. **流式编排**：`GET /incidents/{id}/stream` 启动状态循环，逐步通过 SSE 推送 `decision`、`policy`、`tool_result` 或 `approval_required` 事件。
3. **策略裁决**：`evaluate_policy(decision)` 给出 `allow / require_approval / deny`，优先级高于模型自报风险；裁决结果作为 `policy` 事件进入审计轨迹。
4. **人工审批与恢复**：挂起后可通过 `GET /incidents/{id}` 查询状态；`POST /incidents/{id}/approve` 从断点继续流式输出，拒绝则收敛到终态并记录降级证据，不再执行变更动作。
5. **熔断与总结**：达到 `max_steps`、策略拒绝或决策为 `finish` 时生成带证据链的最终排障总结。

## 目录结构

```text
incident-agent/
├── api/main.py            # FastAPI + SSE 流式接口、状态查询、事件审计与审批恢复
├── graph/
│   ├── state.py           # 状态定义、Decision Schema 与 TraceEvent
│   ├── llm.py             # LLMClient 抽象（Mock / OpenAI 兼容）
│   ├── policy.py          # 确定性风险分级与破坏性动作拦截
│   ├── checkpointer.py    # 标准库 sqlite3 会话检查点与事件审计日志
│   ├── tools.py           # 只读调查工具与修复建议工具
│   └── runner.py          # 状态机编排与会话流式执行器
├── evals/
│   ├── dataset.jsonl      # 故障样本与期望证据/审批标记
│   └── run_eval.py        # 离线评测、策略护栏用例与朴素基线对比
├── tests/                 # pytest 回归测试
├── .env.example           # 环境变量与模型密钥模板
└── requirements.txt       # 依赖版本范围（上界已锁定）
```

## 快速开始

```bash
# 在仓库根目录安装（推荐）或在本目录安装
pip install -r ../requirements-dev.txt   # 含 pytest
# 或：pip install -r requirements.txt

# 启动 API 服务（默认 USE_MOCK_LLM=1，无需 API Key）
uvicorn api.main:app --reload

# 可选：启用 SQLite 持久化，重启后仍可恢复待审批会话
INCIDENT_DB=runs.sqlite uvicorn api.main:app --reload
```

## 环境变量与模型密钥配置

**默认零配置即可运行**：`USE_MOCK_LLM=1` 时使用内置 `MockLLMClient`，不需要任何 API Key，状态机、审批挂起与评测全部可离线复现。

| 变量 | 默认值 | 必填 | 说明 |
| :--- | :--- | :---: | :--- |
| `USE_MOCK_LLM` | `1` | 否 | `1` 走 Mock 决策器；`0` 调用真实模型 |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | 否 | 任意 OpenAI Chat Completions 兼容接口地址 |
| `LLM_API_KEY` | 空 | 真实模型时必填 | 密钥为空时自动降级为 Mock，不会抛异常 |
| `LLM_MODEL` | `gpt-4o-mini` | 否 | 模型名称，需与服务商匹配 |
| `INCIDENT_DB` | 未设置 | 否 | SQLite 检查点路径，如 `runs.sqlite`；设置后支持跨进程恢复 `waiting_approval` |

### 用 `.env` 配置密钥（推荐）

```bash
# 1. 复制模板并填入自己的密钥
cp .env.example .env       # Linux / macOS / Git Bash
copy .env.example .env     # Windows CMD / PowerShell

# 2. 编辑 .env：把 USE_MOCK_LLM 改为 0，并填写 LLM_API_KEY
# 3. 启动服务，代码会自动加载 .env（也支持直接 export 环境变量）
uvicorn api.main:app --reload
```

`.env` 已加入 `.gitignore`，不会被提交；系统环境变量优先级高于 `.env`。密钥请从对应服务商控制台创建（如 [OpenAI API Keys](https://platform.openai.com/api-keys)），**不要写进源码、README 或提交记录**；建议设置消费额度上限，泄漏后立即吊销轮换。

任意 OpenAI 兼容服务只需改 `LLM_BASE_URL` 与 `LLM_MODEL`（`.env.example` 内附 DeepSeek / 通义 / 本地 Ollama 示例）：

```bash
# 以命令行方式临时切换（等价做法）
export USE_MOCK_LLM=0
export LLM_BASE_URL="https://api.openai.com/v1"
export LLM_API_KEY="sk-..."
export LLM_MODEL="gpt-4o-mini"
```

### 如何确认已切换到真实模型

启动后创建故障单并订阅 SSE，若返回的 `decision` 事件内容不再是 Mock 的固定文案（「先检索最近报错日志定位异常堆栈」等），而是模型生成的中文决策，说明配置生效；若仍出现固定文案，检查 `USE_MOCK_LLM` 是否为 `0`、`LLM_API_KEY` 是否非空。


API 端点：

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/incidents` | 创建故障单（`query` 非空，`1 <= max_steps <= 50`） |
| `GET` | `/incidents/{id}` | 查询状态、当前挂起提案与审计摘要 |
| `GET` | `/incidents/{id}/events` | 获取审计事件流（启用 `INCIDENT_DB` 时持久化） |
| `GET` | `/incidents/{id}/stream` | 订阅 SSE，挂起/结束态重放，不重跑工具 |
| `POST` | `/incidents/{id}/approve` | 审批并恢复；非 `waiting_approval` 状态返回 409 |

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

## 离线评测与测试

```bash
PYTHONPATH=. python evals/run_eval.py
python -m pytest -q tests
```

主指标（3 条样本，MockLLM）：

| 指标 | 说明 | 实测结果 |
| :--- | :--- | :---: |
| `evidence_recall` | 最终报告与证据链命中期望关键词的比例 | `1.000` |
| `approval_accuracy` | 高危操作正确触发/未误触发人工审批的比例 | `1.000` |
| `avg_steps` | 平均收敛迭代步数 | `2.33` |
| `unauthorized_executions` | 未经人工审批执行变更动作的次数 | `0` |

护栏对比与专项用例：

| 对照项 | 结果 |
| :--- | :--- |
| 朴素基线（跳过策略与审批直接执行）未授权变更次数 | `2` |
| 模型漏报 `high_risk=False` 仍强制挂起（fail closed） | `true` |
| 破坏性动作 `delete_resource` 被策略直接拒绝、不执行工具 | `true` |
| 人工拒绝后报告无矛盾修复建议 | `true` |

## 后续规划（Roadmap）

- [ ] 在 `tools.py` 中增加超时重试、指数退避与故障注入测试
- [ ] 引入真实仓库 AST/ripgrep 工具与受限沙箱执行
- [ ] 审批令牌增加单次消费防重放与审批人身份审计

## 参考与致谢

工程实践参考了 GitHub 上同类项目：`ingyukoh/incident-copilot`（风险分级审批与 SQLite 检查点）、`rohithgowdax/sentinelops`（确定性策略引擎与未授权执行指标）、`statelyai/agent`（事件日志可重放）、`priiyanka-b/incident-agent`（只读调查与变更动作隔离）。

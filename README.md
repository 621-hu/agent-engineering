# Agent Engineering · Agent 工程项目集

两个面向 Agent 开发岗的**最小闭环工程实践**：零重型依赖、本地一键跑通、带离线评测与回归测试。重点不是调通一次 Demo，而是把**循环控制、人工兜底、记忆一致性与输出可信度**这些生产环境绕不开的问题做成可验证的代码。

> ⚠️ **定位与边界**：这是个人学习/面试展示仓库，用于演示 Agent 工程思路，**严禁直接搬到线上生产**。真实业务还需补齐鉴权、审计、限流、外部系统集成、密钥托管与完整的故障注入测试。

## 适合谁读

| 适合 | 不适合 |
| --- | --- |
| 已掌握 Python 基础语法、能看懂类与类型注解 | 想找开箱即用的生产级 Agent 框架 |
| 了解大模型 API 的基本调用方式（Chat Completions） | 期望零代码直接接入企业业务系统 |
| 想系统入门 Agent 工程：状态机、HITL 审批、混合检索、记忆治理、引用护栏 | 只看结果、不关心评测与可复现性 |

建议学习顺序：先跑 `memory-rag-agent/demo.py` 建立检索/记忆/护栏的直觉，再读 `incident-agent` 的状态机与审批链路，最后看 [`ARCHITECTURE.md`](ARCHITECTURE.md) 理解组件协作与设计取舍。

## 实验案例总览

| 案例名称 | 难度 | 核心能力 | 运行方式 |
| :--- | :---: | :--- | :--- |
| **Memory RAG Agent**（`memory-rag-agent/`） | ⭐⭐ 入门 | BM25 + Dense 的 RRF 混合检索、`scope:subject:predicate` 槽位键记忆去重与 TTL 裁剪、`[doc_id]` 引用校验与证据不足拒答降级；纯标准库 | `python memory-rag-agent/demo.py`<br>`python memory-rag-agent/evals/eval_retrieval.py`<br>`python memory-rag-agent/evals/eval_citation_guard.py` |
| **Incident Agent**（`incident-agent/`） | ⭐⭐⭐ 进阶 | 确定性策略护栏（模型只提议、代码裁决）、显式状态机与最大步数熔断、HITL 人工审批挂起/恢复、SQLite 检查点与事件审计、FastAPI SSE 流式输出、离线评测与朴素基线对比 | `cd incident-agent && uvicorn api.main:app --reload`<br>`PYTHONPATH=. python evals/run_eval.py` |
| **全部回归测试**（`tests/`） | — | 覆盖策略裁决、审批状态机 409 校验、SSE 重放、SQLite 跨进程恢复、`.env` 加载、记忆冲突仲裁、引用护栏 | `python -m pytest -q incident-agent/tests memory-rag-agent/tests` |

## 环境准备

- **Python 版本**：3.10+（CI 使用 3.11，本地 3.13 已验证）；无需 GPU、数据库或外部服务。
- **零 Key 可运行**：两个项目默认使用内置 Mock / 哈希编码器，克隆后不配置任何密钥即可跑通全部演示、评测与测试。
- **模型密钥配置**（仅切换真实模型时需要）：
  1. 复制模板：`cp incident-agent/.env.example incident-agent/.env`（Windows：`copy incident-agent\.env.example incident-agent\.env`）
  2. 在 `.env` 中把 `USE_MOCK_LLM` 改为 `0`，填入 `LLM_API_KEY`，按需修改 `LLM_BASE_URL` / `LLM_MODEL`
  3. 从对应服务商控制台申请 Key（如 OpenAI / DeepSeek / 通义 / 本地 Ollama），**不要写进源码或提交 `.env`**（已加入 `.gitignore`）
  4. 代码会自动加载 `.env`，无需手动 `export`；详细示例与验证方法见 [`incident-agent/README.md`](incident-agent/README.md#环境变量与模型密钥配置)

| 环境变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `USE_MOCK_LLM` | `1` | `1` 走内置 Mock 决策器；`0` 调用真实 OpenAI 兼容模型 |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | 任意 OpenAI Chat Completions 兼容端点 |
| `LLM_API_KEY` | 空 | 模型密钥；为空时自动降级为 Mock，不报错 |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名，需与服务商匹配 |
| `INCIDENT_DB` | 未设置 | SQLite 检查点路径（如 `runs.sqlite`），启用后会话可跨进程恢复 |

## 克隆与安装

```bash
git clone https://github.com/621-hu/agent-engineering.git
cd agent-engineering

python -m venv .venv
source .venv/bin/activate              # Windows PowerShell: .venv\Scripts\Activate.ps1

# 开发/测试一键安装（含运行依赖 + pytest）
pip install -r requirements-dev.txt

# 只想跑演示、不跑测试时：pip install -r requirements.txt
# 需要完全复现当前验证环境：pip install -r requirements.lock.txt
```

依赖版本说明：`requirements.txt` / `incident-agent/requirements.txt` 均设置了版本上下界，避免未来大版本破坏兼容；`requirements.lock.txt` 为已验证的精确版本锁文件（CI 直接使用它安装）。

## 一键验证

```bash
python -m pytest -q incident-agent/tests memory-rag-agent/tests   # 15 passed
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

## 文档导航

| 文档 | 内容 |
| :--- | :--- |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 组件协作关系、状态机流转、事件流与关键设计取舍 |
| [`incident-agent/README.md`](incident-agent/README.md) | 排障 Agent 功能、API 端点、环境变量与密钥配置、评测结果 |
| [`memory-rag-agent/README.md`](memory-rag-agent/README.md) | 混合检索、记忆治理、引用护栏的原理与评测结果 |

## 维护说明

本项目为个人学习驱动，更新节奏取决于学习进度，不保证及时响应 issue 或合并 PR；示例依赖的第三方库版本可能随时间过时，建议以 `requirements.lock.txt` 复现验证环境。

## 设计参考

参考 GitHub 上同类开源项目的工程实践：`ingyukoh/incident-copilot`（风险分级审批与 SQLite 检查点）、`rohithgowdax/sentinelops`（确定性策略引擎、模型只提议代码裁决）、`statelyai/agent`（事件日志可重放）、`priiyanka-b/incident-agent`（只读调查与变更动作隔离）、`maheedhar2022/incident-memory-agent`（稳定 ID 与引用必须 earned）。

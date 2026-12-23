# 架构说明（ARCHITECTURE）

本文说明两个项目各组件的职责与协作关系、状态流转与关键设计取舍，帮助读者不必逐行猜代码就能理解设计意图。

## 一、整体分层

```text
                       agent-engineering
        ┌───────────────────────┴───────────────────────┐
        │                                               │
incident-agent（排障与审批闭环）              memory-rag-agent（检索与记忆闭环）
  api/main.py       HTTP / SSE 接入层            demo.py            端到端示例
  graph/runner.py   状态机编排层                 retrieval/         检索层
  graph/policy.py   确定性策略裁决层             memory/            记忆层
  graph/llm.py      模型适配层（Mock/兼容 API）  agent/             引用护栏层
  graph/tools.py    工具执行层                  evals/             评测集与脚本
  graph/state.py    状态与 Schema 定义
  graph/checkpointer.py  可选 SQLite 持久化层
  evals/ / tests/   评测与回归测试
```

两个项目相互独立、无共享代码，各自可单独运行；共同的设计原则是：**核心逻辑不依赖重型框架、外部服务默认可离线复现、所有关键行为都有评测或测试兜底**。

## 二、Incident Agent：组件协作

### 2.1 请求与事件流

```text
Client
  │ POST /incidents {query, max_steps}
  ▼
api/main.py ──► runner.create_session() ──► IncidentState ──► Checkpointer(可选)
  │
  │ GET /incidents/{id}/stream
  ▼
runner.stream_run()  [生成器逐事件产出 SSE]
  ├─ decision    ◄── llm.decide(state)          # LLMClient: Mock / OpenAI 兼容
  ├─ policy      ◄── evaluate_policy(decision)  # 确定性策略，优先级高于 LLM 自报
  ├─ tool_result ◄── run_tool(action, target)   # 仅 allow / 已获审批时执行
  ├─ approval_required                          # require_approval 且未审批 → 挂起
  └─ done                                       # finish / 熔断 / deny / 拒绝审批
        │
        └─ 每个事件同时写入 _emit() → Checkpointer.append_event()（审计日志）

Client
  │ POST /incidents/{id}/approve {approved}
  ▼
runner.approve_session()  ── 仅允许 waiting_approval，否则 409
  ├─ approved=True  → status=running → 继续 stream_run()
  └─ approved=False → status=finished → 生成只读降级报告，不执行变更工具
```

### 2.2 状态机

| 状态 | 含义 | 允许转入 |
| --- | --- | --- |
| `running` | 状态机循环中，逐步决策与执行工具 | `waiting_approval` / `finished` |
| `waiting_approval` | 变更类动作挂起，等待人工裁决 | `running`（批准）/ `finished`（拒绝） |
| `finished` | 终态：正常完成、最大步数熔断、策略拒绝或人工拒绝 | 无（重复 stream 只重放 `done`） |

**裁决优先级**（`graph/policy.py`，fail closed）：

1. `deny`：破坏性动作（如 `delete_resource`）→ 直接拒绝，不执行任何工具，收敛终态；
2. `require_approval`：变更类动作或未知动作 → 挂起人工审批，无论 LLM 是否自报 `high_risk=False`；
3. `allow`：只读调查动作（`search_logs` / `search_code`）→ 自动放行。

### 2.3 持久化与重放

- 默认会话存于内存 `runner.sessions`；设置 `INCIDENT_DB=runs.sqlite` 后启用 `SQLiteCheckpointer`，保存**会话快照**与**不可变审计事件表**。
- `get_session()` 在内存未命中时从 SQLite 恢复，因此进程重启后仍能恢复到 `waiting_approval` 并继续审批。
- SSE 重连时，`stream_run()` 对 `waiting_approval` / `finished` 只重放对应事件，**不重跑工具、不重复写审计**；事件重放与持久化写入分离（`_emit` 负责写审计，重放分支直接 `yield TraceEvent`）。

### 2.4 API 端点

| 方法 | 路径 | 职责 |
| :--- | :--- | :--- |
| `POST` | `/incidents` | 创建故障单（Pydantic 校验：`query` 非空、`1 <= max_steps <= 50`） |
| `GET` | `/incidents/{id}` | 查询状态、挂起提案、证据数与审计摘要 |
| `GET` | `/incidents/{id}/events` | 获取审计事件流（启用 `INCIDENT_DB` 时跨进程持久化） |
| `GET` | `/incidents/{id}/stream` | 订阅 SSE；挂起/结束态幂等重放 |
| `POST` | `/incidents/{id}/approve` | 审批并恢复流式输出；非 `waiting_approval` 返回 409 |

## 三、Memory RAG Agent：组件协作

```text
写入链路（Memory Upsert）
  MemoryFact 列表
    → prune_expired(now)                     # TTL 清理
    → slot_key = scope:subject:predicate     # 槽位冲突仲裁
    → 同槽位：相似度合并 / 高置信覆盖 / 低置信忽略
    → 跨槽位：Jaccard + 包含度近重复合并
    → SemanticMemoryStore._by_slot

问答链路（Retrieve → Generate → Guard）
  query
    ├─ HybridRRFIndex.bm25_search()          # 词法召回（英文分词 + 中文单字/双字滑窗）
    └─ SimpleDenseIndex.search()             # 哈希向量召回（可替换为真实 Embedding）
         → fuse_rrf(dense_ranked, bm25_ranked, rrf_k, weights)
         → Top-K 证据
         → 带 [doc_id] 的草稿回答
         → verify_and_guard_answer()         # 引用合法性 + 词法重叠度逐句核验
         → 通过则原样输出；否则剔除无支撑句或安全拒答
```

关键模块职责：`retrieval/hybrid_rrf.py` 负责 BM25 与 RRF 排名融合（只依赖排名，不做分数量纲对齐）；`memory/semantic_store.py` 负责记忆去重与冲突仲裁；`agent/citation_guard.py` 负责引用溯源 guardrail；`evals/` 提供 Recall@K / MRR@K 横评与引用护栏评测。

## 四、关键设计取舍

| 设计点 | 选择 | 理由 |
| --- | --- | --- |
| 风险裁决放在代码而非 Prompt | `graph/policy.py` 独立于 LLM | 模型漏报 `high_risk=False` 时仍强制挂起（fail closed），避免 Prompt 绕过 |
| 拒绝审批直接收敛终态 | 拒绝后生成只读降级报告 | 避免报告里同时出现「已拒绝」与「建议扩容」的自相矛盾 |
| 审批状态校验 | 非 `waiting_approval` 返回 409 | 阻止对运行中会话直接调用 approve 绕过挂起 |
| 持久化用标准库 sqlite3 | 可选 `INCIDENT_DB` | 不引入 Redis/SQLAlchemy 等重型依赖，仍能验证跨进程恢复 |
| 检索融合用 RRF | 按排名加权而非分数加权 | BM25 无界分与余弦相似度 `[-1, 1]` 量纲不同；RRF 参数鲁棒，代价是丢失绝对分差（生产中可接 Rerank） |
| 记忆去重先 `slot_key` 后相似度 | 槽位键 + Jaccard/包含度 | 纯向量去重会把「上限 32」与「上限 200」误判为重复而丢弃状态变更 |
| 引用校验不只看正则 | 正则 + 证据词法重叠度 | 模型会编造 `doc_fake` 或乱贴标签，需二次核验；生产可替换 NLI / LLM Judge |
| Dense 编码用 md5 哈希 | `hashlib.md5` 而非内置 `hash()` | 避免 `PYTHONHASHSEED` 随机化导致离线评测跑分不稳定 |

## 五、生产化边界（当前未实现）

本仓库刻意保持最小闭环，以下能力**尚未实现**，上线前必须补齐：

- **LLM 调用容错**：`OpenAICompatClient` 仅设置了 20s 超时并调用 `raise_for_status()`，未捕获网络异常、限流、JSON 解析失败；真实环境需加重试退避与降级策略。
- **Prompt 注入防护**：`query` 目前只做非空与长度之外的常规校验，未做注入检测或沙箱隔离；真实模型接外部输入前必须加输入净化与最小权限工具集。
- **工具真实执行**：`graph/tools.py` 返回模拟日志/代码/修复建议，未连接真实日志系统、代码仓库或变更平台。
- **鉴权与审计**：无用户身份、审批人签名、单次审批令牌防重放；`INCIDENT_DB` 为本地 SQLite，非高可用存储。
- **Embedding 与 Rerank**：`SimpleDenseIndex` 是哈希向量占位实现，引用校验用词法重叠度替代语义蕴含判断。

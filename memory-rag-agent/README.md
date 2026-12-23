# Memory RAG Agent

聚焦 **混合检索、长期记忆治理与引用溯源** 的知识库 Agent。实现 **BM25 + Dense 向量召回的 RRF 融合**、**基于槽位键的记忆去重合并与 TTL 过期清理**，以及 **引用校验与证据不足拒答降级**。全部核心模块仅依赖 Python 标准库，离线可复现。

## 核心特性

- **RRF 混合检索（`retrieval/hybrid_rrf.py`）**：结合词法（BM25，兼顾英文分词与中文单字/双字滑窗）与向量召回排名，避免不同检索器分数量纲不一致的问题；重复 `doc_id` 保留首次（最高）排名。
- **记忆去重与冲突覆盖（`memory/semantic_store.py`）**：以 `scope:subject:predicate` 作为槽位键区分“同义重复合并”与“新值冲突覆盖”，相似度结合 Jaccard 与包含度兜底（识别「上限 32」→「上限 32 条连接」这类中文同义扩展），支持置信度仲裁与 TTL 自动清理。
- **引用校验与拒答护栏（`agent/citation_guard.py`）**：逐句核验 `[doc_id]` 是否存在于真实检索证据中、是否存在无支撑断言，低支撑句子自动剔除或触发拒答。

## 架构说明

数据流分为两条链路：

1. **写入链路（Memory Upsert）**：从对话/文档中抽取结构化 `MemoryFact` → 清理过期条目 → 按 `slot_key` 判断冲突覆盖或相似度去重 → 写入活跃记忆库。
2. **问答链路（Retrieve → Generate → Guard）**：查询同时走 BM25 与 Dense 召回 → 通过 RRF 按排名融合取 Top-K → 生成带 `[doc_id]` 的草稿回答 → 经 `verify_and_guard_answer` 校验后输出最终结果。

## 目录结构

```text
memory-rag-agent/
├── retrieval/hybrid_rrf.py        # BM25 索引与 RRF 排名融合
├── memory/semantic_store.py       # 槽位键去重、冲突更新与 TTL 裁剪
├── agent/citation_guard.py        # 引用合法性校验与拒答降级
├── evals/
│   ├── retrieval_dataset.jsonl    # 检索评测集
│   ├── eval_retrieval.py          # Recall@K / MRR@K 横向对比脚本
│   └── eval_citation_guard.py     # 引用护栏离线评测
├── tests/                         # pytest 回归测试
└── demo.py                        # 端到端最小运行示例
```

## 快速开始

> **环境变量与密钥**：本项目**不需要任何环境变量或 LLM/Embedding API Key**，全部核心模块仅依赖 Python 标准库，离线即可完整复现。如需接入真实 Embedding 模型，可自行增加配置变量并在 `evals/eval_retrieval.py` 的 `_embed` / `SimpleDenseIndex` 中替换编码逻辑。

```bash
# 运行端到端演示（零第三方依赖；若从仓库根目录运行，先 pip install -r requirements-dev.txt 以使用 pytest）
python demo.py

# 运行检索对比评测
python evals/eval_retrieval.py

# 运行引用护栏评测与单元测试
python evals/eval_citation_guard.py
python -m pytest -q tests
```

## 检索评测对比

使用 `evals/eval_retrieval.py` 在相同语料与 4 条查询集上横向对比（K=3，`rrf_k=60`）。Dense 侧内置稳定哈希向量索引（基于 `hashlib.md5`，避免 `PYTHONHASHSEED` 随机化；接真实 Embedding 时替换 `_embed` 逻辑即可）：

| Method | Recall@3 | MRR@3 | 备注 |
| :--- | :---: | :---: | :--- |
| Pure BM25 | `0.875` | `1.000` | 精确术语命中强，同义改写较弱 |
| Dense | `1.000` | `1.000` | 语义泛化强，精确代号易漏召回 |
| **Hybrid RRF** | **`0.875`** | **`1.000`** | **兼顾字面与语义召回** |

> 说明：示例语料仅 5 篇文档、4 条查询，三种方法差距不大，RRF 在 q3（多相关文档且伴随噪声词）上因 BM25 排名靠后而未超过 Dense；在更大规模、含同义改写与噪声文档的真实语料上，RRF 的排名鲁棒性优势更明显。可将 `dense_weight` / `rrf_k` 作为消融实验参数继续调优。

## 引用护栏评测

`evals/eval_citation_guard.py` 用 6 条标注样本覆盖有效引用、幻觉引用、无引用断言、低支撑与空回答：

| 指标 | 说明 | 实测结果 |
| :--- | :--- | :---: |
| `citation_accuracy` | `passed` 判定与标注一致的比例 | `1.000` |
| `guard_accuracy` | 降级/拒答行为与标注一致的比例 | `1.000` |
| `refusal_rate` | 触发安全拒答的样本比例 | `0.333` |

## 工程取舍说明

- **为什么用 RRF 而不是线性加权？** BM25 无界分与余弦相似度 `[-1, 1]` 量纲不同，RRF 仅依赖排名，参数鲁棒性更高；生产中可在 RRF Top-20 后接 Cross-Encoder Rerank 补回分差信息。
- **为什么先按 `slot_key` 再做相似度去重？** 纯向量去重容易把“上限 32”和“上限 200”误判为重复而丢弃新值；槽位键能显式分离“同义合并”和“状态变更”。
- **引用校验为什么不能只看正则 `[doc_id]`？** 模型很容易“乱贴标签”（如编造 `doc_fake` 或把无关文档贴在句尾），必须结合证据文本重叠度或 NLI / LLM Judge 做二次核验；当前使用词法重叠度做轻量核验，后续可替换为语义蕴含模型。

"""引用护栏离线评测：量化幻觉引用拦截、无引用剔除与拒答降级效果。

参考 SentinelOps 的 120 条原子陈述引用核查与 incident-memory-agent 的
「引用必须被召回证据 earned」原则，用确定性标注样本评估护栏行为。
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.citation_guard import verify_and_guard_answer

EVIDENCE = {
    "doc_pool": "数据库连接池上限为 32，超时阈值 5000ms，建议开启熔断降级。",
    "doc_auth": "JWT 访问令牌有效期为 15 分钟，刷新令牌为 7 天。",
    "doc_deploy": "灰度发布先切 5% 流量，观察 504 错误率与 P99 延迟。",
}

CASES = [
    {"id": "c1", "answer": "数据库连接池上限为 32，超时阈值 5000ms [doc_pool]。", "expect_pass": True, "expect_refusal": False},
    {"id": "c2", "answer": "连接池上限为 32 [doc_pool]。Redis 集群已自动扩容 [doc_fake]。", "expect_pass": False, "expect_refusal": False},
    {"id": "c3", "answer": "连接池上限为 32 [doc_pool]。另外系统支持多云部署。", "expect_pass": False, "expect_refusal": False},
    {"id": "c4", "answer": "灰度发布先切 5% 流量，观察 504 错误率与 P99 延迟 [doc_deploy]。", "expect_pass": True, "expect_refusal": False},
    {"id": "c5", "answer": "Kubernetes 集群已跨区域容灾 [doc_pool]。", "expect_pass": False, "expect_refusal": True},
    {"id": "c6", "answer": "", "expect_pass": False, "expect_refusal": True},
]


def evaluate() -> dict:
    pass_hits = 0
    refusal_hits = 0
    refusals = 0
    details = []

    for case in CASES:
        report = verify_and_guard_answer(case["answer"], EVIDENCE)
        is_refusal = report.guarded_answer.startswith("检索到的证据不足以支撑")
        ok = (report.passed == case["expect_pass"]) and (is_refusal == case["expect_refusal"])
        pass_hits += int(report.passed == case["expect_pass"])
        refusal_hits += int(is_refusal == case["expect_refusal"])
        refusals += int(is_refusal)
        details.append({
            "id": case["id"],
            "passed": report.passed,
            "invalid_ids": report.invalid_ids,
            "unsupported": len(report.unsupported_sentences),
            "refusal": is_refusal,
            "expected_match": ok,
        })

    n = len(CASES)
    return {
        "samples": n,
        "citation_accuracy": round(pass_hits / n, 3),
        "guard_accuracy": round(refusal_hits / n, 3),
        "refusal_rate": round(refusals / n, 3),
        "details": details,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))

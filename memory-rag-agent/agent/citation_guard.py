from __future__ import annotations

import re
from dataclasses import dataclass

CITATION_PATTERN = re.compile(r"\[([A-Za-z0-9_.:-]+)\]")


@dataclass
class CitationReport:
    passed: bool
    cited_ids: list[str]
    invalid_ids: list[str]
    unsupported_sentences: list[str]
    guarded_answer: str


def _content_tokens(text: str) -> set[str]:
    clean = CITATION_PATTERN.sub("", text.lower())
    return {t for t in re.findall(r"[a-z0-9_\u4e00-\u9fff]{2,}", clean)}


def verify_and_guard_answer(
    answer: str,
    evidence_by_id: dict[str, str],
    min_overlap_ratio: float = 0.15,
    refusal_message: str = "检索到的证据不足以支撑该结论，暂不作肯定回答；请补充相关文档或缩小查询范围。",
) -> CitationReport:
    cited_ids = list(dict.fromkeys(CITATION_PATTERN.findall(answer)))
    valid_ids = set(evidence_by_id.keys())
    invalid_ids = [cid for cid in cited_ids if cid not in valid_ids]

    sentences = [s.strip() for s in re.split(r"(?<=[。！？.!?])\s*", answer) if s.strip()]
    unsupported: list[str] = []

    for sent in sentences:
        sent_cites = CITATION_PATTERN.findall(sent)
        if not sent_cites:
            unsupported.append(sent)
            continue

        sent_tokens = _content_tokens(sent)
        if not sent_tokens:
            continue

        ev_tokens: set[str] = set()
        for cid in sent_cites:
            if cid in evidence_by_id:
                ev_tokens |= _content_tokens(evidence_by_id[cid])

        overlap = len(sent_tokens & ev_tokens) / max(len(sent_tokens), 1)
        if overlap < min_overlap_ratio:
            unsupported.append(sent)

    passed = (len(cited_ids) > 0) and (len(invalid_ids) == 0) and (len(unsupported) == 0)
    if passed:
        guarded = answer
    else:
        # 降级策略：只保留有有效引用且有重叠支撑的句子；若全灭则拒答
        kept = [s for s in sentences if s not in unsupported and all(c in valid_ids for c in CITATION_PATTERN.findall(s))]
        guarded = "\n".join(kept) if kept else refusal_message

    return CitationReport(
        passed=passed,
        cited_ids=cited_ids,
        invalid_ids=invalid_ids,
        unsupported_sentences=unsupported,
        guarded_answer=guarded,
    )

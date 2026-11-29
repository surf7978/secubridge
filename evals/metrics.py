"""검색 지표: Recall@k, MRR, nDCG@k.

ranked는 검색기가 낸 chunk_id의 순서 목록, gold는 사람이 정한 정답 chunk_id 집합이다.
정답이 0건이면 분모가 없으므로 예외를 낸다(조용히 0.0으로 두지 않는다).
"""
import math


def recall_at_k(ranked: list[str], gold: set[str], k: int) -> float:
    if not gold:
        raise ValueError("정답이 0건입니다: 분모 없는 재현율은 숫자가 아닙니다")
    return len(set(ranked[:k]) & gold) / len(gold)


def mrr(ranked: list[str], gold: set[str]) -> float:
    for rank, cid in enumerate(ranked, 1):
        if cid in gold:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: list[str], gold: set[str], k: int) -> float:
    dcg = sum(1 / math.log2(r + 1) for r, cid in enumerate(ranked[:k], 1) if cid in gold)
    ideal = sum(1 / math.log2(r + 1) for r in range(1, min(len(gold), k) + 1))
    return dcg / ideal if ideal else 0.0

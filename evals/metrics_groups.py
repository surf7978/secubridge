"""정답 묶음 단위 검색 지표(평가셋 v3용): 묶음 Recall@k, 묶음 MRR.

정답 묶음은 원래 정답 청크(`gold_chunks`) 하나와, 그 청크와 같은 내용으로 인정한 청크들의 집합이다.
묶음 안의 청크 중 하나만 찾아도 그 묶음을 찾은 것으로 친다. 같은 묶음의 청크를 여러 개 찾아도 한 번만 센다.
기존 청크 단위 지표(`metrics.py`)는 v1·v2용으로 그대로 둔다.
"""


def _check(groups: list[set[str]]) -> None:
    if not groups:
        raise ValueError("정답 묶음이 0개입니다: 분모 없는 재현율은 숫자가 아닙니다")
    if any(not g for g in groups):
        raise ValueError("빈 정답 묶음이 있습니다")


def group_recall_at_k(ranked: list[str], groups: list[set[str]], k: int) -> float:
    """상위 k개 안에서 하나라도 찾은 정답 묶음의 비율."""
    _check(groups)
    top = set(ranked[:k])
    return sum(bool(top & g) for g in groups) / len(groups)


def group_mrr(ranked: list[str], groups: list[set[str]]) -> float:
    """어느 묶음이든 묶음에 든 청크가 처음 나온 순위의 역수. 없으면 0."""
    _check(groups)
    members = set().union(*groups)
    for rank, cid in enumerate(ranked, 1):
        if cid in members:
            return 1.0 / rank
    return 0.0

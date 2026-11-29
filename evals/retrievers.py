"""D2 베이스라인 검색기: BM25(글자 2-gram), 밀집(KURE-v1, 로컬), RRF.

고유 청크(duplicate_of == null)만 색인한다. 정답과 순위는 모두 chunk_id 단위다.
밀집 벡터는 data/emb_kure_v1.npy에 캐시한다(없으면 `python evals/retrievers.py embed`로 생성).
임베딩은 로컬 모델이라 코퍼스와 질문이 외부로 나가지 않는다.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.rag.bm25 import BM25, ngram, load_chunks as read_official_chunks
CHUNKS = ROOT / "data" / "chunks.jsonl"
EMB = ROOT / "data" / "emb_kure_v1.npy"
EMB_IDS = ROOT / "data" / "emb_kure_v1.ids.json"
MODEL = "nlpai-lab/KURE-v1"


def load_chunks() -> list[dict]:
    return read_official_chunks(CHUNKS)




def pick_device(requested: str | None = None) -> str:
    """요청한 장치를 쓰고, 없으면 CUDA > MPS > CPU 순으로 고른다."""
    if requested:
        return requested
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def sync_device(device: str) -> None:
    import torch

    if device.startswith("cuda"):
        torch.cuda.synchronize()
    elif device == "mps":
        torch.mps.synchronize()


class Dense:
    def __init__(self, chunks: list[dict], device: str | None = None):
        import numpy as np
        from sentence_transformers import SentenceTransformer

        ids = json.loads(EMB_IDS.read_text())
        if ids != [c["chunk_id"] for c in chunks]:
            raise RuntimeError("임베딩 캐시의 chunk_id가 현재 청크와 다릅니다: 다시 embed 하세요")
        self.ids, self.mat = ids, np.load(EMB)
        self.device = pick_device(device)
        self.model = SentenceTransformer(MODEL, device=self.device)

    def search(self, q: str, k: int = 10) -> list[tuple[str, float]]:
        v = self.model.encode([q], normalize_embeddings=True)[0]
        sims = self.mat @ v
        top = sims.argsort()[::-1][:k]
        return [(self.ids[i], float(sims[i])) for i in top]


def rrf_scored(lists: list[list[str]], k: int = 10, K: int = 60) -> list[tuple[str, float]]:
    sc: dict[str, float] = defaultdict(float)
    for lst in lists:
        for rank, cid in enumerate(lst, 1):
            sc[cid] += 1 / (K + rank)
    return sorted(sc.items(), key=lambda x: -x[1])[:k]


def rrf(lists: list[list[str]], k: int = 10, K: int = 60) -> list[str]:
    return [cid for cid, _ in rrf_scored(lists, k=k, K=K)]


def embed(device: str | None = None) -> None:
    import numpy as np
    from sentence_transformers import SentenceTransformer

    chunks = load_chunks()
    device = pick_device(device)
    m = SentenceTransformer(MODEL, device=device)
    texts = [c["text"] for c in chunks]
    # 긴 청크가 몰리지 않게 길이순으로 배치해 속도를 높이고, 저장은 원래 순서로 되돌린다.
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    out = np.zeros((len(texts), 1024), dtype="float32")
    B = 16
    for s in range(0, len(order), B):
        idx = order[s : s + B]
        out[idx] = m.encode([texts[i] for i in idx], batch_size=B, normalize_embeddings=True)
        if (s // B) % 100 == 0:
            print(f"{s}/{len(order)}", flush=True)
    sync_device(device)
    np.save(EMB, out)
    EMB_IDS.write_text(json.dumps([c["chunk_id"] for c in chunks]))
    print("저장:", EMB, out.shape)


if __name__ == "__main__":
    if sys.argv[1:2] == ["embed"] and sys.argv[2:] in ([], ["--device", sys.argv[-1]]):
        embed(sys.argv[-1] if len(sys.argv) == 4 else None)
    else:
        print(__doc__)

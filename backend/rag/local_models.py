"""Self-hosted search models and their corpus-specific vector cache."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock

from backend.services.artifact_identity import sha256_utf8_lf


EMBEDDING_MODEL = ("nlpai-lab/KURE-v1", "444abe2a0ef1d6fd226b31de0b94133430b4de8e")
RERANK_MODEL = ("BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e")
MAX_TOKENS = 512
BATCH_SIZE = 24
DIMENSIONS = 1024
_MODEL_LOCK = RLock()


def model_path(root: Path, model: tuple[str, str]) -> Path:
    return root / model[0].replace("/", "__") / model[1]


@lru_cache(maxsize=2)
def _corpus_sha(corpus: Path, mtime_ns: int, size: int) -> str:
    return sha256_utf8_lf(corpus)


def vector_path(root: Path, corpus: Path, ids: list[str]) -> tuple[Path, str]:
    stat = corpus.stat()
    digest = _corpus_sha(corpus, stat.st_mtime_ns, stat.st_size)
    identity = {
        "corpus": digest, "order": sha256("\n".join(ids).encode()).hexdigest(),
        "model": EMBEDDING_MODEL, "max_tokens": MAX_TOKENS, "pooling": "cls", "dtype": "bfloat16",
    }
    key = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:20]
    return root / f"kure-{key}.npy", digest


def validate_matrix(matrix, count: int) -> None:
    import numpy as np

    if matrix.shape != (count, DIMENSIONS) or matrix.dtype != np.float32 or not np.isfinite(matrix).all():
        raise ValueError("LOCAL_EMBEDDING_MATRIX_INVALID")


@lru_cache(maxsize=1)
def load_matrix(path: Path, mtime_ns: int, size: int, count: int):
    import numpy as np

    matrix = np.load(path, allow_pickle=False)
    validate_matrix(matrix, count)
    return matrix


@lru_cache(maxsize=2)
def _load_model(path: Path, device: str, *, rerank: bool):
    import torch
    from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    loader = AutoModelForSequenceClassification if rerank else AutoModel
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = loader.from_pretrained(path, dtype=dtype, local_files_only=True).to(device).eval()
    return tokenizer, model


def encode(root: Path, texts: list[str], *, device: str = "cpu"):
    import numpy as np
    import torch

    with _MODEL_LOCK:
        tokenizer, model = _load_model(model_path(root, EMBEDDING_MODEL), device, rerank=False)
    vectors = []
    with torch.inference_mode():
        for offset in range(0, len(texts), BATCH_SIZE):
            tokens = tokenizer(
                texts[offset:offset + BATCH_SIZE], padding=True, truncation=True,
                max_length=MAX_TOKENS, return_tensors="pt",
            ).to(device)
            cls = model(**tokens).last_hidden_state[:, 0, :].float()
            vectors.append(torch.nn.functional.normalize(cls, p=2, dim=1).cpu().numpy())
    result = np.concatenate(vectors)
    validate_matrix(result, len(texts))
    return result


def rerank(root: Path, query: str, documents: list[str], *, device: str = "cpu") -> list[float]:
    import numpy as np
    import torch

    with _MODEL_LOCK:
        tokenizer, model = _load_model(model_path(root, RERANK_MODEL), device, rerank=True)
    pairs = [(query, document) for document in documents]
    scores = []
    with torch.inference_mode():
        for offset in range(0, len(pairs), BATCH_SIZE):
            tokens = tokenizer(
                pairs[offset:offset + BATCH_SIZE], padding=True, truncation=True,
                max_length=MAX_TOKENS, return_tensors="pt",
            ).to(device)
            scores.extend(model(**tokens).logits.float().squeeze(-1).cpu().tolist())
    if not np.isfinite(scores).all():
        raise ValueError("LOCAL_RERANK_SCORES_INVALID")
    return scores


def rank_dense(matrix, vector, ids: list[str]) -> list[str]:
    import numpy as np

    return [ids[i] for i in np.argsort(-(matrix @ vector), kind="stable")]

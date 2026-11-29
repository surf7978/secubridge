"""샘플 100건을 로컬 KURE-v1로 임베딩해 시간을 잰다. 사용: bench_local.py {mps|cpu} [batch]"""
import json, sys, time, platform
from pathlib import Path
import torch
from sentence_transformers import SentenceTransformer

dev = sys.argv[1]; bs = int(sys.argv[2]) if len(sys.argv) > 2 else 16
here = Path(__file__).parent
texts = [json.loads(l)["text"] for l in (here / "sample_100.jsonl").open()]
t0 = time.time(); m = SentenceTransformer("nlpai-lab/KURE-v1", device=dev); load = time.time() - t0
tok = sum(len(m.tokenizer(t)["input_ids"]) for t in texts)
m.encode(texts[:bs], batch_size=bs)  # 워밍업(첫 호출 컴파일·캐시 제외)
if dev == "mps": torch.mps.synchronize()
t0 = time.time(); e = m.encode(texts, batch_size=bs, normalize_embeddings=True)
if dev == "mps": torch.mps.synchronize()
sec = time.time() - t0
r = {"model": "nlpai-lab/KURE-v1", "device": dev, "batch": bs, "n": len(texts), "dim": int(e.shape[1]),
     "seconds": round(sec, 2), "chunks_per_sec": round(len(texts) / sec, 2), "avg_tokens": round(tok / len(texts), 1),
     "model_load_sec": round(load, 1), "est_10k_sec": round(sec * 100, 0), "torch": torch.__version__,
     "machine": platform.platform(), "threads": torch.get_num_threads()}
print(json.dumps(r, ensure_ascii=False))
with (here / "results_local.jsonl").open("a") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")

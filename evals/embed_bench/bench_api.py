"""샘플 100건을 OpenRouter 경유 text-embedding-3-small로 임베딩해 시간·토큰·비용을 잰다.
키는 환경변수 OPENROUTER_API_KEY (직접 실행: set -a; source .env; set +a; python bench_api.py)."""
import json, time, os
from pathlib import Path
import tiktoken
from openai import OpenAI

here = Path(__file__).parent
texts = [json.loads(l)["text"] for l in (here / "sample_100.jsonl").open()]
model, price = "openai/text-embedding-3-small", 0.02  # OpenRouter 모델명, $/1M 토큰(OpenAI 단가 기준 추정)
tok = sum(len(tiktoken.get_encoding("cl100k_base").encode(t)) for t in texts)
c = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"]); t0 = time.time()
resp = c.embeddings.create(model=model, input=texts)
sec = time.time() - t0
used = resp.usage.total_tokens
r = {"model": model, "n": len(texts), "seconds": round(sec, 2), "tokens_api": used, "tokens_tiktoken": tok,
     "cost_usd_100": round(used / 1e6 * price, 6), "est_10k_usd": round(used / 1e6 * price * 100, 4), "est_10k_sec_single_batch": round(sec * 100)}
print(json.dumps(r, ensure_ascii=False))
with (here / "results_api.jsonl").open("a") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")

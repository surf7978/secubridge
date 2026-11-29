"""HF_HUB_OFFLINE=1 상태에서 임베딩과 리랭크가 도는지 확인한다."""
import os, sys, time
assert os.environ.get("HF_HUB_OFFLINE") == "1", "HF_HUB_OFFLINE=1 로 실행하세요"
from sentence_transformers import SentenceTransformer, CrossEncoder
t = time.time()
e = SentenceTransformer("nlpai-lab/KURE-v1", device="mps", local_files_only=True)
v = e.encode(["SQL 삽입 보안약점 조치 방법"], normalize_embeddings=True)
print("embed ok", v.shape, round(time.time() - t, 1), "s")
t = time.time()
r = CrossEncoder("BAAI/bge-reranker-v2-m3", device="mps", local_files_only=True)
s = r.predict([("SQL 삽입 조치", "PreparedStatement로 바인딩 변수를 사용한다."), ("SQL 삽입 조치", "점심 메뉴는 김치찌개다.")])
print("rerank ok", [round(float(x), 3) for x in s], round(time.time() - t, 1), "s")
assert s[0] > s[1], "리랭크 순서가 이상함"

# G2: 평가자가 `docker compose up` 한 줄로 띄울 수 있어야 합니다.
FROM python:3.12-slim

WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY frontend/ui/ ./frontend/ui/
COPY data/ ./data/
# voyage-4 벡터(data/emb_api)를 이미지에 넣어 배포에서도 BM25+벡터 혼합 검색을 씁니다.
ENV DENSE_VECTOR_DIR=/app/data/emb_api
COPY db/02_user_memories.sql ./db/02_user_memories.sql

ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port \"$PORT\""]

"""청크 본문의 잡음(세로 목차, 반복 쪽 머리말)을 지운다. 청크 경계와 chunk_id는 바꾸지 않는다.
실행: python3 -I data/clean_chunk_noise.py [--limit N] [--changed-out 파일]
  --limit N: 아직 정리되지 않은 청크 가운데 파일 순서로 앞의 N개만 정리한다(PR을 나눠 반영할 때 사용).
  --changed-out: 이번 실행에서 바뀐 chunk_id 목록을 JSON으로 쓴다(벡터 재임베딩 대상).

규칙
1) 세로 목차: 한 줄이 한글 1~2자(․· 포함), '제N장', 숫자만인 줄이 이어진 블록 가운데
   한 글자 줄이 8개 이상이고 '제N장'·숫자 줄이 2개 이상인 블록을 지운다(한 글자씩 끊긴 표 머리글은 남긴다).
2) 쪽 머리말: PDF에서 chunk_noise_headers.json에 고정한 문서별 머리말 꼴(숫자를 #로 바꾼 줄)과 같은 줄을 지운다.
   목록은 '쪽번호 + 제목' 또는 '제목 + 쪽번호' 꼴(제목에 숫자 없음, 한글 5자 이상)이 같은 문서에서 5번 이상 나온 줄로 만들었다.
정리한 청크는 text·chars·chunk_sha256·page_spans를 새 본문 기준으로 다시 쓴다. manifest.jsonl은 바꾸지 않는다."""
import argparse, collections, hashlib, json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
CHUNKS = os.path.join(HERE, "chunks.jsonl")
HEADERS = os.path.join(HERE, "chunk_noise_headers.json")
_ONE = re.compile(r"[가-힣․·]{1,2}")
_SEP = re.compile(r"제\s*\d+\s*장|\d{1,2}")
_HDR = re.compile(r"^(\d{1,3}\s+(?P<a>\S.{2,39})|(?P<b>\S.{2,39}?)\s+\d{1,3})$")
VERT_MIN, SEP_MIN, HDR_MIN, HDR_HANGUL = 8, 2, 5, 5


def header_key(line):
    """머리말 후보면 숫자를 #로 바꾼 꼴을, 아니면 None을 돌려준다."""
    m = _HDR.match(line.strip())
    if not m:
        return None
    title = m.group("a") or m.group("b")
    if len(re.findall(r"[가-힣]", title)) < HDR_HANGUL or re.search(r"\d", title):
        return None
    return re.sub(r"\d+", "#", line.strip())


def find_header_keys(rows):
    """문서별 반복 머리말 꼴. chunk_noise_headers.json을 다시 만들 때만 쓴다."""
    cnt = collections.defaultdict(collections.Counter)
    for d in rows:
        if d.get("duplicate_of") or not d["source_path"].lower().endswith(".pdf"):
            continue
        for line in d["text"].splitlines():
            k = header_key(line)
            if k:
                cnt[d["doc_id"]][k] += 1
    return {doc: sorted(k for k, v in c.items() if v >= HDR_MIN) for doc, c in sorted(cnt.items())
            if any(v >= HDR_MIN for v in c.values())}


def noise_lines(text, keys=()):
    """지울 줄 번호 집합."""
    lines, drop, i = text.split("\n"), set(), 0
    while i < len(lines):
        j, ones, seps = i, 0, 0
        while j < len(lines) and (_ONE.fullmatch(lines[j].strip()) or _SEP.fullmatch(lines[j].strip())):
            ones += bool(_ONE.fullmatch(lines[j].strip()))
            seps += bool(_SEP.fullmatch(lines[j].strip()))
            j += 1
        if ones >= VERT_MIN and seps >= SEP_MIN:
            drop.update(range(i, j))
        i = max(j, i + 1)
    keys = set(keys)
    if keys:
        drop.update(n for n, line in enumerate(lines) if n not in drop and header_key(line) in keys)
    return drop


def respan(text, spans, drop):
    """지운 줄을 뺀 본문 기준으로 page_spans를 다시 계산한다. 이어 붙이는 줄바꿈은 앞 줄의 쪽으로 본다."""
    if not spans:
        return spans
    page_at = [None] * len(text)
    for s in spans:
        for i in range(s["start"], min(s["end"] + 1, len(text))):
            page_at[i] = s["page"]
    lines, starts, pos = text.split("\n"), [], 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    kept = [n for n in range(len(lines)) if n not in drop]
    old = []
    for k, n in enumerate(kept):
        old += range(starts[n], starts[n] + len(lines[n]))
        if k < len(kept) - 1:
            old.append(starts[n] + len(lines[n]))
    out = []
    for new_i, old_i in enumerate(old):
        p = page_at[old_i] if old_i < len(page_at) else None
        p = p if p is not None else (out[-1]["page"] if out else spans[0]["page"])
        if out and out[-1]["page"] == p:
            out[-1]["end"] = new_i
        else:
            out.append({"page": p, "start": new_i, "end": new_i})
    return out


def clean_row(row, keys=()):
    """정리한 행(새 dict) 또는 바뀔 것이 없으면 None."""
    drop = noise_lines(row["text"], keys)
    if not drop:
        return None
    lines = row["text"].split("\n")
    new = "\n".join(line for n, line in enumerate(lines) if n not in drop)
    if not new.strip():
        return None
    out = dict(row, text=new, chars=len(new), chunk_sha256=hashlib.sha256(new.encode()).hexdigest())
    if row.get("page_spans"):
        out["page_spans"] = respan(row["text"], row["page_spans"], drop)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", default=CHUNKS)
    ap.add_argument("--headers", default=HEADERS)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--changed-out")
    a = ap.parse_args()
    with open(a.headers, encoding="utf-8") as f:
        keys = json.load(f)
    with open(a.chunks, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    changed = []
    for i, row in enumerate(rows):
        if row.get("duplicate_of") or (a.limit is not None and len(changed) >= a.limit):
            continue
        new = clean_row(row, keys.get(row["doc_id"], ()))
        if new:
            rows[i] = new
            changed.append(row["chunk_id"])
    with open(a.chunks, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    if a.changed_out:
        with open(a.changed_out, "w", encoding="utf-8") as f:
            json.dump(changed, f, ensure_ascii=False, indent=0)
    print(f"정리한 청크 {len(changed)}개")


if __name__ == "__main__":
    main()

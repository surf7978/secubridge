"""질의에 사전을 적용한다. 원 질문은 항상 유지하고, 추가어와 근거만 돌려준다."""
import json,re,unicodedata as ud
from pathlib import Path
def norm(s): return re.sub(r"\s+","",ud.normalize("NFC",s)).lower()
def has(q,form):
    f=norm(form)
    if f.isascii() and f.replace("-","").isalnum() and len(f)<=6:
        return re.search(rf"(?<![0-9a-z]){re.escape(f)}(?![0-9a-z])",q) is not None
    return f in q
def load(path): return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
def expand(query,items,enabled=("synonym","situation")):
    q=norm(query); add={}; fired=[]; held=[]
    for it in items:
        if it["type"]=="synonym" and "synonym" in enabled:
            hit=[f for f in it["forms"] if has(q,f)]
            if hit:
                for f in it["forms"]:
                    if f not in hit: add[f]=max(add.get(f,0),it["weight"])
                fired.append(it["id"])
    sit=[]
    for it in items:
        if it["type"]!="situation" or "situation" not in enabled: continue
        if not all(any(has(q,a) for a in g) for g in it["all"]): continue
        if any(has(q,n) for n in it["none"]): held.append((it["id"],"보류 조건")); continue
        sit.append(it)
    # 같은 혼동군에서 둘 이상 걸리면 어느 쪽인지 단서가 부족하므로 모두 보류한다.
    for it in sit:
        rivals=[o["id"] for o in sit if o is not it and set(o["groups"])&set(it["groups"])]
        if rivals: held.append((it["id"],"혼동군 충돌:"+",".join(rivals))); continue
        for t in it["terms"]:
            if not has(q,t): add[t]=max(add.get(t,0),it["weight"])
        fired.append(it["id"])
    return {"original":query,"added":sorted(add.items()),"fired":fired,"held":held}

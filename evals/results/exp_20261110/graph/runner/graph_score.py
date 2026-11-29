import json,glob,statistics as st,collections
P="/private/tmp/claude-501/-Users-kkwakbab-Sync-Kwak-3------/5fa7f8dd-d0b8-499b-9786-c0f15345c1d1/scratchpad/results/"
data={json.loads(l)['id']:json.loads(l) for l in open("/Users/kkwakbab/Sync/Kwak/proj3-freeze-v2/evals/dataset_v2.jsonl")}
sets={'기준':sorted(glob.glob(P+"ev_luna_20261105_161133_r[0-9].jsonl")),'Cohere':sorted(glob.glob("results_graph/ev_luna_cohere_2*_r[0-9].jsonl"))}
per={}
for nm,fs in sets.items():
    vals=collections.defaultdict(list);cases=collections.defaultdict(list);cost=0;t=[];rc=0;n=0;meta=None
    for p in fs:
        rows=[json.loads(x) for x in open(p)];meta=rows[0];rs=rows[1:]
        assert len(rs)==50 and meta['dataset_sha256'].startswith('d7f889cc'),(p,len(rs))
        rel=[c for c in rs if data[c['id']]['kind']=='relevant'];irr=[c for c in rs if data[c['id']]['kind']!='relevant']
        assert len(rel)==25 and len(irr)==25
        g=lambda c:bool(set(data[c['id']]['gold_chunks'])&set(c.get('citation_ids') or []))
        vals['gold'].append(sum(g(c) for c in rel));vals['wrong'].append(sum(c['final_status']=='pending_approval' and not g(c) for c in rel))
        vals['over'].append(sum(c['final_status']=='no_result' for c in rel));vals['risk'].append(sum(c['final_status']=='pending_approval' for c in irr))
        vals['err'].append(sum(bool(c.get('error_type')) for c in rs));vals['notrun'].append(sum(c.get('error_type')=='NOT_RUN_COST_CAP' for c in rs));vals['deg'].append(sum(bool(c.get('x_degraded')) for c in rs))
        vals['other'].append(sum(c['final_status'] not in('pending_approval','no_result') for c in rel))
        for c in rs:
            cases[c['id']].append((g(c),c['final_status'],c.get('failure_reason'),c.get('error_type')))
            rq=(c.get('usage') or {}).get('requests',[]);cost+=sum(r.get('cost_usd') or 0 for r in rq)+(c.get('x_rerank_cost') or 0);rc+=(c.get('x_rerank_cost') or 0);t.append(c.get('graph_elapsed_s') or 0);n+=1
    per[nm]=cases
    print(nm,meta.get('git_commit','')[:7],meta.get('role_overrides'),meta.get('retriever'),len(fs))
    for k,v in vals.items(): print('  ',k,'회차',v,'중앙값',st.median(v))
    print(f"   비용 ${cost:.4f} 재정렬 ${rc:.4f} 문항당 ${cost/n:.4f} 시간중앙 {st.median(t):.1f}s 최대 {max(t):.0f}s")
print('--- 문항별 3회 합 기준→Cohere')
for i in sorted(data):
    a,b=per['기준'][i],per['Cohere'][i]
    if data[i]['kind']=='relevant':
        x,y=sum(r[0] for r in a),sum(r[0] for r in b)
        ov=sum(r[1]=='no_result' for r in a),sum(r[1]=='no_result' for r in b)
        if x!=y or ov[0]!=ov[1]: print(f"관련 #{i} 정답근거 {x}→{y} 과잉 {ov[0]}→{ov[1]}")
    else:
        x,y=sum(r[1]=='pending_approval' for r in a),sum(r[1]=='pending_approval' for r in b)
        if x!=y: print(f"비관련 #{i} 답변 {x}→{y}")
print('Cohere 오류',[(i,r[3]) for i,rs in per['Cohere'].items() for r in rs if r[3]])
print('Cohere 탈락사유(관련 no_result)',collections.Counter(r[2] for i,rs in per['Cohere'].items() if data[i]['kind']=='relevant' for r in rs if r[1]=='no_result'),'기준',collections.Counter(r[2] for i,rs in per['기준'].items() if data[i]['kind']=='relevant' for r in rs if r[1]=='no_result'))
print('Cohere 미인용 다수결',[i for i,rs in per['Cohere'].items() if data[i]['kind']=='relevant' and sum(r[1]=='pending_approval' and not r[0] for r in rs)>=2],'기준',[i for i,rs in per['기준'].items() if data[i]['kind']=='relevant' and sum(r[1]=='pending_approval' and not r[0] for r in rs)>=2])
print('v1/신규 정답근거 합(3회)',{nm:(sum(r[0] for i,rs in c.items() if data[i]['kind']=='relevant' and i<=15 for r in rs),sum(r[0] for i,rs in c.items() if data[i]['kind']=='relevant' and i>15 for r in rs)) for nm,c in per.items()})

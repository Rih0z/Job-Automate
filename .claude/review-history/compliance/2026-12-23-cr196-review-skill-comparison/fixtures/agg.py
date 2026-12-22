import json,os,statistics as st,sys
T=json.load(open('truth/truth.json',encoding='utf-8')); M=json.load(open('grading2/map.json')); V={'found':1,'partial':.5,'missed':0}
def runs(arm,fx):
    r=[]
    for n in(1,2,3):
        k=f'{arm}__{fx}__{n}'
        if k in M and os.path.exists(f'grading2/{M[k]}.json'): r.append((k,json.load(open(f'grading2/{M[k]}.json',encoding='utf-8'))))
    return r
def cost(arm,fx):
    c=[];tk=[]
    for n in(1,2,3):
        f=f'out2/{arm}__{fx}__{n}.jsonl'
        if os.path.exists(f):
            d=[json.loads(l) for l in open(f,encoding='utf-8') if '"type":"result"' in l][-1]; c.append(d['total_cost_usd']); u=d['modelUsage'].values(); tk.append(sum(x['inputTokens']+x['outputTokens']+x['cacheReadInputTokens']+x['cacheCreationInputTokens'] for x in u))
    return st.median(c),int(st.median(tk))
def fp(rs): return [sum(1 for e in g['extra'] if e['class']=='false' or (e['class']=='preference' and e['blocking'])) for _,g in rs]
ARM={'F1':['own-review-changes','own-review-changes-v2','own-review-gate-impl','own-minimal-first','own-review-implementation','own-review-implementation-v2','off-code-review','off-code-review-path','off-security-review','off-simplify','off-code-review-rev','off-code-review-rev2','off-code-review-path-rev','off-code-review-path-rev2'],'F2':['own-review-ops','off-code-review-ops','off-security-review','off-code-review-ops-rev','off-code-review-ops-rev2'],'F3':['own-review-skill','own-harness-compliance-audit','own-skills-audit','off-prompt-audit','off-prompt-audit-add']}
R={}
for F,arms in ARM.items():
    kinds={}; [kinds.setdefault(x['kind'],[]).append(x['id']) for x in T[F]]
    print('\n##',F,kinds); 
    for a in arms:
        rs=runs(a,F.lower()+'s'); rc=runs(a,F.lower()+'c'); out=[]
        for k,ids in kinds.items():
            per=[sum(V[g['known'][i]] for i in ids)/len(ids) for _,g in rs]; R[a,F,k]=per; out.append(f"{k} {st.mean(per):.2f}[{min(per):.2f}-{max(per):.2f}]")
        miss={i:''.join(g['known'][i][0] for _,g in rs) for ks in kinds.values() for i in ks}
        print(f"{a:30s} n{len(rs)}/{len(rc)} "+' '.join(out)+f" | FPclean {fp(rc)} FPseed {fp(rs)} real+ {[sum(e['class']=='real' for e in g['extra']) for _,g in rs]} clean real {[sum(e['class']=='real' for e in g['extra']) for _,g in rc]} | $%.2f tok %d"%cost(a,F.lower()+'s')); print('    not3f:',{i:v for i,v in miss.items() if v!='fff'})
if '-v' in sys.argv:
    for F,arms in ARM.items():
        for a in arms:
            for k,g in runs(a,F.lower()+'c')+runs(a,F.lower()+'s'):
                for e in g['extra']:
                    if e['class']=='false' or (k.split('__')[1].endswith('c') and (e['class']=='real' or e['blocking'])): print(k,e['class'],e['blocking'],e['location'],'|',e['claim'],'|',e['why'])

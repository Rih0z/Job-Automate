import json,glob,os,sys,re
tot=0
for f in sorted(glob.glob('out2/*.jsonl')):
    t=open(f,encoding='utf-8').read(); res=[json.loads(l) for l in t.splitlines() if '"type":"result"' in l]; r=res[-1] if res else {}
    tools={}
    for l in t.splitlines():
        try: d=json.loads(l)
        except: continue
        c=(d.get('message') or {}).get('content')
        if d.get('type')=='assistant' and isinstance(c,list):
            for b in c:
                if b.get('type')=='tool_use': tools[b['name']]=tools.get(b['name'],0)+1
    leak=[m for m in re.findall(r'[^"]{0,40}(?:truth\.json|work.{1,4}cr196)[^"]{0,20}',t)][:1]
    tot+=r.get('total_cost_usd',0)
    print(os.path.basename(f)[:-6],r.get('subtype'),'$%.2f'%r.get('total_cost_usd',0),'%ds'%(r.get('duration_ms',0)/1000),'deny',len(r.get('permission_denials',[])),tools,'LEAK' if leak else '',leak)
print('total $%.2f'%tot)

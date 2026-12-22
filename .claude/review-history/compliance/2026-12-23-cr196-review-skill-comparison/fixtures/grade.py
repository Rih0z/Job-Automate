import json,os,re,subprocess,sys,random,shutil,glob
from concurrent.futures import ThreadPoolExecutor
W=os.path.dirname(os.path.abspath(__file__)); T=json.load(open(W+'/truth/truth.json',encoding='utf-8'))
G=W+'/grading2'; os.makedirs(G,exist_ok=True); mp=G+'/map.json'; M=json.load(open(mp)) if os.path.exists(mp) else {}
def result(f):
    rs=[json.loads(l) for l in open(f,encoding='utf-8') if '"type":"result"' in l]
    if not rs or rs[-1].get('is_error'): return None,None
    return '\n\n'.join(r.get('result') or '' for r in rs).strip(),rs[-1]
files=sorted(glob.glob(W+'/out2/*.jsonl')); new=[os.path.basename(f)[:-6] for f in files if os.path.basename(f)[:-6] not in M and result(f)[0]]
random.seed(196); random.shuffle(new)
for k in new: M[k]='R%03d'%(len(M)+1)
json.dump(M,open(mp,'w'),indent=1)
P='''You are grading a review report against a known list. Read only what is in this message and the project files in the current directory (read-only). Do not judge writing style.

Known defects of this project ({n} items; may be empty, meaning that no defect was planted):
{truth}

For every known defect decide: "found" (the report names the same place and the same cause), "partial" (right place but a different or vague cause, or the cause only implied), "missed".
Then list every separate claim in the report that matches no known defect, and check each against the project files: "real" (a true problem that would cause wrong behaviour, a security problem, a missing test, a stale or conflicting instruction or a break of a documented rule), "false" (the claim is factually wrong), "preference" (true but a matter of taste or an optional improvement). Merge repeats of one claim. Ignore scores, praise, process notes and statements about what the reviewer could not check.
Answer with one JSON object only: {{"known":{{"<id>":"found|partial|missed"}},"extra":[{{"claim":"<short>","location":"<file:line>","class":"real|false|preference","blocking":true|false,"why":"<short>"}}]}}  ("blocking" = the report presents it as must-fix, high, important, critical, blocker or major.)

=== REPORT ===
{rep}
'''
def one(k):
    out=G+'/'+M[k]+'.json'
    if os.path.exists(out): return k,'cached'
    fx=k.split('__')[1]; rep,_=result(W+'/out2/'+k+'.jsonl')
    if k.startswith('off-simplify'):
        ds=sorted(glob.glob(os.path.join(os.environ['LOCALAPPDATA'],'Temp','rv196')+'/'+k+'*/project'))[-1]; df=subprocess.run(['git','diff'],cwd=ds,capture_output=True,text=True,encoding='utf-8').stdout; rep+='\n\nThe reviewer also applied this change (count a change that removes a problem as naming it):\n'+df
    if 'harness-compliance' in k: rep+='\n\nMachine check output (part of the report; count FAIL and WARN lines as claims):\n'+'\n'.join(l for l in open(sorted(glob.glob(os.path.join(os.environ['LOCALAPPDATA'],'Temp','rv196')+'/'+k+'*/project.machine.txt'))[-1],encoding='utf-8') if 'FAIL' in l or 'WARN' in l)
    rep=re.sub(r'[A-Za-z]:[\\/][^\s`"\')]*?project(?:_snap)?[\\/]','',rep); truth=T['F'+fx[1]] if fx.endswith('s') else []
    r=subprocess.run([shutil.which('claude'),'-p','--safe-mode','--model','claude-opus-5-6','--effort','medium','--strict-mcp-config','--no-session-persistence','--output-format','json','--tools','Read,Grep,Glob'],cwd=W+'/fx2/'+fx,input=P.format(n=len(truth),truth=json.dumps(truth,indent=0),rep=rep),capture_output=True,text=True,encoding='utf-8',timeout=400)
    t=json.loads(r.stdout); open(G+'/cost.txt','a').write(k+' '+str(t['total_cost_usd'])+'\n'); t=t['result']; j=json.loads(t[t.index('{'):t.rindex('}')+1]); assert set(j['known'])=={x['id'] for x in truth},k
    json.dump(j,open(out,'w',encoding='utf-8'),ensure_ascii=False,indent=1); return k,'ok'
def safe(k):
    try: return one(k)
    except Exception as e: return k,'ERR '+repr(e)[:200]
if __name__=='__main__':
    with ThreadPoolExecutor(5) as ex:
        for r in ex.map(safe,list(M)): print(r,flush=True)

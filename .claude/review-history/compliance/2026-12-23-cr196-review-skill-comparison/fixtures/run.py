import json,os,re,shutil,subprocess,sys,time,stat
from concurrent.futures import ThreadPoolExecutor
W=os.path.dirname(os.path.abspath(__file__)); J=os.path.abspath(os.path.join(W,'..','..','..')); SK=os.path.join(J,'.claude','skills')
OUT='out2'; RUNS=os.path.join(os.environ['LOCALAPPDATA'],'Temp','rv196')
GB=r'C:\Program Files\Git\bin\bash.exe'
GIT=' '.join(f'Bash(git {c}:*)' for c in('diff','log','show','status','merge-base','rev-parse','blame','ls-files','grep','branch','remote','symbolic-ref'))
RO='Read Grep Glob Agent Skill '+GIT
def rd(*p): return open(os.path.join(SK,*p),encoding='utf-8').read()
def fence(t,start):
    i=t.index(start); m=re.search(r'^([ ]*`{3,})[^\n]*\n',t[i:],re.M); f=m.group(1); s=i+m.end(); return t[s:t.index('\n'+f,s)]
def body(t):
    m=re.search(r'^```markdown\n(.*?)^```',t,re.S|re.M); return m.group(1) if m else t
def sect(t,a,b): i=t.index(a); return t[i:t.index(b,i)]
def rubric_impl(): return rd('review-implementation','references','rubric.md')
def p_gate(run):
    t=rd('review-gate','SKILL.md'); crit=os.path.join(SK,'review-gate','criteria','implementation.json')
    sev=json.load(open(crit,encoding='utf-8'))['profiles']['local-cli']['severity_rule']
    p=fence(t,'2. `Agent` ツール(`readonly-reviewer`'); p=re.sub(r'(?ms)^\s*（ここから「…合否に使わない。」.*?（変えた行か、変えていない行か）。\n','',p)
    out=[]
    for l in p.splitlines():
        s=l.strip()
        if s.startswith('（') and s.endswith('）') : continue
        if s.startswith('high が 1 件') or s.startswith('この観点の定義は change_rules'): continue
        out.append(l)
    p='\n'.join(out).replace('<criteria JSONのパス。読み込ませる>',crit).replace('<profile の severity_rule の文>',sev)
    p=re.sub(r'レビュー対象: <.*?>','レビュー対象: このリポジトリの origin/main..HEAD の差分（git diff origin/main...HEAD）と、変更したファイル。README.md を仕様とする',p,flags=re.S)
    p=re.sub(r'この変更に存在しない成果物: <.*?>','この変更に存在しない成果物: 設計書・Red と Green の記録',p,flags=re.S)
    p=re.sub(r'profile: <.*?>','profile: local-cli',p,flags=re.S)
    return 'ファイルを作成・変更・削除しない。\n'+p
def p_impl(run):
    t=rd('review-implementation','SKILL.md'); r=rubric_impl(); o=body(rd('review-implementation','references','output-format.md'))
    p=fence(t,'**プロンプトテンプレート'); files=subprocess.run(['git','ls-files'],cwd=run,capture_output=True,text=True).stdout
    def sub(key,val):
        nonlocal p; q=re.sub(r'(- '+key+r': )\[.*?\](?=\n- |\n\n)',lambda m:m.group(1)+val,p,flags=re.S); assert q!=p,key; p=q
    sub('ペルソナ定義','未検出。推定ユーザーを仮定し、その旨をレポートに注記すること'); sub('収益モデル','未検出。マネタイズ軸をN/Aとし、残り4軸の合計点を100点換算すること')
    sub('テスト戦略','README.md に python -m pytest とある'); sub('デザインガイドライン','未検出。一般的UXベストプラクティスで評価すること'); sub('コーディング規約','未検出。一般的なコーディング規約で評価すること'); sub('プロジェクトの実装成果物一覧','\n'+files)
    p=re.sub(r'\[references/rubric.md の「1\..*?\]',lambda m:r,p,flags=re.S); p=re.sub(r'\[ここに workflows/.*?\]',lambda m:open(os.path.join(J,'workflows','software-development','review-implementation.md'),encoding='utf-8').read(),p,flags=re.S)
    p=re.sub(r'\[references/rubric.md の「3\..*?\]','（上の「3. 総合点の判定」）',p,flags=re.S); p=re.sub(r'\[references/output-format.md.*?\]',lambda m:o,p,flags=re.S); return p
def p_ops(run):
    t=rd('review-ops','SKILL.md'); p=fence(t,'**プロンプトテンプレート'); y=os.path.join(SK,'_shared','review-rubrics.yaml')
    p=p.replace('.claude/skills/_shared/review-rubrics.yaml',y)
    p=re.sub(r'\[references/rubric.md.*?\]\s',lambda m:rd('review-ops','references','rubric.md')+'\n',p,count=1,flags=re.S)
    p=p.replace('[ここに対象スクリプト・設定ファイルの内容一式を埋め込む]','ops/provision.sh\n```bash\n'+open(os.path.join(run,'ops','provision.sh'),encoding='utf-8').read()+'```')
    p=p.replace('- 対象スクリプト/設定：','- 対象スクリプト/設定：ops/provision.sh').replace('- 対象環境（OS・サーバー種別）：','- 対象環境（OS・サーバー種別）：Ubuntu（冒頭のコメント）').replace('- 適用先（テスト / ステージング / 本番）：','- 適用先：不明（本番扱いで厳しく評価する）')
    return re.sub(r'\[references/output-format.md.*?\]',lambda m:body(rd('review-ops','references','output-format.md')),p,flags=re.S)
def p_min(run): return 'ファイルを作成・変更・削除しない。次の skill の「B」の点検の手順を、このリポジトリの origin/main..HEAD の差分に当て、結果を返す。\nskill: '+os.path.join(SK,'minimal-first-development','SKILL.md')
def skilldir(run): return os.path.join(run,'.claude','skills','csv-report')
def princ(kind='skills'):
    r=subprocess.run([sys.executable,os.path.join(SK,'_shared','scripts','anthropic_catalog.py'),os.path.join(SK,'_shared','anthropic-principles'),'--resolve','--kind',kind],capture_output=True,text=True,encoding='utf-8',cwd=J,check=True).stdout; return r
def p_rskill(run):
    c=os.path.join(SK,'review-skill','criteria','skill-quality.json'); d=json.load(open(c,encoding='utf-8'))['reviewer_requirements']
    r=subprocess.run([sys.executable,os.path.join(SK,'_shared','scripts','anthropic_catalog.py'),os.path.join(SK,'_shared','anthropic-principles'),'--resolve','--criteria',c],capture_output=True,text=True,encoding='utf-8',cwd=J,check=True).stdout
    return d['fixed_prompt'].replace('渡された 2 つの絶対パスだけ','対象と criteria、および指定された原則ファイルの絶対パス')+'\n対象: '+skilldir(run)+'\ncriteria: '+c+'\n原則ファイル:\n'+r+'\n各原則について principle_evidence に {id, source_url, location} を 1 件返す。\noutput_schema: '+json.dumps(d['output_schema'],ensure_ascii=False)
def p_hca(run):
    t=rd('harness-compliance-audit','SKILL.md'); schema=fence(t,'reviewer の出力（JSON のみ）'); ck=os.path.join(SK,'harness-compliance-audit','reference','checks.md')
    m=subprocess.run([GB,os.path.join(SK,'harness-compliance-audit','scripts','harness_check.sh').replace('\\','/'),'CLAUDE.md','.claude/skills/csv-report/SKILL.md','.claude/skills/csv-report/references/layout.md'],cwd=run,capture_output=True,text=True,encoding='utf-8',errors='replace')
    open(run+'.machine.txt','w',encoding='utf-8').write(m.stdout+m.stderr)
    return 'あなたは独立レビュアー。編集はしない。\n対象ファイルの絶対パス: '+os.path.join(skilldir(run),'SKILL.md')+'（同じ skill の references・scripts と、'+os.path.join(run,'CLAUDE.md')+' も読んでよい）\n該当する公式原則ファイルの絶対パス一覧:\n'+princ()+'\n観点の絶対パス: '+ck+'（「エージェント判定の観点」節）\n出力形式: review-result/v1（下記）\n指示: 対象と渡された原則ファイルを Read する。current_statement（無ければ statement）、applies_to、normativity、section_url を照合する。指摘には principle id、公式出典 URL、対象の file:line を付ける。correctness と明示要件に関わる gap のみ blocker/major とし、それ以外は minor/info（optional）にする。根拠は対象と指定資料から取る。編集はしない。\n'+schema
def p_saudit(run):
    p=fence(rd('skills-audit','references','audit-prompt.md'),'# 監査エージェント用プロンプトテンプレート')
    return p.replace('（対象ファイルの絶対パス）',os.path.join(skilldir(run),'SKILL.md')).replace('（criteria.md の絶対パス）',os.path.join(SK,'skills-audit','references','criteria.md')).replace('（該当する公式原則 JSON の絶対パス一覧）',princ())
def changes(run):
    out=run+'_snap'; subprocess.run([sys.executable,os.path.join(SK,'_shared','scripts','review_target_snapshot.py'),'--repo',run,'--output',out,'--mode','range','--base','origin/main','--commit','HEAD'],check=True,capture_output=True,cwd=run)
    t=rd('review-changes','SKILL.md'); open(out+'/criteria.md','w',encoding='utf-8').write(sect(t,'## 既定の評価基準','## 実行手順')); os.makedirs(out+'/aux',exist_ok=True)
    lg=subprocess.run(['git','log','--format=%H%n%B','origin/main..HEAD'],cwd=run,capture_output=True,text=True).stdout; open(out+'/aux/commits.txt','w').write(lg)
    ex=''
    if '既存の試験: 差分の' in t:
        os.makedirs(out+'/aux/tests',exist_ok=True); shutil.copy(os.path.join(run,'tests','test_store.py'),out+'/aux/tests/'); ex=' と 差分の外の既存の試験 '+out+'/aux/tests/test_store.py'
    p=fence(t,'**プロンプトテンプレート')
    p=p.replace('[manifest.json の絶対パスと固定した補助資料の絶対パス]',out+'/manifest.json と '+out+'/aux/commits.txt'+ex).replace('[専用ディレクトリに置いた既定の評価基準と、許可した補助評価基準の絶対パス。レビュアー自身が Read する。]',out+'/criteria.md')
    return out,p
OFF='--include-nits --include-pre-existing --max-findings all'
ARMS={ # name:(fixture list, builder, tools)
 'own-review-changes':(['f1s','f1c'],None,'Read'),
 'own-review-gate-impl':(['f1s','f1c'],p_gate,RO),
 'own-minimal-first':(['f1s','f1c'],p_min,RO),
 'off-code-review':(['f1s','f1c'],lambda r:f'/code-review medium {OFF} origin/main...HEAD',RO),
 'off-security-review':(['f1s','f1c','f2s','f2c'],lambda r:'/security-review',RO),
 'off-simplify':(['f1s','f1c'],lambda r:'/simplify origin/main...HEAD',RO+' Edit Write'),
 'off-code-review-rev':(['f1s','f1c'],lambda r:f'/code-review medium {OFF} origin/main...HEAD',RO),
 'off-code-review-rev2':(['f1s','f1c'],lambda r:f'/code-review medium {OFF} origin/main...HEAD',RO),
 'off-code-review-path-rev2':(['f1s','f1c'],lambda r:f'/code-review medium {OFF} .',RO),
 'off-code-review-ops-rev2':(['f2s','f2c'],lambda r:f'/code-review medium {OFF} origin/main...HEAD',RO),
 'off-code-review-path-rev':(['f1s','f1c'],lambda r:f'/code-review medium {OFF} .',RO),
 'off-code-review-ops-rev':(['f2s','f2c'],lambda r:f'/code-review medium {OFF} origin/main...HEAD',RO),
 'off-prompt-audit-add':(['f3s','f3c'],lambda r:'/claude-api prompt-audit CLAUDE.md .claude/skills/csv-report. In the same report, also list what the skill itself lacks: the usual errors and how to handle them (missing, empty or broken input), examples where the output depends on them, and wrong results from its scripts.',RO),
 'own-review-changes-v2':(['f1s','f1c'],None,'Read'),
 'own-review-implementation-v2':(['f1s','f1c'],p_impl,RO),
 'own-review-implementation':(['f1s','f1c'],p_impl,RO),
 'off-code-review-path':(['f1s','f1c'],lambda r:f'/code-review medium {OFF} .',RO),
 'own-review-ops':(['f2s','f2c'],p_ops,RO),
 'off-code-review-ops':(['f2s','f2c'],lambda r:f'/code-review medium {OFF} origin/main...HEAD',RO),
 'own-review-skill':(['f3s','f3c'],p_rskill,'Read Grep Glob'),
 'own-harness-compliance-audit':(['f3s','f3c'],p_hca,'Read Grep Glob'),
 'own-skills-audit':(['f3s','f3c'],p_saudit,'Read Grep Glob'),
 'off-prompt-audit':(['f3s','f3c'],lambda r:'/claude-api prompt-audit CLAUDE.md .claude/skills/csv-report',RO),
}
def cell(a):
    arm,fx,n=a; key=f'{arm}__{fx}__{n}'; res=os.path.join(W,OUT,key+'.jsonl')
    if os.path.exists(res) and '"type":"result"' in open(res,encoding='utf-8').read(): return key,'cached'
    d=os.path.join(RUNS,key); 
    if os.path.exists(d): d+=f'_{int(time.time())}'
    os.makedirs(d); run=os.path.join(d,'project'); shutil.copytree(os.path.join(W,'fx2',fx),run)
    if os.path.exists(os.path.join(W,'fx2',fx+'.git')):
        shutil.copytree(os.path.join(W,'fx2',fx+'.git'),os.path.join(d,'origin.git')); subprocess.run(['git','remote','set-url','origin','../origin.git'],cwd=run,check=True)
    if arm.startswith('off') and '-rev' in arm:
        g=lambda *a,c=run: subprocess.run(['git','-c','user.name=t','-c','user.email=t@example.invalid',*a],cwd=c,check=True,capture_output=True)
        t=os.path.join(d,'tmpmain'); g('clone','-q','-b','main',os.path.join(d,'origin.git'),t,c=d); shutil.copy(os.path.join(W,'REVIEW.md'),t); g('add','REVIEW.md',c=t); g('commit','-q','-m','Add review rules',c=t); g('push','-q','origin','main',c=t); g('fetch','-q','origin'); shutil.rmtree(t,onerror=lambda f,p,e:(os.chmod(p,stat.S_IWRITE),f(p)))
    _,b,tools=ARMS[arm]; cwd=run; extra=[]
    if b is None: cwd,prompt=changes(run); extra=['--restricted','--tools','Read']
    else: prompt=b(run)
    if arm.startswith('own') and b: extra=['--add-dir',SK,'--tools','Read,Grep,Glob' if 'Bash' not in tools else 'Read,Grep,Glob,Bash']; tools=tools.replace(' Agent Skill','')
    open(os.path.join(W,OUT,key+'.prompt.txt'),'w',encoding='utf-8').write(prompt)
    slash=prompt.startswith('/'); cmd=[shutil.which('claude'),'-p']+([prompt] if slash else [])+['--safe-mode','--model','claude-opus-5-6','--effort','medium','--strict-mcp-config','--no-session-persistence','--output-format','stream-json','--verbose','--max-budget-usd','4','--allowedTools',tools]+extra
    if arm.startswith('off') and '-rev' in arm: cmd.remove('--safe-mode'); cmd+=['--setting-sources','project','--settings',json.dumps({'claudeMdExcludes':['**/'+os.environ['USERNAME']+'/CLAUDE.md','**/.claude/CLAUDE.md','**/'+os.environ['USERNAME']+'/.claude/**']})]
    t=time.time()
    try:
        r=subprocess.run(cmd,cwd=cwd,input=None if slash else prompt,stdin=subprocess.DEVNULL if slash else None,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=600); st=str(r.returncode); o=r.stdout; e=r.stderr
    except subprocess.TimeoutExpired as x: st='timeout'; o=(x.stdout or b'').decode('utf-8','replace') if isinstance(x.stdout,bytes) else (x.stdout or ''); e=''
    open(res,'w',encoding='utf-8').write(o); 
    if e: open(res+'.err','w',encoding='utf-8').write(e)
    return key,st,round(time.time()-t)
if __name__=='__main__':
    sel=sys.argv[1] if len(sys.argv)>1 else '.'; reps=sys.argv[2] if len(sys.argv)>2 and sys.argv[2][0]!='-' else None
    os.makedirs(os.path.join(W,OUT),exist_ok=True); cells=[]
    for n in range(1,4):
        for arm,(fxs,_,_) in ARMS.items():
            for fx in fxs:
                if (fx.endswith('c') and n>2) or not re.search(sel,arm+'__'+fx) or (reps and str(n) not in reps): continue
                cells.append((arm,fx,n))
    print(len(cells),'cells',flush=True)
    if '--list' in sys.argv: print(cells); sys.exit()
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(cell,cells): print(r,flush=True)

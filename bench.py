"""Validate questions, estimate costs at published rates, check model catalogs or run a paid test.
Paid calls require confirmation. The runner omits answer keys, never retries automatically and keeps secrets out of logs.
"""
import argparse, json, os, pathlib, re, random, statistics, time, urllib.request, urllib.error, math, hashlib
ROOT=pathlib.Path(__file__).resolve().parent
MODELS=json.loads((ROOT/'models.json').read_text())
QUESTIONS=[json.loads(l) for l in (ROOT/'data/questions.jsonl').read_text().splitlines()]
ENDPOINTS={'openrouter':('https://openrouter.ai/api/v1','OPENROUTER_API_KEY'),'lyber':('https://api.lyber.ai/v1','LYBER_API_KEY'),'venice':('https://api.venice.ai/api/v1','VENICE_API_KEY'),'jev':('https://api.typesafe.ai/v1','TYPESAFE_API_KEY')}
LETTERS='ABCD'
def key(provider):
    _,env=ENDPOINTS[provider]
    k=os.environ.get(env) or (os.environ.get('JEV_API_KEY') if provider=='jev' else None)
    if not k: raise RuntimeError('Missing '+env)
    return k
def request(provider,path,payload=None):
    base,_=ENDPOINTS[provider]
    req=urllib.request.Request(base+path, data=None if payload is None else json.dumps(payload).encode(), headers={'Authorization':'Bearer '+key(provider),'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=45) as r:
        return json.loads(r.read())
def prompt(q):
    return q['question']+'\n'+'\n'.join(f'{l}) {c}' for l,c in zip(LETTERS,q['choices']))+'\nReturn only a JSON object: {"answer":"A","confidence":0.85}. Replace A with the correct letter and 0.85 with your estimated probability of correctness, between 0 and 1. Do not include explanations.'
def query(m,q,cap):
    p=m['provider'];t=time.perf_counter()
    if p=='jev':
        payload={'model':m['model'],'state':q['question'],'questions':{'a':{'type':'choice','instructions':'Select the correct answer.','criteria':{l:c for l,c in zip(LETTERS,q['choices'])}}}}
        path='/systemone'
    else:
        payload={'model':m['model'],'messages':[{'role':'user','content':prompt(q)}],'max_tokens':cap,'temperature':0,**m['params']}
        if p=='openrouter':payload['provider']={'sort':'price','allow_fallbacks':False}
        if p=='venice':payload['venice_parameters']={'include_venice_system_prompt':False,'enable_web_search':'off'}
        path='/chat/completions'
    row={'id':q['id'],'category':q['category'],'split':q['split'],'config':m['id'],'requested_model':m['model'],'request':payload,'answer':None,'confidence':None,'correct':False}
    try:
        r=request(p,path,payload);row['latency_s']=time.perf_counter()-t;row['response']=r
        usage=r.get('usage') or {}
        row['usage']=usage
        inp=usage.get('prompt_tokens',usage.get('input_tokens'));out=usage.get('completion_tokens',usage.get('output_tokens'))
        row['input_tokens']=inp;row['output_tokens']=out
        row['resolved_model']=r.get('model');row['upstream_provider']=r.get('provider')
        reported=usage.get('cost')
        row['reported_cost_usd']=float(reported) if reported is not None else None
        row['estimated_cost_usd']=(inp*m['input']+(out or 0)*m['output'])/1e6 if inp is not None and (out is not None or m['output']==0) else None
        if p=='jev':
            a=r['answers']['a'];v=a['choice'];conf=a['confidence']
        else:
            a=json.loads(r['choices'][0]['message']['content']);v=a['answer'];conf=a['confidence']
        if not isinstance(v,str) or v not in LETTERS or len(v)!=1:raise ValueError('invalid answer')
        if isinstance(conf,bool) or not isinstance(conf,(int,float)) or not math.isfinite(conf) or not 0<=conf<=1:raise ValueError('invalid confidence')
        row.update(answer=v,confidence=conf,correct=LETTERS[q['correct_index']]==v)
    except urllib.error.HTTPError as e:
        row.update(error='HTTP '+str(e.code),latency_s=time.perf_counter()-t)
    except Exception as e:
        row.update(error=type(e).__name__,latency_s=row.get('latency_s',time.perf_counter()-t))
    return row
def validate():
    assert len(QUESTIONS)==1000
    assert len({q['id'] for q in QUESTIONS})==1000
    assert len({q['question'] for q in QUESTIONS})==1000
    assert all(len(set(q['choices']))==4 and 0<=q['correct_index']<4 for q in QUESTIONS)
    for c in {q['category'] for q in QUESTIONS}:
        assert sum(q['category']==c and q['split']=='test' for q in QUESTIONS)==160
        assert sum(q['category']==c and q['split']=='calibration' for q in QUESTIONS)==40
    print('Validated 1000 rows, unique prompts and IDs, four distinct options, 200/800 split.')
    print('Dataset SHA256:',hashlib.sha256((ROOT/'data/questions.jsonl').read_bytes()).hexdigest())
def estimate(ms,n,inp,out):
    total=0
    for m in ms:
        v=n*(inp*m['input']+out*m['output'])/1e6
        print(f"{m['id']:20} {m['input']:7.4f}/{m['output']:7.4f} USD/M   ${v:.4f}")
        total+=v
    print(f'Estimated total: ${total:.4f} ({n*len(ms)} calls; {inp} input, {out} billable output tokens/call)')
    return total
def catalog(ms):
    for p in sorted({m['provider'] for m in ms}):
        try:
            data=request(p,'/models')
            ids={x['id'] for x in data.get('data',data.get('models',[])) if isinstance(x,dict) and 'id' in x}
            for m in ms:
                if m['provider']==p: print(m['id'],'present' if m['model'] in ids else 'not confirmed in catalog')
        except Exception as e:print(p,type(e).__name__,str(e) if isinstance(e,RuntimeError) else '')
def selected(split,n):
    pool=[q for q in QUESTIONS if split=='all' or q['split']==split]
    rng=random.Random(342)
    rng.shuffle(pool)
    if n is None:return pool
    # round robin over categories, keeping same order for all providers
    groups=[[q for q in pool if q['category']==c] for c in sorted({q['category'] for q in pool})]
    return [q for group in zip(*groups) for q in group][:n]
def run(a,ms):
    assert a.limit is None or a.limit>0
    qs=selected(a.split,a.limit)
    if not a.confirm_paid:raise SystemExit('No requests sent. Check the model catalog and prices before using --confirm-paid.')
    for p in {m['provider'] for m in ms}:key(p)
    if a.budget<=0:raise SystemExit('Specify a positive budget.')
    folder=ROOT/'results';folder.mkdir(exist_ok=True)
    path=folder/(a.run_id+'.jsonl')
    if not re.fullmatch(r'[a-zA-Z0-9_-]+',a.run_id):raise SystemExit('Invalid run ID')
    existing=[json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []
    done={(x['config'],x['id']) for x in existing}
    # Conservative reservation, not a provider-enforced cap. Stop on missing usage.
    spent=sum(max(x.get('reported_cost_usd') or 0,x.get('estimated_cost_usd') or 0) for x in existing)
    if any(x.get('estimated_cost_usd') is None and x.get('reported_cost_usd') is None for x in existing):raise SystemExit('Check the previous request cost with the provider before using a new run ID.')
    with path.open('a') as f:
        for q in qs:
            for m in ms:
                if (m['id'],q['id']) in done:continue
                reserve=(max(2048,len(prompt(q).encode())*2)*m['input']+a.max_tokens*m['output'])/1e6
                if spent+reserve>a.budget:raise SystemExit(f'Stopped before the next call to stay within budget. Estimated spending so far is ${spent:.4f}.')
                row=query(m,q,a.max_tokens)
                f.write(json.dumps(row)+'\n');f.flush()
                cost=max(row.get('reported_cost_usd') or 0,row.get('estimated_cost_usd') or 0)
                spent+=cost
                print(m['id'],q['id'],row.get('error','ok'),f'${spent:.5f}',flush=True)
                if row.get('estimated_cost_usd') is None and row.get('reported_cost_usd') is None:raise SystemExit('Stopped because the request cost is unknown. Check your provider billing records.')
def pct(v,p):
    return sorted(v)[max(0,math.ceil(p*len(v))-1)]
def metrics(rows):
    return dict(n=len(rows),accuracy=sum(r['correct'] for r in rows)/len(rows),p50=statistics.median(r['latency_s'] for r in rows),p90=pct([r['latency_s'] for r in rows],.9),cost=sum(max(r.get('reported_cost_usd') or 0,r.get('estimated_cost_usd') or 0) for r in rows),invalid=sum(r.get('answer') is None for r in rows))
def simulate(file):
    rows=[json.loads(l) for l in pathlib.Path(file).read_text().splitlines()]
    groups={}
    for r in rows:
        key=(r['config'],r['id'])
        if key in groups:raise SystemExit('Duplicate result: '+str(key))
        groups[key]=r
    models=sorted({r['config'] for r in rows})
    result={'standalone':{},'cascades':[]}
    for m in models:
        test=[r for r in rows if r['config']==m and r['split']=='test']
        if test:result['standalone'][m]=metrics(test)
    for m in models:
        for b in models:
            if m==b:continue
            common=[q for q in QUESTIONS if (m,q['id']) in groups and (b,q['id']) in groups]
            if not common or not any(q['split']=='calibration' for q in common) or not any(q['split']=='test' for q in common):continue
            for threshold in [i/20 for i in range(21)]:
                for split in ['calibration','test']:
                    rr=[];fallback=0
                    for q in common:
                        if q['split']!=split:continue
                        x=groups[m,q['id']];y=groups[b,q['id']]
                        esc=x['answer'] is None or x['confidence'] is None or x['confidence']<threshold
                        fallback+=esc
                        chosen=y if esc and y['answer'] is not None else x
                        cost=lambda r:max(r.get('reported_cost_usd') or 0,r.get('estimated_cost_usd') or 0)
                        rr.append({'correct':chosen['correct'],'answer':chosen['answer'],'latency_s':x['latency_s']+(y['latency_s'] if esc else 0),'estimated_cost_usd':cost(x)+(cost(y) if esc else 0)})
                    result['cascades'].append({'first':m,'backup':b,'threshold':threshold,'split':split,'fallback_rate':fallback/len(rr),**metrics(rr)})
    print(json.dumps(result,indent=2))
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['validate','estimate','catalog','run','simulate'])
    p.add_argument('--models',nargs='+');p.add_argument('--limit',type=int);p.add_argument('--split',default='calibration',choices=['all','calibration','test']);p.add_argument('--max-tokens',type=int,default=256);p.add_argument('--input-tokens',type=int,default=300);p.add_argument('--output-tokens',type=int,default=100);p.add_argument('--budget',type=float,default=0);p.add_argument('--confirm-paid',action='store_true');p.add_argument('--run-id',default='pilot');p.add_argument('--results')
    a=p.parse_args();ms=[m for m in MODELS if not a.models or m['id'] in a.models]
    if a.models and len(ms)!=len(set(a.models)):p.error('unknown model config')
    if a.max_tokens<=0:p.error('max tokens must be positive')
    if a.action=='validate':validate()
    elif a.action=='estimate':estimate(ms,a.limit or 1000,a.input_tokens,a.output_tokens)
    elif a.action=='catalog':catalog(ms)
    elif a.action=='run':run(a,ms)
    elif a.action=='simulate':
        if not a.results:p.error('--results required')
        simulate(a.results)
if __name__=='__main__':main()


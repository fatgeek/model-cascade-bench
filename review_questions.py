"""Blind independent review via OpenRouter. No answer keys sent; raw replies retained."""
import concurrent.futures as cf
import json, os, pathlib, urllib.request, urllib.error, argparse, time, collections
ROOT=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'results/review-v01'
MODEL='google/gemini-3.1-flash-lite'
QS=[json.loads(x) for x in (ROOT/'data/questions.jsonl').read_text().splitlines()]
BATCHES=[QS[i:i+25] for i in range(0,len(QS),25)]
PROMPT="""You are independently auditing a multiple-choice benchmark. Answer every question without assuming an answer key. Select the best option A-D, or null if none is valid. Flag ambiguity, multiple valid choices, factual errors in the question, misleading or badly formed options, or a lack of a defensible unique answer. Judge difficulty for a general-purpose AI (easy, medium, hard). Do not flag a question merely for being easy. For each item output id, answer, difficulty, issue (null if none; otherwise a short specific explanation). Return a JSON object with a 'reviews' array, exactly one entry per supplied ID. No prose outside JSON."""
def one(i):
    path=OUT/f'batch-{i:02}.json'
    if path.exists():
        d=json.loads(path.read_text())
        if d.get('valid'):return (i,'cached',d.get('cost',0))
    batch=BATCHES[i]
    data=[{'id':q['id'],'question':q['question'],'options':dict(zip('ABCD',q['choices']))} for q in batch]
    body={'model':MODEL,'messages':[{'role':'system','content':PROMPT},{'role':'user','content':json.dumps(data)}],
          'temperature':0,'max_tokens':3000,'reasoning':{'effort':'minimal','exclude':True},
          'response_format':{'type':'json_object'}}
    req=urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+os.environ['OPENROUTER_API_KEY'],'Content-Type':'application/json'})
    d={'batch':i,'valid':False,'expected_ids':[q['id'] for q in batch]}
    try:
        with urllib.request.urlopen(req,timeout=55) as r:d['raw']=json.load(r)
        usage=d['raw'].get('usage') or {}
        d['cost']=float(usage['cost']) if usage.get('cost') is not None else (usage.get('prompt_tokens',0)*.25+usage.get('completion_tokens',0)*1.5)/1e6
        content=d['raw']['choices'][0]['message']['content']
        reviews=json.loads(content)['reviews']
        assert len(reviews)==len(batch) and {r['id'] for r in reviews}==set(d['expected_ids'])
        for r in reviews:
            assert r['answer'] in ('A','B','C','D',None) and r['difficulty'] in ('easy','medium','hard') and 'issue' in r and (r['issue'] is None or isinstance(r['issue'],str))
        d['reviews']=reviews;d['valid']=True
    except urllib.error.HTTPError as e:d['error']='HTTP '+str(e.code)
    except Exception as e:d['error']=type(e).__name__
    if path.exists():
        path=OUT/f'batch-{i:02}-retry-{time.time_ns()}.json'
    path.write_text(json.dumps(d,indent=2))
    return (i,'ok' if d['valid'] else d.get('error','invalid'),d.get('cost'))
def summarize():
    reviews={};cost=0;unknown=0;files=list(OUT.glob('batch-*.json'))
    for p in files:
        d=json.loads(p.read_text());cost+=d.get('cost',0);unknown+=('cost' not in d)
        if d.get('valid'):reviews.update({r['id']:r for r in d['reviews']})
    by=collections.defaultdict(collections.Counter);flagged=[];disagreements=[]
    for q in QS:
        if q['id'] not in reviews:continue
        r=reviews[q['id']];c=by[q['category']];c['reviewed']+=1;c[r['difficulty']]+=1
        if r['issue']:c['flagged']+=1;flagged.append({'question':q,'review':r})
        if r['answer']!='ABCD'[q['correct_index']]:c['disagree']+=1;disagreements.append({'question':q,'review':r})
    report={'reviewer':MODEL,'reviewed':len(reviews),'missing':len(QS)-len(reviews),'reported_or_estimated_cost':cost,'requests_without_cost':unknown,'by_category':dict(by),'disagreements':disagreements,'flagged':flagged}
    (OUT/'summary.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ('disagreements','flagged')},indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--start',type=int,default=0);p.add_argument('--end',type=int,default=1);p.add_argument('--workers',type=int,default=5);p.add_argument('--summary',action='store_true');a=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    if not a.summary:
        assert 0<=a.start<a.end<=len(BATCHES)
        with cf.ThreadPoolExecutor(max_workers=a.workers) as pool:
            for f in cf.as_completed([pool.submit(one,i) for i in range(a.start,a.end)]):print(f.result(),flush=True)
    summarize()

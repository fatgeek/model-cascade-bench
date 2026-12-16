"""Blind cross-family review of flagged/disputed items; independent outputs and costs."""
import json, os, pathlib, urllib.request, concurrent.futures as cf, collections
ROOT=pathlib.Path(__file__).resolve().parent
OUT=ROOT/'results/adjudication-v01'
prior=json.loads((ROOT/'results/review-v01/summary.json').read_text())
items={x['question']['id']:x['question'] for k in ('disagreements','flagged') for x in prior[k]}
questions=list(items.values())
models={'anthropic/claude-sonnet-5.5':(2,10),'deepseek/deepseek-v4-pro':(.4125,1.5568)}
batches=[questions[i:i+10] for i in range(0,len(questions),10)]
def run(model,i):
    p=OUT/(model.replace('/','_')+f'-{i:02}.json')
    if p.exists():
        old=json.loads(p.read_text())
        if old.get('valid'):return model,i,'cached'
        raise RuntimeError('Prior invalid response; inspect before retrying')
    batch=batches[i]
    prompt="""Independently solve every multiple-choice question below. You have not been given any answer key or prior review. For arithmetic, actually compute the result and show a short check. For classification, consider whether a unique label is justified without an explicit taxonomy. Return only a JSON object with a reviews array of objects having id, answer (A/B/C/D or null), rationale (short calculation or reasoning), issue (null or a specific ambiguity/defect), difficulty (easy/medium/hard). Exactly one entry per ID. Do not infer intended answers if multiple answers are defensible; flag them."""
    data=[{'id':q['id'],'question':q['question'],'options':dict(zip('ABCD',q['choices']))} for q in batch]
    body={'model':model,'messages':[{'role':'system','content':prompt},{'role':'user','content':json.dumps(data)}],'temperature':0,'max_tokens':4000,'response_format':{'type':'json_object'}}
    if model.startswith('deepseek'):body['reasoning']={'effort':'medium','exclude':True}
    req=urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+os.environ['OPENROUTER_API_KEY'],'Content-Type':'application/json'})
    result={'model':model,'batch':i,'valid':False}
    try:
        with urllib.request.urlopen(req,timeout=65) as r:result['raw']=json.load(r)
        u=result['raw'].get('usage') or {}; ip,op=models[model]
        result['cost']=float(u['cost']) if u.get('cost') is not None else (u.get('prompt_tokens',0)*ip+u.get('completion_tokens',0)*op)/1e6
        text=result['raw']['choices'][0]['message']['content']
        reviews=json.loads(text)['reviews']
        assert len(reviews)==len(batch) and {x['id'] for x in reviews}=={q['id'] for q in batch}
        for x in reviews:
            assert x['answer'] in ('A','B','C','D',None) and 'issue' in x and isinstance(x['rationale'],str)
        result.update(valid=True,reviews=reviews)
    except Exception as e:result['error']=type(e).__name__+': '+str(e)[:160]
    p.write_text(json.dumps(result,indent=2))
    return model,i,'ok' if result['valid'] else result['error']
if __name__=='__main__':
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        for f in cf.as_completed([pool.submit(run,m,i) for m in models for i in range(len(batches))]):print(f.result(),flush=True)
    reviews={m:{} for m in models}; costs=collections.Counter(); unknown=0
    for p in OUT.glob('*-[0-9][0-9].json'):
        d=json.loads(p.read_text());costs[d['model']]+=d.get('cost',0);unknown+='cost' not in d
        if d['valid']:reviews[d['model']].update({x['id']:x for x in d['reviews']})
    rows=[]
    for q in questions:
        rows.append({'question':q,'key':'ABCD'[q['correct_index']],'reviews':{m:r.get(q['id']) for m,r in reviews.items()}})
    result={'n':len(questions),'coverage':{m:len(r) for m,r in reviews.items()},'costs':dict(costs),'unknown_cost_requests':unknown,'rows':rows}
    (OUT/'summary.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))

"""Measure how JSON parsing and enforced schemas affect the cascade result."""
import argparse
import json
from collections import Counter

import bench
from deadline_upstreams import read
import release_audit as fresh
import release_audit_data as data
import release_matrix as matrix
import release_replay as replay

RUN=bench.ROOT/"results/release-format-v01"
REPORT=bench.ROOT/"results/release-replay-v01/format-sensitivity.json"
SCHEMA={"type":"json_schema","json_schema":{"name":"benchmark_choice","strict":True,"schema":{
    "type":"object",
    "properties":{"answer":{"type":"string","enum":list(bench.LETTERS)},"confidence":{"type":"number"}},
    "required":["answer","confidence"],"additionalProperties":False,
}}}


def embedded_response(content):
    """Accept one identifiable JSON choice object, independent of surrounding prose."""
    decoder=json.JSONDecoder()
    options=[]
    if not isinstance(content,str):
        return None
    for index,char in enumerate(content):
        if char!="{":
            continue
        try:
            candidate,_=decoder.raw_decode(content[index:])
        except ValueError:
            continue
        if isinstance(candidate,dict) and candidate.get("answer") in list(bench.LETTERS):
            options.append(candidate)
    return options[0] if len(options)==1 else None


def adjust(result, raw, question):
    if result["choice"] is not None or result["error"]!="invalid_answer":
        return result
    choices=(raw.get("response") or {}).get("choices") or [{}]
    message=choices[0].get("message") or {}
    value=embedded_response(message.get("content"))
    if value is None:
        return result
    index=bench.LETTERS.index(value["answer"])
    confidence=value.get("confidence")
    if type(confidence) not in (float,int) or not 0<=confidence<=1:
        confidence=None
    return {**result,"choice":index,"confidence":confidence,
            "correct":index==question["correct_index"],"error":None}


def recover(root, models, rows, *, historical=None):
    by_id={q["id"]:q for q in rows}
    adjusted={}
    parsed={}
    for name,res in models.items():
        if name=="jev":
            adjusted[name]=res
            parsed[name]={}
            continue
        events=read(root/f"{name}.jsonl")
        raw={r["id"]:r for r in events if r["event"]=="attempt_result"}
        # Raw content must come from the selected call, including reused invalid answers.
        for qid, row in res.items():
            if row["source"] != "matrix":
                raw[qid] = (historical or {}).get(name, {}).get(qid, {})
        upgraded={qid:adjust(r,raw.get(qid,{}),by_id[qid]) for qid,r in res.items()}
        parsed[name]={qid:r for qid,r in upgraded.items() if r is not res[qid]}
        adjusted[name]=upgraded
    return adjusted,parsed


def format_scores(original,adjusted,parsed,ids,policies):
    return dict(
        strict_standalone={k:replay.score(replay.standalone(v,ids)) for k,v in original.items()},
        parsed_standalone={k:replay.score(replay.standalone(v,ids)) for k,v in adjusted.items()},
        recovered={k:dict(Counter("correct" if found[qid]["correct"] else "wrong"
                                  for qid in ids if qid in found)) for k,found in parsed.items()},
        parsed_cascades={name:replay.score(replay.replay(policy,adjusted,ids)) for name,policy in policies.items()},
    )


def run_schema():
    examples=read(data.DATA)
    assert examples==data.generate()
    previous=read(fresh.RUN/"or-haiku.jsonl")
    assert previous[-1]["event"]=="finish" and previous[-1]["completed"]==len(examples)
    model=next(m for m in matrix.pilot.configurations() if m["id"]=="or-haiku")
    model={**model,"params":{**model["params"],"response_format":SCHEMA}}
    RUN.mkdir(exist_ok=False)
    with (RUN/"manifest.json").open("x") as out:
        json.dump(dict(model=model,endpoint=matrix.SPECS["or-haiku"][0],
                       dataset_sha256=matrix.digest(data.DATA),control_sha256=matrix.digest(fresh.RUN/"or-haiku.jsonl")),
                  out,indent=2)
    matrix.collect(model,examples,{},bench.key("openrouter"),matrix.Pace(0.),directory=RUN)


def analyze():
    rows=read(matrix.REVISED)
    models,_,_=replay.load_matrix(rows)
    frozen=json.loads(fresh.LOCKED.read_text())
    policies={k:replay.Policy(**r["policy"]) for k,r in frozen["candidates"].items()}
    test=[q["id"] for q in rows if q["split"]=="test"]
    fixed,parsed=recover(matrix.RUN,models,rows)
    output={"matrix":format_scores(models,fixed,parsed,test,policies)}
    cases=read(data.DATA)
    ids=[q["id"] for q in cases]
    audit_manifest=json.loads((fresh.RUN/"manifest.json").read_text())
    audit={name:{r["id"]:r for r in read(fresh.RUN/f"{name}.jsonl") if r["event"]=="result"}
           for name in audit_manifest["models"]}
    adjusted,recovered=recover(fresh.RUN,audit,cases)
    output["audit"]=format_scores(audit,adjusted,recovered,ids,policies)
    schema_runs=read(RUN/"or-haiku.jsonl")
    schema={r["id"]:r for r in schema_runs if r["event"]=="result"}
    assert schema_runs[-1]["event"]=="finish"
    assert schema_runs[0]["configuration"]["params"]["response_format"]==SCHEMA
    assert schema.keys()==set(ids)
    keys={q["id"]:q["correct_index"] for q in cases}
    assert all(r["correct"]==(r["choice"]==keys[qid]) for qid,r in schema.items())
    output["schema"]={"standalone":replay.score(replay.standalone(schema,ids)),
                      "cascades":{name:replay.score(replay.replay(p,{**audit,"or-haiku":schema},ids))
                                  for name,p in policies.items()}}
    with REPORT.open("x") as out:
        json.dump(output,out,indent=2,allow_nan=False)
    print("Held-out recovered choices:",output["matrix"]["recovered"])
    print("Audit schema:",output["schema"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("schema","analyze"))
    p.add_argument("--confirm-paid",action="store_true")
    args=p.parse_args()
    if args.action=="schema":
        if not args.confirm_paid:
            p.error("--confirm-paid is required for inference")
        run_schema()
    else:
        analyze()

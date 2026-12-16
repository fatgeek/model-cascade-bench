"""Freeze cascade policies on calibration and replay them on fixed test IDs."""
import argparse
import itertools
import json
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass
from statistics import median

import bench
from deadline_upstreams import read
import release_matrix as acquisition

THRESHOLDS=(None,.50,.70,.80,.90,.95)
BOOTSTRAP_DRAWS=2000
FLOOR_TOLERANCE=.01
SEED=419203


@dataclass(frozen=True)
class Policy:
    primary: str
    backup: str
    cutoff: float | None


def digest(path):
    return acquisition.digest(path)


def load_matrix(questions):
    run=acquisition.RUN
    manifest=json.loads((run/"manifest.json").read_text())
    assert manifest["dataset_sha256"]==digest(acquisition.REVISED)
    assert manifest["protocol_sha256"]==digest(acquisition.PROTOCOL)
    ids={q["id"]:q for q in questions}
    assert manifest["dataset_ids"]==list(ids)
    models={"jev":{r["id"]:r for r in read(run/"jev.jsonl")}}
    transport={}
    for config in acquisition.SPECS:
        events=read(run/f"{config}.jsonl")
        start,finish=events[0],events[-1]
        assert start["event"]=="start" and start["endpoint"]==acquisition.SPECS[config][0]
        assert finish["event"]=="finish" and not finish["stopped"]
        result=[r for r in events if r["event"]=="result"]
        calls=[(r["id"],r["number"]) for r in events if r["event"]=="attempt"]
        completed=[(r["id"],r["number"]) for r in events if r["event"]=="attempt_result"]
        assert len(set(calls))==len(calls)==len(completed)==finish["new_attempts"]
        assert set(calls)==set(completed) and all(qid in ids for qid,_ in calls)
        assert len(result)==len(ids)==finish["completed"]
        models[config]={r["id"]:r for r in result}
        assert sum(r["source"]=="matrix" for r in result)==len({qid for qid,_ in calls})
        attempts=[r for r in events if r["event"]=="attempt_result"]
        errors=Counter(r["error"] for r in attempts if r["error"])
        reported=[r["reported_cost_usd"] for r in attempts if r["reported_cost_usd"] is not None]
        transport[config]=dict(new_attempts=len(attempts),new_reported_usd=math.fsum(reported),
                              billed_attempts=len(reported),attempt_errors=dict(errors),
                              reused=Counter(r["source"] for r in result if r["source"]!="matrix"))
    for config,rows in models.items():
        assert rows.keys()==ids.keys()
        for qid,r in rows.items():
            assert r["correct"]==(r["choice"]==ids[qid]["correct_index"])
            assert r["choice"] is None or 0<=r["choice"]<4
            assert r["confidence"] is None or 0<=r["confidence"]<=1
            if config!="jev" and r["choice"] is not None:
                assert r["provider"]==acquisition.SPECS[config][1]
    return models,transport,manifest


def corrected_matrix(rows, recorded):
    """Retain the first matching completion, with the same timing basis for all calls."""
    _, cached = acquisition.reuse(rows)
    merged = {**recorded, "or-gptoss": {**recorded["or-gptoss"], **cached}}
    return final_attempts(merged)


def final_attempts(matrix):
    return {name: {qid: dict(row, replay_s=row["latency_s"]) for qid,row in results.items()}
            for name,results in matrix.items()}


def duration(row):
    return row["replay_s"] if "replay_s" in row else row["retry_inclusive_s"]


def cost(row):
    if row["cost_usd"] is not None:
        return row["cost_usd"],"reported"
    if row["estimate_usd"] is not None:
        return row["estimate_usd"],"estimated"
    if row["status"]==429:
        return 0.,"rejected"
    return 0.,"unknown"


def latency(values):
    data=sorted(values)
    return dict(p50_ms=median(data)*1000,p95_ms=data[math.ceil(len(data)*.95)-1]*1000)


def score(outcomes):
    n=len(outcomes)
    known_cost=math.fsum(r["cost"] for r in outcomes.values())
    correct=sum(r["correct"] for r in outcomes.values())
    return dict(n=n,correct=correct,accuracy=correct/n,
                valid=sum(r["valid"] for r in outcomes.values()),
                backup_calls=sum(r["backup"] for r in outcomes.values()),
                fixes=sum(r["fix"] for r in outcomes.values()),
                regressions=sum(r["regression"] for r in outcomes.values()),
                usd=known_cost,cost_usd_per_correct=known_cost/correct if correct else None,
                cost_states=dict(Counter(s for r in outcomes.values() for s in r["cost_states"])),
                latency=latency(r["time"] for r in outcomes.values()))


def standalone(rows,ids):
    out={}
    for qid in ids:
        first=rows[qid]
        price,state=cost(first)
        out[qid]=dict(correct=first["correct"],valid=first["choice"] is not None,backup=False,
                      fix=False,regression=False,cost=price,cost_states=(state,),
                      time=duration(first))
    return out


def replay(policy,matrix,ids,*,eager=False,random_flags=None):
    primary,backup=matrix[policy.primary],matrix[policy.backup]
    out={}
    for qid in ids:
        a,b=primary[qid],backup[qid]
        invalid=a["choice"] is None
        if random_flags is None:
            flagged=invalid or (policy.cutoff is not None and
                                (a["confidence"] is None or a["confidence"]<policy.cutoff))
        else:
            flagged=invalid or qid in random_flags
        asked=flagged or eager
        picked=b if flagged and b["choice"] is not None else a
        price,state=cost(a)
        states=[state]
        runtime=duration(a)
        if asked:
            backup_price,backup_state=cost(b)
            price+=backup_price
            states.append(backup_state)
        if flagged:
            btime=duration(b)
            runtime=max(runtime,btime) if eager else runtime+btime
        out[qid]=dict(correct=picked["correct"],valid=picked["choice"] is not None,backup=asked,
                      fix=picked["correct"] and not a["correct"],
                      regression=a["correct"] and not picked["correct"],cost=price,cost_states=states,
                      time=runtime)
    return out


def qualifies(metrics,floor):
    return metrics["accuracy"]+1e-12>=floor and not metrics["cost_states"].get("unknown")


def price_rank(record):
    policy,metrics=record
    return (metrics["usd"],metrics["latency"]["p95_ms"],-metrics["correct"],policy.primary,policy.backup)


def accuracy_rank(record):
    return (-record[1]["correct"],*price_rank(record))


def select(matrix,calibration):
    singles={name:score(standalone(rows,calibration)) for name,rows in matrix.items()}
    leading=min(singles,key=lambda name:(-singles[name]["correct"],singles[name]["usd"],name))
    floor=singles[leading]["accuracy"]-FLOOR_TOLERANCE
    chosen=[]
    for p,b in itertools.permutations(matrix,2):
        candidates=[]
        for cutoff in THRESHOLDS:
            policy=Policy(p,b,cutoff)
            candidates.append((policy,score(replay(policy,matrix,calibration))))
        valid=[row for row in candidates if qualifies(row[1],floor)]
        chosen.append(min(valid,key=price_rank) if valid else min(candidates,key=accuracy_rank))
    valid=[row for row in chosen if qualifies(row[1],floor)]
    finalists={
        "cheapest":min(valid,key=price_rank) if valid else min(chosen,key=accuracy_rank),
        "highest_accuracy":min(valid,key=accuracy_rank) if valid else min(chosen,key=accuracy_rank),
    }
    return leading,floor,singles,chosen,finalists


def family_blocks(first,second,questions,ids):
    categories={}
    for qid in ids:
        q=questions[qid]
        families=categories.setdefault(q["category"],{})
        families.setdefault(q["family"],[]).append(qid)
    return [[(sum(first[q]["correct"]-second[q]["correct"] for q in family),len(family))
             for family in families.values()] for families in categories.values()]


def cluster_ci(first,second,questions,ids):
    blocks=family_blocks(first,second,questions,ids)
    rng=random.Random(SEED)
    samples=[]
    for _ in range(BOOTSTRAP_DRAWS):
        picked=[part for block in blocks for part in rng.choices(block,k=len(block))]
        samples.append(100*sum(x for x,_ in picked)/sum(n for _,n in picked))
    samples.sort()
    return [samples[math.ceil(BOOTSTRAP_DRAWS*q)-1] for q in (.025,.975)]


def random_probability(policy,matrix,ids):
    actual=replay(policy,matrix,ids)
    primary=matrix[policy.primary]
    backup=matrix[policy.backup]
    valid=[qid for qid in ids if primary[qid]["choice"] is not None]
    total=math.fsum(cost(backup[qid])[0] for qid in valid)
    selected=math.fsum(cost(backup[qid])[0] for qid in valid if actual[qid]["backup"])
    return selected/total if total else 0.


def analyze(output, *, historical=False):
    if not __debug__:
        raise RuntimeError("Replay validation requires Python without optimization")
    rows=read(acquisition.REVISED)
    qmap={q["id"]:q for q in rows}
    matrix,transport,manifest=load_matrix(rows)
    if not historical:
        matrix = corrected_matrix(rows, matrix)
    calibration=[q["id"] for q in rows if q["split"]=="calibration"]
    test=[q["id"] for q in rows if q["split"]=="test"]
    leading,floor,cal,ordered,finalists=select(matrix,calibration)
    candidate=finalists["cheapest"][0]
    probability=random_probability(candidate,matrix,calibration)
    frozen=dict(calibration_n=len(calibration),accuracy_floor=floor,calibration_baseline=leading,
                candidates={name:dict(policy=asdict(p),calibration=m,qualifies=qualifies(m,floor))
                            for name,(p,m) in finalists.items()},random_probability=probability)
    output.mkdir(exist_ok=False)
    with (output/"frozen-policies.json").open("x") as file:
        json.dump(frozen,file,indent=2,allow_nan=False)
    baseline=standalone(matrix[leading],test)
    standalone_results={name:score(standalone(model,test)) for name,model in matrix.items()}
    paired=[dict(policy=asdict(p),calibration=m,test=score(replay(p,matrix,test)))
            for p,m in ordered]
    finalist_metrics={}
    for name,(p,_) in finalists.items():
        replayed=replay(p,matrix,test)
        by_category={}
        for category in sorted({q["category"] for q in rows}):
            subset={qid:result for qid,result in replayed.items() if qmap[qid]["category"]==category}
            by_category[category]=score(subset)
        finalist_metrics[name]=dict(policy=asdict(p),test=score(replayed),
                                    paired_accuracy_delta_ci_pp=cluster_ci(replayed,baseline,qmap,test),
                                    by_category=by_category)
    rng=random.Random(SEED)
    random_flags={qid for qid in test if rng.random()<probability}
    summary=dict(dataset_sha256=manifest["dataset_sha256"],protocol_sha256=manifest["protocol_sha256"],
                 calibration=cal,standalone=standalone_results,ordered_pairs=paired,
                 finalists=finalist_metrics,random_matched=score(replay(candidate,matrix,test,random_flags=random_flags)),
                 eager=score(replay(candidate,matrix,test,eager=True)),transport=transport,
                 calibration_baseline=leading,bootstrap_draws=BOOTSTRAP_DRAWS)
    with (output/"summary.json").open("x") as file:
        json.dump(summary,file,indent=2,allow_nan=False)
    print(f"Verified {len(matrix)} × {len(rows)}; reported {len(paired)} ordered pairs")
    for name,r in standalone_results.items():
        print(name,r["correct"],r["usd"],round(r["latency"]["p95_ms"],1))
    for name,r in finalist_metrics.items():
        print(name,r["policy"],r["test"]["correct"],r["test"]["usd"],
              round(r["test"]["latency"]["p95_ms"],1),r["paired_accuracy_delta_ci_pp"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=acquisition.Path,required=True)
    p.add_argument("--historical",action="store_true",help="Reproduce original r3 scoring")
    args=p.parse_args()
    analyze(args.output, historical=args.historical)

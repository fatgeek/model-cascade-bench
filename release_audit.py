"""Evaluate the frozen finalists on fresh cases and an options-only control."""
import argparse
import http.client
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

import bench
import confirmation
import jev_only as jev
from deadline_live import SYSTEMIC
from deadline_upstreams import read
import release_audit_data as data
import release_matrix as matrix
import release_replay as replay

LOCKED=bench.ROOT/"results/release-replay-v01/frozen-policies.json"
RUN=bench.ROOT/"results/release-audit-v01"


def jev_audit(rows, key, *, control=False, directory=RUN, dataset=data.DATA):
    source="options-only" if control else "audit"
    path=directory/("jev-options-only.jsonl" if control else "jev.jsonl")
    conn=http.client.HTTPSConnection(jev.HOST,timeout=jev.TIMEOUT)
    redaction=json.dumps(key)[1:-1]
    count=0
    with path.open("x") as out:
        def record(event,**fields):
            line=json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
            out.write(line.replace(redaction,"[REDACTED]")+"\n")
            out.flush()
            os.fsync(out.fileno())

        record("start",model=jev.MODEL,dataset_sha256=matrix.digest(dataset),mode=source)
        try:
            for q in rows:
                case={**q,"question":"Choose one option."} if control else q
                record("attempt",id=q["id"])
                result=jev.attempt(conn,case,key)
                record("raw",id=q["id"],**result)
                record("result",id=q["id"],choice=result["chosen_index"],confidence=result["confidence"],
                       correct=result["correct"],status=result["http_status"],source=source,error=result["error"],
                       latency_s=result["latency_s"],retry_inclusive_s=result["latency_s"],
                       cost_usd=result["reported_cost_usd"],estimate_usd=result["estimated_cost_usd"],
                       provider="TypeSafe",model=result["resolved_model"])
                count+=1
                if result["http_status"] in SYSTEMIC:
                    break
        finally:
            conn.close()
        record("finish",completed=count)
    print(f"Jev {source}: {count}/{len(rows)}",flush=True)
    return count


def score_audit(rows, model_ids, frozen, *, directory=RUN, dataset=data.DATA, lock=LOCKED):
    qmap={q["id"]:q for q in rows}
    known={}
    ids=list(qmap)
    for name in ("jev",*model_ids,"jev-options-only"):
        events=read(directory/f"{name}.jsonl")
        results={r["id"]:r for r in events if r["event"]=="result"}
        if (events[-1]["event"]!="finish" or events[-1].get("stopped")
                or len(ids)!=events[-1]["completed"] or results.keys()!=qmap.keys()
                or sum(e["event"]=="result" for e in events)!=len(ids)):
            raise ValueError(f"Incomplete journal for {name}")
        for qid,r in results.items():
            if r["correct"]!=(r["choice"]==qmap[qid]["correct_index"]):
                raise ValueError(f"Score mismatch for {name} {qid}")
        known[name]=results
    control=known.pop("jev-options-only")
    singles={name:replay.score(replay.standalone(results,ids)) for name,results in known.items()}
    finalists={}
    for name,entry in frozen["candidates"].items():
        policy=replay.Policy(**entry["policy"])
        outcomes=replay.replay(policy,known,ids)
        finalists[name]=dict(policy=entry["policy"],audit=replay.score(outcomes),by_category={
            category:replay.score({qid:outcome for qid,outcome in outcomes.items() if qmap[qid]["category"]==category})
            for category in data.GENERATORS})
    summary=dict(dataset_sha256=matrix.digest(dataset),frozen_policy_sha256=matrix.digest(lock),
                 standalone=singles,finalists=finalists,
                 options_only=replay.score(replay.standalone(control,ids)),
                 options_only_mean_confidence=mean(r["confidence"] for r in control.values() if r["confidence"] is not None))
    with (directory/"summary.json").open("x") as out:
        json.dump(summary,out,indent=2,allow_nan=False)
    print("Audit complete", {k:v["correct"] for k,v in singles.items()},
          {k:v["audit"]["correct"] for k,v in finalists.items()},flush=True)


CONFIRM_RUN = bench.ROOT / "results/confirmation-rc4"


def run():
    if not __debug__:
        raise RuntimeError("Data validation requires Python without optimization")
    confirmation.verify()
    directory = CONFIRM_RUN
    dataset = confirmation.DATA
    lock = confirmation.INPUT / "manifest.json"
    rows = read(dataset)
    frozen = json.loads(lock.read_text())
    targets={frozen["calibration_baseline"]}
    for entry in frozen["candidates"].values():
        targets.update((entry["policy"]["primary"],entry["policy"]["backup"]))
    model_ids=sorted(targets-{"jev"})
    configs={m["id"]:m for m in matrix.pilot.configurations()}
    api_key=bench.key("openrouter")
    jev_key=Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    if not jev_key or not api_key:
        raise ValueError("Missing credentials")
    directory.mkdir(exist_ok=False)
    with (directory/"manifest.json").open("x") as out:
        json.dump(dict(dataset_sha256=matrix.digest(dataset),frozen_policy_sha256=matrix.digest(lock),
                       primary_matrix_manifest_sha256=matrix.digest(matrix.RUN/"manifest.json"),
                       models=["jev",*model_ids],cases=len(rows), runner_sha256=matrix.digest(Path(__file__)),
                       collector_sha256=matrix.digest(Path(matrix.__file__))),out,indent=2)
    pace=matrix.Pace(0.)
    with ThreadPoolExecutor(max_workers=len(model_ids)+1) as pool:
        tasks=[pool.submit(matrix.collect,configs[name],rows,{},api_key,pace,directory=directory) for name in model_ids]
        for control in (False, True):
            count = jev_audit(rows, jev_key, control=control, directory=directory, dataset=dataset)
            if count != len(rows):
                raise RuntimeError("Incomplete Jev collection")
        for name, task in zip(model_ids, tasks):
            if task.result() != len(rows):
                raise RuntimeError(f"Incomplete {name} collection")
    score_audit(rows, model_ids, frozen, directory=directory, dataset=dataset, lock=lock)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--confirm-paid",action="store_true",required=True)
    p.parse_args()
    run()

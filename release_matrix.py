"""Acquire and journal the fixed v0.2.1 release matrix."""
import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock

import bench
import jev_only as jev
import pilot
from deadline_live import SYSTEMIC
from deadline_upstreams import PinnedOpener, read
from v02_dataset import digest, verify
from v02_repair import REVISED

RUN=bench.ROOT/"results/release-matrix-v01"
PROTOCOL=bench.ROOT/"release-candidate/protocol.md"
# Fallback USD per million tokens on the pinned endpoints, checked 2026-12-16.
# Historical replay reads the recorded charges and estimates from the journals.
SPECS={
    "or-gptoss":("baseten/fp4/us","BaseTen",.077,.385,.65),
    "or-gemini":("google-ai-studio","Google AI Studio",.25,1.5,.30),
    "or-mistral":("mistral/zdr","Mistral",.15,.60,.32),
    "or-qwen":("darkbloom/int4","Darkbloom",.024,.144,.40),
    "or-haiku":("anthropic","Anthropic",.10,.50,.40),
}
ATTEMPT_LIMIT=4


class Pace:
    def __init__(self, spacing):
        self.spacing=spacing
        self.after=0.
        self.lock=Lock()

    def before_call(self):
        while True:
            with self.lock:
                now=time.monotonic()
                wait=self.after-now
                if wait<=0:
                    self.after=now+self.spacing
                    return
            time.sleep(min(wait,5.))

    def delay(self, seconds):
        with self.lock:
            self.after=max(self.after,time.monotonic()+seconds)


def normalize_chat(row, *, source, elapsed=None):
    letter=row["answer"]
    return dict(id=row["id"],choice=bench.LETTERS.index(letter) if letter is not None else None,
                confidence=row["confidence"],correct=row["correct"],status=row["status"],
                source=source,error=row["error"],latency_s=row["latency_s"],
                retry_inclusive_s=row["latency_s"] if elapsed is None else elapsed,
                cost_usd=row["reported_cost_usd"],estimate_usd=row["estimated_cost_usd"],
                provider=row["upstream"], model=row["model"])


def reuse(rows):
    original=bench.ROOT/"results/v02-jev/events.jsonl"
    repairs=bench.ROOT/"results/v02-repairs/events.jsonl"
    first=bench.ROOT/"results/v02-flagged-baseten/events.jsonl"
    recovery=bench.ROOT/"results/v02-backup-recovery/events.jsonl"
    qmap={q["id"]:q for q in rows}
    j=[r for r in read(original) if r["event"]=="result" and r["id"] in qmap]
    j.extend(r for r in read(repairs) if r["event"]=="result" and r.get("stage")=="jev")
    assert len(j)==len(qmap)==len({r["id"] for r in j})
    jev_rows={}
    for r in j:
        q=qmap[r["id"]]
        assert r["resolved_model"]=="jev-1.14.0"
        assert r["chosen_index"] is not None and r["chosen_text"]==q["choices"][r["chosen_index"]]
        assert r["correct"]==(r["chosen_index"]==q["correct_index"])
        jev_rows[q["id"]]=dict(id=q["id"],choice=r["chosen_index"],confidence=r["confidence"],
                               correct=r["correct"],status=r["http_status"],source="v02-jev",
                               error=None,latency_s=r["latency_s"],retry_inclusive_s=r["latency_s"],
                               cost_usd=r["reported_cost_usd"],estimate_usd=r["estimated_cost_usd"],
                               provider="TypeSafe",model=r["resolved_model"])
    old=read(first)
    assert old[0]["endpoint"]==SPECS["or-gptoss"][0]
    prior=next(m for m in pilot.configurations() if m["id"]=="or-gptoss")
    assert old[0]["model"]["model"]==prior["model"] and old[0]["model"]["params"]==prior["params"]
    # A matching completed attempt counts even when the response cannot be parsed.
    original_rows = {q["id"]: q for q in read(bench.ROOT/"data/questions-v02.jsonl")}
    gpt={}
    for origin,events in (("v02-first-backup",old),("v02-serial-recovery",read(recovery))):
        for r in events:
            if (r["event"]!="result" or r["id"] not in qmap or r["status"]==429
                    or qmap[r["id"]] != original_rows.get(r["id"]) or r["id"] in gpt):
                continue
            assert r["upstream"]=="BaseTen" and r["model"]==prior["model"]
            assert r["correct"]==(r["answer"]==bench.LETTERS[qmap[r["id"]]["correct_index"]])
            gpt[r["id"]]=normalize_chat(r,source=origin)
    return jev_rows,gpt


def retry_hint(row):
    data=((row["response"] or {}).get("error") or {}).get("metadata") or {}
    try:
        seconds=float(data.get("retry_after_seconds"))
        if 0<=seconds<3600:
            return max(2.,seconds),data.get("limit_source")
    except (ValueError,TypeError):
        pass
    return 5.,data.get("limit_source")


def collect(config, rows, cached, key, global_pace, *, directory=RUN):
    slug,provider,inp,out,spacing=SPECS[config["id"]]
    model={**config,"input":inp,"output":out}
    pace=Pace(spacing)
    stop=Event()
    lock=Lock()
    completed=0
    attempts=0
    redaction=json.dumps(key)[1:-1]
    with (directory/f"{model['id']}.jsonl").open("x") as out_file:
        def record(event, **fields):
            line=json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
            out_file.write(line.replace(redaction,"[REDACTED]")+"\n")
            out_file.flush()
            os.fsync(out_file.fileno())

        def task(q):
            nonlocal completed,attempts
            qid=q["id"]
            if stop.is_set():
                return
            if qid in cached:
                score=cached[qid]
            else:
                opener=PinnedOpener(slug)
                initiated=None
                for number in range(1,ATTEMPT_LIMIT+1):
                    pace.before_call()
                    global_pace.before_call()
                    if stop.is_set():
                        return
                    with lock:
                        record("attempt",id=qid,number=number)
                    if initiated is None:
                        initiated=time.monotonic()
                    result=pilot.attempt(opener,model,q,key)
                    with lock:
                        attempts+=1
                        record("attempt_result",id=qid,number=number,**result)
                    if result["status"]==429:
                        waiting,limit=retry_hint(result)
                        pace.delay(waiting)
                        if limit and not str(limit).startswith("upstream"):
                            global_pace.delay(waiting)
                        if number<ATTEMPT_LIMIT:
                            continue
                    break
                score=normalize_chat({"id":qid,**result},source="matrix",
                                     elapsed=time.monotonic()-initiated)
                if result["status"] in SYSTEMIC or (result["upstream"] and result["upstream"]!=provider):
                    stop.set()
            with lock:
                record("result",**score)
                completed+=1
                if completed%100==0 or completed==len(rows):
                    print(f"{model['id']}: {completed}/{len(rows)} paired results, {attempts} new attempts",flush=True)

        record("start",configuration=model,endpoint=slug,request_spacing_s=spacing,rows=len(rows),
               reused=len(cached),attempt_limit=ATTEMPT_LIMIT)
        with ThreadPoolExecutor(max_workers=5) as pool:
            for _ in pool.map(task,rows):
                pass
        record("finish",completed=completed,new_attempts=attempts,stopped=stop.is_set())
    return completed


def run():
    if not __debug__:
        raise RuntimeError("Matrix validation requires Python without optimization")
    rows=read(REVISED)
    verify(rows)
    jev_rows,gpt=reuse(rows)
    models={m["id"]:m for m in pilot.configurations() if m["id"] in SPECS}
    assert models.keys()==SPECS.keys()
    key=bench.key("openrouter")
    RUN.mkdir(exist_ok=False)
    with (RUN/"manifest.json").open("x") as out:
        json.dump(dict(dataset_sha256=digest(REVISED),protocol_sha256=digest(PROTOCOL),
                       dataset_ids=[q["id"] for q in rows],configurations=models,specs=SPECS,
                       model_attempt_limit=ATTEMPT_LIMIT,runner_sha256=digest(Path(__file__)),
                       jev_reuse=1000,gptoss_reuse=len(gpt)),out,indent=2)
    with (RUN/"jev.jsonl").open("x") as out:
        out.writelines(json.dumps(jev_rows[q["id"]])+"\n" for q in rows)
    print(f"Reused 1,000 Jev results and {len(gpt)} matching GPT-OSS answers.",flush=True)
    global_pace=Pace(0.)
    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        jobs={model:pool.submit(collect,models[model],rows,gpt if model=="or-gptoss" else {},key,global_pace)
              for model in models}
        for name,job in jobs.items():
            print(f"{name} finished: {job.result()} rows",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--confirm-paid",action="store_true",required=True)
    p.parse_args()
    run()

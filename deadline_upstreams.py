"""Compare two pinned GPT-OSS providers on a diagnostic deadline sample."""
import argparse
import hashlib
import json
import os
from pathlib import Path

import bench
import deadline_live as live
import jev_only as jev
import pilot

RUN = bench.ROOT / "results/jev-backup-upstreams-v01"
ENDPOINTS = {
    "coreweave/fp4": {"provider": "CoreWeave", "input": .03, "output": .17},
    "baseten/fp4/us": {"provider": "BaseTen", "input": .10, "output": .50},
}


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def plan():
    events = read(live.RUN/"events.jsonl")
    start,finish = events[0],events[-1]
    assert start["event"]=="start" and finish["event"]=="finish" and finish["stop"] is None
    assert start["deadline_s"]==live.DEADLINE and start["threshold"]==live.THRESHOLD
    assert start["dataset_sha256"]==hashlib.sha256(live.DATA.read_bytes()).hexdigest()
    probes = [r for r in events if r["event"]=="backup_result"]
    baseline = {r["id"]:r for r in events if r["event"]=="live_result"}
    groups = {
        **{r["id"]:"prior_429" for r in probes if r["status"]==429},
        **{r["id"]:"timely_control" for r in
           [q for q in probes if q["answer"] is not None and not q["late"]][:6]},
        **{r["id"]:"late_control" for r in
           [q for q in probes if q["answer"] is not None and q["late"]][:6]},
    }
    sample = [q for q in read(live.DATA) if q["id"] in groups]
    assert start["model"]["id"]=="or-gptoss"
    return sample,groups,baseline,start["model"]


def route(slug):
    return {"only":[slug],"order":[slug],"allow_fallbacks":False,"require_parameters":True}


class PinnedOpener:
    def __init__(self, slug):
        self.provider = route(slug)
        self.opener = pilot.build_opener(pilot.NoRedirect())

    def open(self, request, *, timeout):
        body = json.loads(request.data)
        body["provider"] = self.provider
        request.data = json.dumps(body).encode()
        return self.opener.open(request, timeout=timeout)


def run():
    sample,groups,baseline,model = plan()
    secret = bench.key("openrouter")
    redaction = json.dumps(secret)[1:-1]
    RUN.mkdir(exist_ok=False)
    with (RUN/"events.jsonl").open("x") as journal:
        def record(event,**fields):
            line = json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
            journal.write(line.replace(redaction,"[REDACTED]")+"\n")
            journal.flush()
            os.fsync(journal.fileno())

        record("start", ids=[q["id"] for q in sample],groups=groups,endpoints=ENDPOINTS,
               deadline_s=live.DEADLINE,model=model,
               dataset_sha256=hashlib.sha256(live.DATA.read_bytes()).hexdigest(),
               baseline_sha256=hashlib.sha256((live.RUN/"events.jsonl").read_bytes()).hexdigest(),
               runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        openers={slug:PinnedOpener(slug) for slug in ENDPOINTS}
        counts=dict.fromkeys(ENDPOINTS,0)
        blocked=set()
        for i,question in enumerate(sample):
            qid=question["id"]
            sequence=list(ENDPOINTS)
            if i%2:
                sequence.reverse()
            for slug in sequence:
                if slug in blocked:
                    continue
                params={**model,**{k:ENDPOINTS[slug][k] for k in ("input","output")}}
                record("attempt",id=qid,endpoint=slug,request={**pilot.request_body(params,question),
                                                             "provider":route(slug)})
                result=pilot.attempt(openers[slug],params,question,secret)
                counts[slug]+=1
                record("result",id=qid,endpoint=slug,group=groups[qid],
                       jev_latency_s=baseline[qid]["jev"]["latency_s"],**result)
                if result["status"] in (401,402):
                    blocked.update(ENDPOINTS)
                elif result["status"] in (400,403,404,405,422):
                    blocked.add(slug)
            if (i+1)%5==0 or i+1==len(sample):
                print(f"Compared {i+1}/{len(sample)} questions; calls {counts}",flush=True)
            if len(blocked)==len(ENDPOINTS):
                break
        record("finish",counts=counts,blocked=sorted(blocked))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--confirm-paid",action="store_true",required=True)
    p.parse_args()
    run()

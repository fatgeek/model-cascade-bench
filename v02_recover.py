"""Retry rate-limited backup requests once, at a paced serial rate."""
import argparse
import time

import bench
import pilot
from deadline_live import SYSTEMIC
from deadline_upstreams import PinnedOpener, read
from v02_dataset import digest
from v02_repair import REVISED, RUN as REPAIRS
from v02_run import BACKUP_RUN, ENDPOINT, journal, metadata

RUN=bench.ROOT/"results/v02-backup-recovery"


def retry_interval(result):
    error=(result["response"] or {}).get("error") or {}
    interval=(error.get("metadata") or {}).get("retry_after_seconds")
    try:
        return max(2.,float(interval))
    except (TypeError,ValueError):
        return 5.


def run():
    original=read(BACKUP_RUN/"events.jsonl")
    repairs=read(REPAIRS/"events.jsonl")
    assert original[-1]["event"]==repairs[-1]["event"]=="finish"
    flagged={r["id"] for r in original if r["event"]=="result" and r["status"]==429}
    flagged.update(r["id"] for r in repairs if r.get("stage")=="backup" and r["event"]=="result" and r["status"]==429)
    sample=[q for q in read(REVISED) if q["id"] in flagged]
    model=original[0]["model"]
    key=bench.key("openrouter")
    opener=PinnedOpener(ENDPOINT)
    with journal(RUN,key) as record:
        record("start",ids=[q["id"] for q in sample],dataset_sha256=digest(REVISED),
               endpoint=ENDPOINT,mode="one serial reattempt on 429 only; wait at least 2 s and honor Retry-After",
               original_backup_sha256=digest(BACKUP_RUN/"events.jsonl"))
        count=0
        stop=None
        waiting=5.
        for q in sample:
            if waiting>60.:
                stop="retry_after_exceeds_60_seconds"
                break
            time.sleep(waiting)
            record("attempt",**metadata(q))
            result=pilot.attempt(opener,model,q,key)
            record("result",**metadata(q),**result)
            count+=1
            if count%20==0:
                print(f"Serial recovery: {count}/{len(sample)} attempted",flush=True)
            if result["status"] in SYSTEMIC:
                stop=result["error"]
                break
            waiting=retry_interval(result) if result["status"]==429 else 2.
        record("finish",completed=count,stop=stop,dataset_sha256=digest(REVISED))
    print(f"Serial recovery: {count}/{len(sample)} attempted",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--confirm-paid",action="store_true",required=True)
    p.parse_args()
    run()

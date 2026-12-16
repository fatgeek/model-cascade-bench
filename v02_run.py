"""Run Jev once across v0.2 and compare the pinned backup on flagged test rows."""
import argparse
import http.client
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Lock

import bench
import jev_only as jev
import pilot
from deadline_live import SYSTEMIC
from deadline_upstreams import PinnedOpener, read
from jev_backup_heldout import THRESHOLD, plan as prior_plan
import v02_dataset as dataset

JEV_RUN = bench.ROOT/"results/v02-jev"
BACKUP_RUN = bench.ROOT/"results/v02-flagged-baseten"
ENDPOINT = "baseten/fp4/us"
LANES = 2


@contextmanager
def journal(directory, key):
    directory.mkdir(exist_ok=False)
    redaction=json.dumps(key)[1:-1]
    lock=Lock()
    with (directory/"events.jsonl").open("x") as out:
        def record(event,**fields):
            with lock:
                line=json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
                out.write(line.replace(redaction,"[REDACTED]")+"\n")
                out.flush()
                os.fsync(out.fileno())
        yield record


def metadata(q):
    return {k:q[k] for k in ("id","category","family","difficulty","split")}


def jev_pass(rows, key, manifest):
    conn=http.client.HTTPSConnection(jev.HOST,timeout=jev.TIMEOUT)
    by_id={}
    stop=None
    with journal(JEV_RUN,key) as record:
        record("start",**manifest,requested_model=jev.MODEL,mode="serial HTTPS keep-alive; no retries",
               code_sha256=dataset.digest(Path(__file__)),ids=[q["id"] for q in rows])
        try:
            for n,q in enumerate(rows,1):
                record("attempt",**metadata(q))
                result=jev.attempt(conn,q,key)
                record("result",**metadata(q),**result)
                by_id[q["id"]]=result
                if n%100==0 or n==1:
                    print(f"Jev: {n}/{len(rows)} attempted",flush=True)
                if (n==1 and result["error"]) or result["http_status"] in SYSTEMIC:
                    stop=result["error"]
                    break
        finally:
            conn.close()
        record("finish",completed=len(by_id),stop=stop,dataset_sha256=dataset.digest(dataset.DATA))
    return by_id,stop


def below_cutoff(result):
    return result["chosen_index"] is None or result["confidence"] is None or result["confidence"]<THRESHOLD


def backup_pass(rows, by_id, key, manifest, model):
    sample=[q for q in rows if q["split"]=="test" and below_cutoff(by_id[q["id"]])]
    blocked=Event()
    with journal(BACKUP_RUN,key) as record:
        record("start",dataset_sha256=manifest["dataset_sha256"],endpoint=ENDPOINT,model=model,
               source_journal_sha256=dataset.digest(JEV_RUN/"events.jsonl"),
               threshold=THRESHOLD,live_route_categories=["math","logic"],lanes=LANES,
               ids=[q["id"] for q in sample])

        def lane(index):
            opener=PinnedOpener(ENDPOINT)
            count=0
            for q in sample[index::LANES]:
                if blocked.is_set():
                    break
                record("attempt",lane=index,**metadata(q))
                result=pilot.attempt(opener,model,q,key)
                record("result",lane=index,**metadata(q),**result)
                count+=1
                if count%25==0:
                    print(f"BaseTen lane {index+1}: {count} attempted",flush=True)
                if result["status"] in SYSTEMIC:
                    blocked.set()
                    record("stop_lane",lane=index,reason=result["error"])
                    break
            return count

        with ThreadPoolExecutor(max_workers=LANES) as pool:
            counts=list(pool.map(lane,range(LANES)))
        record("finish",completed=sum(counts),blocked=blocked.is_set(),
               dataset_sha256=dataset.digest(dataset.DATA))
    print(f"BaseTen: {sum(counts)}/{len(sample)} flagged held-out questions attempted",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-paid",action="store_true",required=True)
    parser.parse_args()
    rows=read(dataset.DATA)
    dataset.verify(rows)
    assert rows==dataset.generate()
    manifest=json.loads(dataset.MANIFEST.read_text())
    assert manifest["dataset_sha256"]==dataset.digest(dataset.DATA)
    assert manifest["generator_sha256"]==dataset.digest(Path(dataset.__file__))
    assert not JEV_RUN.exists() and not BACKUP_RUN.exists()
    jev_key=Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    or_key=bench.key("openrouter")
    assert jev_key and or_key
    _,models,_=prior_plan()
    model=models[0]
    assert model["id"]=="or-gptoss"
    by_id,stop=jev_pass(rows,jev_key,manifest)
    if not stop:
        backup_pass(rows,by_id,or_key,manifest,model)

"""Replace three ambiguous extraction lookups and retain their original attempts."""
import argparse
import http.client
import json
import os
import re
from pathlib import Path

import bench
import jev_only as jev
import pilot
from deadline_upstreams import PinnedOpener, read
from jev_backup_heldout import plan as prior_plan
import v02_dataset as dataset
import v02_run as runner

REVISED = bench.ROOT/"data/questions-v02.1.jsonl"
RUN = bench.ROOT/"results/v02-repairs"


def extraction(q):
    text,query=q["question"].removeprefix("Here are four records. ").rsplit(". What is the ",1)
    field,lookup=query.removesuffix("? Copy the value exactly.").split(" in the record ",1)
    records=[]
    for entry in text.split(" | "):
        location,*values=entry.split("; ")
        record={"Location":location.removeprefix("Location ")}
        record.update(pair.split("=",1) for pair in values)
        records.append(record)
    if lookup.startswith("for the "):
        lookup_field,lookup_value="Location",lookup.removeprefix("for the ")
    else:
        lookup_field,lookup_value=lookup.removeprefix("whose ").split(" is ",1)
    return records,field,lookup_field,lookup_value


def revamp(rows):
    corrected=[]
    mapping={}
    for q in rows:
        if q["category"]!="extraction":
            corrected.append(q)
            continue
        records,field,key,value=extraction(q)
        matches=[r for r in records if r[key]==value]
        expected=q["choices"][q["correct_index"]]
        assert sum(r[field]==expected for r in matches)==1
        if len(matches)==1:
            corrected.append(q)
            continue
        prefix,num=re.fullmatch(r"(.*-)(\d+)",value).groups()
        occupied={r[key] for r in records}
        for r in matches:
            if r[field]==expected:
                continue
            new_value=f"{prefix}{int(num)+1}"
            while new_value in occupied:
                num=int(num)+1
                new_value=f"{prefix}{int(num)+1}"
            occupied.add(new_value)
            r[key]=new_value
        parts=[]
        for r in records:
            parts.append(f"Location {r['Location']}; "+"; ".join(f"{k}={v}" for k,v in r.items() if k!="Location"))
        question=f"Here are four records. {' | '.join(parts)}. What is the {field} in the record whose {key} is {value}? Copy the value exactly."
        updated=dict(q,id=q["id"]+"-r1",question=question,replaces=q["id"])
        records,field,key,value=extraction(updated)
        assert [r[field] for r in records if r[key]==value]==[expected]
        mapping[q["id"]]=updated["id"]
        corrected.append(updated)
    assert set(mapping)=={"v02-extraction-088","v02-extraction-092","v02-extraction-094"}
    dataset.verify(corrected)
    return corrected,mapping


def run(revised,mapping):
    assert not RUN.exists()
    for path in (runner.JEV_RUN,runner.BACKUP_RUN):
        assert read(path/"events.jsonl")[-1]["event"]=="finish"
    jev_key=Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    or_key=bench.key("openrouter")
    assert jev_key and or_key
    _,models,_=prior_plan()
    endpoint=PinnedOpener(runner.ENDPOINT)
    conn=http.client.HTTPSConnection(jev.HOST,timeout=jev.TIMEOUT)
    repair_rows=[q for q in revised if "replaces" in q]
    with runner.journal(RUN,jev_key) as record:
        redaction=json.dumps(or_key)[1:-1]
        record("start",mapping=mapping,dataset_sha256=dataset.digest(REVISED),endpoint=runner.ENDPOINT)
        try:
            for q in repair_rows:
                record("attempt",stage="jev",**runner.metadata(q))
                result=jev.attempt(conn,q,jev_key)
                record("result",stage="jev",**runner.metadata(q),**result)
                if q["split"]=="test" and runner.below_cutoff(result):
                    record("attempt",stage="backup",**runner.metadata(q))
                    alternative=pilot.attempt(endpoint,models[0],q,or_key)
                    safe_result=json.loads(json.dumps(alternative).replace(redaction,"[REDACTED]"))
                    record("result",stage="backup",**runner.metadata(q),**safe_result)
        finally:
            conn.close()
        record("finish",completed=len(repair_rows),dataset_sha256=dataset.digest(REVISED))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","run"))
    p.add_argument("--confirm-paid",action="store_true")
    args=p.parse_args()
    revised,mapping=revamp(read(dataset.DATA))
    if args.action=="prepare":
        with REVISED.open("x") as out:
            out.writelines(json.dumps(q,ensure_ascii=False)+"\n" for q in revised)
        print("Verified all 100 extraction lookups have exactly one matching source row.",flush=True)
    else:
        if not args.confirm_paid:
            p.error("--confirm-paid is required for inference")
        assert read(REVISED)==revised
        run(revised,mapping)

"""Run the fixed deadline live on new items with GPT-OSS pinned to BaseTen."""
import argparse
import json

import deadline_live as live
from deadline_upstreams import PinnedOpener, read

DATA = live.bench.ROOT / "data/deadline-baseten-v01.jsonl"
RUN = live.bench.ROOT / "results/jev-backup-baseten-live-v01"
SEED = 805143
ENDPOINT = "baseten/fp4/us"
DEADLINE = live.DEADLINE
THRESHOLD = live.THRESHOLD
should_escalate = live.should_escalate


def verify(rows):
    prior = {q["question"] for q in live.bench.QUESTIONS}
    for path in (live.EARLIER_DATA, live.DATA):
        prior.update(q["question"] for q in read(path))
    assert len(rows)==len({r["question"] for r in rows})==len({r["id"] for r in rows})==96
    assert not prior.intersection(r["question"] for r in rows)
    assert rows==live.generate(SEED)
    print("Verified 96 new cases, with no exact overlap in the three prior sets.",flush=True)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","run"))
    p.add_argument("--confirm-paid",action="store_true")
    args=p.parse_args()
    if args.action=="prepare":
        rows=live.generate(SEED)
        verify(rows)
        with DATA.open("x") as out:
            out.writelines(json.dumps(row)+"\n" for row in rows)
    else:
        if not args.confirm_paid:
            p.error("--confirm-paid is required for inference")
        rows=read(DATA)
        verify(rows)
        live.run(rows,dataset=DATA,output=RUN,opener=PinnedOpener(ENDPOINT),endpoint=ENDPOINT)

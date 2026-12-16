"""Generate, verify, and run a fresh math/logic test of the frozen Jev route."""
import argparse
import hashlib
import http.client
import itertools
import json
import math
import os
import random
import re
import time
from pathlib import Path

import bench
import jev_only as jev
import pilot
from jev_backup_heldout import THRESHOLD, plan as heldout_plan

DATA = bench.ROOT / "data/fresh-live-v01.jsonl"
RUN = bench.ROOT / "results/jev-backup-fresh-live-v01"
SEED = 641039
PER_FAMILY = 12
ROUTE_CATEGORIES = {"math", "logic"}
SYSTEMIC = {400, 401, 402, 403, 404, 405, 422}


def generate():
    rng = random.Random(SEED)
    rows = []

    def add(category, family, question, answer, alternatives):
        choices = [str(item) for item in (answer, *alternatives)]
        assert len(choices) == len(set(choices)) == 4
        rng.shuffle(choices)
        rows.append(dict(id=f"fresh-{len(rows)+1:03d}", category=category, family=family,
                         question=question, choices=choices, correct_index=choices.index(str(answer))))

    for i in range(PER_FAMILY):
        orig, drop = 100 * (9 + i), rng.randrange(8, 39)
        current = orig * (100 - drop) // 100
        add("math", "reverse_discount",
            f"After a {drop}% discount, a machine cost ${current}. What was its original price in dollars?",
            orig, [orig - 20, orig + 20, current + drop])

        m, n, low, step = rng.randrange(2, 11), rng.randrange(3, 19), 40 + i, rng.randrange(2, 8)
        high, mean = low + (m+n)*step, low+n*step
        add("math", "weighted_mean", f"One group has {m} readings with mean {low}. Another group has "
            f"{n} readings with mean {high}. What is the mean across all readings?", mean,
            [mean-step, mean+step, mean+2*step])

        divisor, q, rem = 9 + i, rng.randrange(14, 38), rng.randrange(2, 8)
        limit = divisor*q + rem + rng.randrange(1, divisor)
        best = divisor*q + rem
        add("math", "bounded_congruence", f"What is the largest nonnegative integer at most "
            f"{limit} that leaves remainder {rem} when divided by {divisor}?", best,
            [best-divisor, best-1, best+divisor])

        a, b, mins = 2+i, rng.randrange(3, 14), rng.randrange(2, 10)
        total = math.lcm(a,b) * mins
        both = total//a + total//b
        add("math", "combined_work", f"Line A makes {total} units in {a} minutes. Line B makes "
            f"{total} units in {b} minutes. Working together at their constant rates, how many "
            "units do they make in one minute?", both, [both-1, both+1, both+2])

        a,b,c,d,e = rng.sample(tuple("ABCDEFGH"),5)
        rank = rng.randrange(1,6)
        ordered = [b,d,e,a,c]
        correct = ordered[rank-1]
        add("logic","scheduled_order",f"Schedule jobs {a}, {b}, {c}, {d}, {e}, one per position. "
            f"{a} is before {c}; {b} is immediately before {d}; {e} is before {a}; "
            f"{d} is before {e}. Which job is in position {rank}?", correct,
            rng.sample([job for job in ordered if job != correct],3))

        a,b,c = rng.sample(tuple("ABCDEFGH"),3)
        on = i % 2
        add("logic","switch_constraints", f"There are three switches {a}, {b}, and {c}. Exactly one "
            f"of {a} and {b} is on. {b} is on if and only if {c} is on. "
            f"{c} is {'on' if on else 'off'}. How many switches are on?", 1+on, [x for x in range(4) if x != 1+on])

        inc, mult, start = rng.randrange(2,10), rng.randrange(2,5), 7+i
        final = ((start+inc)*mult+inc)*mult
        add("logic","alternating_operations",f"A machine starts with {start}. Its operations repeat: "
            f"add {inc}, then multiply by {mult}. What number is displayed after four operations?",
            final,[final-inc,final+inc,(start+inc)*mult+inc])

        a,b,c,d,e,f = rng.sample(tuple("ABCDEFGH"),6)
        edges = [f"{a}->{b}",f"{b}->{c}",f"{c}->{d}",f"{d}->{e}",f"{b}->{a}",f"{f}->{a}"]
        rng.shuffle(edges)
        add("logic","directed_reachability",f"The directed links are {', '.join(edges)}. "
            f"Starting at node {a}, which listed node can be reached in exactly two moves?",c,[d,e,f])
    rng.shuffle(rows)
    return rows


def satisfying_choices(row):
    text, family, options = row["question"], row["family"], row["choices"]
    nums = [int(x) for x in re.findall(r"\d+", text)]
    if family == "reverse_discount":
        discount, price = nums
        return [x for x in options if (100-discount)*int(x) == 100*price]
    if family == "weighted_mean":
        n1,a,n2,b = nums
        observations = [a]*n1 + [b]*n2
        return [x for x in options if int(x)*len(observations) == sum(observations)]
    if family == "bounded_congruence":
        limit,remainder,divisor = nums
        answer = next(n for n in range(limit,-1,-1) if n % divisor == remainder)
        return [x for x in options if int(x) == answer]
    if family == "combined_work":
        units_a,minutes_a,units_b,minutes_b = nums
        # Compare as an exact rational, independently of the constructor's integer rates.
        denominator = minutes_a*minutes_b
        return [x for x in options if int(x)*denominator == units_a*minutes_b + units_b*minutes_a]
    if family == "scheduled_order":
        labels = re.findall(r"\b[A-H]\b", text.split(", one per position.")[0])
        facts = re.findall(r"([A-H]) is (immediately )?before ([A-H])", text)
        assert len(labels) == 5 and len(facts) == 4
        feasible = set()
        for candidate in itertools.permutations(labels):
            offsets = [(candidate.index(after)-candidate.index(before), adjacent)
                       for before,adjacent,after in facts]
            if all(gap == 1 if adjacent else gap > 0 for gap,adjacent in offsets):
                feasible.add(candidate[nums[0]-1])
        assert len(feasible) == 1
        return [x for x in options if x in feasible]
    if family == "switch_constraints":
        a,b = re.search(r"Exactly one of ([A-H]) and ([A-H]) is on",text).groups()
        left,c = re.search(r"([A-H]) is on if and only if ([A-H]) is on",text).groups()
        pin,state = re.search(r"([A-H]) is (on|off)\. How many",text).groups()
        totals = {sum(bits.values()) for values in itertools.product((False,True),repeat=3)
                  for bits in [dict(zip((a,b,c),values))]
                  if bits[a] != bits[b] and bits[left] == bits[c] and bits[pin] == (state == "on")}
        assert len(totals) == 1
        return [x for x in options if int(x) in totals]
    if family == "alternating_operations":
        value,inc,mult = nums
        for step in range(4):
            value = value*mult if step % 2 else value+inc
        return [x for x in options if int(x) == value]
    assert family == "directed_reachability"
    edges = re.findall(r"([A-H])->([A-H])",text)
    start = re.search(r"Starting at node ([A-H])",text).group(1)
    after_one = {b for a,b in edges if a == start}
    after_two = {b for a,b in edges if a in after_one}
    return [x for x in options if x in after_two]


def verify(rows):
    assert len(rows) == len({r["id"] for r in rows}) == len({r["question"] for r in rows}) == 96
    original = {q["question"] for q in bench.QUESTIONS}
    assert not original.intersection(r["question"] for r in rows)
    for row in rows:
        assert len(set(row["choices"])) == 4
        assert satisfying_choices(row) == [row["choices"][row["correct_index"]]], row["id"]
    print("Verified 96 unique fresh keys and their four choices.", flush=True)


def should_escalate(category, result):
    return category in ROUTE_CATEGORIES and (result["chosen_index"] is None or
           result["confidence"] is None or result["confidence"] < THRESHOLD)


def run(rows):
    _, backups, _ = heldout_plan()
    gptoss, gemini = backups
    assert (gptoss["id"],gemini["id"]) == ("or-gptoss","or-gemini")
    jev_key = Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    or_key = bench.key("openrouter")
    assert jev_key and or_key
    redactions = [json.dumps(secret)[1:-1] for secret in (jev_key,or_key)]
    RUN.mkdir(exist_ok=False)
    conn = http.client.HTTPSConnection(jev.HOST,timeout=jev.TIMEOUT)
    opener = pilot.build_opener(pilot.NoRedirect())
    digest = hashlib.sha256(DATA.read_bytes()).hexdigest()
    escalated = []
    with (RUN/"events.jsonl").open("x") as journal:
        def record(event,**fields):
            line = json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
            for secret in redactions:
                line = line.replace(secret,"[REDACTED]")
            journal.write(line+"\n")
            journal.flush()
            os.fsync(journal.fileno())

        record("start",dataset_sha256=digest,ifs_route=sorted(ROUTE_CATEGORIES),threshold=THRESHOLD,
               seed=SEED,ids=[row["id"] for row in rows],jev_model=jev.MODEL,backups=backups,
               runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               mode="serial live Jev then GPT-OSS; Gemini shadow after primary run; no retries")
        completed = shadow_completed = 0
        stop = None
        try:
            for row in rows:
                qid = row["id"]
                record("attempt",stage="jev",id=qid)
                start = time.perf_counter()
                first = jev.attempt(conn,row,jev_key)
                choose_backup = should_escalate(row["category"],first)
                answer = first["correct"]
                backup = None
                if first["http_status"] in SYSTEMIC:
                    stop = f"jev:{first['error']}"
                elif choose_backup:
                    escalated.append(row)
                    record("attempt",stage="gptoss",id=qid)
                    backup = pilot.attempt(opener,gptoss,row,or_key)
                    if backup["answer"] is not None:
                        answer = backup["correct"]
                    if backup["status"] in SYSTEMIC:
                        stop = f"gptoss:{backup['error']}"
                elapsed = time.perf_counter()-start
                record("live_result",id=qid,category=row["category"],family=row["family"],jev=first,
                       gptoss=backup,route_correct=answer,latency_s=elapsed)
                completed += 1
                if completed % 24 == 0:
                    print(f"Live {completed}/{len(rows)}; {len(escalated)} escalated",flush=True)
                if stop:
                    break
        finally:
            conn.close()
        if stop is None:
            for row in escalated:
                record("attempt",stage="gemini",id=row["id"])
                shadow = pilot.attempt(opener,gemini,row,or_key)
                record("shadow_result",id=row["id"],**shadow)
                shadow_completed += 1
                if shadow["status"] in SYSTEMIC:
                    stop = f"gemini:{shadow['error']}"
                    break
        record("finish",completed=completed,escalated=len(escalated),shadow_completed=shadow_completed,
               stop=stop,dataset_sha256=hashlib.sha256(DATA.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","run"))
    parser.add_argument("--confirm-paid",action="store_true")
    args = parser.parse_args()
    if args.action == "prepare":
        questions = generate()
        verify(questions)
        with DATA.open("x") as out:
            out.writelines(json.dumps(row)+"\n" for row in questions)
        print("Dataset SHA-256:",hashlib.sha256(DATA.read_bytes()).hexdigest())
    else:
        if not args.confirm_paid:
            parser.error("--confirm-paid is required for inference")
        questions = [json.loads(line) for line in DATA.read_text().splitlines()]
        verify(questions)
        assert questions == generate(), "Fresh dataset changed from the seeded generator"
        run(questions)

"""Measure a Jev-first 2.5 s deadline and collect the eventual backup response."""
import argparse
import hashlib
import http.client
import itertools
import json
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path

import bench
import jev_only as jev
import pilot
from fresh_live import DATA as EARLIER_DATA, SYSTEMIC, should_escalate
from jev_backup_heldout import THRESHOLD, plan as heldout_plan

DATA = bench.ROOT / "data/deadline-live-v01.jsonl"
RUN = bench.ROOT / "results/jev-backup-deadline-v01"
SEED = 74483
DEADLINE = 2.5


def generate(seed=SEED):
    rng = random.Random(seed)
    rows = []
    nodes = ["ash","birch","cedar","maple","oak"]
    assignments = rng.sample(list(itertools.permutations(nodes,4)),8)

    def add(category, family, text, correct, others, independently_solved):
        choices = [str(x) for x in (correct, *others)]
        assert len(choices) == len(set(choices)) == 4
        assert independently_solved == {correct}, (family, text, independently_solved)
        rng.shuffle(choices)
        rows.append(dict(id=f"deadline-{len(rows)+1:03d}", category=category, family=family,
                         question=text, choices=choices, correct_index=choices.index(str(correct))))

    for i in range(8):
        red, blue, scale = i+2, i+5, rng.randrange(8,20)
        seats, picked = (red+blue)*scale, red*scale
        add("math","part_to_part",f"A hall has {seats} seats. The ratio of red seats to blue "
            f"seats is {red}:{blue}. Every seat is red or blue. How many seats are red?",
            picked,[picked-1,picked+1,seats-picked],
            {x for x in range(seats+1) if blue*x == red*(seats-x)})

        orig, rise, drop = 10000*(i+1), rng.randrange(11,30), rng.randrange(10,39)
        price = (i+1)*(100+rise)*(100-drop)
        add("math","successive_percent",f"A machine costs ${orig}. Its price rises by {rise}%, "
            f"then the new price falls by {drop}%. What is the final price in dollars?",
            price,[price-100,price+100,price+50],
            {x for x in (price-100,price,price+50,price+100)
             if x*10000 == orig*(100+rise)*(100-drop)})

        selected = 180 + 11*i + rng.randrange(10)
        low = selected-rng.randrange(3,20)
        high = low+62
        r7,r9 = selected%7,selected%9
        add("math","two_remainders",f"An integer is between {low} and {high}, inclusive. "
            f"It leaves remainder {r7} on division by 7 and remainder {r9} on division by 9. "
            "What is the integer?",selected,[selected-1,selected+2,selected+7],
            {x for x in range(low,high+1) if x%7 == r7 and x%9 == r9})

        first = 18+i
        vals = [first,first+2,first+9,first+14]
        inserted = first+rng.randrange(3,9)
        rng.shuffle(vals)
        add("math","updated_median",f"The four readings are {', '.join(map(str,vals))}. "
            f"Add the reading {inserted}. What is the median of the five readings?",
            inserted,[first+2,first+9,first+14],{sorted(vals+[inserted])[2]})

        small, large = 4, 7
        count_large, count_small = i+(4 if seed==SEED else 16), i+1
        pieces = large*count_large+small*count_small
        largest_feasible = next(a for a in range(pieces//large,-1,-1) if (pieces-a*large)%small == 0)
        boxes = largest_feasible+(pieces-large*largest_feasible)//small
        all_counts = {a+b for a in range(pieces//large+1) for b in range(pieces//small+1)
                      if large*a+small*b == pieces}
        add("math","exact_packing",f"Pack exactly {pieces} pieces into boxes of 4 and boxes of 7. "
            "Every box used must be full. What is the fewest boxes possible?",
            boxes,[boxes-1,boxes+1,boxes+2],{min(all_counts)})

        inp, out, initial, duration = 17+i, rng.randrange(2,11), 45+i*2, rng.randrange(9,29)
        target = initial+(inp-out)*duration
        add("math","net_flow",f"A tank starts with {initial} liters. One pump adds {inp} liters per "
            f"minute while another removes {out} liters per minute. Both run at constant rates. "
            f"How many minutes until the tank contains {target} liters?",
            duration,[duration-1,duration+1,duration+3],
            {t for t in range(target+1) if initial+inp*t == target+out*t})

        colors = ["amber","blue","coral","green","violet"]
        a,b,c,d,e = rng.sample(colors,5)
        rank = rng.randrange(1,6)
        chosen = [c,b,a,e,d][rank-1]
        feasible = set()
        for order in itertools.permutations(colors):
            loc = {color:k for k,color in enumerate(order)}
            if loc[c] < loc[b] and loc[a]-loc[b] == 1 and loc[a] < loc[e] < loc[d]:
                feasible.add(order[rank-1])
        add("logic","arrival_position",f"Five runners finish in distinct places. {c.title()} "
            f"finishes ahead of {b}. {a.title()} finishes immediately after {b}. {e.title()} "
            f"finishes after {a} and before {d}. Who is in place {rank}?",
            chosen,rng.sample([color for color in colors if color != chosen],3),feasible)

        blue, green = bool(i%2), bool(i//2%2)
        invert = bool(i//4)
        amber, violet = blue != green, blue and green
        coral = not amber if invert else amber or violet
        n_on = sum((amber,violet,coral))
        feasible = {x+y+z for x,y,z in itertools.product((0,1),repeat=3)
                    if (x == (blue+green == 1) and y == (blue+green == 2)
                        and z == (x == 0 if invert else x+y > 0))}
        add("logic","boolean_circuit",f"Blue is {'on' if blue else 'off'} and green is "
            f"{'on' if green else 'off'}. Amber is on exactly when one of blue and green is on. "
            "Violet is on exactly when both are on. "
            + ("Coral is on exactly when amber is off. " if invert else
               "Coral is on exactly when amber or violet or both are on. ")
            + "How many of amber, violet, and coral are on?",
            n_on,[x for x in range(4) if x != n_on],feasible)

        order = rng.sample(nodes,5)
        start = i%5
        steps = i+6
        transitions = {node:order[(k+1)%5] for k,node in enumerate(order)}
        result = order[(start+steps)%5]
        facts = list(transitions.items())
        rng.shuffle(facts)
        reached = order[start]
        for _ in range(steps):
            reached = transitions[reached]
        add("logic","state_cycle","The only transitions are "
            + ", ".join(f"{a} to {b}" for a,b in facts)
            + f". Starting at {order[start]}, where are you after exactly {steps} moves?",
            result,rng.sample([node for node in nodes if node != result],3),{reached})

        a,b,c,d,e = rng.sample(nodes,5)
        edges = [(a,b),(a,c),(b,d),(c,e),(d,e)]
        rng.shuffle(edges)
        distances = {a:0}
        front = {a}
        while front:
            next_front = {v for u,v in edges if u in front and v not in distances}
            for node in next_front:
                distances[node] = 1+distances[next(iter(front))]
            front = next_front
        destination = d if i%2 else b
        expected = 2 if i%2 else 1
        add("logic","shortest_path","The only directed links are "
            + ", ".join(f"{u} to {v}" for u,v in edges)
            + f". What is the fewest moves needed to get from {a} to {destination}?",
            expected,[x for x in range(1,5) if x != expected],{distances[destination]})

        a,b,c,d = rng.sample(colors,4)
        legal = {subset for subset in itertools.combinations(sorted((a,b,c,d)),2)
                 if not (a in subset and b not in subset) and not (c in subset and d in subset)}
        def label(pair):
            return " and ".join(sorted(pair))
        right = label((a,b))
        all_pairs = [label(pair) for pair in itertools.combinations((a,b,c,d),2)]
        legal_labels = {label(subset) for subset in legal}
        bad = [pair for pair in all_pairs if pair not in legal_labels]
        assert len(bad) == 3
        add("logic","allowed_pair",f"Choose exactly two from {a}, {b}, {c}, and {d}. "
            f"If you choose {a}, you must also choose {b}. You may not choose both {c} and {d}. "
            "Which listed pair is allowed?",right,bad,legal_labels.intersection([right,*bad]))

        pools = assignments[i]
        a,b,c,d = pools
        found = set()
        for order in itertools.permutations(pools):
            if order[2] == d and order[3] == a and order[0] != b:
                found.add(order[i%2])
        add("logic","unique_assignment",f"Assign {a}, {b}, {c}, and {d} to lockers 1 through 4, "
            f"one per locker. {d.title()} is in locker 3, {a} is in locker 4, and "
            f"{b} is not in locker 1. Who is in locker {1+i%2}?",
            [c,b][i%2],[d,a,[b,c][i%2]],found)
    rng.shuffle(rows)
    if seed != SEED:
        names = {"blue":"lark","green":"tern","amber":"robin","violet":"swift","coral":"finch"}
        for row in rows:
            if row["family"] == "boolean_circuit":
                pattern = r"\b(blue|green|amber|violet|coral)\b"
                row["question"] = re.sub(pattern,lambda match:names[match[0].lower()],
                                          row["question"],flags=re.IGNORECASE).capitalize()
            row["id"] = row["id"].replace("deadline-","baseten-",1)
    return rows


def verify(rows):
    old = {q["question"] for q in bench.QUESTIONS}
    old.update(json.loads(line)["question"] for line in EARLIER_DATA.read_text().splitlines())
    assert len(rows) == len({r["id"] for r in rows}) == len({r["question"] for r in rows}) == 96
    assert not old.intersection(r["question"] for r in rows)
    assert rows == generate()
    print("Verified 96 fresh questions in 12 families.",flush=True)


def run(rows, *, dataset=DATA, output=RUN, opener=None, endpoint=None):
    _, backups, _ = heldout_plan()
    model = backups[0]
    assert model["id"] == "or-gptoss"
    jev_key = Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    or_key = bench.key("openrouter")
    assert jev_key and or_key
    redactions = [json.dumps(key)[1:-1] for key in (jev_key,or_key)]
    output.mkdir(exist_ok=False)
    connection = http.client.HTTPSConnection(jev.HOST,timeout=jev.TIMEOUT)
    if opener is None:
        opener = pilot.build_opener(pilot.NoRedirect())
    with (output/"events.jsonl").open("x") as journal, ThreadPoolExecutor(max_workers=1) as worker:
        def record(event,**values):
            line = json.dumps({"event":event,"time_utc":jev.timestamp(),**values})
            for secret in redactions:
                line = line.replace(secret,"[REDACTED]")
            journal.write(line+"\n")
            journal.flush()
            os.fsync(journal.fileno())

        def primary(question):
            result = jev.attempt(connection,question,jev_key)
            return result,time.perf_counter()

        def backup(question):
            result = pilot.attempt(opener,model,question,or_key)
            return result,time.perf_counter()

        digest = hashlib.sha256(dataset.read_bytes()).hexdigest()
        record("start",dataset_sha256=digest,runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               ids=[r["id"] for r in rows],threshold=THRESHOLD,deadline_s=DEADLINE,model=model,
               pinned_endpoint=endpoint,
               mode="serial routes; publish at deadline; drain one in-flight backup before next item")
        escalated = completed = late = primary_timeouts = 0
        stop = None
        try:
            for question in rows:
                qid = question["id"]
                record("attempt",id=qid,stage="jev")
                start = time.perf_counter()
                cutoff = start+DEADLINE
                pending = worker.submit(primary, question)
                try:
                    first, ready = pending.result(timeout=max(0, cutoff-time.perf_counter()))
                except TimeoutError:
                    first = ready = None
                if ready is None or ready > cutoff:
                    # Publish a miss first. Drain separately for billing and safe socket reuse.
                    primary_timeouts += 1
                    record("live_result", id=qid, category=question["category"], family=question["family"],
                           jev=None, selected="timeout", correct=False, latency_s=time.perf_counter()-start)
                    delayed, arrived = pending.result()
                    record("late_primary", id=qid, arrival_s=arrived-start, jev=delayed)
                    completed += 1
                    if delayed["http_status"] in SYSTEMIC:
                        stop = f"jev:{delayed['error']}"
                        break
                    continue
                future = eventual = arrived = None
                selected = "jev"
                if first["http_status"] in SYSTEMIC:
                    stop = f"jev:{first['error']}"
                elif should_escalate(question["category"],first) and time.perf_counter() < cutoff:
                    record("attempt",id=qid,stage="gptoss")
                    escalated += 1
                    future = worker.submit(backup,question)
                    try:
                        eventual,arrived = future.result(timeout=max(0,cutoff-time.perf_counter()))
                    except TimeoutError:
                        pass
                    if arrived is not None and arrived <= cutoff and eventual["answer"] is not None:
                        selected = "gptoss"
                published = time.perf_counter()
                correct = (eventual if selected == "gptoss" else first)["correct"]
                record("live_result",id=qid,category=question["category"],family=question["family"],
                       jev=first,selected=selected,correct=correct,latency_s=published-start)
                if future is not None:
                    eventual,arrived = future.result()
                    beyond_deadline = arrived > cutoff
                    late += beyond_deadline
                    record("backup_result",id=qid,arrival_s=arrived-start,late=beyond_deadline,**eventual)
                    if eventual["status"] in SYSTEMIC:
                        stop = f"gptoss:{eventual['error']}"
                completed += 1
                if completed % 24 == 0:
                    print(f"{completed}/{len(rows)} complete, {escalated} backups, {late} late",flush=True)
                if stop:
                    break
        finally:
            connection.close()
        record("finish",completed=completed,escalated=escalated,late=late,primary_timeouts=primary_timeouts,stop=stop,
               dataset_sha256=hashlib.sha256(dataset.read_bytes()).hexdigest())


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
    else:
        if not args.confirm_paid:
            parser.error("--confirm-paid is required for inference")
        questions = [json.loads(line) for line in DATA.read_text().splitlines()]
        verify(questions)
        run(questions)

"""Create new decision tasks with matched distractors and explicit policy outcomes."""
import argparse
import hashlib
import itertools
import json
import random
from collections import Counter
from pathlib import Path

import bench
from deadline_upstreams import read
from v02_repair import REVISED

INPUT=bench.ROOT/"results/release-audit-input"
DATA=INPUT/"questions.jsonl"
SEED=879419
PER_CATEGORY=16
LABELS=("maple","juniper","cedar","willow","linden","ash","alder","elm","beech","spruce")
PUBLIC_PROTOCOL=bench.ROOT/"release-candidate/protocol.md"


def unique_four(build,calculate):
    while True:
        candidates=[build() for _ in range(4)]
        values=[calculate(v) for v in candidates]
        if len(set(values))==4:
            return candidates,values


def math_case(rng,i):
    def build():
        return rng.randrange(8,38),rng.randrange(6,21),rng.randrange(18,47)
    def formula(row):
        count,price,credit=row
        subtotal=count*price-credit
        return subtotal+(0 if subtotal>=300 else 19)
    rows,values=unique_four(build,formula)
    labels=rng.sample(LABELS,4)
    pick=rng.randrange(4)
    body="; ".join(f"{label}: {n} units, {p} dollars per unit, {c} dollar coupon"
                   for label,(n,p,c) in zip(labels,rows))
    count,price,credit=rows[pick]
    balance=sum([price]*count)-credit
    expected=(19 if balance<300 else 0)+balance
    assert values[pick]==expected
    prompt=(f"Orders: {body}. Subtract the coupon from the merchandise amount. A resulting balance below "
            f"300 dollars incurs a 19 dollar delivery fee; all other balances incur zero. What does the "
            f"{labels[pick]} order cost after these steps, in dollars?")
    return prompt,values,expected


def code_case(rng,i):
    def build():
        return tuple(rng.randrange(1,9) for _ in range(6+(i%3)))
    def formula(xs):
        totals={}
        for index,value in enumerate(xs):
            totals[value]=totals.get(value,0)+index+1
        return sum(total for value,total in totals.items() if value%2==1)
    cases,values=unique_four(build,formula)
    pick=rng.randrange(4)
    data=cases[pick]
    expected=sum(index for index,n in enumerate(data,1) if n&1)
    assert expected==values[pick]
    prompt=(f"In Python 3, run this code. What integer is printed?\n"
            f"values = {list(data)}\ncounts = {{}}\n"
            "for position, value in enumerate(values, 1):\n"
            "    counts[value] = counts.get(value, 0) + position\n"
            "print(sum(position_sum for value, position_sum in counts.items() if value % 2 == 1))")
    return prompt,values,expected


def validation_case(rng,i):
    names=rng.sample(LABELS,4)
    target=rng.randrange(4)
    mode=i%4
    records=[]
    for index,name in enumerate(names):
        prefix=rng.choice(("PA","QB","RC","SD","TE"))
        seq=rng.randrange(120,890)
        intact=f"{prefix}-{seq:03d}"
        suffix=seq%7
        shown=prefix
        if index==target:
            if mode==0: suffix=(suffix+1)%7
            elif mode==1: shown="ZZ"
            elif mode==2: intact=intact.replace("-","/")
            else: intact=f"{prefix}-{seq:03d}0"
        records.append((name,intact,shown,suffix))
    def accepts(code,stated,check):
        left,sep,right=code.partition("-")
        return sep=="-" and len(left)==2 and left.isalpha() and left==stated and len(right)==3 and right.isdigit() and int(right)%7==check
    invalid=[name for name,code,stated,check in records if not accepts(code,stated,check)]
    assert invalid==[names[target]]
    body="; ".join(f"{name}: code {code}, type {stated}, check {check}" for name,code,stated,check in records)
    prompt=("Validation rules: the code must consist of the stated two-letter type, then a hyphen, then "
            f"exactly three digits. The check must equal the three-digit number modulo seven. {body}. "
            "Which named entry fails validation?")
    return prompt,names,invalid[0]


def eligibility_case(rng,i):
    modes=("release","ask","escalate","exclude")
    status=modes[i%4]
    a,b=rng.randrange(14,200),rng.randrange(14,200)
    if a==b:
        b+=1
    item=rng.choice(LABELS)
    state="closed" if status=="exclude" else "open"
    amount1=None if status=="ask" and i//4%2 else a
    amount2={"release":a,"ask":a if amount1 is None else None,"escalate":b,"exclude":a}[status]
    if state!="open":
        action="Exclude the closed item"
    elif amount1 is None or amount2 is None:
        action="Request the missing value"
    elif amount1!=amount2:
        action="Escalate the conflicting values"
    else:
        action="Release the confirmed value"
    choices=["Exclude the closed item","Request the missing value",
             "Escalate the conflicting values","Release the confirmed value"]
    text=lambda n:"missing" if n is None else str(n)
    prompt=("Apply this policy in order. Closed items must go to exclusion regardless of whether the values agree. "
            "For open items, request missing values, escalate disagreements between present values, and release only "
            f"confirmed matching values. Item {item} is {state}. Register A is {text(amount1)}. "
            f"Register B is {text(amount2)}. Which one action should be taken?")
    expected=dict(zip(modes,(choices[3],choices[1],choices[2],choices[0])))[status]
    assert action==expected
    return prompt,choices,expected


def instructions_case(rng,i):
    names=rng.sample(LABELS,4)
    hours=rng.sample(range(12,58),4)
    work=rng.sample(range(30,86),4)
    entries=list(zip(names,hours,work))
    ranked=sorted(entries,key=lambda r:r[1])
    count=i%2+2
    picked=sorted(ranked[:count],key=lambda r:-r[2])[0][0]
    expected=max(ranked[:count],key=lambda r:r[2])[0]
    assert picked==expected
    body="; ".join(f"{label} has {time} hours available and {load} assigned units" for label,time,load in entries)
    prompt=(f"Assignments: {body}. Apply these steps in order. Keep only the {count} entries with the "
            "fewest hours available; then, among those entries, return the label with the most assigned units.")
    return prompt,names,expected


def extraction_case(rng,i):
    sites=rng.sample(LABELS,4)
    suppliers=rng.sample(("Cedar Labs","Firth Supply","Arrow Print","Oak Works","Hill Tools","North Paper"),4)
    references=[f"PO-{770+19*i+n}" for n in rng.sample(range(100),4)]
    amounts=rng.sample(range(500,1800),4)
    days=rng.sample(range(1,25),4)
    records=list(zip(suppliers,sites,references,amounts,days))
    pick=rng.randrange(4)
    supplier,site,reference,amount,day=records[pick]
    body="; ".join(f"{seller} ships to {where}, purchase order {ref}, amount {cash}, delivery day {d}"
                   for seller,where,ref,cash,d in records)
    target=[ref for seller,where,ref,_,_ in records if seller==supplier and where==site]
    assert target==[reference]
    prompt=f"Shipments: {body}. Return only the purchase-order value for the shipment from {supplier} to {site}."
    return prompt,references,reference


def logic_case(rng,i):
    names=rng.sample(LABELS,4)
    a,b,c,d=names
    allowed=[(x,y,z) for x,y,z in itertools.permutations(names,3) if x!=a and z!=d and y==b and a in (x,y,z)]
    expected=[x for x in allowed if x[2]==a]
    assert len(expected)==2
    wanted=expected[i%2]
    unused=next(x for x in names if x not in wanted)
    feasible=[p for p in expected if unused not in p]
    assert feasible==[wanted]
    values=[" / ".join(x) for x in (wanted,wanted[::-1],(a,wanted[0],b),(unused,b,a))]
    prompt=(f"Choose three of {', '.join(names)} and put them in a line. {b} is in the middle. "
            f"{a} must be used, but cannot go first. {d} cannot go last. {unused} must be left out. "
            "Which lineup satisfies every constraint?")
    return prompt,values,values[0]


def tool_case(rng,i):
    obj=rng.choice(("warehouse roster","building calendar","delivery register","meeting schedule"))
    name=LABELS[i%len(LABELS)]
    tasks=(
        "Read the current owner of the entry called {name}, without editing it.",
        "Preview the owner change for {name} and leave the stored entry alone.",
        "A supervisor approved the owner change on {name}. Apply it to the stored entry.",
        "Compare the two stored versions of {name}, showing the differences without editing.",
    )
    choices=["read_entry","preview_change","apply_approved_change","compare_stored_versions"]
    target=i%4
    prompt=(f"In a simulation of a {obj}, the available actions are read_entry (read live fields), preview_change "
            "(show a proposed edit without saving), apply_approved_change (save a previously approved edit), "
            "and compare_stored_versions (read differences between two saved versions). "
            f"Request: {tasks[target].format(name=name)} Which action directly satisfies the request?")
    return prompt,choices,choices[target]


GENERATORS={"math":math_case,"code_comprehension":code_case,"error_detection":validation_case,
            "answerability":eligibility_case,"instruction_following":instructions_case,
            "extraction":extraction_case,"logic":logic_case,"tool_selection":tool_case}


def generate():
    rng=random.Random(SEED)
    rows=[]
    for category,make in GENERATORS.items():
        for i in range(PER_CATEGORY):
            question,choices,answer=make(rng,i)
            options=list(map(str,choices))
            assert len(set(options))==4 and str(answer) in options
            rng.shuffle(options)
            rows.append(dict(id=f"audit-{category}-{i+1:02d}",category=category,family=f"audit-{category}",
                             split="audit",difficulty="not_assigned",question=question,choices=options,
                             correct_index=options.index(str(answer))))
    rng.shuffle(rows)
    assert len(rows)==len({q["question"] for q in rows})==len({q["id"] for q in rows})==128
    other={q["question"] for q in read(REVISED)}|{q["question"] for q in bench.QUESTIONS}
    assert not other.intersection(q["question"] for q in rows)
    assert Counter(q["category"] for q in rows)==dict.fromkeys(GENERATORS,PER_CATEGORY)
    return rows


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","verify"))
    args=p.parse_args()
    rows=generate()
    if args.action=="prepare":
        INPUT.mkdir(exist_ok=False)
        with DATA.open("x") as out:
            out.writelines(json.dumps(q)+"\n" for q in rows)
        with (INPUT/"manifest.json").open("x") as out:
            json.dump(dict(rows=len(rows),seed=SEED,protocol_sha256=hashlib.sha256(PUBLIC_PROTOCOL.read_bytes()).hexdigest(),
                           dataset_sha256=hashlib.sha256(DATA.read_bytes()).hexdigest(),
                           generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()),out,indent=2)
    else:
        assert rows==read(DATA)
    print(f"Verified {len(rows)} novel cases across {len(GENERATORS)} audit categories.")

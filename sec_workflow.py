"""Validate the frozen route on newly authored questions from issuer reports."""
import argparse
import json
import random
import re
import time
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

import bench
import deadline_live as live
import report_workflow
from deadline_upstreams import PinnedOpener, read

INPUT = bench.ROOT / "results/sec-workflow-input-v01"
DATA = INPUT / "questions.jsonl"
REPORTS = INPUT / "reports.json"
RUN = bench.ROOT / "results/jev-sec-workflow-v01"
ENDPOINT = report_workflow.ENDPOINT
SEED = 663120
PERCENT = Decimal(".01")
PROMPTS = {
    "revenue_change": "What is current-quarter revenue minus prior-quarter revenue? Give USD millions.",
    "operating_income_change": "What is current-quarter operating income minus prior-quarter operating income? Give USD millions.",
    "net_income_change": "What is current-quarter net income minus prior-quarter net income? Give USD millions.",
    "operating_margin": "What is current-quarter operating income as a percentage of current-quarter revenue?",
    "operating_margin_change": "Subtract the prior-quarter operating margin from the current-quarter operating margin. Give percentage points.",
    "combined_net_margin": "Add net income across the two quarters and divide that sum by total revenue across the two quarters. Give a percentage.",
    "incremental_margin": "Divide the year-over-year change in operating income by the year-over-year change in revenue. Give a percentage.",
    "net_income_growth": "What is the percentage change in net income from the prior-year quarter to the current quarter?",
}
FIELDS = {"revenue":"Revenue","operating":"Operating income","net":"Net income"}


def reference(report):
    r1,r0=report["revenue"]
    o1,o0=report["operating"]
    n1,n0=report["net"]
    return {
        "revenue_change":Fraction(r1-r0),
        "operating_income_change":Fraction(o1-o0),
        "net_income_change":Fraction(n1-n0),
        "operating_margin":100*Fraction(o1,r1),
        "operating_margin_change":100*(Fraction(o1,r1)-Fraction(o0,r0)),
        "combined_net_margin":100*Fraction(n1+n0,r1+r0),
        "incremental_margin":100*Fraction(o1-o0,r1-r0),
        "net_income_growth":100*(Fraction(n1,n0)-1),
    }


def display(value, family):
    unit=Decimal(1) if family in ("revenue_change","operating_income_change","net_income_change") else PERCENT
    if isinstance(value,Fraction):
        value=Decimal(value.numerator)/Decimal(value.denominator)
    result=value.quantize(unit,rounding=ROUND_HALF_UP)
    return format(result,"f")


def calculate(row):
    """Parse the normalized excerpt and compute the supplied metric."""
    text=row["question"].partition("\n\nQuestion: ")[0]
    numbers={}
    for key,label in FIELDS.items():
        if row["layout"]=="table":
            pattern=rf"^{label} \| ([\d,]+) \| ([\d,]+)$"
        else:
            pattern=rf"^{label} was ([\d,]+) this quarter and ([\d,]+) in the prior-year quarter\.$"
        current,prior=re.search(pattern,text,flags=re.MULTILINE).groups()
        numbers[key]=tuple(Decimal(n.replace(",","")) for n in (current,prior))
    r1,r0=numbers["revenue"]
    o1,o0=numbers["operating"]
    n1,n0=numbers["net"]
    rates={
        "revenue_change":lambda:r1-r0,
        "operating_income_change":lambda:o1-o0,
        "net_income_change":lambda:n1-n0,
        "operating_margin":lambda:(o1*100)/r1,
        "operating_margin_change":lambda:100*(o1*r0-o0*r1)/(r0*r1),
        "combined_net_margin":lambda:100*(n1+n0)/(r1+r0),
        "incremental_margin":lambda:100*(o1-o0)/(r1-r0),
        "net_income_growth":lambda:100*(n1-n0)/n0,
    }
    return display(rates[row["family"]](),row["family"])


def prepare():
    reports=json.loads(REPORTS.read_text())
    answers={r["id"]:{metric:display(value,metric) for metric,value in reference(r).items()} for r in reports}
    rng=random.Random(SEED)
    rows=[]
    for i,r in enumerate(reports):
        for j,(family,question) in enumerate(PROMPTS.items()):
            layout="table" if (i+j)%2 else "prose"
            items=list(FIELDS.items())
            rng.shuffle(items)
            title=(f"{r['name']} GAAP quarterly results. Current period: {r['period']}. "
                   f"Prior-year comparison: {r['prior_period']}. Amounts are in USD millions.")
            if layout=="table":
                details="Metric | Current | Prior-year comparison\n"+"\n".join(
                    f"{label} | {r[key][0]:,} | {r[key][1]:,}" for key,label in items)
            else:
                details="\n".join(f"{label} was {r[key][0]:,} this quarter and {r[key][1]:,} in the prior-year quarter."
                                  for key,label in items)
            if r.get("note"):
                details+="\n"+r["note"]
            rule=" For a ratio, round only the final answer to two decimal places."
            correct=answers[r["id"]][family]
            alternatives={other[family] for name,other in answers.items() if name!=r["id"]}-{correct}
            choices=[correct,*rng.sample(sorted(alternatives),3)]
            rng.shuffle(choices)
            rows.append(dict(id=f"{r['id']}-{family}",category="math",family=family,layout=layout,
                             question=f"{title}\n{details}\n\nQuestion: {question}{rule}",
                             choices=choices,correct_index=choices.index(correct),source=r["source"]))
    rng.shuffle(rows)
    assert len(rows)==len({r["id"] for r in rows})==len({r["question"] for r in rows})==64
    for r in rows:
        assert calculate(r)==r["choices"][r["correct_index"]]
        assert len(set(map(Decimal,r["choices"])))==4
    return rows


def calculator_baseline(rows,output):
    with (output/"calculator.jsonl").open("x") as out:
        for q in rows:
            start=time.perf_counter()
            choice=calculate(q)
            elapsed=time.perf_counter()-start
            row=dict(id=q["id"],answer=choice,correct=choice==q["choices"][q["correct_index"]],
                     latency_s=elapsed)
            out.write(json.dumps(row)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","run"))
    parser.add_argument("--confirm-paid",action="store_true")
    args=parser.parse_args()
    rows=prepare()
    print(f"Verified {len(rows)} newly authored questions against independent arithmetic.",flush=True)
    if args.action=="prepare":
        with DATA.open("x") as out:
            out.writelines(json.dumps(r)+"\n" for r in rows)
    else:
        if not args.confirm_paid:
            parser.error("--confirm-paid is required for inference")
        assert read(DATA)==rows
        live.run(rows,dataset=DATA,output=RUN,opener=PinnedOpener(ENDPOINT),endpoint=ENDPOINT)
        calculator_baseline(rows,RUN)
        if not read(RUN/"events.jsonl")[-1]["stop"]:
            report_workflow.complete_standalone(rows,dataset=DATA,output=RUN)
            report_workflow.options_only(rows,dataset=DATA,output=RUN)

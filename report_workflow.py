"""Run a four-option TAT-QA report-arithmetic adaptation through the frozen route."""
import argparse
import ast
import hashlib
import http.client
import json
import operator
import os
import random
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from pathlib import Path
from collections import defaultdict

import bench
import deadline_live as live
import jev_only as jev
import pilot
from deadline_upstreams import PinnedOpener, read

INPUT = bench.ROOT / "results/tatqa-input-v01"
SOURCE = INPUT / "tatqa_dataset_test_gold.json"
SOURCE_SHA = "c4d08418359c1d76468dec420ee748a37f48c06b63cb8ec2766f19d5d314b597"
SOURCE_COMMIT = "870accc41953dcde885aabeb963d94aabdc0fbc3"
DATA = INPUT / "questions.jsonl"
RUN = bench.ROOT / "results/jev-report-workflow-v01"
CONTROL_DATA = INPUT / "questions-controlled.jsonl"
CONTROL_RUN = bench.ROOT / "results/jev-report-workflow-controlled-v01"
ENDPOINT = "baseten/fp4/us"
SEED = 40126
PER_STRATUM = 12
MAX_BYTES = 12_000
MATH = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul, ast.Div:operator.truediv}


def evaluate(node):
    if isinstance(node,ast.Constant) and type(node.value) in (float,int):
        return Fraction(str(node.value)), 0
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
        value,count=evaluate(node.operand)
        return (-value if isinstance(node.op,ast.USub) else value), count
    if isinstance(node,ast.BinOp) and type(node.op) in MATH:
        a,n_a=evaluate(node.left)
        b,n_b=evaluate(node.right)
        return MATH[type(node.op)](a,b), n_a+n_b+1
    raise ValueError("unsupported arithmetic expression")


def exact_gold(question):
    gold=question["answer"]
    expression=question.get("derivation","").strip().replace(",","").replace("−","-")
    if type(gold) not in (int,Decimal) or not re.fullmatch(r"[0-9 .()+*/-]{1,200}",expression):
        return None
    gold=Decimal(gold).normalize()
    if not gold.is_finite() or gold.adjusted()>12 or gold.as_tuple().exponent<-6:
        return None
    try:
        result,operations=evaluate(ast.parse(expression,mode="eval").body)
        with localcontext() as ctx:
            ctx.prec=50
            unrounded=Decimal(result.numerator)/Decimal(result.denominator)
            unit=Decimal(1).scaleb(min(0,gold.as_tuple().exponent))
            rounded=unrounded.quantize(unit,rounding=ROUND_HALF_UP)
    except (ValueError,SyntaxError,ArithmeticError,RecursionError):
        return None
    return (gold,operations) if operations>0 and rounded==gold else None


def context_text(context):
    table="\n".join("\t".join(str(cell) for cell in line) for line in context["table"]["table"])
    paragraphs="\n\n".join(p["text"] for p in sorted(context["paragraphs"],key=lambda p:p["order"]))
    return f"Financial report excerpt\n\nTable:\n{table}\n\nAccompanying text:\n{paragraphs}"


def prepare(*, controlled=False):
    source=SOURCE.read_bytes()
    assert hashlib.sha256(source).hexdigest()==SOURCE_SHA
    contexts=json.loads(source,parse_float=Decimal)
    rng=random.Random(SEED+controlled)
    buckets={(basis,steps):[] for basis in ("table","table-text") for steps in ("single","multiple")}
    original_ids={q["id"] for q in read(DATA)} if controlled else set()
    used_contexts={doc["table"]["uid"] for doc in contexts
                   if any(q["uid"] in original_ids for q in doc["questions"])}
    distractors=defaultdict(list)
    unique_text=set()
    for context in contexts:
        text=context_text(context)
        for q in context["questions"]:
            if q["answer_type"]!="arithmetic" or q["answer_from"] not in ("table","table-text"):
                continue
            checked=exact_gold(q)
            if checked is None or q["scale"] not in ("","percent","million","thousand"):
                continue
            gold,operations=checked
            scale=q["scale"]
            if controlled and not gold:
                continue
            unit={"":"", "percent":" Answer choices are in percent.",
                  "million":" Answer choices are in millions.",
                  "thousand":" Answer choices are in thousands."}[scale]
            prompt=f"{text}\n\nQuestion: {q['question']}{unit}"
            if len(prompt.encode())>MAX_BYTES or prompt in unique_text:
                continue
            unique_text.add(prompt)
            stratum=(q["answer_from"],"single" if operations==1 else "multiple")
            buckets[stratum].append((context["table"]["uid"],q["uid"],prompt,gold,scale,operations))
            if controlled:
                distractors[scale,gold.is_signed(),gold.adjusted()].append((context["table"]["uid"],gold))
    for bucket in buckets.values():
        rng.shuffle(bucket)

    rows=[]
    seen_tables=used_contexts.copy()
    for stratum in buckets:
        count=0
        for table,qid,prompt,gold,scale,operations in buckets[stratum]:
            if table in seen_tables:
                continue
            unit=Decimal(1).scaleb(min(0,gold.as_tuple().exponent))
            if controlled:
                pool={value.quantize(unit,rounding=ROUND_HALF_UP)
                      for context,value in distractors[scale,gold.is_signed(),gold.adjusted()]
                      if context!=table}
                pool.discard(gold)
                if len(pool)<3:
                    continue
                wrong=rng.sample(sorted(pool),3)
            else:
                step=max(unit,(abs(gold)*Decimal(".08")).quantize(unit,rounding=ROUND_HALF_UP))
                wrong=[gold+step*i for i in rng.sample([-3,-2,-1,1,2,3],3)]
            options=[format(x,"f") for x in [gold,*wrong]]
            assert len(set(Decimal(x) for x in options))==4
            answer=options[0]
            rng.shuffle(options)
            rows.append(dict(id=qid,category="math",family="/".join(stratum),question=prompt,
                             choices=options,correct_index=options.index(answer),scale=scale,
                             operations=operations))
            seen_tables.add(table)
            count+=1
            if count==PER_STRATUM:
                break
        if count!=PER_STRATUM:
            raise RuntimeError(f"Insufficient independently checked contexts for {stratum}")
    rng.shuffle(rows)
    assert len(rows)==len({r["id"] for r in rows})==len(seen_tables-used_contexts)==4*PER_STRATUM
    return rows


def complete_standalone(rows, *, dataset, output):
    events=read(output/"events.jsonl")
    finish=events[-1]
    assert finish["event"]=="finish" and finish["stop"] is None and finish["completed"]==len(rows)
    reached={e["id"] for e in events if e["event"]=="backup_result"}
    first=events[0]
    assert first["dataset_sha256"]==hashlib.sha256(dataset.read_bytes()).hexdigest()
    assert first["pinned_endpoint"]==ENDPOINT
    secret=bench.key("openrouter")
    redaction=json.dumps(secret)[1:-1]
    opener=PinnedOpener(ENDPOINT)
    with (output/"standalone.jsonl").open("x") as out:
        def record(event,**fields):
            line=json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
            out.write(line.replace(redaction,"[REDACTED]")+"\n")
            out.flush()
            os.fsync(out.fileno())

        count=0
        stop=None
        record("start",reused=len(reached),ids=[q["id"] for q in rows if q["id"] not in reached],
               endpoint=ENDPOINT,dataset_sha256=first["dataset_sha256"],
               runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        for q in rows:
            if q["id"] in reached:
                continue
            record("attempt",id=q["id"])
            result=pilot.attempt(opener,first["model"],q,secret)
            record("result",id=q["id"],**result)
            count+=1
            if result["status"] in live.SYSTEMIC:
                stop=result["error"]
                break
        record("finish",calls=count,stop=stop)
        print(f"Standalone GPT-OSS: {count} new calls and {len(reached)} reused.",flush=True)


def options_only(rows, *, dataset, output):
    secret=Path(os.environ["JEV_KEY_FILE"]).read_text().strip()
    redaction=json.dumps(secret)[1:-1]
    conn=http.client.HTTPSConnection(jev.HOST,timeout=jev.TIMEOUT)
    with (output/"options-only.jsonl").open("x") as out:
        def record(event,**fields):
            line=json.dumps({"event":event,"time_utc":jev.timestamp(),**fields})
            out.write(line.replace(redaction,"[REDACTED]")+"\n")
            out.flush()
            os.fsync(out.fileno())

        count=0
        stop=None
        record("start",ids=[q["id"] for q in rows],dataset_sha256=hashlib.sha256(dataset.read_bytes()).hexdigest(),
               prompt="Choose one numeric option.")
        try:
            for q in rows:
                record("attempt",id=q["id"])
                result=jev.attempt(conn,{**q,"question":"Choose one numeric option."},secret)
                record("result",id=q["id"],**result)
                count+=1
                if result["http_status"] in live.SYSTEMIC:
                    stop=result["error"]
                    break
        finally:
            conn.close()
        record("finish",calls=count,stop=stop)
        print(f"Options-only Jev control: {count} calls.",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","run"))
    p.add_argument("--confirm-paid",action="store_true")
    p.add_argument("--controlled",action="store_true")
    args=p.parse_args()
    dataset,output=(CONTROL_DATA,CONTROL_RUN) if args.controlled else (DATA,RUN)
    questions=prepare(controlled=args.controlled)
    if args.action=="prepare":
        with dataset.open("x") as out:
            out.writelines(json.dumps(q)+"\n" for q in questions)
        print(f"Prepared {len(questions)} verified choices across four strata.",flush=True)
    else:
        if not args.confirm_paid:
            p.error("--confirm-paid is required for inference")
        assert read(dataset)==questions
        live.run(questions,dataset=dataset,output=output,opener=PinnedOpener(ENDPOINT),endpoint=ENDPOINT)
        if not read(output/"events.jsonl")[-1]["stop"]:
            complete_standalone(questions,dataset=dataset,output=output)
            if args.controlled:
                options_only(questions,dataset=dataset,output=output)

"""Build the 1,000-item, ten-category benchmark from frozen sources and rules."""
import argparse
import hashlib
import itertools
import json
import random
import re
from collections import Counter
from pathlib import Path

from bench import ROOT, QUESTIONS

INPUT = ROOT / "results/v02-input"
DATA = ROOT / "data/questions-v02.jsonl"
MANIFEST = INPUT / "manifest.json"
SEED = 730214
CATEGORIES = (
    "knowledge", "math", "logic", "classification", "extraction", "instruction_following",
    "tool_selection", "code_comprehension", "error_detection", "answerability",
)
DIFFICULTY = ("easy",)*2 + ("moderate",)*3 + ("hard",)*3 + ("expert",)*2
SOURCES = {
    "world-bank-countries.json": "c9acf3932785191a649cbc04c3056af4cf64a236e5c3b49d49be25ddb0440bce",
    "pubchem-elements.json": "6abc1932a117fccc4c61bf9cdbcf96a0355beac82cddba82bd436e6ce4aee72a",
}
COLORS = ("amber","blue","coral","green","indigo","ivory","jade","lilac","ochre","violet","silver","teal")
ARTIFACTS = ("invoice","calendar","estimate","receipt","quote","ledger","schedule","handoff","roster","summary")
PLACES = ("library","studio","annex","depot","office","workshop","bakery","clinic","gallery","lab")


def source(name):
    data=(INPUT/name).read_bytes()
    assert hashlib.sha256(data).hexdigest()==SOURCES[name]
    return json.loads(data)


def choice_case(question, options, matches):
    choices=list(dict.fromkeys(map(str,options)))
    assert len(choices)==4, (question,choices)
    correct=[value for value in choices if matches(value)]
    assert len(correct)==1, (question,choices,correct)
    return question,choices,correct[0]


def known_case(question, answer, alternatives, rng):
    answer=str(answer)
    wrong=sorted(set(map(str,alternatives))-{answer})
    return choice_case(question,[answer,*rng.sample(wrong,3)],lambda option:option==answer)


def numerical_case(question, answer, alternatives, rng):
    # Distractors come from alternative calculations or irregular perturbations.
    span=max(6,min(90,abs(answer)//4+3))
    noise=rng.sample(range(-span,span+1),5)
    return known_case(question,answer,[*alternatives,*[answer+x for x in noise]],rng)


def knowledge_cases(rng):
    old_capitals={re.fullmatch(r"What is the capital of (.+)\?",q["question"])[1]
                  for q in QUESTIONS if re.fullmatch(r"What is the capital of (.+)\?",q["question"])}
    countries=[c for c in source("world-bank-countries.json")[1]
               if c["name"] not in old_capitals and c["capitalCity"] and c["region"]["value"]!="Aggregates"]
    capitals=Counter(c["capitalCity"] for c in countries)
    countries=[c for c in countries if capitals[c["capitalCity"]]==1]
    rng.shuffle(countries)
    table=source("pubchem-elements.json")["Table"]
    es=[dict(zip(table["Columns"]["Column"],r["Cell"])) for r in table["Row"]]
    by_number={int(e["AtomicNumber"]):e for e in es}
    assert len(by_number)==118
    region_pool={c["region"]["value"] for c in countries}
    weights=[e for e in es if re.fullmatch(r"\d+\.\d+",e["AtomicWeight"])]
    configuration_pool=[e for e in es if e["ElectronConfiguration"]]
    group_pool={e["GroupBlock"] for e in es if e["GroupBlock"]}
    for f in range(10):
        elements=rng.sample(es[:42] if f<5 else es[36:104],10)
        for i,e in enumerate(elements):
            c=countries[(f*10+i)%len(countries)]
            name,symbol,n=e["Name"],e["Symbol"],int(e["AtomicNumber"])
            if f==0:
                case=known_case(f"For the economy listed as {c['name']}, which capital city is recorded in the World Bank country data?",
                                c["capitalCity"],capitals,rng)
            elif f==1:
                case=known_case(f"Which element has the chemical symbol {symbol}?",
                                name,[a["Name"] for a in es[:50]],rng)
            elif f==2:
                case=known_case(f"The World Bank lists {c['capitalCity']} as the capital city of which economy?",
                                c["name"],[a["name"] for a in countries],rng)
            elif f==3:
                case=known_case(f"What is the atomic number of {name}?",n,
                                [m for m in range(max(1,n-8),min(119,n+9))],rng)
            elif f==4:
                case=known_case(f"Which symbol belongs to the element with atomic number {n}?",
                                symbol,[a["Symbol"] for a in es[max(0,n-7):n+6]],rng)
            elif f==5:
                case=known_case(f"In the World Bank country data, which geographic region contains {c['name']}?",
                                c["region"]["value"],region_pool,rng)
            elif f==6:
                case=known_case(f"How does PubChem classify {name} in its periodic table Group/Block field?",
                                e["GroupBlock"],group_pool,rng)
            elif f==7:
                w=weights[i+26]
                case=known_case(f"Which element has the atomic weight listed as {w['AtomicWeight']} in the PubChem periodic table?",
                                w["Name"],[a["Name"] for a in weights[i+20:i+37]],rng)
            elif f==8:
                v=configuration_pool[i+47]
                case=known_case(f"Which element is listed with electron configuration {v['ElectronConfiguration']} in the PubChem periodic table?",
                                v["Name"],[a["Name"] for a in configuration_pool[i+43:i+52]],rng)
            else:
                other=by_number[n-1]
                case=known_case(f"Which element is immediately before {name} in atomic-number order?",
                                other["Name"],[a["Name"] for a in es[n-5:n+3] if a is not e],rng)
            yield f,i,case


def math_cases(rng):
    for f in range(10):
        for i in range(10):
            a,b,c=37+17*i+rng.randrange(10),6+rng.randrange(13),3+rng.randrange(13)
            if f==0:
                prompt=f"A school buys {a} boxes of chalk with {b} sticks in each box, then gives away {c} sticks. How many remain?"
                answer=a*b-c
                distract=[a*b+c,a*(b-c),(a-c)*b]
                assert answer+c==sum([b]*a)
            elif f==1:
                prompt=f"A van has {a} parcels. After delivering {b} and collecting {c}, how many parcels are in the van?"
                answer=a-b+c
                distract=[a-c+b,a+b+c,a-b-c]
                assert answer+b==a+c
            elif f==2:
                multiplier=i+2
                total=(b+c)*multiplier
                prompt=f"A class has {total} students, all in one of two clubs. The ratio of drama to chess members is {b}:{c}. How many belong to drama?"
                answer=b*multiplier
                distract=[c*multiplier,total-b,total-c]
                assert [x for x in range(total+1) if c*x==b*(total-x)]==[answer]
            elif f==3:
                total=a*b+c
                prompt=f"A reading starts at {c} and increases by a fixed amount in each of {b} intervals, ending at {total}. How much was added per interval?"
                answer=a
                distract=[total//b,a+c,a+b]
                assert sum([answer]*b)+c==total
            elif f==4:
                total=(a//10+10)*b
                prompt=f"A bus travels {total} miles in {b} hours at a constant speed. At that speed, how many miles does it travel in {c} hours?"
                answer=(total//b)*c
                distract=[total+c,total//c,total//b]
                assert answer*b==total*c
            elif f==5:
                price=a*100
                effect=(b+3)*(c+2)
                prompt=f"A price of {price} dollars is raised by {b+3}%, then the raised price is reduced by {c+2}%. What is the net change in cents?"
                answer=100*a*(b-c+1)-a*effect
                distract=[100*a*(b-c+1),-100*a*(b-c+1),a*effect]
                assert answer+price*100==a*(100+b+3)*(100-c-2)
            elif f==6:
                n=(a*b)+c
                divisor=b+c
                prompt=f"What is the greatest nonnegative multiple of {divisor} that is strictly less than {n}?"
                answer=((n-1)//divisor)*divisor
                distract=[answer-divisor,answer+divisor,n//b*b]
                assert answer%divisor==0 and answer<n<=answer+divisor
            elif f==7:
                width=b+c
                balances=[a,a+width,a+2*width]
                prompt=f"Group sizes are {b}, {c}, and {width}. Their respective means are {balances[0]}, {balances[1]}, and {balances[2]}. What is the overall mean rounded to the nearest integer, with halves rounded up?"
                num=sum(n*v for n,v in zip((b,c,width),balances))
                den=2*width
                answer=(2*num+den)//(2*den)
                distract=[sum(balances)//3,num//den,(num+c)//den]
                assert (2*answer-1)*den<=2*num<(2*answer+1)*den
            elif f==8:
                d,e=5,7
                n=a+b*c
                low=n-3-i
                prompt=f"An integer lies between {low} and {low+34}, inclusive. Dividing by 5 leaves remainder {n%d}. Dividing by 7 leaves remainder {n%e}. What is the integer?"
                answer=n
                distract=[n-d,n+e,n+2]
                assert [x for x in range(low,low+35) if x%d==n%d and x%e==n%e]==[answer]
            else:
                small,large=4+b,19+c
                n=a*small+(i+2)*large
                fits=[x+(n-x*large)//small for x in range(n//large+1) if (n-x*large)%small==0]
                prompt=f"Fill containers of capacities {small} and {large} exactly, with no partially filled container. What is the smallest number of containers that can hold {n} items in total?"
                answer=min(fits)
                distract=[a+i+2,n//large,(n+small-1)//small]
                assert any(x+y==answer and x*large+y*small==n
                           for x in range(n//large+1) for y in [max(0,answer-x)])
            yield f,i,numerical_case(prompt,answer,distract,rng)


def logic_cases(rng):
    for f in range(10):
        for i in range(10):
            names=rng.sample(COLORS,5)
            a,b,c,d,e=names
            if f in (0,2,5,8):
                ordered=[b,d,e,a,c]
                if f==0:
                    rules=[(b,d,False),(d,e,False),(e,a,False),(a,c,False)]
                    pos=i%2
                elif f==2:
                    rules=[(b,d,True),(d,e,False),(e,a,False),(a,c,False)]
                    pos=i%5
                elif f==5:
                    rules=[(b,d,True),(d,e,False),(e,a,True),(a,c,False)]
                    pos=(2*i)%5
                else:
                    rules=[(a,c,True),(b,d,False),(d,e,True),(e,a,False)]
                    pos=(3*i)%5
                clue="; ".join(f"{x} is {'immediately ' if adjacent else ''}before {y}" for x,y,adjacent in rules)
                outputs={perm[pos] for perm in itertools.permutations(names)
                         if all((perm.index(y)-perm.index(x)==1 if adjacent else perm.index(y)>perm.index(x))
                                for x,y,adjacent in rules)}
                answer=ordered[pos]
                assert outputs=={answer}
                case=known_case(f"Place jobs {', '.join(names)} in one line. {clue}. Which job is at position {pos+1} when counted from the front?",
                                answer,names,rng)
            elif f in (1,3,6,9):
                edges=[(a,b),(a,c),(b,d),(c,e),(d,e)]
                rng.shuffle(edges)
                goals={1:(b,1),3:(d,2),6:(e,2),9:(e,3)}
                goal,steps=goals[f]
                text=", ".join(f"{x} to {y}" for x,y in edges)
                if f==9:
                    edges=[(x,y) for x,y in edges if (x,y)!=(c,e)]
                    prompt=f"The only directed links are {text}. The link from {c} to {e} is closed. How many moves are in the shortest open route from {a} to {goal}?"
                else:
                    prompt=f"The only directed links are {text}. How many moves are in the shortest route from {a} to {goal}?"
                reached={a}
                for n in range(1,steps+1):
                    reached={y for x,y in edges if x in reached}
                    assert (goal in reached)==(n==steps)
                case=choice_case(prompt,range(1,5),lambda option:int(option)==steps)
            else:
                pin=i%2==0
                state="on" if pin else "off"
                if f==4:
                    rule=f"{a} and {b} have opposite states. {b} and {c} have the same state. {c} is {state}."
                    candidates=[(not pin,pin,pin)]
                    checks=lambda x,y,z:x!=y and y==z and z==pin
                else:
                    rule=f"{a} is {state}. {b} is on exactly when {a} is off. {c} is on exactly when both {a} and {b} are off."
                    candidates=[(pin,not pin,False)]
                    checks=lambda x,y,z:x==pin and y!=x and z==(not x and not y)
                assert [p for p in itertools.product((False,True),repeat=3) if checks(*p)]==candidates
                case=choice_case(f"Three switches are named {a}, {b}, and {c}. {rule} How many are on?",
                                 range(4),lambda option:int(option)==sum(candidates[0]))
            yield f,i,case


CLASS = (
    ("Duplicate charge","same payment captured twice",("annual renewal","locker fee","conference pass","monthly plan","training registration")),
    ("Identity verification","a signed-in user must prove ownership before changing identity details",("email address","recovery phone","legal name","billing contact","account owner")),
    ("Permission grant","an already verified user needs access to an existing resource",("shared calendar","vendor ledger","team roster","project plan","archive")),
    ("Connectivity outage","multiple devices lose access to the same network service",("wireless network","print server","internal directory","branch connection","shared resolver")),
    ("Hardware repair","a single device has a physically damaged component",("charger socket","hinge","screen panel","trackpad","power switch")),
    ("Application defect","an existing app has a repeatable software failure",("CSV export","print dialog","calendar sync","label preview","formula editor")),
    ("Backup recovery","a previous stored version must be retrieved",("weekly schedule","signed quote","annual report","template library","archived roster")),
    ("Standard provisioning","an approved new resource must be created",("team workspace","visitor account","shared mailbox","conference room calendar","label printer")),
    ("Tax correction","a single charge was captured once but tax was calculated incorrectly",("service invoice","class registration","courier shipment","subscription renewal","equipment purchase")),
    ("Security review","activity appears to come from an unauthorized actor",("login approval","account export","recovery request","workspace invitation","routing change")),
)


def classification_cases(rng):
    symptoms=(
        "The {obj} shows two completed captures under the same order. The amount and tax on each capture are correct.",
        "The requester can sign in normally and wants to change the {obj}, but the change is blocked until ownership is confirmed.",
        "The requester already proved their identity. They can sign in, and ask for permission to open the existing {obj}.",
        "The {obj} is unreachable from three devices at once. Those devices reach their own local applications normally.",
        "The {obj} on one device has a visible physical break. Other devices are working normally.",
        "The existing app consistently crashes when the user opens {obj}. It reproduces on a second working machine.",
        "The requester asks to restore an older saved copy of the {obj} from a retained snapshot.",
        "An authorized manager approved creating a new {obj}. No existing resource needs repair or recovery.",
        "The {obj} was charged once and its pre-tax price is right. The charged tax differs from the tax approved for the order.",
        "The owner denies initiating the unexpected {obj}. The event is recorded under the owner's account.",
    )
    taxonomy="; ".join(f"{label}: {rule}" for label,rule,_ in CLASS)
    for f,(label,_,objects) in enumerate(CLASS):
        for i in range(10):
            obj=objects[i%5]
            context=("This request came in after routine maintenance; classify only its stated symptom. "
                     if i>=5 else "")
            ticket=symptoms[f].format(obj=obj)
            prompt=f"Use this help-desk taxonomy: {taxonomy}. {context}Ticket from the {PLACES[i]}: {ticket} Which queue owns it?"
            yield f,i,known_case(prompt,label,[r[0] for r in CLASS],rng)


def extraction_cases(rng):
    fields=("invoice","purchase order","tracking reference","supplier code","due date","tax","balance",
            "return reference","batch code","document total")
    prefixes=("INV","PO","TRK","SUP","DATE","TAX","BAL","RET","BATCH","TOTAL")
    for f,field in enumerate(fields):
        for i in range(10):
            sites=rng.sample(PLACES,4)
            first=1700+100*f+6*i
            records=[]
            for j,site in enumerate(sites):
                values={key:(f"{prefix}-{first+j*2+rng.randrange(10)}") for key,prefix in zip(fields,prefixes)}
                values.update({"due date":f"2027-{(f%8)+1:02d}-{i*2+j+1:02d}",
                               "tax":f"${11+f*11+i+j:.2f}","balance":f"${320+i*9+j*17:.2f}",
                               "document total":f"${480+f*9+i*11+j*13:.2f}"})
                records.append((site,values))
            if len({r[1][field] for r in records})!=4:
                for j,(_,values) in enumerate(records):
                    values[field]=f"{prefixes[f]}-{first+10*j}"
            target=records[(i+f)%4]
            rendered=[]
            for site,values in records:
                selected=list(fields if f>=5 else (field,fields[(f+1)%10],fields[(f+2)%10]))
                rng.shuffle(selected)
                rendered.append(f"Location {site}; "+ "; ".join(f"{name}={values[name]}" for name in selected))
            if f>=8:
                lookup=fields[(f+3)%10]
                key=f"the record whose {lookup} is {target[1][lookup]}"
            else:
                key=f"the record for the {target[0]}"
            prompt=f"Here are four records. {' | '.join(rendered)}. What is the {field} in {key}? Copy the value exactly."
            values=[v[field] for _,v in records]
            yield f,i,choice_case(prompt,values,lambda option:option==target[1][field])


def instruction_cases(rng):
    instructions=(
        "Return the label with the largest score.",
        "Return the label with the smallest quantity.",
        "Discard paused records. From the rest, return the label with the highest score.",
        "Discard active records. From the rest, return the label with the lowest quantity.",
        "Keep only records with quantity at least the stated cutoff. Return the lowest-score label among those.",
        "Sort by score from highest to lowest, take the first three, then return the one with the lowest quantity.",
        "Keep active records, compute score plus quantity, then return the label with the largest result. Break ties alphabetically.",
        "Choose the lowest-score active record. If its quantity is below the cutoff, instead return the highest-score paused record.",
        "Keep only records with quantity at least the cutoff. Sort those by quantity from largest to smallest, take the first two, then return the one whose label is alphabetically earlier.",
        "Take the two highest scores. Among those, return the record with the lowest quantity unless both are paused. If both are paused, return the highest-score active record.",
    )
    for f,rule in enumerate(instructions):
        for i in range(10):
            labels=rng.sample(COLORS,4)
            scores=rng.sample(range(11,99),4)
            amounts=rng.sample(range(1,40),4)
            states=["active","active","paused","paused"]
            rng.shuffle(states)
            rows=list(zip(labels,scores,amounts,states))
            cutoff=sorted(amounts)[1]
            by_score=sorted(rows,key=lambda r:r[1])
            by_qty=sorted(rows,key=lambda r:r[2])
            active=[r for r in by_score if r[3]=="active"]
            paused=[r for r in by_score if r[3]=="paused"]
            eligible=[r for r in rows if r[2]>=cutoff]
            top=by_score[-2:]
            chosen=(
                by_score[-1],by_qty[0],active[-1],min(paused,key=lambda r:r[2]),
                min(eligible,key=lambda r:r[1]),min(by_score[-3:],key=lambda r:r[2]),
                min(active,key=lambda r:(-r[1]-r[2],r[0])),
                paused[-1] if active[0][2]<cutoff else active[0],
                min([r for r in by_qty if r[2]>=cutoff][-2:],key=lambda r:r[0]),
                active[-1] if all(r[3]=="paused" for r in top) else min(top,key=lambda r:r[2]),
            )[f]
            text="; ".join(f"{label}: score {score}, quantity {qty}, {state}" for label,score,qty,state in rows)
            cutoff_text=f" The cutoff is {cutoff}." if f in (4,7,8) else ""
            prompt=f"Records: {text}.{cutoff_text} Apply this rule exactly: {rule}"
            yield f,i,choice_case(prompt,labels,lambda option:option==chosen[0])


TOOLS = (
    ("inspect_item","read a named item's current fields without changing it",
     "Read the current owner and status of the existing {obj}; leave the item alone."),
    ("list_matches","find existing items by a filter, including their identifiers",
     "Find the existing {obj} entries whose state is archived and return their identifiers."),
    ("preview_edit","show the fields an edit would change without saving",
     "Show what would change if the due date on the {obj} moved to Friday; the change has no approval yet."),
    ("create_item","save a new item once authorization is already recorded",
     "Approval for a new {obj} is recorded. Create the item because it does not exist."),
    ("validate_draft","check a draft against required fields without saving or creating it",
     "Check the draft {obj} for missing mandatory fields. The requester has not asked to store it."),
    ("apply_edit","save an approved edit to an existing item",
     "The approver signed off on changing the named {obj} owner's field. Save that approved edit."),
    ("audit_history","read who applied earlier changes and when they occurred",
     "Identify who changed the owner of the {obj} yesterday and what time they did it."),
    ("restore_revision","replace a current item's fields with those from an authorized earlier revision",
     "An authorized request says to roll the current {obj} back to last Friday's saved revision."),
    ("get_job_status","read whether a previously submitted background job completed",
     "A background export of the {obj} has already been submitted. Determine whether that job completed."),
    ("compare_revisions","show differences between two already stored revisions without replacing either",
     "Identify which fields differed between the two published {obj} revisions and keep both revisions saved."),
)


def tool_cases(rng):
    catalog="; ".join(f"{tool}: {description}" for tool,description,_ in TOOLS)
    labels=[t[0] for t in TOOLS]
    for f,(answer,_,task) in enumerate(TOOLS):
        for i,obj in enumerate(ARTIFACTS):
            prompt=(f"In a mock records app, tool capabilities are: {catalog}. "
                    f"Request: {task.format(obj=obj)} Which one tool directly satisfies the request?")
            yield f,i,known_case(prompt,answer,labels,rng)


def code_cases(rng):
    snippets=(
        "sum(data[1:])",
        "len(data[::2])",
        "sum(x for x in data if x % 2 == 0)",
        "len(set(data)) + data.count(data[0])",
        "sorted(data)[-2] - min(data)",
        "sum(x*i for i,x in enumerate(data) if i % 2 == 1)",
        "sum(y - x for x,y in zip(data,data[1:]) if y < x)",
        "sum(data[-3:][::-1][i] * (i+1) for i in range(3))",
        "sum(i for i,x in enumerate(data) if x in data[:i])",
        "sum((max(data[:i+1])-x) for i,x in enumerate(data))",
    )
    for f,code in enumerate(snippets):
        for i in range(10):
            data=[rng.randrange(3,23) for _ in range(5+i%3)]
            manual=(
                sum(data)-data[0], (len(data)+1)//2,
                sum(x for x in data if not x&1),
                len(dict.fromkeys(data))+sum(x==data[0] for x in data),
                sorted(data,reverse=True)[1]-sorted(data)[0],
                sum(data[k]*k for k in range(1,len(data),2)),
                -sum(max(0,data[k]-data[k+1]) for k in range(len(data)-1)),
                data[-1]+2*data[-2]+3*data[-3],
                sum(i for i,v in enumerate(data) if data.index(v)<i),
                sum(max(data[:j])-data[j-1] for j in range(1,len(data)+1)),
            )[f]
            # The expression is selected exclusively from the fixed local snippet table above.
            check=eval(code,{"__builtins__":{},"data":data,"sum":sum,"len":len,"set":set,
                             "sorted":sorted,"min":min,"max":max,"enumerate":enumerate,"zip":zip,"range":range})
            assert type(check) is int and check==manual
            prompt=f"In Python 3, `data = {data}`. What integer does this expression return? `{code}`"
            yield f,i,numerical_case(prompt,manual,[sum(data),min(data),max(data),len(data)],rng)


ERROR_RULES=(
    ("units","unit price","line amount","Line amount must equal units times unit price.",lambda a,b:a*b),
    ("opened tickets","closed tickets","remaining tickets","Remaining tickets must equal opened tickets minus closed tickets.",lambda a,b:a-b),
    ("base amount","shipping","grand total","Grand total must equal base amount plus shipping.",lambda a,b:a+b),
    ("first reading","second reading","difference","Difference must equal the absolute difference between the two readings.",lambda a,b:abs(a-b)),
    ("total items","pack size","left over","Left over must equal the remainder after dividing total items by pack size.",lambda a,b:a%b),
    ("start counter","end counter","count covered","Count covered includes both endpoints and must equal end counter minus start counter plus one.",lambda a,b:b-a+1),
    ("old quota","extra allowance","revised quota","Revised quota must equal the smaller of 100 and old quota plus extra allowance.",lambda a,b:min(100,a+b)),
    ("gross payment","refund","service points","Service points must equal the integer part of (gross payment minus refund) divided by 5.",lambda a,b:(a-b)//5),
    ("blocks configured","minutes per block","chargeable minutes","Chargeable minutes must equal blocks configured times minutes per block minus the first 15 minutes, with a minimum of zero.",lambda a,b:max(0,a*b-15)),
    ("first bin","second bin","packing code","Packing code must equal the sum of the two bins if the sum is even, or the sum plus 3 if it is odd.",lambda a,b:a+b+3*((a+b)%2)),
)


def error_cases(rng):
    for f,(x,y,z,rule,calc) in enumerate(ERROR_RULES):
        for i in range(10):
            labels=rng.sample(COLORS,4)
            bad=rng.randrange(4)
            rows=[]
            for j,label in enumerate(labels):
                a=16+3*i+rng.randrange(9)
                b=3+rng.randrange(12)
                if f==5:
                    b+=a
                printed=calc(a,b)
                if j==bad:
                    printed+=rng.choice((-2,-1,1,2))
                    if printed<0:
                        printed=calc(a,b)+1
                rows.append((label,a,b,printed))
            text="; ".join(f"{label}: {a}, {b}, {c}" for label,a,b,c in rows)
            prompt=f"Columns are {x}, {y}, {z}. Rule: {rule} Rows: {text}. Which row violates the rule?"
            violations={row for row,a,b,c in rows if calc(a,b)!=c}
            assert violations=={labels[bad]}
            yield f,i,choice_case(prompt,labels,violations.__contains__)


def answerability_cases(rng):
    choices=("A unique value is supported","The required value is missing","The supplied values conflict",
             "The rule excludes this record")
    fields=("lead time in days","room capacity","approved seat count","quantity shipped","number of keys issued",
            "total containers","reserved units","number of appointments","approved payment limit","hours of access")
    for f,field in enumerate(fields):
        for i in range(10):
            n=17+7*i+f
            current=COLORS[i]
            status=(i+3*f)%4
            if status==0:
                allowed=True
                values=[n,n]
                clue=f"Source one gives {n}; source two independently confirms {n}."
            elif status==1:
                allowed=True
                values=[]
                clue=f"Neither source gives this field. An unrelated record lists {n}."
            elif status==2:
                allowed=True
                values=[n,n+f+1]
                clue=f"Source one gives {n}; source two gives {n+f+1} for the same field and record."
            else:
                allowed=False
                values=[n,n]
                clue=f"Both sources give {n} for this record."
            state="approved" if allowed else "archived"
            if not allowed:
                expected=choices[3]
            elif not values:
                expected=choices[1]
            elif len(set(values))>1:
                expected=choices[2]
            else:
                expected=choices[0]
            assert expected==choices[status]
            prompt=(f"The {current} record is {state}. Determine whether its {field} can be reported. "
                    "Only approved records are in scope. Treat the two sources as equally authoritative and use only "
                    f"evidence about that record and field. {clue} Which assessment applies?")
            yield f,i,choice_case(prompt,choices,lambda option:option==expected)


GENERATORS=dict(zip(CATEGORIES,(
    knowledge_cases,math_cases,logic_cases,classification_cases,extraction_cases,instruction_cases,
    tool_cases,code_cases,error_cases,answerability_cases,
)))


def calibration_families(category_index):
    # Split on complete families. Rotate held-in families to cover all difficulty bands across categories.
    return {category_index,(category_index+5)%10}


def generate():
    rows=[]
    for k,category in enumerate(CATEGORIES):
        rng=random.Random(SEED+k*197)
        for f,i,(question,choices,answer) in GENERATORS[category](rng):
            rng.shuffle(choices)
            rows.append(dict(id=f"v02-{category}-{f*10+i+1:03d}",category=category,
                             family=f"{category}-{f+1:02d}",difficulty=DIFFICULTY[f],
                             split="calibration" if f in calibration_families(k) else "test",
                             question=question,choices=choices,correct_index=choices.index(answer)))
    random.Random(SEED).shuffle(rows)
    return rows


def verify(rows):
    assert len(rows)==len({q["id"] for q in rows})==len({q["question"] for q in rows})==1000
    assert not ({q["question"] for q in rows}&{q["question"] for q in QUESTIONS})
    assert all(len(set(q["choices"]))==4 and 0<=q["correct_index"]<4 for q in rows)
    assert Counter(q["category"] for q in rows)==dict.fromkeys(CATEGORIES,100)
    assert all(n==10 for n in Counter(q["family"] for q in rows).values())
    assert len({q["family"] for q in rows})==100
    assert not ({q["family"] for q in rows if q["split"]=="test"}&
                {q["family"] for q in rows if q["split"]=="calibration"})
    for category in CATEGORIES:
        group=[q for q in rows if q["category"]==category]
        assert Counter(q["difficulty"] for q in group)=={"easy":20,"moderate":30,"hard":30,"expert":20}
        assert Counter(q["split"] for q in group)=={"calibration":20,"test":80}


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","verify"))
    args=p.parse_args()
    rows=generate()
    verify(rows)
    if args.action=="prepare":
        with DATA.open("x") as out:
            out.writelines(json.dumps(q,ensure_ascii=False)+"\n" for q in rows)
        with MANIFEST.open("x") as out:
            json.dump({"dataset_sha256":digest(DATA),"generator_sha256":digest(Path(__file__)),
                       "sources":SOURCES,"seed":SEED,"categories":CATEGORIES},out,indent=2)
            out.write("\n")
    else:
        assert rows==[json.loads(line) for line in DATA.read_text().splitlines()]
        assert json.loads(MANIFEST.read_text())["dataset_sha256"]==digest(DATA)
    print(f"Verified {len(rows)} unique items, ten categories, 100 families, and a family-disjoint 200/800 split.")

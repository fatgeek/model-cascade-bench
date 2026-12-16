"""Check the aggregate package offline with standard Python, no API credentials."""
import csv
import hashlib
import json
import math
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parent


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(name):
    return hashlib.sha256((ROOT/name).read_bytes()).hexdigest()


def read_table(name):
    with (ROOT/name).open(newline='',encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


def verify():
    metrics = json.loads((ROOT/'metrics.json').read_text())
    follow = metrics['confirmation']
    lock = json.loads((ROOT/'confirmation-lock.json').read_text())
    frozen = json.loads((ROOT/'frozen-policies.json').read_text())
    for file, expected in [('confirmation.md',lock['protocol_sha256']),
                           ('protocol.md',metrics['protocol_sha256']),
                           ('frozen-policies.json',metrics['frozen_policy_sha256']),
                           ('confirmation-lock.json',follow['frozen_policy_sha256'])]:
        check(digest(file)==expected, 'Digest mismatch for '+file)
    check(follow['dataset_sha256']==lock['dataset_sha256'], 'Confirmation digest mismatch')
    for file,count in [('standalone.csv',6),('ordered-pairs.csv',30),('calibration.csv',186),
                       ('confirmation.csv',63),('format-sensitivity.csv',30)]:
        rows = read_table(file)
        check(len(rows)==count,file)
        for row in rows:
            check(int(row['correct'])/int(row['n'])==float(row['accuracy']),file+' accuracy')
            check(int(row['unknown_cost_rows'])==0,file+' missing cost')
    grid = read_table('calibration.csv')
    singles = [s for s in grid if not s['backup']]
    check(len(singles)==6 and {s['primary'] for s in singles}==set(metrics['calibration']),
          'Calibration model list')
    for row in singles:
        score = metrics['calibration'][row['primary']]
        check(int(row['n'])==score['n']==frozen['calibration_n']
              and int(row['correct'])==score['correct']
              and math.isclose(float(row['cost_usd']),score['usd']), 'Standalone calibration mismatch')
    leader = min(singles,key=lambda s:(-int(s['correct']),float(s['cost_usd']),s['primary']))
    baseline_id = leader['primary']
    check(all(data['calibration_baseline']==baseline_id for data in (metrics,frozen,lock)),
          'Calibration baseline mismatch')
    floor = float(leader['accuracy'])-.01
    check(math.isclose(floor,frozen['accuracy_floor']), 'Calibration floor')
    def price(row):
        return (float(row['cost_usd']),float(row['p95_ms']),-int(row['correct']),row['primary'],row['backup'])
    def accuracy(row):
        return (-int(row['correct']),*price(row))
    def qualifies(row):
        return float(row['accuracy'])+1e-12>=floor
    eligible = []
    for pair in metrics['ordered_pairs']:
        p = pair['policy']
        options = [s for s in grid if (s['primary'],s['backup'])==(p['primary'],p['backup'])]
        good = list(filter(qualifies,options))
        winner = min(good,key=price) if good else min(options,key=accuracy)
        check(len(options)==6 and winner['cutoff']==str(p['cutoff'] or 'invalid-only'), 'Cutoff mismatch')
        if good:
            eligible.append(winner)
    base = metrics['standalone'][baseline_id]
    for key, rank in [('cheapest',price),('highest_accuracy',accuracy)]:
        winner = min(eligible,key=rank)
        final = metrics['finalists'][key]
        policy = final['policy']
        check(policy==frozen['candidates'][key]['policy']==lock['candidates'][key]['policy'],key)
        check((winner['primary'],winner['backup'],winner['cutoff'])==
              (policy['primary'],policy['backup'],str(policy['cutoff'] or 'invalid-only')),key)
        blocks = metrics['family_blocks'][key]
        check(sum(x for group in blocks for x,n in group)==final['test']['correct']-base['correct'],key)
        rng = random.Random(metrics['bootstrap_seed'])
        draws = []
        for _ in range(metrics['bootstrap_draws']):
            sample = [b for group in blocks for b in rng.choices(group,k=len(group))]
            draws.append(100*sum(x for x,n in sample)/sum(n for x,n in sample))
        draws.sort()
        ci = [draws[math.ceil(len(draws)*q)-1] for q in (.025,.975)]
        check(ci==final['paired_accuracy_delta_ci_pp'],key+' interval')
    for key,score in follow['scores'].items():
        for field in ('n','correct','backup_calls','fixes','regressions','usd'):
            check(math.isclose(sum(s[key][field] for s in follow['by_category'].values()),score[field]),key)
    for title,route,baseline in [('Held out',metrics['finalists']['cheapest']['test'],base),
                                  ('Confirmation',follow['scores']['cheapest'],follow['scores'][baseline_id])]:
        savings = 100*(1-route['usd']/baseline['usd'])
        print(title, route['correct'], 'vs',baseline['correct'],'of',route['n'],f'with {savings:.2f}% savings')
    print('Aggregate checks passed.')


if __name__=='__main__':
    verify()

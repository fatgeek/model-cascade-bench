"""Rebuild the aggregate-only six-model RC4 from private journals. No API calls."""
import argparse
import csv
import itertools
import json
import math
import shutil
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import confirmation as c
from release_chart import draw_chart
import release_audit as audit
import release_format as fmt
import release_four_model as exports
import release_replay as r
import v02_repair

root = r.bench.ROOT
acq = r.acquisition
names = {**exports.MODELS, 'or-gemini':'Gemini Flash Lite', 'or-qwen':'Qwen4 35B'}
routes = {'cheapest':'Jev → Haiku below 0.70', 'alternative':'Jev → Haiku below 0.80',
          'highest_accuracy':'Haiku → Jev on invalid reply'}
policies = {k:r.Policy(**v) for k,v in c.POLICIES.items()}
source = root/'release-rc4'


def table(path, rows):
    with path.open('x', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def flat(name, score, **metadata):
    return dict(**metadata, name=name,
                **{k:score[k] for k in ('n','correct','accuracy','valid','backup_calls','fixes','regressions')},
                cost_usd=score['usd'], **score['latency'], unknown_cost_rows=score['cost_states'].get('unknown',0))


def timing(matrix, ids):
    result = {}
    for name, model in matrix.items():
        # Exclude every reused row from the retry-inclusive subpopulation.
        subset = [model[i] for i in ids if model[i]['source']=='matrix']
        if subset:
            result[name] = dict(n=len(subset), final_attempt=r.latency(x['latency_s'] for x in subset),
                                including_retries=r.latency(x['retry_inclusive_s'] for x in subset))
    return result


def confirmation():
    c.verify()
    run = audit.CONFIRM_RUN
    lock = source/'confirmation-lock.json'
    manifest = json.loads((run/'manifest.json').read_text())
    if (lock.read_bytes() != (c.INPUT/'manifest.json').read_bytes()
            or manifest['frozen_policy_sha256'] != r.digest(lock)
            or manifest['dataset_sha256'] != r.digest(c.DATA)
            or manifest['models'] != ['jev','or-gptoss','or-haiku']):
        raise ValueError('Confirmation input mismatch')
    rows = c.generate()
    keys = {q['id']:q['correct_index'] for q in rows}
    matrix, charges = {}, {}
    for name in [*manifest['models'],'jev-options-only']:
        journal = r.read(run/f'{name}.jsonl')
        model = {e['id']:e for e in journal if e['event']=='result'}
        if (journal[-1]['event']!='finish' or journal[-1].get('stopped')
                or journal[-1]['completed']!=len(keys) or model.keys()!=keys.keys()
                or sum(e['event']=='result' for e in journal)!=len(keys)
                or any(x['correct']!=(x['choice']==keys[i]) for i,x in model.items())):
            raise ValueError('Bad confirmation journal')
        if name.startswith('or-'):
            attempts = [e for e in journal if e['event']=='attempt_result']
            if (journal[0]['endpoint']!=acq.SPECS[name][0]
                    or any(x['provider']!=acq.SPECS[name][1] for x in model.values() if x['status']==200)
                    or len(attempts)!=sum(e['event']=='attempt' for e in journal)):
                raise ValueError('Check confirmation transport')
            for qid in keys:
                history = [e for e in attempts if e['id']==qid]
                if not 1<=len(history)<=acq.ATTEMPT_LIMIT or any(e['status']!=429 for e in history[:-1]):
                    raise ValueError('Illegal retry')
            charges[name] = dict(attempts=len(attempts), rejected=sum(e['status']==429 for e in attempts),
                                 reported_usd=math.fsum(e['reported_cost_usd'] for e in attempts
                                                       if e['reported_cost_usd'] is not None))
        else:
            if {e['model'] for e in model.values()}!={'jev-1.14.0'}:
                raise ValueError('Jev revision mismatch')
            charges[name] = dict(attempts=len(model), estimated_usd=math.fsum(x['estimate_usd'] for x in model.values()))
        matrix[name] = model
    matrix = r.final_attempts(matrix)
    control = matrix.pop('jev-options-only')
    parsed, found = fmt.recover(run, matrix, rows)
    outcomes = {k:r.replay(p,matrix,keys) for k,p in policies.items()}
    def scores(items):
        return {k:r.score(v) for k,v in items.items()}
    singles = {k:r.standalone(v,keys) for k,v in matrix.items()}
    all_results = {**singles, **outcomes, 'choices_only':r.standalone(control,keys)}
    categories = {}
    for cat in audit.data.GENERATORS:
        subset = [q['id'] for q in rows if q['category']==cat]
        categories[cat] = scores({k:{i:v[i] for i in subset} for k,v in all_results.items()})
    return dict(dataset_sha256=manifest['dataset_sha256'], frozen_policy_sha256=r.digest(lock),
                scores=scores(all_results), by_category=categories, acquisition=charges,
                timing=timing(matrix,keys), format_sensitivity=fmt.format_scores(matrix,parsed,found,keys,policies))


def build(out):
    if not __debug__:
        raise RuntimeError('Rebuild requires Python without optimization')
    out.mkdir()
    for filename in ('README.md','methods.md','confirmation-lock.json','verify.py'):
        shutil.copy(source/filename,out)
    shutil.copy(c.PLAN,out)
    shutil.copy(acq.PROTOCOL,out)
    rows = r.read(acq.REVISED)
    if v02_repair.revamp(r.read(root/'data/questions-v02.jsonl'))[0]!=rows:
        raise ValueError('Revised corpus does not match repairs')
    acq.verify(rows)
    recorded, _, _ = r.load_matrix(rows)
    matrix = r.corrected_matrix(rows,recorded)
    cal = [q['id'] for q in rows if q['split']=='calibration']
    test = [q['id'] for q in rows if q['split']=='test']
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)/'replay'
        r.analyze(work)
        summary = json.loads((work/'summary.json').read_text())
        shutil.copy(work/'frozen-policies.json',out)
    original = json.loads((exports.SOURCE/'metrics.json').read_text())
    if any(entry['policy']!=original['finalists'][k]['policy'] or entry['policy']!=c.POLICIES[k]
           for k,entry in summary['finalists'].items()):
        raise ValueError('Frozen policies changed')
    # The only changed choices must be the two earlier, billed format failures.
    changed = [i for i in test if recorded['or-gptoss'][i]['choice']!=matrix['or-gptoss'][i]['choice']]
    historical = {}
    for run in ('v02-flagged-baseten','v02-backup-recovery'):
        for e in r.read(root/'results'/run/'events.jsonl'):
            if e['event']=='result' and e['id'] in changed and e['status']==200:
                historical[e['id']] = e
    if set(changed)!={'v02-math-086','v02-error_detection-051'} or historical.keys()!=set(changed):
        raise ValueError('Unexpected comparator corrections')
    fixed, parsed = fmt.recover(acq.RUN,matrix,rows,historical={'or-gptoss':historical})
    sens = fmt.format_scores(matrix,fixed,parsed,test,policies)
    sens['strict_cascades'] = {k:r.score(r.replay(v,matrix,test)) for k,v in policies.items()}
    lead, floor, _, _, finalists = r.select(fixed,cal)
    sens['exploratory_calibration'] = dict(baseline=lead, floor=floor,
                                            cheapest=asdict(finalists['cheapest'][0]))
    summary.update(format_sensitivity=sens, confirmation=confirmation(),
                   timing_new_calls=timing(matrix,test), bootstrap_seed=r.SEED,
                   correction=dict(original_gptoss=original['standalone']['or-gptoss'],
                       replaced_answers=len(changed),
                       excluded_replacement_usd=math.fsum(recorded['or-gptoss'][i]['cost_usd'] for i in changed),
                       restored_completion_usd=math.fsum(matrix['or-gptoss'][i]['cost_usd'] for i in changed),
                       scored_gptoss_sources=Counter(matrix['or-gptoss'][i]['source'] for i in test)))
    qmap = {q['id']:q for q in rows}
    baseline = r.standalone(matrix['or-gptoss'],test)
    summary['family_blocks'] = {k:r.family_blocks(r.replay(policies[k],matrix,test),baseline,qmap,test)
                                for k in summary['finalists']}
    summary['acquisition_transport'] = summary.pop('transport')
    summary['controls'] = dict(random=summary.pop('random_matched'),eager=summary.pop('eager'))
    # Keep earlier audit totals for the correction record, separate from confirmation.
    summary["historical_audit"] = {
        "standalone": original["audit"]["standalone"],
        "finalists": {k:v["audit"] for k,v in original["audit"]["finalists"].items()},
        "schema": original["format_sensitivity"]["schema"]["standalone"],
        "timing_basis": "original r3",
    }
    summary['frozen_policy_sha256'] = r.digest(out/'frozen-policies.json')
    exports.write_json(out/'metrics.json',summary)
    table(out/'standalone.csv',[flat(names[k],s) for k,s in summary['standalone'].items()])
    paired = []
    for row in summary['ordered_pairs']:
        p = row['policy']
        cutoff = p['cutoff'] or 'invalid-only'
        paired.append(flat(names[p['primary']]+' → '+names[p['backup']],row['test'],
                           primary=names[p['primary']],backup=names[p['backup']],cutoff=cutoff))
    table(out/'ordered-pairs.csv',paired)
    grid = [flat(names[k],s,primary=k,backup='',cutoff='') for k,s in summary['calibration'].items()]
    for a,b in itertools.permutations(matrix,2):
        for t in r.THRESHOLDS:
            score = r.score(r.replay(r.Policy(a,b,t),matrix,cal))
            grid.append(flat(names[a]+' → '+names[b],score,primary=a,backup=b,cutoff=t or 'invalid-only'))
    table(out/'calibration.csv',grid)
    labels = {**names, **routes, 'choices_only':'Jev choices only'}
    follow = summary['confirmation']
    table(out/'confirmation.csv',[flat(labels[k],v,category=cat)
          for cat,items in {'all':follow['scores'],**follow['by_category']}.items() for k,v in items.items()])
    table(out/'format-sensitivity.csv',[flat(labels[k],v,scope=scope,parser=mode)
          for scope,scores in [('held-out',sens),('confirmation',follow['format_sensitivity'])]
          for mode,items in [('strict',{**scores['strict_standalone'], **(sens['strict_cascades']
                 if scope=='held-out' else {k:follow['scores'][k] for k in policies})}),
                 ('embedded',{**scores['parsed_standalone'],**scores['parsed_cascades']})]
          for k,v in items.items()])
    draw_chart(out/'tradeoffs.png', summary)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    build(parser.parse_args().output)

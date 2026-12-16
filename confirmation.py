"""Generate and check the RC4 confirmation set without touching historical inputs."""
import itertools
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import bench
import release_audit_data as old
from deadline_upstreams import read
from v02_dataset import digest

SEED = 20261216
INPUT = bench.ROOT / 'results/confirmation-input-rc4'
DATA = INPUT / 'questions.jsonl'
PLAN = bench.ROOT / 'confirmation.md'
POLICIES = {
    'cheapest': dict(primary='jev', backup='or-haiku', cutoff=.70),
    'alternative': dict(primary='jev', backup='or-haiku', cutoff=.80),
    'highest_accuracy': dict(primary='or-haiku', backup='jev', cutoff=None),
}


def logic_blocks(rng):
    for _ in range(4):
        names = rng.sample(old.LABELS, 4)
        # Swap two independent pairs. The first two comparisons each leave two options.
        orders = [left + right for left in itertools.permutations(names[:2])
                  for right in itertools.permutations(names[2:])]
        rng.shuffle(orders)
        options = [' / '.join(order) for order in orders]
        targets = orders.copy()
        rng.shuffle(targets)
        for wanted in targets:
            a, b, c, d = wanted
            clues = [f'{b} comes after {a}', f'{c} comes before {d}',
                     f'{b} is immediately before {c}']
            rng.shuffle(clues)
            prompt = ('Use each of ' + ', '.join(names) + ' once in a line. '
                      + '. '.join(clues) + '. Which lineup satisfies all three rules?')
            possible = [o for o in itertools.permutations(names)
                        if o.index(b) > o.index(a) and o.index(c) < o.index(d)
                        and o.index(b) + 1 == o.index(c)]
            if possible != [wanted]:
                raise ValueError('ambiguous logic key')
            yield prompt, options, ' / '.join(wanted)


def check_logic(rows):
    blocks = defaultdict(list)
    for row in rows:
        if row['category'] == 'logic':
            blocks[tuple(row['choices'])].append(row['correct_index'])
    if len(blocks) != 4 or any(sorted(keys) != list(range(4)) for keys in blocks.values()):
        raise ValueError('unbalanced options-only control')


def generate():
    rng = random.Random(SEED)
    seen = {q['question'] for q in [*read(old.DATA), *read(old.REVISED), *bench.QUESTIONS]}
    rows = []
    for category, make in old.GENERATORS.items():
        blocks = logic_blocks(rng)
        for i in range(16):
            if category == 'logic':
                question, choices, answer = next(blocks)
            else:
                for _ in range(100):
                    question, values, answer = make(rng, i)
                    if question not in seen:
                        break
                choices = list(map(str, values))
                rng.shuffle(choices)
            if question in seen or len(set(choices)) != 4:
                raise ValueError('duplicate prompt or options')
            seen.add(question)
            rows.append(dict(id=f'rc4-{category}-{i+1:02d}', category=category,
                             family=f'rc4-{category}', split='confirmation', question=question,
                             choices=choices, correct_index=choices.index(str(answer))))
    rng.shuffle(rows)
    check_logic(rows)
    if Counter(r['category'] for r in rows) != dict.fromkeys(old.GENERATORS, 16):
        raise ValueError('unexpected confirmation distribution')
    return rows


def manifest():
    return dict(dataset_sha256=digest(DATA), protocol_sha256=digest(PLAN),
                generator_sha256=digest(Path(__file__)), seed=SEED, rows=128,
                calibration_baseline='or-gptoss',
                candidates={k: dict(policy=v) for k,v in POLICIES.items()})


def verify():
    if read(DATA) != generate() or json.loads((INPUT/'manifest.json').read_text()) != manifest():
        raise ValueError('confirmation lock mismatch')


if __name__ == '__main__':
    rows = generate()
    INPUT.mkdir(exist_ok=False)
    DATA.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (INPUT/'manifest.json').write_text(json.dumps(manifest(), indent=2)+'\n')
    verify()
    print('Locked', len(rows), 'items', digest(DATA))

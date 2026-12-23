"""Offline synthetic review under delayed feedback and missing measurements."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np

from modules.ml_engine import _simulation
from scripts.missing_review import COLUMN, WINDOW, allocate, sources_now, visible_scores
from scripts.quality_lab import DAYS, DELAYS, K, ROOT, admitted, check_lock, digest, encoded, fit, model_hash, score
from scripts.quality_metrics import rank_ids
from scripts.validate_grades import _quota

SEEDS = tuple(range(300, 310))
RATES = (5, 20, 40)
N_AUDIT = 2
N_TOP = K - N_AUDIT


def blinded(learner, x, mask, median):
    data = x.copy()
    data[mask, COLUMN] = np.nan
    return visible_scores(learner, data, mask, median)


def split_sample(order, rng):
    """Retain eight, then draw two uniformly from the remaining positions."""
    order = np.asarray(order)
    if (order.ndim != 1 or order.dtype.kind not in 'iu' or len(order) < K or
            not np.array_equal(np.sort(order), np.arange(len(order)))):
        raise ValueError("Expected a permutation of positions.")
    head = order[:N_TOP]
    random = rng.choice(order[N_TOP:], size=N_AUDIT, replace=False)
    return np.concatenate((head, random))


def rotate(ids, order, reviewed):
    """Never use an outcome to decide which cases to rotate."""
    head = order[:N_TOP]
    rest = order[N_TOP:]
    fresh = [i for i in rest if int(ids[i]) not in reviewed][:N_AUDIT]
    fallback = [i for i in rest[:N_AUDIT] if i not in fresh]
    return np.asarray([*head, *fresh, *fallback][:K])


def pick(ids, scores, mask, rng):
    ranking = rank_ids(ids, scores, len(ids))
    return dict(median=ranking[:K], two=allocate(ids, scores, mask, 2),
                four=allocate(ids, scores, mask, 4), sample=split_sample(ranking, rng))


def repeated(ids, scores, masks):
    """Three views of the same originals. No training or labels in this function."""
    if len(scores) != 3 or len(masks) != 3:
        raise ValueError("Exactly three views are required.")
    seen = set()
    history = []
    for values, mask in zip(scores, masks):
        ranked = rank_ids(ids, values, len(ids))
        rotated = rotate(ids, ranked, seen)
        choices = dict(median=ranked[:K], two=allocate(ids, values, mask, 2), rotate=rotated)
        history.append({key: ids[pos].tolist() for key, pos in choices.items()})
        seen.update(history[-1]["rotate"])
    return history


def one_seed(seed):
    init, natural, _ = np.random.SeedSequence(seed).spawn(3)
    tx, ty = _quota(100, init)
    x, y = _simulation(WINDOW * len(DAYS), natural)
    days = np.repeat(DAYS, WINDOW)
    draws = np.random.default_rng([seed, 951]).random(len(x))
    extra = np.random.default_rng([seed, 291]).random((2, len(x))) < .20
    # Once an earlier outcome arrives its full measurement is assumed restored.
    # The same admitted prefix produces the same model, even across lags.
    fits, learners, windows = {}, {}, []
    for day in DAYS:
        ids = np.flatnonzero(days == day)
        current = x[ids]
        panels = {}
        for lag in DELAYS:
            ready = admitted(days, day, lag)
            n = int(ready.sum())
            if n not in learners:
                train = np.concatenate((tx, x[ready]))
                target = np.concatenate((ty, y[ready]))
                learner = fit(train, target, seed)
                middle = float(np.median(train[:, COLUMN]))
                learners[n] = (learner, middle)
                fits[str(n)] = dict(input=digest(train, target), model=model_hash(learner), median=middle)
            learner, middle = learners[n]
            whole = score(learner, current)[0]
            cases = {}
            for rate in RATES:
                mask = draws[ids] < rate / 100
                values = blinded(learner, current, mask, middle)
                picks = pick(ids, values, mask, np.random.default_rng([seed, day, 819]))
                cases[str(rate)] = dict(input=digest(mask, values),
                    selected={k: ids[v].tolist() for k, v in picks.items()})
                if (lag, rate) == (7, 20):
                    masks = [mask, *extra[:, ids]]
                    views = [values] + [blinded(learner, current, m, middle) for m in masks[1:]]
                    history = repeated(ids, views, masks)
                    hashes = [digest(m, v) for m, v in zip(masks, views)]
            panels[str(lag)] = dict(available=n, pending=int((days < day).sum()) - n,
                full=ids[rank_ids(ids, whole, K)].tolist(), full_scores=digest(whole), cases=cases)
        # Only the evaluation ledger sees current labels; all choices are now fixed.
        windows.append(dict(day=day, start=int(ids[0]), positives=ids[y[ids] == 2].tolist(),
                            masked={str(p): ids[draws[ids] < p / 100].tolist() for p in RATES},
                            panels=panels, rounds=history, round_inputs=hashes))
    return dict(seed=seed, evaluation=digest(x, y), fits=fits, windows=windows)


def sources():
    out = sources_now()
    for name in ('joint_review', 'joint_summary', 'review_controls'):
        path = 'scripts/' + name + '.py'
        out[path] = sha256((ROOT/path).read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    return out


def study():
    from scripts.joint_summary import summarize
    from scripts.review_controls import examples
    pin = sources()
    runs = []
    for seed in SEEDS:
        runs.append(one_seed(seed))
        print("Joint review", seed, flush=True)
    report = dict(schema='triguard.joint.v1', scope='synthetic_only', sources=pin, runs=runs,
                  versions={n: version(n) for n in ('numpy','scipy','pandas','scikit-learn',
                                                    'joblib','threadpoolctl','chardet')},
                  summary=summarize(runs), checks=examples())
    if pin != sources():
        raise ValueError('Sources changed during replay.')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--verify', type=Path)
    parser.add_argument('--check-web', action='store_true')
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Use a new output file.')
    prior = json.loads(args.verify.read_bytes()) if args.verify else None
    result = study()
    if args.verify:
        check_lock(result, prior)
        print('JOINT_REPLAY_PASS')
    if args.check_web:
        from scripts.joint_summary import web_bytes
        if (ROOT/'public-statistics/joint-data.js').read_bytes().replace(b'\r\n', b'\n') != web_bytes(result):
            raise ValueError('Public examples differ from this run.')
        print('JOINT_WEB_PASS')
    with args.out.open('xb') as f:
        f.write(encoded(result) + b'\n')


if __name__ == '__main__':
    main()

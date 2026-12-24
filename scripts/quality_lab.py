"""Offline synthetic quality experiments. No real records or serialized model loading."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys

import numpy as np
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import MinMaxScaler

from modules.ml_engine import _classifier, _simulation
from scripts.quality_metrics import (burden, change, combined, feedback_summary, paired_interval,
                                     rank_with_minimum, read_study, selection)
from scripts.replay_io import check_lock, encoded, publish, read_replay
from scripts.validate_grades import _quota

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "crossed.csv"
SEEDS = tuple(range(42, 52))
FRESH = tuple(range(400, 410))
SCHEMA = "triguard.synthetic.v2"
K = 10
DAYS = (0, 4, 8, 12, 16)
DELAYS = (2, 7, 14)
MASKED_DELAY = 7
MINIMUM = 2
SOURCES = ("modules/ml_engine.py", "modules/risk_engine.py", "modules/preprocess.py",
           "modules/upload_security.py", "scripts/validate_grades.py",
           "scripts/quality_metrics.py", "scripts/quality_lab.py", "scripts/replay_io.py",
           "examples/crossed.csv")


def digest(*arrays):
    h = sha256()
    for a in arrays:
        a = np.ascontiguousarray(a, dtype="<f8")
        h.update(encoded(a.shape))
        h.update(a.tobytes())
    return h.hexdigest()


def model_hash(model):
    """Fingerprint fitted prediction state, not an untrusted pickle."""
    scaler, forest = model.steps[0][1], model.steps[1][1]
    h = sha256(encoded(forest.get_params()))
    h.update(encoded(scaler.get_params()))
    h.update(digest(scaler.scale_, scaler.min_, forest.classes_).encode())
    for estimator in forest.estimators_:
        tree = estimator.tree_
        h.update(digest(tree.children_left, tree.children_right, tree.threshold, tree.feature,
                        tree.value, tree.missing_go_to_left).encode())
    return h.hexdigest()


def fit(x, y, seed):
    return make_pipeline(MinMaxScaler(), _classifier(seed)).fit(x, y)


def score(model, x):
    classes = model.classes_
    if 2 not in classes:
        raise ValueError("Cannot rank an untrained grade.")
    prob = model.predict_proba(x)
    return prob[:, np.flatnonzero(classes == 2)[0]], classes[prob.argmax(axis=1)] == 2


def admitted(days, now, delay):
    """Strict availability at start of day. No contemporaneous or pending labels."""
    days = np.asarray(days)
    if (days.ndim != 1 or days.dtype.kind not in "iu" or type(now) is not int
            or type(delay) is not int or delay < 0):
        raise ValueError("Use integer days and a nonnegative lag.")
    return np.array([int(day) + delay < now for day in days], dtype=bool)


def window(scores, truth, ids, k):
    selected = selection(ids, scores, truth, k)
    stats = burden(np.isin(ids, selected["ids"]), truth)
    return {"selected": selected, "counts": stats}


def checked_path(seed, initial, candidate, x, y, days, delay, *, mask=None, minimum=0):
    """One policy, one review history. Only returned outcomes from its own picks enter fit."""
    tx, ty = initial
    if mask is None:
        if minimum:
            raise ValueError("A minimum requires a missing mask.")
        mask = np.zeros(len(x), dtype=bool)
    else:
        if mask.shape != (len(x),) or mask.dtype.kind != "b":
            raise ValueError("Expected one missing flag per row.")
        # Receipt of an outcome never restores the missing feature, including at refit.
        x = x.copy()
        x[mask, 5] = np.median(tx[:, 5])
    reviewed, records = [], []
    for today in DAYS:
        ids = np.flatnonzero(days == today)
        past = np.asarray(sorted(reviewed), dtype=np.intp)
        ready = past[admitted(days[past], today, delay)]
        train = np.concatenate((tx, x[ready]))
        target = np.concatenate((ty, y[ready]))
        model = fit(train, target, seed) if ready.size else candidate
        values, _ = score(model, x[ids])
        pos = rank_with_minimum(ids, values, mask[ids], K, minimum)
        chosen = ids[pos]
        reviewed.extend(chosen.tolist())
        # Outcomes for this cohort are used only for retrospective evaluation.
        selected = dict(ids=chosen.tolist(), hits=chosen[y[chosen] == 2].tolist())
        records.append(dict(day=today, delay=delay, training_ids=ready.tolist(),
                            pending=int(past.size - ready.size), train=digest(train, target),
                            model=model_hash(model), inputs=digest(x[ids], mask[ids]),
                            output=digest(values), selected=selected,
                            masked_selected=chosen[mask[chosen]].tolist(),
                            counts=burden(np.isin(ids, chosen), y[ids] == 2)))
    return records


def feedback_windows(seed, initial, candidate, x, y, days, mask, *, masked_only):
    inputs = (seed, initial, candidate, x, y, days)
    paths = {} if masked_only else {
        f"delay_{lag}": checked_path(*inputs, lag) for lag in DELAYS}
    paths["median"] = checked_path(*inputs, MASKED_DELAY, mask=mask)
    paths["minimum_two"] = checked_path(*inputs, MASKED_DELAY, mask=mask, minimum=MINIMUM)
    return [dict(day=day, positives=np.flatnonzero((days == day) & (y == 2)).tolist(),
                 masked_ids=np.flatnonzero((days == day) & mask).tolist(),
                 masked_positives=np.flatnonzero((days == day) & mask & (y == 2)).tolist(),
                 checked={key: rows[i] for key, rows in paths.items()})
            for i, day in enumerate(DAYS)]


def one_seed(seed, *, masked_only=False):
    development, natural, _ = np.random.SeedSequence(seed).spawn(3)
    train_x, train_y = _quota(100, development)
    x, y = _simulation(10_000, natural)
    candidate = fit(train_x, train_y, seed)
    # A common mask and perturbation for all comparisons, independent of labels.
    rng = np.random.default_rng([seed, 951])
    absent = rng.random(len(x)) < .20
    days = np.repeat(DAYS, len(x) // len(DAYS))
    cohorts = feedback_windows(seed, (train_x, train_y), candidate, x, y, days, absent,
                               masked_only=masked_only)
    run = dict(seed=seed, quota_training=digest(train_x, train_y), evaluation=digest(x, y),
               quota_model=model_hash(candidate), windows=cohorts)
    if masked_only:
        return run

    original = _simulation(300, seed)
    truth = y == 2
    reference = fit(*original, seed)
    ref_pred = reference.predict(x)
    scores, flags = score(candidate, x)
    masked = x.copy()
    masked[absent, 5] = np.median(train_x[:, 5])
    noisy = np.clip(x + rng.uniform(-1, 1, x.shape), 0, 100)
    missing_scores, _ = score(candidate, masked)
    noisy_scores, _ = score(candidate, noisy)
    for cohort in cohorts:
        today = cohort["day"]
        ids = np.flatnonzero(days == today)
        actual = truth[ids]
        base = window(scores[ids], actual, ids, K)
        # Match the argmax workload independently inside each window. No outcomes set K.
        m = int(flags[ids].sum())
        matched = (window(scores[ids], actual, ids, m) if m else
                   {"counts": burden(flags[ids], actual), "selected": {
                       "ids": [], "hits": [], "low": 0, "high": 0, "tied": False}})
        alternatives = {"matched": matched, "argmax": burden(flags[ids], actual),
                        "k5": window(scores[ids], actual, ids, 5),
                        "k20": window(scores[ids], actual, ids, 20)}
        for label, other in (("missing", missing_scores), ("noise", noisy_scores)):
            alt = window(other[ids], actual, ids, K)
            alt["change"] = change(base["selected"], alt["selected"])
            alternatives[label] = alt
        # All panels score the same day. Completed historical measurements are intact.
        cache = {}
        for delay in DELAYS:
            ready = admitted(days, today, delay)
            n = int(ready.sum())
            if n not in cache:
                tx = np.concatenate((train_x, x[ready]))
                ty = np.concatenate((train_y, y[ready]))
                fitted = fit(tx, ty, seed) if n else candidate
                predicted, _ = score(fitted, x[ids])
                cache[n] = dict(model=model_hash(fitted), train=digest(tx, ty),
                                output=digest(predicted), **window(predicted, actual, ids, K))
            result = cache[n]
            alternatives["delay_" + str(delay)] = dict(
                result, available=n, pending=int((days < today).sum()) - n,
                change=change(base["selected"], result["selected"]))
        cohort.update(masked_rows=int(absent[ids].sum()), fixed=base,
                      argmax_ids=ids[flags[ids]].tolist(), **alternatives)
    run.update(reference=burden(ref_pred == 2, truth), candidate=burden(flags, truth),
               original_training=digest(*original), original_model=model_hash(reference),
               predictions=digest(ref_pred, scores, flags),
               perturbed=digest(masked, missing_scores, noisy, noisy_scores))
    return run


def summarize(runs):
    if len({r["seed"] for r in runs}) != len(runs):
        raise ValueError("Duplicate seed.")
    results = {key: combined([run[key] for run in runs]) for key in ("reference", "candidate")}
    for key in ("fixed", "matched", "k5", "k20", "missing", "noise", *["delay_" + str(d) for d in DELAYS]):
        records = [w[key] for r in runs for w in r["windows"]]
        total = combined([row["counts"] for row in records])
        total.update(boundary_ties=sum(r["selected"]["tied"] for r in records),
                     min_hits=sum(r["selected"]["low"] for r in records),
                     max_hits=sum(r["selected"]["high"] for r in records))
        if key in ("missing", "noise") or key.startswith("delay_"):
            total.update(retained=sum(r["change"]["retained"] for r in records),
                         gained=sum(len(r["change"]["gained"]) for r in records),
                         lost=sum(len(r["change"]["lost"]) for r in records))
        results[key] = total
    pairs = [(set(w["argmax_ids"]), set(w["matched"]["selected"]["ids"]))
             for r in runs for w in r["windows"]]
    results["matched"].update(retained=sum(len(a & b) for a, b in pairs),
                              different_windows=sum(a != b for a, b in pairs))
    results["checked"] = feedback_summary(runs)
    for name in ("tp", "fp"):
        left = {r["seed"]: r["candidate"][name] for r in runs}
        right = {r["seed"]: sum(w["fixed"]["counts"][name] for w in r["windows"])
                 for r in runs}
        results["paired_" + name] = paired_interval(left, right)
        results["paired_" + name]["seed_deltas"] = {str(k): right[k]-left[k] for k in left}
    return results


def sources_digest():
    return {p: sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in SOURCES}


def study(seeds=SEEDS, fresh=FRESH):
    sources = sources_digest()
    if len(set(seeds) | set(fresh)) != len(seeds) + len(fresh):
        raise ValueError("Expected disjoint, unique seeds.")
    runs = []
    for seed in seeds:
        runs.append(one_seed(seed))
        print("Completed synthetic seed", seed, flush=True)
    confirmation = []
    for seed in fresh:
        confirmation.append(one_seed(seed, masked_only=True))
        print("Completed masked feedback seed", seed, flush=True)
    versions = {n: version(n) for n in ("numpy", "scipy", "pandas", "scikit-learn",
                                       "joblib", "threadpoolctl", "chardet")}
    summary = summarize(runs)
    summary["fresh_checked"] = feedback_summary(confirmation)
    report = dict(schema=SCHEMA, scope="synthetic_only", k=K, days=list(DAYS),
                  masked_delay=MASKED_DELAY, minimum=MINIMUM, versions=versions, sources=sources,
                  runs=runs, fresh_runs=confirmation, summary=summary, gage=read_study(SAMPLE))
    if sources_digest() != sources:
        raise ValueError("Source changed during study.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New JSON path. Never overwritten.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--grr", type=Path, help="Only evaluate a balanced local measurement CSV.")
    mode.add_argument("--verify", type=Path, help="Repeat the full benchmark and match a prior JSON.")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Output file already exists.")
    prior = None
    if args.verify is not None:
        prior = read_replay(args.verify)
        if prior.get("schema") != SCHEMA:
            raise ValueError(f"REPLAY_MISMATCH: expected {SCHEMA}. Generate a new baseline.")
    if args.grr is not None:
        result = {"scope": "local_grr_only", "gage": read_study(args.grr)}
    else:
        result = study()
    summary = result["summary"] if "summary" in result else result["gage"]
    payload = publish(args.out, result, prior)
    print(platform.platform(), sys.version.split()[0], sha256(payload).hexdigest())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.verify is not None:
        print("EXACT_REPLAY_PASS")


if __name__ == "__main__":
    main()

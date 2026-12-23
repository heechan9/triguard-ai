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
from scripts.quality_metrics import (burden, change, combined, paired_interval, read_study,
                                     selection)
from scripts.validate_grades import _quota

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "crossed.csv"
SEEDS = tuple(range(42, 52))
K = 10
DAYS = (0, 4, 8, 12, 16)
DELAYS = (2, 7, 14)
SOURCES = ("modules/ml_engine.py", "modules/risk_engine.py", "modules/preprocess.py",
           "modules/upload_security.py", "scripts/validate_grades.py",
           "scripts/quality_metrics.py", "scripts/quality_lab.py", "examples/crossed.csv")


def encoded(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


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


def one_seed(seed):
    development, natural, _ = np.random.SeedSequence(seed).spawn(3)
    original = _simulation(300, seed)
    train_x, train_y = _quota(100, development)
    x, y = _simulation(10_000, natural)
    truth = y == 2
    reference = fit(*original, seed)
    candidate = fit(train_x, train_y, seed)
    ref_pred = reference.predict(x)
    scores, flags = score(candidate, x)
    # A common mask and perturbation for all comparisons, independent of labels.
    rng = np.random.default_rng([seed, 951])
    absent = rng.random(len(x)) < .20
    masked = x.copy()
    masked[absent, 5] = np.median(train_x[:, 5])
    noisy = np.clip(x + rng.uniform(-1, 1, x.shape), 0, 100)
    missing_scores, _ = score(candidate, masked)
    noisy_scores, _ = score(candidate, noisy)
    days = np.repeat(DAYS, len(x) // len(DAYS))
    cohorts = []
    for today in DAYS:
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
        cohorts.append(dict(day=today, masked_rows=int(absent[ids].sum()), fixed=base, **alternatives))
    return dict(seed=seed, reference=burden(ref_pred == 2, truth), candidate=burden(flags, truth),
                original_training=digest(*original), quota_training=digest(train_x, train_y),
                evaluation=digest(x, y), original_model=model_hash(reference),
                quota_model=model_hash(candidate), predictions=digest(ref_pred, scores, flags),
                perturbed=digest(masked, missing_scores, noisy, noisy_scores), windows=cohorts)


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


def study(seeds=SEEDS):
    sources = sources_digest()
    runs = []
    for seed in seeds:
        runs.append(one_seed(seed))
        print("Completed synthetic seed", seed, flush=True)
    versions = {n: version(n) for n in ("numpy", "scipy", "pandas", "scikit-learn",
                                       "joblib", "threadpoolctl", "chardet")}
    if sources_digest() != sources:
        raise ValueError("Source changed during study.")
    return dict(schema="triguard.synthetic.v1", scope="synthetic_only", k=K, days=list(DAYS),
                versions=versions, sources=sources, runs=runs, summary=summarize(runs),
                gage=read_study(SAMPLE))


def check_lock(current, previous):
    """Require the complete, fresh replay. No tolerance-based upgrade to an exact match."""
    if encoded(current) != encoded(previous):
        raise ValueError("REPLAY_MISMATCH: compare sources, packages, model, input and output hashes.")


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
        prior = json.loads(args.verify.read_text(encoding="utf-8"))
    if args.grr is not None:
        result = {"scope": "local_grr_only", "gage": read_study(args.grr)}
    else:
        result = study()
    with args.out.open("xb") as f:
        f.write(encoded(result) + b"\n")
    print(platform.platform(), sys.version.split()[0], sha256(encoded(result)).hexdigest())
    print(json.dumps(result.get("summary", result["gage"]), ensure_ascii=False, indent=2))
    if args.verify is not None:
        check_lock(result, prior)
        print("EXACT_REPLAY_PASS")


if __name__ == "__main__":
    main()

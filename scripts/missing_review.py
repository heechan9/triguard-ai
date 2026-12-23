"""Synthetic, fixed-workload review of missing measurements. No regional scoring."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np

from modules.ml_engine import _simulation
from scripts.quality_lab import (K, ROOT, SEEDS, check_lock, digest, encoded, fit,
                                 model_hash, score, sources_digest)
from scripts.quality_metrics import burden, change, combined, paired_interval, rank_ids
from scripts.validate_grades import _quota

FRESH = tuple(range(100, 120))
FOLLOWUP = tuple(range(200, 230))
RESERVE = 4
WINDOW = 2000
COLUMN = 5
POLICIES = ("complete", "median", "two", "reserve", "random_four", "adaptive")


def allocate(ids, scores, missing, seats):
    """Pick up to seats missing records, backfilling only if a stratum is too small."""
    ids, scores, missing = map(np.asarray, (ids, scores, missing))
    if missing.shape != ids.shape or missing.dtype.kind != "b":
        raise ValueError("Use one boolean mask per record.")
    if type(seats) is not int or not 0 <= seats <= K:
        raise ValueError("Invalid reserved review count.")
    order = rank_ids(ids, scores, len(ids))
    if len(order) < K:
        raise ValueError("Not enough records for fixed K.")
    unseen = order[missing[order]]
    seen = order[~missing[order]]
    n = min(len(unseen), max(seats, K-len(seen)))
    return np.concatenate((unseen[:n], seen[:K-n]))


def visible_scores(model, measured, missing, training_median):
    """Missing entries must already be redacted. A false mask must not hide NaNs."""
    measured, missing = np.asarray(measured), np.asarray(missing)
    if (measured.ndim != 2 or measured.shape[1] != 7 or missing.dtype.kind != "b"
            or missing.shape != (len(measured),) or not np.isfinite(training_median)
            or not np.array_equal(np.isnan(measured[:, COLUMN]), missing)):
        raise ValueError("Inconsistent mask, redacted values or training statistic.")
    clean = measured.copy()
    clean[missing, COLUMN] = training_median
    if not np.isfinite(clean).all():
        raise ValueError("Unexpected missing or infinite value.")
    return score(model, clean)[0]


def choose(ids, scores, missing, random_keys):
    # No labels, hidden measurements or complete-data scores enter these choices.
    if np.shape(random_keys) != np.shape(ids):
        raise ValueError("One control key per ID required.")
    adaptive = 2 if 10 * int(np.count_nonzero(missing)) < len(ids) else RESERVE
    return {"median": rank_ids(ids, scores, K),
            "two": allocate(ids, scores, missing, 2),
            "reserve": allocate(ids, scores, missing, RESERVE),
            "adaptive": allocate(ids, scores, missing, adaptive),
            "random_four": allocate(ids, np.where(missing, random_keys, scores), missing, RESERVE)}


def evaluate(ids, missing, truth, choices):
    records = {}
    for name, pos in choices.items():
        pos = np.asarray(pos)
        if (pos.shape != (K,) or pos.dtype.kind not in "iu" or
                (pos < 0).any() or (pos >= len(ids)).any()):
            raise ValueError("Invalid review positions.")
        selected = np.zeros(len(ids), dtype=bool)
        selected[pos] = True
        if selected.sum() != K:
            raise ValueError("Duplicate or incomplete review allocation.")
        item = dict(ids=ids[pos].tolist(), hits=ids[pos][truth[pos]].tolist())
        records[name] = dict(selected=item, counts=burden(selected, truth),
                             masked_ids=ids[pos][missing[pos]].tolist(),
                             masked_selected=int((selected & missing).sum()),
                             masked_hits=int((selected & missing & truth).sum()))
    for item in records.values():
        item["change"] = change(records["median"]["selected"], item["selected"])
    return dict(start=int(ids[0]), masked=int(missing.sum()), masked_positives=int((truth & missing).sum()),
                positives=ids[truth].tolist(), masked_positive_ids=ids[missing & truth].tolist(),
                policies=records)


def run_seed(seed, stress=False):
    development, natural, _ = np.random.SeedSequence(seed).spawn(3)
    tx, ty = _quota(100, development)
    x, y = _simulation(10_000, natural)
    learner = fit(tx, ty, seed)
    med = float(np.median(tx[:, COLUMN]))
    full = score(learner, x)[0]
    draws = np.random.default_rng([seed, 951]).random(len(x))
    control = np.random.default_rng([seed, 413]).random(len(x))
    masks = {"random20": draws < .2}
    if stress:
        # These are repeated stress tests of the same subjects, not extra cohorts.
        masks.update(random05=draws < .05, random40=draws < .40,
                     block20=(np.arange(len(x)) % WINDOW < 400),
                     high_seventh=x[:, 6] >= 55.)
    panels = {}
    for name, mask in masks.items():
        redacted = x.copy()
        redacted[mask, COLUMN] = np.nan
        scores = visible_scores(learner, redacted, mask, med)
        windows = []
        for ids in np.arange(len(x)).reshape(-1, WINDOW):
            choices = choose(ids, scores[ids], mask[ids], control[ids])
            choices["complete"] = rank_ids(ids, full[ids], K)
            windows.append(evaluate(ids, mask[ids], y[ids] == 2, choices))
        panels[name] = dict(windows=windows, input_hash=digest(mask, scores, control))
    return dict(seed=seed, training=digest(tx, ty), model=model_hash(learner), evaluation=digest(x, y),
                complete_scores=digest(full), training_median=med, panels=panels)


def summarize(runs, panel):
    by_seed = {r["seed"]: r["panels"][panel]["windows"] for r in runs}
    if len(by_seed) != len(runs):
        raise ValueError("Repeated seed.")
    rows = [w for group in by_seed.values() for w in group]
    summary = {"masked": sum(w["masked"] for w in rows),
               "masked_positives": sum(w["masked_positives"] for w in rows)}
    for name in POLICIES:
        items = [w["policies"][name] for w in rows]
        total = combined([item["counts"] for item in items])
        for key in ("masked_selected", "masked_hits"):
            total[key] = sum(item[key] for item in items)
        for key in ("gained", "lost"):
            total[key] = sum(len(item["change"][key]) for item in items)
        total["observed_hits"] = total["tp"] - total["masked_hits"]
        total["observed_positives"] = total["positives"] - summary["masked_positives"]
        summary[name] = total

    # Exact conditional expectation over all uniform samples of the missing stratum.
    # These labels are used only for evaluation, after selection has been fixed.
    summary["random_expected_tp"] = summary["reserve"]["observed_hits"] + sum(
        w["policies"]["reserve"]["masked_selected"] * w["masked_positives"] / w["masked"]
        for w in rows if w["masked"])

    def totals(policy):
        return {seed: sum(w["policies"][policy]["counts"]["tp"] for w in group)
                for seed, group in by_seed.items()}

    left = totals("median")
    for policy in ("two", "reserve", "adaptive"):
        right = totals(policy)
        comparison = paired_interval(left, right)
        comparison["per_seed"] = {str(s): right[s]-left[s] for s in left}
        support = summary[policy]["observed_positives"]
        lost = summary["median"]["observed_hits"] - summary[policy]["observed_hits"]
        comparison["observed_loss_pp"] = 100 * lost / support if support else None
        comparison["within_two_pp"] = 100 * lost <= 2 * support if support else None
        summary[policy]["vs_median"] = comparison
    return summary


def sources_now():
    sources = sources_digest()
    sources["scripts/missing_review.py"] = sha256(
        (ROOT / "scripts/missing_review.py").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return sources


def study():
    sources = sources_now()
    seeds_all = SEEDS + FRESH + FOLLOWUP
    if len(set(seeds_all)) != len(seeds_all):
        raise ValueError("Development seed reused.")
    versions = {n: version(n) for n in ("numpy", "scipy", "pandas", "scikit-learn",
                                       "joblib", "threadpoolctl", "chardet")}
    result = dict(schema="triguard.missing.v1", scope="synthetic_only",
                  sources=sources, versions=versions, k=K, reserve=RESERVE, window=WINDOW)
    for group, seeds in (("development", SEEDS), ("fresh", FRESH), ("followup", FOLLOWUP)):
        runs = []
        for seed in seeds:
            runs.append(run_seed(seed, stress=group != "development"))
            print(group, seed, flush=True)
        summaries = {key: summarize(runs, key) for key in runs[0]["panels"]}
        result[group] = dict(runs=runs, summaries=summaries)
    if sources != sources_now():
        raise ValueError("Source changed during run.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a new output path.")
    prior = None if args.verify is None else json.loads(args.verify.read_text(encoding="utf-8"))
    result = study()
    with args.out.open("xb") as f:
        f.write(encoded(result) + b"\n")
    for group in ("development", "fresh", "followup"):
        for name, panel in result[group]["summaries"].items():
            print(group, name, "support", panel["complete"]["positives"],
                  "full", panel["complete"]["tp"], "median", panel["median"]["tp"],
                  "reserved", panel["reserve"]["tp"], "gained", panel["reserve"]["gained"],
                  "lost", panel["reserve"]["lost"])
    if args.verify is not None:
        check_lock(result, prior)
        print("MISSING_REPLAY_PASS")


if __name__ == "__main__":
    main()

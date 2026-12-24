"""Synthetic review diagnostics. Only the crossed measurement study accepts user data."""
import csv
import math
from pathlib import Path

import numpy as np


def rank_ids(ids, scores, k):
    """Return an ordered list. Break exact score ties by stable integer ID."""
    ids, scores = np.asarray(ids), np.asarray(scores)
    if (ids.ndim != 1 or ids.shape != scores.shape or ids.dtype.kind not in "iu"
            or len(np.unique(ids)) != len(ids) or scores.dtype.kind not in "fiu"
            or not np.isfinite(scores).all() or (scores < 0).any() or (scores > 1).any()
            or type(k) is not int or not 1 <= k <= len(ids)):
        raise ValueError("Check IDs, probability scores and K.")
    return np.lexsort((ids, -scores.astype(float)))[:k]


def rank_with_minimum(ids, scores, mask, k, minimum):
    """Guarantee a floor, never a ceiling. Backfill any shortage in global rank order."""
    mask = np.asarray(mask)
    if (mask.shape != np.shape(ids) or mask.dtype.kind != "b" or type(k) is not int
            or type(minimum) is not int or not 0 <= minimum <= k or not 1 <= k <= len(ids)):
        raise ValueError("Check the missing mask, budget and minimum.")
    order = rank_ids(ids, scores, len(ids))
    reserved = order[mask[order]][:minimum]
    chosen = np.zeros(len(order), dtype=bool)
    chosen[reserved] = True
    free = order[~chosen[order]]
    chosen[free[:k - len(reserved)]] = True
    return order[chosen[order]]


def selection(ids, scores, truth, k):
    order = rank_ids(ids, scores, k)
    ids, scores, truth = map(np.asarray, (ids, scores, truth))
    if truth.shape != scores.shape or truth.dtype.kind != "b":
        raise ValueError("One boolean outcome required per score.")
    bound = scores[order[-1]]
    tied, above = scores == bound, scores > bound
    seats = k - int(above.sum())
    sure = int(truth[above].sum())
    low = sure + max(0, seats - int((~truth[tied]).sum()))
    high = sure + min(seats, int(truth[tied].sum()))
    return dict(ids=ids[order].tolist(), hits=ids[order][truth[order]].tolist(),
                tied=int(tied.sum()) > seats, low=low, high=high)


def change(reference, other):
    a, b = set(reference["ids"]), set(other["ids"])
    x, y = set(reference["hits"]), set(other["hits"])
    if len(a) != len(b) or not a or not x <= a or not y <= b or (x & b) != (y & a):
        raise ValueError("Inconsistent selections.")
    return dict(retained=len(a & b), gained=sorted(y - x), lost=sorted(x - y))


def burden(flags, truth):
    flags, truth = map(np.asarray, (flags, truth))
    if (flags.ndim != 1 or not flags.size or flags.shape != truth.shape
            or flags.dtype.kind != "b" or truth.dtype.kind != "b"):
        raise ValueError("Aligned boolean arrays required.")
    return dict(rows=int(flags.size), positives=int(truth.sum()), flagged=int(flags.sum()),
                tp=int((flags & truth).sum()), fp=int((flags & ~truth).sum()),
                missed=int((~flags & truth).sum()))


def combined(rows):
    if not rows:
        raise ValueError("No windows.")
    total = {k: sum(r[k] for r in rows) for k in ("rows", "positives", "flagged", "tp", "fp", "missed")}
    total["precision"] = total["tp"] / total["flagged"] if total["flagged"] else None
    total["recall"] = total["tp"] / total["positives"] if total["positives"] else None
    total["false_per_1000"] = 1000 * total["fp"] / total["rows"]
    return total


def paired_interval(left, right, draws=2000, seed=810):
    """Mean difference (right minus left) over independent seed runs, never individual rows."""
    if (set(left) != set(right) or len(left) < 2 or type(draws) is not int or draws < 2):
        raise ValueError("Use matching independent replicates.")
    delta = np.array([right[key] - left[key] for key in sorted(left)], float)
    if delta.ndim != 1 or not np.isfinite(delta).all():
        raise ValueError("Nonfinite or nonscalar comparison.")
    samples = np.random.default_rng(seed).choice(delta, (draws, len(delta)), replace=True)
    lo, hi = np.percentile(samples.mean(axis=1), [2.5, 97.5])
    return dict(n=len(delta), draws=draws, mean=float(delta.mean()), low=float(lo), high=float(hi))


def feedback_summary(runs):
    """Compare policies within a seed and window, never by pooling row IDs across seeds."""
    windows = [w for r in runs for w in r["windows"]]
    totals = {}
    for name in windows[0]["checked"]:
        rows = [w["checked"][name] for w in windows]
        total = combined([r["counts"] for r in rows])
        if name in ("median", "minimum_two"):
            total["masked_selected"] = sum(len(r["masked_selected"]) for r in rows)
            total["masked_positives"] = sum(len(w["masked_positives"]) for w in windows)
            total["masked_hits"] = sum(len(set(r["masked_selected"]) & set(r["selected"]["hits"]))
                                       for r in rows)
            total["observed_positives"] = total["positives"] - total["masked_positives"]
            total["observed_hits"] = total["tp"] - total["masked_hits"]
        if name != "median":
            # Compare complete inputs to all-label retraining at the same lag.
            # Compare the two masked policies to each other, both with checked labels only.
            refs = [w["checked"]["median"] if name == "minimum_two" else w[name] for w in windows]
            changes = [change(ref["selected"], row["selected"]) for ref, row in zip(refs, rows)]
            total.update(retained=sum(c["retained"] for c in changes),
                         gained=sum(len(c["gained"]) for c in changes),
                         lost=sum(len(c["lost"]) for c in changes))
        totals[name] = total

    def by_seed(policy):
        return {r["seed"]: sum(w["checked"][policy]["counts"]["tp"] for w in r["windows"])
                for r in runs}

    baseline, candidate = by_seed("median"), by_seed("minimum_two")
    pair = paired_interval(baseline, candidate)
    pair["seed_deltas"] = {str(s): candidate[s] - baseline[s] for s in baseline}
    n = totals["median"]["observed_positives"]
    lost = totals["median"]["observed_hits"] - totals["minimum_two"]["observed_hits"]
    pair["observed_loss_pp"] = 100 * lost / n if n else None
    pair["within_two_pp"] = 100 * lost <= 2 * n if n else None
    totals["minimum_two"]["vs_median"] = pair
    return totals


def gage_rr(rows):
    """Balanced crossed random-effects ANOVA with interaction always retained."""
    cells = {}
    for part, operator, trial, value in rows:
        key = (part, operator, trial)
        if (key in cells or not all(isinstance(k, str) and k and k.strip() == k for k in key)
                or isinstance(value, bool) or not math.isfinite(float(value)) or abs(float(value)) > 1e12):
            raise ValueError("Duplicate, invalid ID or measurement.")
        cells[key] = float(value)
    if not cells:
        raise ValueError("No measurements.")
    parts, operators, trials = [sorted(set(v)) for v in zip(*cells)]
    p, o, r = map(len, (parts, operators, trials))
    if min(p, o, r) < 2 or p * o * r != len(cells):
        raise ValueError("Use a complete, balanced part × operator × trial design with ≥2 of each.")
    x = np.array([[[cells[i, j, k] for k in trials] for j in operators] for i in parts])
    x -= x.flat[0].item()
    mean, cell = x.mean(), x.mean(axis=2)
    pm, om = cell.mean(axis=1), cell.mean(axis=0)
    err = np.square(x - cell[:, :, None]).sum() / (p * o * (r - 1))
    inter = r * np.square(cell - pm[:, None] - om + mean).sum() / ((p - 1) * (o - 1))
    op = p * r * np.square(om - mean).sum() / (o - 1)
    part = o * r * np.square(pm - mean).sum() / (p - 1)
    raw = dict(repeatability=float(err), interaction=float((inter - err) / r),
               operator=float((op - inter) / (p * r)), part=float((part - inter) / (o * r)))
    var = {key: max(0., val) for key, val in raw.items()}
    reproducibility = var["operator"] + var["interaction"]
    rr = var["repeatability"] + reproducibility
    total = rr + var["part"]
    return dict(parts=p, operators=o, repeats=r, raw=raw, variance=var,
                reproducibility=reproducibility, grr_variance=rr,
                percent_study_variation=100 * math.sqrt(rr / total) if total else None)


def read_study(path):
    if Path(path).stat().st_size > 2_000_000:
        raise ValueError("Measurement CSV too large.")
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        if next(reader, None) != ["part", "operator", "trial", "value"]:
            raise ValueError("Expected part,operator,trial,value")
        return gage_rr(reader)

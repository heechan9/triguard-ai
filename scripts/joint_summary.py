"""Recount the saved synthetic selections without importing a trained model."""
from fractions import Fraction
import json
from math import comb
from pathlib import Path
import sys

POLICIES = ('median', 'two', 'four', 'sample')
PRICES = (10, 12, 14)
LAGS, RATES = ('2', '7', '14'), ('5', '20', '40')
DAYS = (0, 4, 8, 12, 16)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def checked_ids(values, start, count=None):
    require(type(values) is list and all(type(i) is int and start <= i < start+2000 for i in values),
            "Invalid ID or window")
    ids = set(values)
    require(len(values) == len(ids) and (count is None or count == len(ids)), "Duplicate ID or wrong budget")
    return ids


def estimate(population, certain, sampled, results):
    """HT total for a fixed certainty group and an SRS without replacement from its complement."""
    require(type(population) is int and 0 < population and len(certain)+len(sampled) <= population,
            "Invalid population")
    require(len(set(certain+sampled)) == len(certain+sampled) and set(results) <= set(certain+sampled),
            "Mismatched sample")
    if not sampled or set(results) != set(certain+sampled) or any(type(x) is not bool for x in results.values()):
        return None
    return sum(results[i] for i in certain) + Fraction((population-len(certain))*sum(
        results[i] for i in sampled), len(sampled))


def no_hit_probability(left, positives, picks):
    """Probability of zero positives for a uniform sample without replacement."""
    require(all(type(i) is int for i in (left, positives, picks)) and
            0 <= positives <= left and 0 < picks <= left, "Invalid random audit")
    return Fraction(comb(left-positives, picks), comb(left, picks))


def budget(pairs, limit):
    """Keep the original workload, and compare the same feasible windows only."""
    require(type(limit) is int and limit > 0 and pairs, "Invalid comparison limit")
    violations = [r for r in pairs if r['cost'] > limit]
    both = [r for r in pairs if max(r['cost'], r['base_cost']) <= limit]
    return dict(over=len(violations), first=violations[0]['key'] if violations else None,
                joint=len(both), delta=sum(r['tp']-r['base'] for r in both) if both else None)


def inventory(runs):
    require([r['seed'] for r in runs] == list(range(300, 310)) and
            all(type(r['seed']) is int for r in runs), "Wrong seeds")
    for run in runs:
        require([w['day'] for w in run['windows']] == list(DAYS), "Wrong schedule")
        require(set(run['fits']) == {str(i*2000) for i in range(5)}, "Training inventory")
        for j, w in enumerate(run['windows']):
            start = 2000*j
            require(type(w['start']) is int and w['start'] == start and type(w['day']) is int, "Wrong window")
            checked_ids(w['positives'], start)
            require(set(w['masked']) == set(RATES) and set(w['panels']) == set(LAGS), "Panel inventory")
            low, mid, high = [checked_ids(w['masked'][r], start) for r in RATES]
            require(low <= mid <= high, "Masks must be nested")
            for lag in LAGS:
                panel = w['panels'][lag]
                n = sum(day+int(lag) < w['day'] for day in DAYS)*2000
                require(type(panel['available']) is int and type(panel['pending']) is int
                        and (panel['available'], panel['pending']) == (n, start-n)
                        and set(panel['cases']) == set(RATES), "Future or missing feedback")
                checked_ids(panel['full'], start, 10)
                for rate in RATES:
                    mask = set(w['masked'][rate])
                    selected = panel['cases'][rate]['selected']
                    require(set(selected) == set(POLICIES), "Wrong policies")
                    for key in POLICIES:
                        picks = checked_ids(selected[key], start, 10)
                        if key in ('two','four'):
                            seats = 2 if key == 'two' else 4
                            require(len(picks & mask) == min(len(mask), max(seats,len(mask)-1990)),
                                    "Incorrect reserve")
                    require(selected['median'][:8] == selected['sample'][:8], "Changed certainty group")
            ref = w['panels']['7']['cases']['20']
            require(len(w['rounds']) == len(w['round_inputs']) == 3
                    and w['round_inputs'][0] == ref['input'], "Missing repeated view")
            seen = set()
            for i, view in enumerate(w['rounds']):
                require(set(view) == {'median','two','rotate'}, "Incorrect repeated policies")
                for values in view.values():
                    checked_ids(values, start, 10)
                require(view['rotate'][:8] == view['median'][:8], "Rotation displaced fixed cases")
                # Three rounds can use at most 30 of 2,000 slots. Fresh IDs always exist.
                require(seen.isdisjoint(view['rotate'][8:]), "Rotation repeated a reviewed case")
                seen.update(view['rotate'])
                if i == 0:
                    require(view['rotate'] == view['median'] and
                            all(view[k] == ref['selected'][k] for k in ('median','two')), "Round one mismatch")
            yield str(run['seed']) + '/' + str(w['day']), w


def round_stats(windows):
    result = {}
    for policy in ('median','two','rotate'):
        caught = occurrences = unique = 0
        persistent = []
        for key, w in windows:
            positive = set(w['positives'])
            reviews = [set(v[policy]) for v in w['rounds']]
            union = set.union(*reviews)
            unique += len(union)
            caught += len(union & positive)
            occurrences += sum(len(positive - review) for review in reviews)
            persistent.extend(key+'/'+str(i) for i in sorted(positive - union))
        result[policy] = dict(unique=unique, caught=caught, missed_three=len(persistent),
                              missed_occurrences=occurrences, ids=persistent)
    return result


def compare(windows, lag, rate):
    report = {}
    for policy in POLICIES:
        gained = lost = masked_hits = observed = 0
        selected_masked = estimate_total = random_hits = 0
        miss_probability = Fraction(1)
        pairs = []
        for key, w in windows:
            choices = w['panels'][lag]['cases'][rate]['selected']
            truth, mask = set(w['positives']), set(w['masked'][rate])
            base, chosen = set(choices['median']), set(choices[policy])
            hits = chosen & truth
            gained += len(hits - base)
            lost += len((base & truth) - chosen)
            masked_hits += len(hits & mask)
            observed += len(hits - mask)
            selected_masked += len(chosen & mask)
            pairs.append(dict(key=key, cost=10+len(chosen & mask), base_cost=10+len(base & mask),
                              tp=len(hits), base=len(base & truth)))
            if policy == 'sample':
                top, rest = choices['sample'][:8], choices['sample'][8:]
                random_hits += len(set(rest) & truth)
                miss_probability *= no_hit_probability(1992, len(truth-set(top)), 2)
                value = estimate(2000, top, rest, {i: i in truth for i in chosen})
                require(value is not None and value.denominator == 1, "Sampling contract")
                estimate_total += int(value)
        report[policy] = dict(hits=observed+masked_hits, observed=observed, masked_hits=masked_hits,
                              selected_masked=selected_masked, gained=gained, lost=lost,
                              limits={str(k): budget(pairs, k) for k in PRICES})
        if policy == 'sample':
            report[policy].update(estimate=estimate_total, random_hits=random_hits,
                                  zero_ppm=round(1_000_000*miss_probability))
    full = sum(len(set(w['panels'][lag]['full']) & set(w['positives'])) for _, w in windows)
    hidden = sum(len(set(w['masked'][rate]) & set(w['positives'])) for _, w in windows)
    support = sum(len(w['positives']) for _, w in windows)-hidden
    for row in report.values():
        drop = report['median']['observed'] - row['observed']
        row.update(observed_drop=drop, within_two_pp=100*drop <= 2*support if support else None)
    return dict(complete=full, masked=hidden, policies=report)


def summarize(runs):
    windows = list(inventory(runs))
    return dict(rows=2000*len(windows), reviews=10*len(windows), windows=len(windows),
                positives=sum(len(w['positives']) for _, w in windows),
                repeated=round_stats(windows),
                grid={lag: {rate:compare(windows,lag,rate) for rate in RATES} for lag in LAGS})


def web_bytes(result):
    summary = result['summary']
    checks = result['checks']
    public = {**summary, 'repeated':{k:{f:v for f,v in row.items() if f != 'ids'}
              for k,row in summary['repeated'].items()},
              'controls':{k:checks[k] for k in ('receipts','reasons','issues','recovery','timing')}}
    return ('const JointData = '+json.dumps(public, sort_keys=True, separators=(',',':'))+';\n').encode()


def strict_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate field")
    return obj


def audit(path):
    from scripts.review_controls import examples
    data = json.loads(Path(path).read_bytes(), object_pairs_hook=strict_object)
    require(data['schema']=='triguard.joint.v1' and data['scope']=='synthetic_only', 'Wrong study')
    canonical = lambda item: json.dumps(item, sort_keys=True, allow_nan=False)
    require(canonical(examples()) == canonical(data['checks']), "Different control cases")
    summary = summarize(data['runs'])
    require(canonical(summary)==canonical(data['summary']), "Different summary")
    for lag, cases in summary['grid'].items():
        for rate, case in cases.items():
            print(lag,rate,'complete / median / two / four / sample',case['complete'],
                  *(case['policies'][k]['hits'] for k in POLICIES))
    print("JOINT_COUNTS_PASS", Path(path).name)


if __name__ == '__main__':
    if len(sys.argv)<2:
        raise SystemExit("Supply at least one saved joint result.")
    for path in sys.argv[1:]:
        audit(path)

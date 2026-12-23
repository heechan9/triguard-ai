"""Small, offline examples of review evidence. No live alerts or user data."""
from collections import defaultdict
import re

STAGES = {"capture": 3, "check": 7}


def number(n):
    return type(n) is int and 0 <= n <= 10**9


def token(x):
    return isinstance(x, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,48}', x) is not None


def ledger(rows, session, revision):
    """Bind each receipt to a run, checkpoint and channel, retaining input reasons."""
    if not token(session) or not number(revision):
        raise ValueError("Invalid context.")
    grouped = defaultdict(list)
    reasons = []
    for index, row in enumerate(rows):
        if (not isinstance(row, dict) or set(row) !=
                {'session','revision','step','channel','origin','complete','age','count'}
                or not all(token(row[k]) for k in ('session','origin'))
                or not all(number(row[k]) for k in ('revision','step','age','count'))
                or row['channel'] not in ('ranking','audit') or type(row['complete']) is not bool):
            reasons.append("malformed")
        elif (row['session'], row['revision']) != (session, revision):
            reasons.append("historical")
        else:
            grouped[row['step'], row['channel']].append((index, row))
            reasons.append("duplicate")
    records = {}
    for key, items in grouped.items():
        first, value = items[0]
        if any(v != value for _, v in items):
            for i, _ in items:
                reasons[i] = "conflict"
            records[key] = "conflict"
        else:
            status = "incomplete" if not value['complete'] else "stale" if value['age'] > 2 else "usable"
            reasons[first] = status
            records[key] = value if status == "usable" else status
    return reasons, records


def checkpoint(records, step, durations):
    if not number(step) or not isinstance(durations, dict) or set(durations)-set(STAGES):
        raise ValueError("Invalid checkpoint.")
    # Distinct names are necessary in this example, not proof of independence.
    left, right = (records.get((step, c), "absent") for c in ('ranking', 'audit'))
    issues = [c + "/" + v for c, v in (('ranking', left), ('audit', right)) if isinstance(v, str)]
    if not issues:
        if left['origin'] == right['origin']:
            issues.append('shared_origin')
        if left['count'] != right['count']:
            issues.append('disagree')
    for name, limit in STAGES.items():
        if not number(durations.get(name)):
            issues.append(name + '/unmeasured')
        elif durations[name] > limit:
            issues.append(name + '/overrun')
    return issues


def recover(steps):
    streak, last, result = 0, None, []
    for index, ready in steps:
        if (not number(index) or type(ready) is not bool or
                (last is not None and index <= last)):
            raise ValueError("Check step order and readiness.")
        if last is None or index != last + 1 or not ready:
            streak = 0
        if ready:
            streak += 1
        result.append('hold' if not ready else 'recheck' if streak < 2 else 'clear')
        last = index
    return result


def alert(events, reason, start, end):
    if not (token(reason) and number(start) and number(end) and start <= end):
        raise ValueError("Invalid alert window.")
    times = []
    for name, when in events:
        if not token(name) or not number(when):
            raise ValueError("Invalid alert.")
        if name == reason:
            times.append(when)
    if not times:
        return 'missing'
    return 'on_time' if any(start <= t <= end for t in times) else 'wrong_time'


def examples():
    def row(step, channel, **fields):
        return {**dict(session='demo', revision=1, step=step, channel=channel, origin=channel,
                       age=1, count=10, complete=True), **fields}
    events = [row(0, 'ranking'), row(0, 'ranking'), row(0, 'audit', revision=0),
              row(0, 'audit', complete='false'), row(1, 'ranking'), row(1, 'audit', origin='ranking'),
              row(2, 'ranking'), row(2, 'audit'), row(2, 'audit', count=9)]
    events.extend([row(3, 'ranking'), row(3, 'audit'),
                   row(4, 'ranking', complete=False), row(4, 'audit', age=3)])
    for step in (5, 6):
        events.extend([row(step, 'ranking'), row(step, 'audit')])
    reasons, records = ledger(events, 'demo', 1)
    problems = [checkpoint(records, s, dict(capture=4 if s == 3 else 2, check=5)) for s in range(7)]
    return dict(receipts=events, reasons=reasons, issues=problems,
                recovery=recover([(i, not x) for i, x in enumerate(problems)]),
                timing=alert([('delay', 4), ('reserve', 1)], 'reserve', 3, 5))

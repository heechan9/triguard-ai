"""Fixed-capacity review of pre-scored cases, independent of regional scoring."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import random
import re

from modules.upload_security import read_csv_upload

FIELDS = ("회차", "대상ID", "점수", "결측", "확인결과", "결과수신회차")
MAX_ROWS = 20_000
MAX_BYTES = 4 * 1024 * 1024
METHODS = {"rank": "점수순", "reserve": "결측 자리 확보", "sample": "무작위 점검", "rotate": "미점검 우선"}
REGIONAL = {"지방청", "통합Risk", "인력Risk", "감염병DC", "물자Risk", "위험등급"}
EXTRAS = {"입영인원_감소율", "병역판정검사_감소율", "병역면제율", "재신체검사율", "입영_차질률", "인구_보정점수"}


@dataclass(frozen=True)
class Case:
    key: str
    score: Decimal
    missing: bool | None


@dataclass(frozen=True)
class Study:
    groups: dict[int, list[Case]]
    # Kept separate so selection never sees an outcome, even when it is already known.
    feedback: dict[tuple[int, str], tuple[int, bool]]
    masks_known: bool
    digest: str
    regional: bool


def csv_bytes(rows):
    buf = StringIO(newline="")
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def _valid_id(key):
    return bool(re.fullmatch(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣_.-]{0,63}", key))


def regional_template(pairs):
    """No proxy labels or inferred missingness, including for archived risk grades."""
    rows = []
    for key, score in pairs:
        if not isinstance(key, str) or not _valid_id(key):
            raise ValueError("지방청 이름을 확인하세요.")
        rows.append((1, key, score, "", "", ""))
    return csv_bytes([FIELDS, *rows])


def _round(value, line):
    if not re.fullmatch(r"[1-9][0-9]{0,5}", value):
        raise ValueError(f"{line}행의 회차는 1~999999 사이 정수로 입력하세요.")
    return int(value)


def parse_upload(upload):
    raw = read_csv_upload(upload, max_bytes=MAX_BYTES)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp949")
        except UnicodeDecodeError:
            raise ValueError("UTF-8 또는 CP949 CSV가 필요합니다.") from None

    if any(len(line) > 1024 for line in StringIO(text, newline="")):
        raise ValueError("한 줄이 1,024자를 초과합니다.")
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    groups, feedback, seen, masks = {}, {}, set(), set()
    try:
        header = next(reader, [])
        columns = set(header)
        regional = REGIONAL <= columns <= REGIONAL | EXTRAS
        if len(columns) != len(header) or (not regional and columns != set(FIELDS)):
            raise ValueError("열 제목과 중복 열을 확인하세요. 점검 양식이나 TriGuard 결과 CSV를 사용하세요.")
        for line, cells in enumerate(reader, 2):
            if line > MAX_ROWS + 1:
                raise ValueError("한 번에 최대 20,000행까지 비교할 수 있습니다.")
            if len(cells) != len(header) or reader.line_num != line:
                raise ValueError(f"{line}행의 열 수나 셀 안의 줄바꿈을 확인하세요.")
            row = dict(zip(header, cells))
            if regional:
                step, key, score = 1, row["지방청"], row["통합Risk"]
                mask = label = received = ""
            else:
                number, key, score, mask, label, received = (row[f] for f in FIELDS)
                step = _round(number, line)
            if not _valid_id(key) or (step, key) in seen:
                raise ValueError(f"{line}행의 대상ID가 올바르지 않거나 같은 회차에서 중복됐습니다.")
            seen.add((step, key))
            if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,6})?", score) or Decimal(score) > 100:
                raise ValueError(f"{line}행의 점수는 0~100 사이의 수로 입력하세요. 소수점은 6자리까지입니다.")
            if mask not in ("", "0", "1"):
                raise ValueError(f"{line}행의 결측 표시는 0 또는 1이어야 합니다.")
            masks.add(mask != "")
            case = Case(key, Decimal(score), mask == "1" if mask else None)
            groups.setdefault(step, []).append(case)
            if label or received:
                if label not in ("0", "1") or not received:
                    raise ValueError(f"{line}행의 확인결과(0 또는 1)와 결과수신회차를 함께 입력하세요.")
                arrival = _round(received, line)
                if arrival < step:
                    raise ValueError(f"{line}행에서 결과가 점검보다 먼저 도착했습니다.")
                feedback[step, key] = (arrival, label == "1")
    except csv.Error:
        raise ValueError("CSV의 따옴표와 열 구성을 확인하세요.") from None
    if not groups or len(groups) > 500:
        raise ValueError("점검 회차가 1~500개인 자료가 필요합니다.")
    if len(masks) > 1:
        raise ValueError("결측 열은 전부 입력하거나 전부 비워 두세요. 빈칸을 0으로 바꾸지 않습니다.")
    ordered = {step: sorted(rows, key=lambda r: (-r.score, r.key)) for step, rows in sorted(groups.items())}
    return Study(ordered, feedback, masks == {True}, sha256(raw).hexdigest(), regional)


@dataclass(frozen=True)
class Options:
    k: int
    seats: int
    minutes: int
    cutoff: int
    seed: int = 42
    normal_cost: int = 1
    missing_cost: int = 2


def _select(group, step, opts, seen):
    """The same sorted population and total K for every policy."""
    k, seats = opts.k, opts.seats
    base = [r.key for r in group]
    head, pool = base[:k-seats], base[k-seats:]
    choices = {"rank": base[:k]}
    if group[0].missing is not None:
        masked = [r.key for r in group if r.missing]
        observed = [r.key for r in group if not r.missing]
        take = min(len(masked), max(seats, k-len(observed)))
        choices["reserve"] = masked[:take] + observed[:k-take]
    choices["sample"] = head + random.Random(f"{opts.seed}/{step}").sample(pool, seats)
    fresh = [key for key in pool if key not in seen]
    choices["rotate"] = head + (fresh + [key for key in pool if key in seen])[:seats]
    return choices


def _repeat(steps, ledger, positives, complete):
    recent = steps[-3:]
    if len(recent) < 3 or recent[-1] - recent[0] != 2 or not all(complete[t] for t in recent):
        return None
    targets = set.intersection(*(positives[t] for t in recent))
    reviewed = set.union(*(set(ledger[t]) for t in recent))
    return dict(rounds=recent, positives=len(targets), missed=sorted(targets-reviewed))


def compare(study, opts):
    if any(type(x) is not int or not 1 <= x <= 999999 for x in (
            opts.k, opts.seats, opts.minutes, opts.cutoff, opts.normal_cost, opts.missing_cost)):
        raise ValueError("점검 설정은 양의 정수로 입력하세요.")
    if not 1 <= opts.seats <= opts.k <= min(map(len, study.groups.values())):
        raise ValueError("배정 자리와 회차별 점검 건수를 확인하세요.")
    if type(opts.seed) is not int or not 0 <= opts.seed <= 999999 or opts.cutoff < max(study.groups):
        raise ValueError("난수 시드 또는 결과 수신 기준을 확인하세요.")
    steps = list(study.groups)
    seen, picks, costs = set(), {}, {}
    for step, group in study.groups.items():
        choices = _select(group, step, opts, seen)
        seen.update(choices["rotate"])
        cost = {r.key: opts.missing_cost if r.missing else opts.normal_cost for r in group}
        for name, ids in choices.items():
            picks.setdefault(name, {})[step] = ids
            costs[name, step] = sum(cost[i] for i in ids) if study.masks_known else None

    # Only inspect confirmed outcomes after all choices have been frozen.
    known = {key: value for key, (arrival, value) in study.feedback.items() if arrival <= opts.cutoff}
    positives = {t: {r.key for r in group if known.get((t, r.key))} for t, group in study.groups.items()}
    pending = {t: sum((t, r.key) not in known for r in group) for t, group in study.groups.items()}
    complete = {t: pending[t] == 0 for t in steps}
    assessed = [t for t in steps if complete[t]]
    reference = {t: positives[t].intersection(picks["rank"][t]) for t in assessed}
    support = sum(len(positives[t]) for t in assessed)
    summary, detail = {}, {}
    for name, ledger in picks.items():
        delta, over, gained, lost, hits = [], [], 0, 0, 0
        unique = set()
        for t, ids in ledger.items():
            unique.update(ids)
            minutes = costs[name, t]
            feasible = minutes <= opts.minutes if minutes is not None else None
            if feasible is False:
                over.append(t)
            common = feasible and costs["rank", t] <= opts.minutes
            found = positives[t].intersection(ids) if complete[t] else None
            if complete[t]:
                gained += len(found-reference[t])
                lost += len(reference[t]-found)
                hits += len(found)
                if common:
                    delta.append(len(found)-len(reference[t]))
            detail[name, t] = dict(minutes=minutes, feasible=feasible,
                                   hits=len(found) if complete[t] else None,
                                   comparable=bool(common and complete[t]))
        summary[name] = dict(unique=len(unique), over=over if study.masks_known else None,
                             hits=hits if assessed else None, missed=support-hits if assessed else None,
                             gained=gained if assessed else None, lost=lost if assessed else None,
                             common=len(delta), net=sum(delta) if delta else None,
                             repeated=_repeat(steps, ledger, positives, complete))
    return dict(picks=picks, summary=summary, detail=detail, known=known,
                support=support if assessed else None, assessed=assessed, pending=pending)


def decision_sheet(study, opts, result, method, step):
    """One record per original, including unselected and pending cases."""
    places = {key: i for i, key in enumerate(result["picks"][method][step], 1)}
    base = set(result["picks"]["rank"][step])
    rows = []
    for rank, case in enumerate(study.groups[step], 1):
        position = places.get(case.key)
        if position is None:
            reason = "미선정"
        elif method == "reserve":
            reason = "결측 그룹" if case.missing else "관측 그룹"
        elif method in ("sample", "rotate") and position > opts.k - opts.seats:
            reason = "무작위" if method == "sample" else "미점검 우선 순번"
        else:
            reason = "점수순"
        change = ("유지" if case.key in base else "추가") if position else (
            "제외" if case.key in base else "미선정")
        label = result["known"].get((step, case.key))
        rows.append({"회차": step, "대상ID": case.key, "점수": float(case.score), "점수 순위": rank,
                     "결측": {None: "미입력", True: "있음", False: "없음"}[case.missing],
                     "선정": reason, "선정 순번": position, "점수순 대비": change,
                     "확인결과": {None: "미확인", True: "양성", False: "음성"}[label]})
    return rows


def export_decisions(study, opts, result, method):
    rows = (r for t in study.groups for r in decision_sheet(study, opts, result, method, t))
    first = next(rows)
    buf = StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["방식", *first])
    writer.writerow([METHODS[method], *first.values()])
    for row in rows:
        writer.writerow([METHODS[method], *row.values()])
    return buf.getvalue().encode("utf-8-sig")


def evidence_bytes(study, opts, result):
    """Bind all ordered selections to this exact input, configuration and summary."""
    def encode(obj):
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")

    return encode(dict(schema="triguard.review.v1", input_sha256=study.digest,
                       options=asdict(opts), evaluated_rounds=result["assessed"], positives=result["support"],
                       pending=result["pending"], summary=result["summary"],
                       selections_sha256=sha256(encode(result["picks"])).hexdigest()))


def matches_evidence(upload, expected):
    """Require an exact match without deserializing an arbitrary uploaded file."""
    try:
        upload.seek(0)
        return upload.read(len(expected)+1) == expected
    finally:
        upload.seek(0)

"""Local boundary data and office scores for the Streamlit regional map."""
from functools import lru_cache
import json
import math
import re
from pathlib import Path

# Reuse the simplified boundaries already shipped with the public statistics site.
BOUNDARIES = Path(__file__).resolve().parents[1] / "public-statistics" / "data" / "korea_provinces.json"
ASSETS = Path(__file__).with_name("ui")
# Boundary code -> short name, reporting offices, interior label anchor,
# label row (negative on the west). The outlines come entirely from GeoJSON.
PROVINCES = {
    "11": ("서울", ("서울",), 126.99, 37.56, -57),
    "21": ("부산", ("부산울산",), 129.06, 35.20, 325),
    "22": ("대구", ("대구경북",), 128.58, 35.85, 233),
    "23": ("인천", ("인천",), 126.68, 37.45, -93),
    "24": ("광주", ("광주전남",), 126.85, 35.16, -302),
    "25": ("대전", ("대전충남",), 127.40, 36.34, 198),
    "26": ("울산", ("부산울산",), 129.25, 35.56, 273),
    "29": ("세종", ("대전충남",), 127.26, 36.56, -219),
    "31": ("경기", ("경인", "경기북부"), 127.37, 37.26, -140),
    "32": ("강원", ("강원", "강원영동"), 128.35, 37.81, 52),
    "33": ("충북", ("충북",), 127.79, 36.77, 125),
    "34": ("충남", ("대전충남",), 126.74, 36.55, -181),
    "35": ("전북", ("전북",), 127.06, 35.74, -260),
    "36": ("전남", ("광주전남",), 126.98, 34.82, -351),
    "37": ("경북", ("대구경북",), 128.88, 36.43, 161),
    "38": ("경남", ("경남",), 128.19, 35.38, 373),
    "39": ("제주", ("제주",), 126.56, 33.38, -445),
}
FIELDS = ("통합Risk", "인력Risk", "감염병DC", "물자Risk")
X_SCALE = 81 * math.cos(math.radians(36))


def project(lon, lat):
    return [round(300 + (lon - 127.78) * X_SCALE, 2), round(20 + (38.62 - lat) * 81, 2)]


def outline(geometry):
    if geometry["type"] not in ("Polygon", "MultiPolygon"):
        raise ValueError("Unsupported boundary")
    polygons = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        polygons = [polygons]
    rings = []
    for polygon in polygons:
        for ring in polygon:
            coords = [project(*point) for point in ring]
            if len(coords) < 4 or any(not (0 <= x <= 592 and 0 <= y <= 484) for x, y in coords):
                raise ValueError("Invalid ring")
            rings.append("M" + " ".join(f"{x},{y}" for x, y in coords) + "Z")
    if not rings:
        raise ValueError("Empty boundary")
    return "".join(rings)


@lru_cache(maxsize=1)
def boundaries():
    """Cache only static paths, never uploaded rows."""
    data = json.loads(BOUNDARIES.read_text(encoding="utf-8"))
    places = {}
    for feature in data["features"]:
        code = feature["properties"]["code"]
        short, offices, lon, lat, row = PROVINCES[code]
        if code in places:
            raise ValueError("Duplicate province")
        places[code] = dict(code=code, label=short, name=feature["properties"]["name"],
                            offices=offices, anchor=project(lon, lat), row=row,
                            path=outline(feature["geometry"]))
    if places.keys() != PROVINCES.keys():
        raise ValueError("Incomplete boundaries")
    return list(places.values())


def office_scores(frame):
    """Only send canonical region keys and aggregate scores to the map."""
    offices = {office for _, group, *_ in PROVINCES.values() for office in group}
    selected = {}
    for name, grade, *values in frame[["지방청", "위험등급", *FIELDS]].itertuples(index=False, name=None):
        if name not in offices:
            continue
        if name in selected or grade not in ("위험", "주의", "정상"):
            raise ValueError("Invalid region")
        scores = [float(x) for x in values]
        if not all(0 <= x <= 100 for x in scores):
            raise ValueError("Invalid score")
        selected[name] = dict(grade=grade, values=scores)
    # Stable secondary order must agree with the CSV queue, even at a tie.
    return dict(sorted(selected.items()))


def source_periods(exam, population):
    """Report only periods identifiable in the inputs used by the score parsers."""
    periods = []
    if "연도" in exam and not exam.empty:
        first, last = int(exam["연도"].min()), int(exam["연도"].max())
        if 1900 <= first <= last <= 2100:
            periods.append(("병역판정", f"{last}년" if first == last else f"{first}–{last}년"))
    if population is not None:
        # parse_population uses the first matching column for each measure.
        dates = []
        for field in ("계_총인구수", "남_20~29세"):
            column = next((c for c in population.columns if field in str(c)), "")
            match = re.match(r"^((?:19|20)[0-9]{2})년(0?[1-9]|1[0-2])월_", str(column).strip())
            if match:
                dates.append(f"{match[1]}년 {int(match[2])}월")
        if len(dates) == 2 and dates[0] == dates[1]:
            periods.append(("인구", dates[0]))
    return periods


def annual_counts(exam, scores):
    """One unique, valid disposition count per office and year, without interpolation."""
    columns = ["지방청", "연도", "처분인원"]
    if exam is None or not set(columns).issubset(exam):
        return {}
    rows = exam.loc[exam["지방청"].isin(scores), columns]
    rows = rows[~rows.duplicated(["지방청", "연도"], keep=False)].dropna()
    result = {}
    for name, year, n in rows.sort_values("연도").itertuples(index=False, name=None):
        if 1900 <= year <= 2100 and 0 <= n <= 1_000_000_000 and float(n).is_integer():
            result.setdefault(name, []).append([int(year), int(n)])
    return {name: points[-7:] for name, points in result.items() if len(points) >= 2}


def previous_scores(upload, scores):
    """Reuse the bounded review parser. Send only office scores, never outcomes or IDs."""
    from modules.review_queue import parse_upload

    study = parse_upload(upload)
    if any(row.key not in scores for group in study.groups.values() for row in group):
        raise ValueError("현재 지도와 일치하는 지방청 이름을 사용하세요.")
    steps = list(study.groups)[-5:]
    prior = {}
    for step in steps:
        for row in study.groups[step]:
            prior.setdefault(row.key, []).append([step, float(row.score)])
    return prior

def render_map(frame, *, simulation=False, exam=None, periods=(), public_files=0):
    import streamlit as st
    from modules.risk_engine import GRADE_CAUTION, GRADE_DANGER

    try:
        places = boundaries()
    except (OSError, TypeError, KeyError, ValueError):
        st.warning("시도 경계 파일을 읽을 수 없습니다. 아래 분석표에서 권역별 점수를 확인하세요.")
        return
    try:
        scores = office_scores(frame)
    except (TypeError, KeyError, ValueError):
        st.warning("권역 중복이나 점수 오류로 지도 표시를 보류합니다. 입력 자료를 확인하세요.")
        return
    if not scores:
        st.info("지도와 연결되는 권역 점수가 없습니다.")
        return
    if len(scores) < len(frame):
        st.warning(f"시도와 연결할 수 없는 {len(frame)-len(scores)}개 권역은 분석표에서만 확인할 수 있습니다.")
    assets = {ext: (ASSETS / f"map.{ext}").read_text(encoding="utf-8") for ext in ("html", "css", "js")}
    component = st.components.v2.component("triguard.regions", **assets)
    slot = st.container()
    prior = {}
    if not simulation:
        with st.expander("이전 통합 점수 연결"):
            st.caption("이번보다 앞선 자료만 올리세요. 같은 기준으로 계산한 결과 CSV 한 개 또는 "
                       "점검 명단의 전체 권역 점검 양식에 회차를 구분해 넣은 CSV를 사용합니다. "
                       "대상ID는 지방청 이름과 같아야 합니다. 최근 5회까지 표시하며 현재 점수와 순위는 유지됩니다.")
            upload = st.file_uploader("이전 권역 점수 CSV", type="csv", max_upload_size=4,
                                      key="prior_public" if public_files else "prior_uploaded")
            if upload is not None:
                try:
                    prior = previous_scores(upload, scores)
                except ValueError as exc:
                    st.warning(f"이전 점수를 연결하지 못했습니다. {exc}")
    with slot:
        component(key="simulation_map" if simulation else "public_map",
                  data=dict(places=places, scores=scores, simulation=simulation, publicFiles=public_files,
                            periods=periods, prior=prior, counts=annual_counts(exam, scores),
                            thresholds=[GRADE_CAUTION, GRADE_DANGER]))

"""Local boundary data and office scores for the Streamlit regional map."""
from base64 import b64encode
from functools import lru_cache
import json
import math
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
                            offices=offices, center=[lon, lat], anchor=project(lon, lat), row=row,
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


@lru_cache(maxsize=1)
def globe_textures():
    """Bundle fixed map assets only. Missing textures leave the regional SVG usable."""
    try:
        return ["data:image/webp;base64," + b64encode((ASSETS / name).read_bytes()).decode("ascii")
                for name in ("earth.webp", "clouds.webp")]
    except OSError:
        return []


def render_map(frame, *, simulation=False, uploaded=False):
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
    assets["js"] += "\n" + (ASSETS / "globe.js").read_text(encoding="utf-8")
    assets["css"] += "\n" + (ASSETS / "globe.css").read_text(encoding="utf-8")
    component = st.components.v2.component("triguard.regions", **assets)
    component(key="simulation_map" if simulation else "public_map",
              data=dict(places=places, textures=globe_textures(), scores=scores, simulation=simulation, uploaded=uploaded,
                        thresholds=[GRADE_CAUTION, GRADE_DANGER],
                        meridians=[[lon, project(lon, 36)[0]] for lon in range(124, 132)],
                        parallels=[[lat, project(128, lat)[1]] for lat in range(33, 39)]))

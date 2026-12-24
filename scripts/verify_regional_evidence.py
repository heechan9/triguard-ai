"""Independently check the frozen regional scores and built release, using stdlib only."""
import argparse
import base64
import hashlib
import json
import subprocess
import sys
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "web/data/risk_snapshot.json"
# Reviewed 2026-09-02 archive. Never derive this pin from a build or live calculation.
ARCHIVE_SHA256 = "a24d11ae5c880a81068c816e141eb1e78f08209de1fa974bb0913e323e36882a"
BOUNDARY_SHA256 = "be46cf9f312aad87971bbf274cae49e114a464b465129fbd824e5aff9bca58d0"
COMPONENTS = ("인력Risk", "감염병DC", "물자Risk")
SCORES = (*COMPONENTS, "통합Risk")
WEIGHTS = {"인력": Decimal("0.4"), "감염병": Decimal("0.4"), "물자": Decimal("0.2")}

# Independent reference for the repository's 2018 boundary codes and reporting
# groups. Neither front end, nor the data preparation code, imports this table.
PROVINCES = {
    "11": ("서울특별시", "서울", ("서울",)),
    "21": ("부산광역시", "부산", ("부산울산",)),
    "22": ("대구광역시", "대구", ("대구경북",)),
    "23": ("인천광역시", "인천", ("인천",)),
    "24": ("광주광역시", "광주", ("광주전남",)),
    "25": ("대전광역시", "대전", ("대전충남",)),
    "26": ("울산광역시", "울산", ("부산울산",)),
    "29": ("세종특별자치시", "세종", ("대전충남",)),
    "31": ("경기도", "경기", ("경인", "경기북부")),
    "32": ("강원도", "강원", ("강원", "강원영동")),
    "33": ("충청북도", "충북", ("충북",)),
    "34": ("충청남도", "충남", ("대전충남",)),
    "35": ("전라북도", "전북", ("전북",)),
    "36": ("전라남도", "전남", ("광주전남",)),
    "37": ("경상북도", "경북", ("대구경북",)),
    "38": ("경상남도", "경남", ("경남",)),
    "39": ("제주특별자치도", "제주", ("제주",)),
}
OFFICES = {office for _, _, group in PROVINCES.values() for office in group}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"Duplicate JSON key: {key}")
        obj[key] = value
    return obj


def invalid_number(value):
    raise ValueError(f"Invalid JSON number: {value}")


def decode(raw):
    return json.loads(raw, parse_float=Decimal, parse_constant=invalid_number,
                      object_pairs_hook=unique_object)


def grade(score):
    return "정상" if score < 35 else "주의" if score < 60 else "위험"


def indexed_scores(rows):
    require(isinstance(rows, list), "Expected regional rows")
    result = {}
    for row in rows:
        name = row["지방청"]
        require(name in OFFICES and name not in result, f"Unknown or duplicate office: {name}")
        for key in SCORES:
            value = row[key]
            require(type(value) in (int, Decimal) and Decimal(value).is_finite() and 0 <= value <= 100,
                    f"{name}: invalid {key}")
        # This fixed archive can be reproduced exactly at two decimal places.
        with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
            total = (2 * row["인력Risk"] + 2 * row["감염병DC"] + row["물자Risk"]) / Decimal(5)
            require(total.quantize(Decimal("0.01")) == row["통합Risk"], f"{name}: weighted total")
        require(grade(row["통합Risk"]) == row["위험등급"], f"{name}: grade")
        result[name] = row
    require(result.keys() == OFFICES, f"Missing offices: {sorted(OFFICES - result.keys())}")
    return result


def reference():
    raw = (ROOT / SOURCE).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == ARCHIVE_SHA256, "Archive changed: review baseline")
    archive = decode(raw)
    require(archive["weights"] == WEIGHTS, "Archive weights")
    rows = indexed_scores(archive["regions"])
    summary = archive["summary"]
    require(summary["regions"] == len(rows), "Archive office count")
    for key, label in (("normal", "정상"), ("caution", "주의"), ("danger", "위험")):
        require(summary[key] == sum(r["위험등급"] == label for r in rows.values()), f"Count: {key}")
    require(all(r["물자Risk"] == summary["national_material_risk"] for r in rows.values()),
            "National material score varies by office")
    return archive["generated_at"], rows


def ranks(rows):
    # Competition ranking, without relying on the presentation sort order for ties.
    return {name: 1 + sum(other["통합Risk"] > row["통합Risk"] for other in rows.values())
            for name, row in rows.items()}


def verify_regional_files(output, rev):
    timestamp, expected = reference()
    data = output / "data"
    score_bytes = (data / "research_scores.json").read_bytes()
    public = decode(score_bytes)
    require(public["source"] == SOURCE and public["source_sha256"] == ARCHIVE_SHA256,
            "Incorrect archive source or hash")
    require(public["generated_at"] == timestamp, "Incorrect archive timestamp")
    require(public["weights"] == WEIGHTS, "Incorrect public weights")
    actual = indexed_scores(public["regions"])
    for name, row in expected.items():
        for key in (*SCORES, "위험등급"):
            require(actual[name][key] == row[key], f"Archive mismatch: {name} {key}")
    report = decode((data / "validation_report.json").read_bytes())
    evidence = report["research_snapshot"]
    score_hash = hashlib.sha256(score_bytes)
    require(report["status"] == "passed" and report["revision"] == rev
            and evidence["source_sha256"] == ARCHIVE_SHA256
            and evidence["export_sha256"] == score_hash.hexdigest()
            and evidence["rows"] == len(expected), "Incorrect validation report")
    geo_bytes = (data / "korea_provinces.json").read_bytes()
    features = decode(geo_bytes)["features"]
    names = [(f["properties"]["code"], f["properties"]["name"]) for f in features]
    require(sorted(names) == sorted((k, v[0]) for k, v in PROVINCES.items()),
            "Province codes or names differ from the reference")
    require(hashlib.sha256(geo_bytes).hexdigest() == BOUNDARY_SHA256, "Boundary geometry changed")
    # Parse the generated constant as data. Never execute a candidate release.
    script = (output / "release-version.js").read_text(encoding="utf-8").strip()
    prefix = "const ReleaseVersion = Object.freeze("
    require(script.startswith(prefix) and script.endswith(");"), "Malformed release version")
    version = decode(script[len(prefix):-2])
    require(version["revision"] == rev, "Incorrect browser revision")
    for key, raw in (("researchIntegrity", score_bytes), ("boundaryIntegrity", geo_bytes)):
        digest = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")
        require(version[key] == "sha256-" + digest, f"Incorrect browser integrity: {key}")


def verify_bundle(output):
    manifest = decode((output / "data/release_manifest.json").read_bytes())
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(manifest["revision"] == head, "Stale release revision")
    verify_regional_files(output, head)
    entries = manifest["files"]
    paths = {p.relative_to(output).as_posix(): p for p in output.rglob("*") if p.is_file()}
    paths.pop("data/release_manifest.json")
    require(paths.keys() == entries.keys(), "Release inventory mismatch")
    for name, path in paths.items():
        raw = path.read_bytes()
        require(entries[name] == {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)},
                f"Release file mismatch: {name}")
    return {"status": "passed", "revision": head, "archive_sha256": ARCHIVE_SHA256,
            "offices": len(OFFICES), "provinces": len(PROVINCES), "files": len(paths),
            "scope": "archived score preservation, weighted totals, grades, boundaries and file hashes"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    try:
        print(json.dumps(verify_bundle(parser.parse_args().dist), ensure_ascii=False, indent=2))
    except (KeyError, TypeError, ValueError, OSError, ArithmeticError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"status": "failed", "reason": str(exc)}, ensure_ascii=False))
        sys.exit(1)

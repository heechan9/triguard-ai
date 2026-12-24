"""Fetch one allowlisted page or inspect a saved HTML file. Write one new JSON report."""
import argparse
from pathlib import Path

from modules.source_fetch import fetch
from modules.source_watch import DEFAULT_TERMS, MAX_BYTES, SOURCES, inspect_page
from scripts.replay_io import publish


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=SOURCES)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Check robots.txt and fetch one public page.")
    mode.add_argument("--html", type=Path, help="Use a saved UTF-8 page with no network access.")
    parser.add_argument("--terms", help="Comma-separated title terms for press only.")
    parser.add_argument("--out", type=Path, required=True, help="New .json path.")
    args = parser.parse_args()
    if args.terms is not None and args.source != "press":
        parser.error("--terms is for press only")
    if args.out.suffix.lower() != ".json" or args.out.exists():
        parser.error("Use a new .json file.")
    try:
        if args.live:
            raw, stamp = fetch(args.source)
        else:
            with args.html.open("rb") as f:
                raw = f.read(MAX_BYTES + 1)
            stamp = None
        report = inspect_page(args.source, raw, fetched_at=stamp,
                              terms=DEFAULT_TERMS if args.terms is None else args.terms)
        publish(args.out, report)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.source == "population":
        print(f"{report['month']} · 시도 {report['region_count']}개 · 대조 보류 {report['unmatched']}건")
    else:
        print(f"제목 {len(report['rows'])}건 · 키워드 일치 {len(report['keywords']['matches'])}건")
    print("검토용 JSON 저장 완료", args.out)


if __name__ == "__main__":
    main()

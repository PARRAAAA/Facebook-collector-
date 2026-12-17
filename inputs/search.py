"""Search phone listings using QMC's Marketplace collector interface.

Usage: uv run python -m inputs.search "iphone 13" vancouver CA
"""

import argparse
import json
import logging
from pathlib import Path

from inputs.collectors.facebook_marketplace import _parse_html, collect


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect Facebook Marketplace phone listings.")
    parser.add_argument("query", help='Phone search, e.g. "iphone 13" or "samsung s24"')
    parser.add_argument("city", nargs="?", default="vancouver", help="Marketplace city slug or numeric ID")
    parser.add_argument("country", nargs="?", type=str.upper, choices=("CA", "US"), default="CA")
    parser.add_argument("--filter", dest="title_filter", help="Case-insensitive text required in the title")
    parser.add_argument("--min-price", type=int, default=0, help="Minimum price in original currency (default: 0)")
    parser.add_argument("--max-price", type=int, help="Maximum price in original currency")
    parser.add_argument("--include-accessories", action="store_true", help="Disable accessory/service title filtering")
    parser.add_argument("--session-dir", type=Path, help="Existing Facebook browser profile (default: data/fb_session)")
    parser.add_argument("--html", type=Path, help="Parse a saved HTML snapshot without opening a browser")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of the readable listing list")
    parser.add_argument("--output", type=Path, help="Also save results to a JSON file")
    args = parser.parse_args()
    if args.min_price < 0 or (args.max_price is not None and args.max_price < args.min_price):
        parser.error("Require 0 <= --min-price <= --max-price.")
    if not args.query.strip():
        parser.error("query must not be empty")

    logging.basicConfig(level=logging.INFO, format="[fb] %(message)s")
    filters = dict(
        min_price=args.min_price, max_price=args.max_price,
        include_accessories=args.include_accessories,
    )
    try:
        if args.html:
            results = _parse_html(args.html.read_text(encoding="utf-8"), args.country, **filters)
        else:
            results = collect(args.query, args.city, args.country, session_dir=args.session_dir, **filters)
        if args.title_filter:
            results = [r for r in results if args.title_filter.casefold() in r.raw_title.casefold()]
        results.sort(key=lambda r: r.original_price if r.original_price is not None else float("inf"))
        payload = json.dumps([r.model_dump(mode="json") for r in results], ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload + "\n", encoding="utf-8")
    except Exception as exc:
        parser.exit(1, f"Collection failed: {exc}\n")

    if args.json:
        print(payload)
    else:
        print(f"\n{len(results)} matches:\n")
        for index, result in enumerate(results, 1):
            amount = f"{result.original_price:,}" if result.original_price is not None else "unknown"
            print(f"{index}. {result.raw_title} — {result.original_currency} {amount}")
            if result.raw_location:
                print(f"   {result.raw_location}")
            print(f"   {result.url}\n")
        if args.output:
            print(f"Saved to {args.output}")


if __name__ == "__main__":
    main()

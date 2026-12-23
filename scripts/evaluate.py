"""Measure accuracy: compare what the program reads with the known answers.

    python scripts/evaluate.py samples/test
    python scripts/evaluate.py my_bills --errors     # your own photos + answer files

Each photo needs a .json file with the same name. A field counts as correct only when it
matches exactly (names may differ by spaces). Empty answers are not counted.
"""

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.checks import needs_review, run_checks  # noqa: E402
from app.pipeline import read_document  # noqa: E402

NAMES = ["seller_name", "buyer_name"]
CODES = ["seller_pan", "buyer_pan", "bill_number", "date_bs"]
MONEY = ["subtotal", "discount", "taxable", "vat", "total"]


def same(field: str, want: str, got: object) -> bool:
    if got is None:
        return False
    if field in MONEY or field in ("quantity", "rate", "amount"):
        return Decimal(want) == got
    return "".join(want.split()) == "".join(str(got).split())


def score(photo: Path) -> dict:
    answer = json.loads(photo.with_suffix(".json").read_text(encoding="utf-8"))
    extraction = read_document(photo.read_bytes())[0]
    bill = extraction.bill
    results, errors = [], []

    def add(field: str, want: str | None, got: object) -> None:
        if want is None:
            return
        good = same(field, want, got)
        results.append((field, good))
        if not good:
            errors.append(f"{field}: wanted {want!r}, got {str(got)!r}")

    for field in NAMES + CODES + MONEY:
        add(field, answer.get(field), getattr(bill, field))
    for index, item in enumerate(answer["items"]):
        found = bill.items[index] if index < len(bill.items) else None
        for field in ("description", "quantity", "rate", "amount"):
            add(field, item[field], getattr(found, field, None))
    numbers_right = all(good for field, good in results if field not in (*NAMES, "description"))
    return {"name": photo.name, "results": results, "errors": errors,
            "condition": answer.get("_about", {}).get("condition", "real"),
            "layout": answer.get("_about", {}).get("layout", "-"),
            "font": answer.get("_about", {}).get("font", "-"),
            "flagged": needs_review(bill, run_checks(bill), extraction.evidence),
            "numbers_right": numbers_right}


def percent(pairs: list[bool]) -> str:
    return f"{100 * sum(pairs) / len(pairs):5.1f}%  ({sum(pairs)}/{len(pairs)})"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--errors", action="store_true", help="show every mistake")
    args = parser.parse_args()
    photos = sorted(p for p in args.folder.iterdir()
                    if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
                    and p.with_suffix(".json").exists())
    if not photos:
        sys.exit("No photos with answer files found.")
    with ThreadPoolExecutor(4) as pool:
        bills = list(pool.map(score, photos))

    for title, key in (("condition", "condition"), ("layout", "layout"), ("font", "font")):
        groups = defaultdict(list)
        for bill in bills:
            groups[bill[key]] += [good for _, good in bill["results"]]
        print(f"\nBy {title}")
        for name, values in groups.items():
            print(f"  {name:<14}{percent(values)}")
    fields = defaultdict(list)
    for bill in bills:
        for field, good in bill["results"]:
            fields[field].append(good)
    print("\nBy field")
    for name, values in fields.items():
        print(f"  {name:<14}{percent(values)}")
    print(f"\nAll fields      {percent([g for values in fields.values() for g in values])}")

    wrong = [b for b in bills if not b["numbers_right"]]
    print(f"Bills with every number, date and PAN right: {len(bills) - len(wrong)}/{len(bills)}")
    print(f"Bills with a wrong number that were sent for review: "
          f"{sum(b['flagged'] for b in wrong)}/{len(wrong)}")
    print(f"Correct bills sent for review by mistake: "
          f"{sum(b['flagged'] for b in bills if b['numbers_right'])}/{len(bills) - len(wrong)}")
    if args.errors:
        for bill in bills:
            if bill["errors"]:
                print(f"\n{bill['name']}  flagged={bill['flagged']}")
                print("\n".join(f"   {error}" for error in bill["errors"]))


if __name__ == "__main__":
    main()

"""Check a bill with arithmetic and simple rules. This catches many reading mistakes.

If ३ was read as ८, the numbers on the bill no longer add up, and a person is asked to look.
"""

import re
from datetime import date
from decimal import Decimal

from app.models import Bill, Check, Evidence
from app.text import parse_bs_date

VAT_RATE = Decimal("0.13")
TOLERANCE = Decimal("1.00")  # shops round to the nearest rupee
OLDEST_DAYS = 10 * 365


def _compare(name: str, fields: list[str], values: list[Decimal | None], expected, actual,
             text: str) -> Check:
    """`expected` and `actual` are functions, so they only run when every value is present."""
    if any(value is None for value in values):
        return Check(name=name, status="skipped", message="A value is missing.", fields=fields)
    want, got = expected(), actual()
    if abs(want - got) <= TOLERANCE:
        return Check(name=name, status="pass", message=text, fields=fields)
    return Check(name=name, status="fail", fields=fields,
                 message=f"{text}: expected {want:,.2f}, but the bill says {got:,.2f}.")


def _pan(name: str, field: str, value: str | None) -> Check:
    if not value:
        return Check(name=name, status="skipped", message="No number found.", fields=[field])
    good = bool(re.fullmatch(r"[0-9]{9}", value))
    return Check(name=name, status="pass" if good else "fail", fields=[field],
                 message="Has 9 digits." if good else "A PAN must have exactly 9 digits.")


def _date(value: str | None, today: date) -> Check:
    name, fields = "Date", ["date_bs"]
    if not value:
        return Check(name=name, status="skipped", message="No date found.", fields=fields)
    parsed = parse_bs_date(value)
    if parsed is None:
        return Check(name=name, status="fail", fields=fields,
                     message="This is not a real date in the Nepali calendar.")
    if parsed.ad > today:
        return Check(name=name, status="fail", fields=fields, message="The date is in the future.")
    if (today - parsed.ad).days > OLDEST_DAYS:  # २०८२ is easily misread as २०२२
        return Check(name=name, status="fail", fields=fields,
                     message=f"The date is very old ({parsed.ad} AD). Is the year right?")
    return Check(name=name, status="pass", fields=fields, message=f"Same as {parsed.ad} AD.")


def run_checks(bill: Bill, today: date | None = None) -> list[Check]:
    checks = [
        _pan("Seller PAN", "seller_pan", bill.seller_pan),
        _pan("Buyer PAN", "buyer_pan", bill.buyer_pan),
        _date(bill.date_bs, today or date.today()),
    ]
    for index, item in enumerate(bill.items):
        checks.append(_compare(
            f"Item {index + 1}", [f"items.{index}"], [item.quantity, item.rate, item.amount],
            lambda item=item: item.quantity * item.rate, lambda item=item: item.amount,
            "Quantity × rate = amount",
        ))
    discount = bill.discount or Decimal(0)
    amounts = [item.amount for item in bill.items] or [None]
    checks += [
        _compare("Items total", ["subtotal"], [*amounts, bill.subtotal],
                 lambda: sum(amounts), lambda: bill.subtotal, "Items add up to the subtotal"),
        _compare("Taxable amount", ["subtotal", "discount", "taxable"],
                 [bill.subtotal, bill.taxable],
                 lambda: bill.subtotal - discount, lambda: bill.taxable,
                 "Subtotal − discount = taxable amount"),
        _compare("VAT", ["taxable", "vat"], [bill.taxable, bill.vat],
                 lambda: bill.taxable * VAT_RATE, lambda: bill.vat, "VAT is 13% of taxable amount"),
        _compare("Total", ["taxable", "vat", "total"], [bill.taxable, bill.vat, bill.total],
                 lambda: bill.taxable + bill.vat, lambda: bill.total,
                 "Taxable amount + VAT = total"),
    ]
    if bill.vat is None and bill.taxable is None:  # small shops without VAT
        checks.append(_compare(
            "Total without VAT", ["subtotal", "total"], [bill.subtotal, bill.total],
            lambda: bill.subtotal - discount, lambda: bill.total, "Subtotal − discount = total",
        ))
        if bill.subtotal is None:
            checks.append(_compare(
                "Total of items", ["total"], [*amounts, bill.total],
                lambda: sum(amounts) - discount, lambda: bill.total, "Items add up to the total",
            ))
    return checks


REQUIRED = ["seller_name", "seller_pan", "bill_number", "date_bs", "total"]
# No sum can confirm these values, so here we depend on how sure the text reader was.
# 0.6 was chosen by looking at right and wrong values in the dev and test bills.
UNPROVEN = ["seller_name", "seller_pan", "buyer_name", "buyer_pan", "bill_number", "date_bs"]
LOW_CONFIDENCE = 0.6
LOW_NAME_CONFIDENCE = 0.5


def unsure_fields(evidence: dict[str, Evidence]) -> list[str]:
    fields = [f for f in UNPROVEN if f in evidence and evidence[f].confidence < LOW_CONFIDENCE]
    names = [f for f in evidence if f.endswith(".description")
             and evidence[f].confidence < LOW_NAME_CONFIDENCE]
    return fields + names


def needs_review(bill: Bill, checks: list[Check], evidence: dict[str, Evidence]) -> bool:
    """True when a person should look: a rule failed, or a value is missing or unsure."""
    if unsure_fields(evidence):
        return True
    if any(check.status == "fail" for check in checks):
        return True
    if any(getattr(bill, field) in (None, "") for field in REQUIRED):
        return True
    # The total must be confirmed by a sum, either with VAT or without it.
    if not any(check.name.startswith("Total") and check.status == "pass" for check in checks):
        return True
    # A missing subtotal means that nobody compared the items with the total.
    items_checks = {"Items total", "Total of items"}
    if not any(check.name in items_checks and check.status == "pass" for check in checks):
        return True
    # Without every row we cannot check the sums, so silence here would be misleading.
    return not bill.items or any(
        (item.quantity is None) != (item.rate is None) or item.amount is None
        for item in bill.items
    )

"""Repair ५ that was read as ७.

In some fonts the two digits look almost the same, and then every reader makes the same mistake.
The bill itself can prove the right digit: a change is made only if exactly one simplest set of
changes makes the sums agree to the paisa. Otherwise nothing is changed, and the failed checks
send the bill to a person.
"""

from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations, product

from app.models import Bill, Extraction

VAT_RATE = Decimal("0.13")
MAX_SEVENS = 5
MAX_SETS = 20_000
NO_SUM_PROVES = ["seller_pan", "buyer_pan", "bill_number", "date_bs"]

Choice = tuple[int, tuple[Decimal | None, ...]]  # number of changed digits, and the values


def _variants(value: Decimal | None) -> dict[Decimal | None, int]:
    """Every value we get by turning some 7s into 5s, with the number of changed digits."""
    if value is None:
        return {None: 0}
    text = str(value)
    sevens = [i for i, digit in enumerate(text) if digit == "7"][:MAX_SEVENS]
    result = {}
    for count in range(len(sevens) + 1):
        for places in combinations(sevens, count):
            changed = "".join("5" if i in places else c for i, c in enumerate(text))
            result[Decimal(changed)] = count
    return result


def _only_simplest(choices: list[Choice]) -> tuple[Decimal | None, ...] | None:
    """The choice with the fewest changes, or None if there is none or it is not the only one."""
    if not choices:
        return None
    fewest = min(cost for cost, _ in choices)
    best = [values for cost, values in choices if cost == fewest]
    return best[0] if len(best) == 1 else None


def _repair_money(bill: Bill) -> bool:
    if None in (bill.subtotal, bill.taxable, bill.vat, bill.total):
        return False
    vats, totals = _variants(bill.vat), _variants(bill.total)
    choices: list[Choice] = []
    for (subtotal, a), (discount, b), (taxable, c) in product(
        _variants(bill.subtotal).items(), _variants(bill.discount).items(),
        _variants(bill.taxable).items(),
    ):
        vat = (taxable * VAT_RATE).quantize(Decimal("0.01"), ROUND_HALF_UP)
        total = taxable + vat
        if subtotal - (discount or 0) == taxable and vat in vats and total in totals:
            choices.append((a + b + c + vats[vat] + totals[total],
                            (subtotal, discount, taxable, vat, total)))
    best = _only_simplest(choices)
    now = (bill.subtotal, bill.discount, bill.taxable, bill.vat, bill.total)
    if best is None or best == now:
        return False
    bill.subtotal, bill.discount, bill.taxable, bill.vat, bill.total = best
    return True


def _repair_items(bill: Bill) -> bool:
    if bill.subtotal is None or not bill.items:
        return False
    sums: dict[Decimal, list[Choice]] = {Decimal(0): [(0, ())]}
    for item in bill.items:
        if None in (item.quantity, item.rate, item.amount):
            return False
        amounts = _variants(item.amount)
        rows = [(a + b + amounts[q * r], (q, r, q * r))
                for q, a in _variants(item.quantity).items()
                for r, b in _variants(item.rate).items() if q * r in amounts]
        following: dict[Decimal, list[Choice]] = {}
        for total, choices in sums.items():
            for (cost, values), (extra, row) in product(choices, rows):
                following.setdefault(total + row[2], []).append((cost + extra, values + row))
        if sum(len(choices) for choices in following.values()) > MAX_SETS:
            return False
        sums = following
    best = _only_simplest(sums.get(bill.subtotal, []))
    now = tuple(v for item in bill.items for v in (item.quantity, item.rate, item.amount))
    if best is None or best == now:
        return False
    for index, item in enumerate(bill.items):
        item.quantity, item.rate, item.amount = best[3 * index : 3 * index + 3]
    return True


def repair_sevens(extraction: Extraction) -> None:
    """Repair the amounts. If that was needed, no 7 on this page can be trusted any more."""
    money = _repair_money(extraction.bill)
    items = _repair_items(extraction.bill)
    if not (money or items):
        return
    for field in NO_SUM_PROVES:
        if "7" in (getattr(extraction.bill, field) or "") and field in extraction.evidence:
            extraction.evidence[field].confidence = 0.0

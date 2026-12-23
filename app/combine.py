"""Combine several readings of the same bill into one.

Different clean-up settings make different mistakes, so we read a bill more than once:
  * PAN, date and bill number: the most common answer wins; valid ones go first
  * names: the reading that is most like all the others wins
  * items: rows at the same height are compared; numbers that multiply correctly win
  * money: among the values that were actually read, take the set that adds up best

Values come from the photo, not from a calculation. Two known reading mistakes are repaired, and
only if the sums on the bill then agree: a lost decimal point (४५.०० read as ४५००), and ५ read
as ७ (see lookalike.py).
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import product

from rapidfuzz import fuzz

from app.checks import run_checks
from app.lookalike import repair_sevens
from app.models import Bill, Evidence, Extraction, Item
from app.text import parse_bs_date

INFO_FIELDS = ["seller_name", "seller_pan", "buyer_name", "buyer_pan", "bill_number", "date_bs"]
MONEY_FIELDS = ["subtotal", "discount", "taxable", "vat", "total"]
ROW_FIELDS = ["quantity", "rate", "amount"]
VALID = {
    "seller_pan": lambda value: re.fullmatch(r"[0-9]{9}", value) is not None,
    "buyer_pan": lambda value: re.fullmatch(r"[0-9]{9}", value) is not None,
    "bill_number": lambda value: re.fullmatch(r"[\w/.-]*[0-9][\w/.-]*", value) is not None,
    "date_bs": lambda value: parse_bs_date(value) is not None,
}


def _score(bill: Bill) -> int:
    statuses = [check.status for check in run_checks(bill)]
    return statuses.count("pass") - statuses.count("fail")


def _row_adds_up(item: Item) -> bool:
    if None in (item.quantity, item.rate, item.amount):
        return False
    return abs(item.quantity * item.rate - item.amount) <= Decimal("1")


def _choose_text(found: list[tuple[str, float]]) -> tuple[str, float]:
    """Choose the reading that is most like all the others.

    `found` has (text, confidence) pairs. Returns the text and how much the readings agree.
    With long names every reading may have a different small mistake, so counting only equal
    answers is not enough.
    """
    def support(text: str) -> float:
        key = "".join(text.split())
        total = sum(weight * (fuzz.ratio(key, "".join(other.split())) / 100) ** 3
                    for other, weight in found)
        mixed = re.search("[a-zA-Z]", text) and re.search("[\u0904-\u0939]", text)
        return total * (0.7 if mixed else 1)  # 'HAT हार्डवेयर' is usually a mistake

    best = max((text for text, _ in found), key=support)
    return best, support(best) / sum(weight for _, weight in found)


def _choose_info(field: str, readings: list[Extraction], result: Extraction) -> None:
    found = [r for r in readings if getattr(r.bill, field) is not None]
    is_valid = VALID.get(field)
    if is_valid:
        found = [r for r in found if is_valid(getattr(r.bill, field))] or found
    if not found:
        return
    pairs = [(getattr(r.bill, field), 0.1 + r.evidence[field].confidence) for r in found]
    if field.endswith("_name"):
        value, _ = _choose_text(pairs)
    else:
        weights: Counter = Counter()
        for candidate, weight in pairs:
            weights[candidate] += weight
        value = weights.most_common(1)[0][0]
    same = [r for r in found if getattr(r.bill, field) == value]
    setattr(result.bill, field, value)
    evidence = max((r.evidence[field] for r in same), key=lambda e: e.confidence).model_copy()
    # Disagreement between readings is a reason to be less sure.
    evidence.confidence = round(evidence.confidence * (0.5 + len(same) / len(readings) / 2), 3)
    result.evidence[field] = evidence


def _without_lost_dot(value: Decimal | None) -> Decimal | None:
    """४५.०० is sometimes read as ४५००. Return 45.00 for 4500, and None if that cannot be."""
    if value is None or value < 100 or value.as_tuple().exponent != 0:
        return None  # 1847.00 was read with its dot, so nothing is lost
    return (value / 100).quantize(Decimal("0.01"))


def _options(votes: Counter) -> list[Decimal | None]:
    """The most common answers, then the same answers with a lost decimal point put back."""
    common = [value for value, _ in votes.most_common(4)]
    repaired = [fixed for v in common if (fixed := _without_lost_dot(v)) and fixed not in common]
    return [*common, *repaired[:2]] or [None]


@dataclass(frozen=True)
class _Row:
    item: Item
    place: Evidence
    name: Evidence

    @property
    def middle(self) -> float:
        return self.place.box.y + self.place.box.h / 2


def _group_rows(readings: list[Extraction]) -> list[list[_Row]]:
    """Put readings of the same table row together, using their height on the page."""
    rows = [_Row(item, r.evidence[f"items.{i}"], r.evidence[f"items.{i}.description"])
            for r in readings for i, item in enumerate(r.bill.items)]
    rows.sort(key=lambda row: row.middle)
    groups: list[list[_Row]] = []
    for row in rows:
        if groups:
            first = groups[-1][0]
            if abs(row.middle - first.middle) < 0.6 * max(row.place.box.h, first.place.box.h):
                groups[-1].append(row)
                continue
        groups.append([row])
    return groups


def _choose_numbers(group: list[_Row]) -> dict[str, Decimal | None]:
    """Choose quantity, rate and amount, which may come from different readings.

    Three separate values that multiply correctly are strong proof that each was read right.
    """
    votes = [Counter(v for row in group if (v := getattr(row.item, field)) is not None)
             for field in ROW_FIELDS]
    options = [_options(vote) for vote in votes]

    def quality(values: tuple) -> tuple[bool, int]:
        trial = Item(**dict(zip(ROW_FIELDS, values, strict=True)))
        return _row_adds_up(trial), sum(vote[v] for vote, v in zip(votes, values, strict=True))

    return dict(zip(ROW_FIELDS, max(product(*options), key=quality), strict=True))


def _choose_items(readings: list[Extraction], result: Extraction) -> None:
    for group in _group_rows(readings):
        item = Item(**_choose_numbers(group))
        if not _row_adds_up(item) and len(group) <= len(readings) / 4:
            continue  # rarely seen and does not add up: probably noise
        item.description, agreement = _choose_text(
            [(row.item.description, 0.1 + row.name.confidence) for row in group])
        place = f"items.{len(result.bill.items)}"
        result.evidence[place] = max((r.place for r in group), key=lambda e: e.confidence)
        name = max((r.name for r in group if r.item.description == item.description),
                   key=lambda e: e.confidence).model_copy()
        name.confidence = round(name.confidence * agreement, 3)
        result.evidence[f"{place}.description"] = name
        result.bill.items.append(item)


def _choose_money(readings: list[Extraction], result: Extraction) -> None:
    votes = {f: Counter(v for r in readings if (v := getattr(r.bill, f)) is not None)
             for f in MONEY_FIELDS}
    options = [_options(votes[f])[:4] for f in MONEY_FIELDS]  # at most 5 * 4**4 sets to try
    if votes["discount"]:
        options[MONEY_FIELDS.index("discount")].append(None)

    def quality(values: tuple) -> tuple[int, int]:
        trial = result.bill.model_copy(update=dict(zip(MONEY_FIELDS, values, strict=True)))
        support = sum(votes[f][v] for f, v in zip(MONEY_FIELDS, values, strict=True)
                      if v is not None)
        return _score(trial), support

    for field, value in zip(MONEY_FIELDS, max(product(*options), key=quality), strict=True):
        if value is None:
            continue
        setattr(result.bill, field, value)
        result.evidence[field] = next(
            r.evidence[field] for r in readings
            if value in (read := getattr(r.bill, field), _without_lost_dot(read))
        )


def _repair_rows(bill: Bill) -> None:
    """1 x 4500 = 4500 looks right even if both dots were lost. The total shows the truth."""
    target = bill.subtotal if bill.subtotal is not None else bill.total
    if target is None or any(item.amount is None for item in bill.items):
        return
    choices = []
    for item in bill.items:
        amount = _without_lost_dot(item.amount)
        choice = [(item.rate, item.amount)]
        if amount is not None:
            choice.append((_without_lost_dot(item.rate) or item.rate, amount))
        choices.append(choice)
    if sum(len(choice) > 1 for choice in choices) > 10:
        return  # too many possibilities to be a proof
    # The first set is "change nothing", so correct rows always stay as they are.
    for rows in product(*choices):
        if abs(sum(amount for _, amount in rows) - target) <= 1:
            for item, (rate, amount) in zip(bill.items, rows, strict=True):
                item.rate, item.amount = rate, amount
            return


def combine(readings: list[Extraction], headings: Sequence[Extraction] = ()) -> Extraction:
    """`headings` are extra readings of the top of the page, used only for the seller's name."""
    ranked = sorted(readings, key=lambda r: (_score(r.bill), len(r.evidence)), reverse=True)
    result = Extraction(bill=Bill(), text=ranked[0].text)
    for field in INFO_FIELDS:
        _choose_info(field, [*ranked, *headings] if field == "seller_name" else ranked, result)
    _choose_items(ranked, result)
    _choose_money(ranked, result)
    _repair_rows(result.bill)
    repair_sevens(result)
    return result

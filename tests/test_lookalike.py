from decimal import Decimal

from app.checks import needs_review, run_checks
from app.lookalike import repair_sevens
from app.models import Item
from tests.helpers import make_bill, make_extraction


def money(text):
    return Decimal(text)


def bill_with_fives():
    items = [Item(description="टेबल", quantity=1, rate=money("5402.00"), amount=money("5402.00")),
             Item(description="मह", quantity=7, rate=money("875.00"), amount=money("6125.00"))]
    return make_bill(items=items, subtotal=money("11527.00"), discount=None,
                     taxable=money("11527.00"), vat=money("1498.51"), total=money("13025.51"))


def read_as_sevens(bill):
    def change(value):
        return None if value is None else Decimal(str(value).replace("5", "7"))

    fields = ("subtotal", "discount", "taxable", "vat", "total")
    items = [Item(description=i.description, quantity=change(i.quantity), rate=change(i.rate),
                  amount=change(i.amount)) for i in bill.items]
    return bill.model_copy(update={**{f: change(getattr(bill, f)) for f in fields},
                                   "items": items})


def test_sums_prove_which_sevens_were_fives():
    extraction = make_extraction(read_as_sevens(bill_with_fives()))
    repair_sevens(extraction)
    assert extraction.bill == bill_with_fives()  # the real 7 in quantity and 875 stays
    # The PAN and the date contain a 7 or may do so; no sum proves them, so a person must look.
    assert extraction.evidence["seller_pan"].confidence == 0
    assert needs_review(extraction.bill, run_checks(extraction.bill), extraction.evidence)


def test_a_correct_bill_is_not_touched():
    extraction = make_extraction(bill_with_fives())
    before = extraction.model_copy(deep=True)
    repair_sevens(extraction)
    assert extraction == before


def test_nothing_changes_without_proof():
    wrong = read_as_sevens(bill_with_fives()).model_copy(update={"total": money("99999.00")})
    extraction = make_extraction(wrong.model_copy(deep=True))
    repair_sevens(extraction)
    assert extraction.bill.total == money("99999.00")
    assert needs_review(extraction.bill, run_checks(extraction.bill), extraction.evidence)

from datetime import date
from decimal import Decimal

import pytest

from app.checks import needs_review, run_checks, unsure_fields
from app.combine import combine
from app.models import Bill, Item
from tests.helpers import make_bill, make_extraction

TODAY = date(2026, 12, 23)


def failed(bill):
    return {check.name for check in run_checks(bill, TODAY) if check.status == "fail"}


def test_a_correct_bill_passes_every_check():
    bill = make_bill()
    checks = run_checks(bill, TODAY)
    assert {check.status for check in checks} == {"pass"}
    assert not needs_review(bill, checks, make_extraction(bill).evidence)


@pytest.mark.parametrize(("change", "name"), [
    ({"seller_pan": "30123456"}, "Seller PAN"),
    ({"buyer_pan": "2012345678"}, "Buyer PAN"),
    ({"date_bs": "2082-13-01"}, "Date"),
    ({"date_bs": "2084-01-01"}, "Date"),  # in the future
    ({"date_bs": "2022-09-08"}, "Date"),  # ८ misread as २
    ({"subtotal": Decimal(4900)}, "Items total"),
    ({"discount": None}, "Taxable amount"),
    ({"vat": Decimal(535)}, "VAT"),
    ({"total": Decimal(5035)}, "Total"),
    ({"items": [Item(description="चामल", quantity=3, rate=1850, amount=3700)]}, "Item 1"),
])
def test_each_mistake_is_caught(change, name):
    assert name in failed(make_bill(**change))


def test_rounding_to_the_nearest_rupee_is_allowed():
    assert failed(make_bill(total=Decimal("5085.90"))) == set()


def test_bill_without_vat():
    bill = make_bill(taxable=None, vat=None, total=Decimal(4500))
    checks = run_checks(bill, TODAY)
    assert not needs_review(bill, checks, {})
    assert "Total without VAT" in failed(make_bill(taxable=None, vat=None))


@pytest.mark.parametrize("change", [
    {"total": None}, {"items": []}, {"seller_name": None}, {"subtotal": None, "taxable": None},
    {"items": [Item(description="चामल", rate=1850, amount=4600)]},
])
def test_missing_values_are_sent_for_review(change):
    bill = make_bill(**change)
    assert needs_review(bill, run_checks(bill, TODAY), {})


def test_an_unsure_value_is_sent_for_review_even_when_the_sums_are_right():
    bill = make_bill()
    evidence = make_extraction(bill, confidence=0.4).evidence
    assert needs_review(bill, run_checks(bill, TODAY), evidence)


def test_combine_prefers_the_values_that_add_up():
    good = make_extraction()
    bad = make_extraction(make_bill(total=Decimal(6085), date_bs="2082-19-08"))
    result = combine([bad, bad, good]).bill
    assert (result.total, result.date_bs) == (5085, "2082-09-08")


def test_combine_repairs_one_row_from_another_reading():
    wrong = Item(description="चामल", quantity=None, rate=1850, amount=3700)
    broken = make_extraction(make_bill(items=[wrong, make_bill().items[1]]))
    assert combine([broken, make_extraction()]).bill.items == make_bill().items


def test_combine_never_invents_a_value():
    # Total could be calculated here, but it was not read, so it must stay empty.
    assert combine([make_extraction(make_bill(total=None))] * 2).bill.total is None
    assert combine([make_extraction(Bill())] * 2).bill == Bill()


def test_disagreement_lowers_confidence():
    other = make_extraction(make_bill(seller_pan="291505556"))
    agreed = combine([make_extraction()] * 2).evidence["seller_pan"].confidence
    split = combine([make_extraction(), other]).evidence["seller_pan"].confidence
    assert split < agreed


def test_numbers_of_one_row_may_come_from_different_readings():
    no_quantity = Item(description="चामल", quantity=None, rate=1850, amount=3700)
    wrong_rate = Item(description="चामल", quantity=2, rate=1350, amount=3700)
    readings = [make_extraction(make_bill(items=[item, make_bill().items[1]]))
                for item in (no_quantity, no_quantity, wrong_rate)]
    assert combine(readings).bill.items[0].quantity == 2


def test_lost_decimal_point_is_repaired_only_when_the_sums_prove_it():
    items = [Item(description="कलम", quantity=1, rate=Decimal("45.00"), amount=Decimal("45.00"))]
    lost = [Item(description="कलम", quantity=1, rate=Decimal(4500), amount=Decimal(4500))]
    proof = combine([make_extraction(make_bill(items=lost, subtotal=Decimal("45.00")))])
    assert proof.bill.items == items
    no_proof = combine([make_extraction(make_bill(items=lost, subtotal=Decimal(4500)))])
    assert no_proof.bill.items == lost


def test_name_closest_to_all_readings_wins():
    names = ["नमुना ट्रेडर्स", "नमना ट्रेडर्स", "नमुना ट्रेडर", "नमुना ट्रेडर्स"]
    readings = [make_extraction(make_bill(seller_name=name)) for name in names]
    assert combine(readings).bill.seller_name == "नमुना ट्रेडर्स"


def test_unsure_item_name_is_reported():
    assert "items.0.description" in unsure_fields(make_extraction(confidence=0.3).evidence)
    assert unsure_fields(make_extraction(confidence=0.9).evidence) == []


def test_receipt_with_only_amounts_is_checked_against_the_total():
    items = [Item(description="Exam Fee", amount=300), Item(description="Tie", amount=75)]
    empty = {"subtotal": None, "discount": None, "taxable": None, "vat": None}
    good = make_bill(items=items, total=Decimal(375), **empty)
    assert not needs_review(good, run_checks(good, TODAY), {})
    assert "Total of items" in failed(make_bill(items=items, total=Decimal(400), **empty))


def test_several_lost_decimal_points():
    items = [Item(description="a", amount=Decimal(value)) for value in ("2000.00", "40000", "300")]
    bill = make_bill(items=items, total=Decimal("2700.00"), subtotal=None, discount=None,
                     taxable=None, vat=None)
    amounts = [item.amount for item in combine([make_extraction(bill)]).bill.items]
    assert amounts == [2000, 400, 300]

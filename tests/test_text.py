from datetime import date
from decimal import Decimal

import pytest

from app.text import label_key, parse_amount, parse_bs_date, parse_pan


@pytest.mark.parametrize(("text", "expected"), [
    ("१,२३,४५६.७८", "123456.78"),
    ("रु.५००", "500"),
    ("500/-", "500"),
    ("५७,२७१,००", "57271.00"),  # the last dot was read as a comma
    ("१.६७८.००", "1678.00"),  # the comma was read as a dot
    ("४५.०", "45.0"),
    ("१र,०००.००", "12000.00"),  # २ was read as the letter र
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "चामल", "र", "१२-३४", "--", ".", "रु."])
def test_parse_amount_refuses_unclear_text(text):
    assert parse_amount(text) is None


def test_parse_date_gives_both_calendars():
    parsed = parse_bs_date("मिति: २०८३/०९/०८")
    assert parsed.bs == "2083-09-08"
    assert parsed.ad == date(2026, 12, 23)


@pytest.mark.parametrize("text", ["2082-13-01", "2082-01-40", "9999-01-01", "hello", ""])
def test_parse_date_refuses_impossible_dates(text):
    assert parse_bs_date(text) is None


def test_pan_and_label_key():
    assert parse_pan("३०१ २३४ ५६७") == "301234567"
    assert parse_pan("none") is None
    assert label_key(" कुल  जम्मा: ") == label_key("कुलजम्मा")

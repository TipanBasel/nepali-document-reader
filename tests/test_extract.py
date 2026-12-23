from decimal import Decimal

from app.extract import extract_bill
from app.ocr import Word, group_lines, split_at_colon, use_digits_from
from tests.helpers import make_lines

BILL = make_lines(
    "नमुना ट्रेडर्स", "स्थायी लेखा नं.: ३०१२३४५६७", "कर बीजक",
    "बीजक नं.: १०४५ मिति: २०८२/०९/०८", "क्रेताको नाम: राम थापा", "स्थायी लेखा नं.: २०१२३४५६७",
    "क्र.सं. विवरण परिमाण दर रकम", "१ चामल २ १,८५०.०० ३,७००.००", "२ चिया पत्ती ५ १८०.०० ९००.००",
    "जम्मा ४,६००.००", "छुट १००.००", "करयोग्य रकम ४,५००.००", "मूल्य अभिवृद्धि कर (१३%) ५८५.००",
    "कुल जम्मा रु. ५,०८५.००",
)


def test_reads_a_whole_bill():
    bill = extract_bill(BILL, 1000, 1000).bill
    assert (bill.seller_name, bill.seller_pan) == ("नमुना ट्रेडर्स", "301234567")
    assert (bill.buyer_name, bill.buyer_pan) == ("राम थापा", "201234567")
    assert (bill.bill_number, bill.date_bs) == ("1045", "2082-09-08")
    assert [item.description for item in bill.items] == ["चामल", "चिया पत्ती"]
    assert (bill.items[1].quantity, bill.items[1].amount) == (5, 900)
    assert (bill.subtotal, bill.discount, bill.taxable) == (4600, 100, 4500)
    assert (bill.vat, bill.total) == (585, 5085)


def test_label_with_a_spelling_mistake_is_still_found():
    bill = extract_bill(make_lines("करयाग्य रकम ४,५००.००"), 1000, 1000).bill
    assert bill.taxable == Decimal(4500)


def test_english_labels():
    lines = make_lines("PAN No.: ३०१२३४५६७", "Customer Name: राम थापा", "Grand Total रु. ५००.००")
    bill = extract_bill(lines, 1000, 1000).bill
    assert (bill.seller_pan, bill.buyer_name, bill.total) == ("301234567", "राम थापा", 500)


def test_missing_values_stay_empty():
    bill = extract_bill(make_lines("केही छैन यहाँ"), 1000, 1000).bill
    assert bill.total is None and bill.seller_pan is None and bill.items == []
    assert extract_bill([], 1000, 1000).bill.total is None


def test_impossible_date_is_kept_for_a_person_to_fix():
    assert extract_bill(make_lines("मिति: २०८२/१३/४५"), 1000, 1000).bill.date_bs == "2082/13/45"


def test_words_at_the_same_height_become_one_line():
    places = [("b", 200, 12), ("a", 10, 10), ("c", 10, 90)]
    words = [Word(text, 1, x, y, 50, 30) for text, x, y in places]
    assert [[w.text for w in line] for line in group_lines(words)] == [["a", "b"], ["c"]]


def test_joined_label_and_value_are_split():
    assert [w.text for w in split_at_colon(Word("मिति:२०८२", 1, 0, 0, 90, 30))] == ["मिति:", "२०८२"]


def test_nepali_digits_replace_the_word_at_the_same_place_only():
    english = [Word("Total", 1, 0, 0, 90, 30), Word("100", 1, 200, 0, 90, 30)]
    nepali = [Word("ठगा१", 1, 0, 0, 90, 30), Word("९००", 1, 201, 0, 90, 30)]
    assert [w.text for w in use_digits_from(english, nepali)] == ["Total", "९००"]


def test_address_is_not_the_seller_name():
    assert extract_bill(make_lines("पोखरा, नेपाल"), 1000, 1000).bill.seller_name is None


def test_mark_in_the_next_column_is_not_part_of_the_name():
    header = make_lines("विवरण परिमाण दर रकम")[0]
    places = [("३", 0), ("चिया", 100), ("पत्ती", 210), ("श्र", 600), ("१७३.००", 800),
              ("२,०७६.००", 1000)]
    row = [Word(text, 0.9, x, 50, 100, 30) for text, x in places]
    item = extract_bill([header, row], 1200, 1000).bill.items[0]
    assert (item.description, item.quantity, item.amount) == ("चिया पत्ती", None, 2076)


def test_a_number_cut_in_two_is_joined_but_columns_are_not():
    parts = [("७६,७३६", 0), ("००", 105), ("२४", 400), ("२०८", 600), ("२/०७/०९", 705)]
    line = group_lines([Word(text, 0.9, x, 0, 100, 30) for text, x in parts])[0]
    assert [word.text for word in line] == ["७६,७३६.००", "२४", "२०८२/०७/०९"]


def test_a_word_returned_twice_is_kept_once():
    words = [Word("फर्निचर", 0.5, 100, 0, 90, 30), Word("फर्निचर", 0.9, 105, 0, 90, 30)]
    assert [word.confidence for word in group_lines(words)[0]] == [0.9]


def test_sum_line_that_looks_like_a_table_heading():
    lines = make_lines("विवरण थान दर जम्मा रकम", "चामल २ ५०.०० १००.००", "जम्मा रकम १००.००")
    bill = extract_bill(lines, 1000, 1000).bill
    assert (bill.subtotal, len(bill.items)) == (100, 1)


def test_name_beside_another_label_is_complete():
    bill = extract_bill(make_lines("ग्राहक: मीना राई बिल मिति: २०८२/०९/०८"), 1000, 1000).bill
    assert (bill.buyer_name, bill.date_bs) == ("मीना राई", "2082-09-08")


def test_english_receipt_with_only_an_amount_column():
    lines = make_lines(
        "PAN: 301234567 Regd: 123/45", "Example Higher Secondary School", "Bill No: 00123",
        "Receipt Date: 2070/01/15", "Name: RAM THAPA Class: ONE", "SN Fee Descriptions Amount Rs",
        "1 Monthly Fee 2000.00", "2 Exam Fee 300.00", "Total Bill: 5000.00 Total 2300.00")
    bill = extract_bill(lines, 1000, 1000).bill
    assert (bill.seller_name, bill.seller_pan) == ("Example Higher Secondary School", "301234567")
    assert (bill.bill_number, bill.date_bs, bill.buyer_name) == ("00123", "2070-01-15", "RAM THAPA")
    assert [(i.description, i.rate, i.amount) for i in bill.items] == [
        ("Monthly Fee", None, 2000), ("Exam Fee", None, 300)]
    assert bill.total == 2300

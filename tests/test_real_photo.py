"""Read real image files with the real Tesseract. Slower than the other tests."""

import json
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.checks import run_checks
from app.ocr import OcrUnavailableError, Word, _setup
from app.pipeline import BadImageError, _is_english, _is_readable, load_image, read_document

SAMPLES = Path(__file__).resolve().parent.parent / "samples" / "dev"


def test_phone_rotation_is_applied():
    image = Image.new("RGB", (400, 300), "white")
    exif = image.getexif()
    exif[274] = 6  # "turn this photo by 90 degrees"
    data = BytesIO()
    image.save(data, "JPEG", exif=exif)
    assert load_image(data.getvalue()).shape[:2] == (400, 300)


def test_tiny_and_unsupported_images_are_refused():
    for size, kind in (((50, 50), "PNG"), ((400, 400), "GIF")):
        data = BytesIO()
        Image.new("RGB", size).save(data, kind)
        with pytest.raises(BadImageError):
            load_image(data.getvalue())


def test_tilted_photo_is_read_correctly():
    try:
        _setup()
    except OcrUnavailableError:
        pytest.skip("Tesseract is not installed")
    photo = SAMPLES / "02_A_photo.jpg"
    answer = json.loads(photo.with_suffix(".json").read_text(encoding="utf-8"))
    bill = read_document(photo.read_bytes())[0].bill
    assert bill.total == Decimal(answer["total"])
    assert (bill.seller_pan, bill.date_bs) == (answer["seller_pan"], answer["date_bs"])
    assert len(bill.items) == len(answer["items"])
    assert not [check for check in run_checks(bill) if check.status == "fail"]


def test_empty_photo_gives_an_empty_bill():
    try:
        _setup()
    except OcrUnavailableError:
        pytest.skip("Tesseract is not installed")
    data = BytesIO()
    Image.new("RGB", (600, 800), "white").save(data, "PNG")
    bill = read_document(data.getvalue())[0].bill
    assert bill.total is None and bill.items == []


def test_unreadable_page_is_not_guessed():
    sure, unsure = Word("चामल", 0.95, 0, 0, 9, 9), Word("fi", 0.4, 0, 0, 9, 9)
    assert _is_readable([[unsure, unsure], [sure, sure, unsure]])
    assert not _is_readable([[unsure, unsure, sure], []])


def test_language_of_the_digits():
    assert _is_english([Word("2070/01/15", 0.9, 0, 0, 9, 9)])
    assert not _is_english([Word("२०६९", 0.9, 0, 0, 9, 9), Word("13%", 0.9, 0, 0, 9, 9)])

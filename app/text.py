"""Helpers for Nepali text: digits, amounts, PAN numbers and Bikram Sambat dates."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import nepali_datetime

_TO_ASCII = str.maketrans("०१२३४५६७८९", "0123456789")
_INVISIBLE = re.compile("[\u200b\u200c\u200d\ufeff]")
_AMOUNT = re.compile(r"\d{1,3}(?:[,.]\d{2,3})*(?:[,.]\d{1,2})?|\d+(?:[,.]\d{1,2})?")
_DATE = re.compile(r"(\d{4})\s*[/\-.।|]\s*(\d{1,2})\s*[/\-.।|]\s*(\d{1,2})")


def ascii_digits(text: str) -> str:
    """Turn ०-९ into 0-9 so the rest of the code handles one kind of digit."""
    return text.translate(_TO_ASCII)


def fix_digits(text: str) -> str:
    """The letter र and the digit २ look alike. Inside a number, र must be २."""
    if re.fullmatch(r"[०-९0-9रे,./\-]+", text) and re.search(r"[०-९0-9]", text):
        return re.sub(r"रे?", "२", text)
    return text


def label_key(text: str) -> str:
    """Simplify text for comparing labels: no spaces, punctuation or invisible characters."""
    text = _INVISIBLE.sub("", text).lower()
    text = re.sub("[\u0900-\u0902\u0951-\u0954]", "", text)  # small dots are often misread: नं
    return re.sub(r"[\s:.,;|()\[\]_\-/'\"%०-९0-9]+", "", text)


def parse_amount(text: str) -> Decimal | None:
    """Read one amount such as 'रु. १,२३,४५६.७८' or '500/-'. None if it is not clear."""
    cleaned = ascii_digits(fix_digits(_INVISIBLE.sub("", text))).strip()
    cleaned = re.sub(r"^(रु|रू|rs|npr)\.?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"/[-=]?$", "", cleaned).strip(" |:;।")
    if not _AMOUNT.fullmatch(cleaned):
        return None
    # Commas and dots are easily confused by the text reader. In Nepali grouping
    # (1,23,456.00) the last whole-number group always has 3 digits, so a final group of
    # 1 or 2 digits must be the paisa, whichever mark is in front of it.
    whole, cents = cleaned, ""
    tail = re.search(r"[,.](\d{1,2})$", cleaned)
    if tail:
        whole, cents = cleaned[: tail.start()], tail.group(1)
    whole = re.sub(r"[,.]", "", whole)
    return Decimal(f"{whole}.{cents}" if cents else whole)


def parse_pan(text: str) -> str | None:
    """Return the digits of a PAN/VAT number. Its length is checked later, in checks.py."""
    text = ascii_digits(text)
    whole = re.search(r"(?<!\d)\d{9}(?!\d)", text)  # 'PAN: 301234567 Regd: 123/45'
    digits = whole.group() if whole else re.sub(r"\D", "", text)
    return digits or None


@dataclass(frozen=True)
class BsDate:
    """A Bikram Sambat date and the matching Gregorian date."""

    bs: str
    ad: date


def parse_bs_date(text: str) -> BsDate | None:
    """Read '२०८३/०९/०८'. None if no such day exists in the Nepali calendar."""
    match = _DATE.search(ascii_digits(fix_digits(text)))
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        ad = nepali_datetime.date(year, month, day).to_datetime_date()
    except (ValueError, KeyError, IndexError):
        return None
    return BsDate(bs=f"{year:04d}-{month:02d}-{day:02d}", ad=ad)

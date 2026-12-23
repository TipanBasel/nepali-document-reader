"""Turn lines of words into a Bill, using the labels printed on Nepali VAT bills.

The text reader makes small spelling mistakes, so labels are compared by similarity
(RapidFuzz) and not by exact match.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from rapidfuzz import fuzz

from app.models import Bill, Box, Evidence, Extraction, Item
from app.ocr import Line, Word
from app.text import ascii_digits, label_key, parse_amount, parse_bs_date, parse_pan

MIN_SIMILARITY = 74
MAX_LABEL_WORDS = 5

INFO_LABELS = {
    "pan": ["स्थायी लेखा नं", "स्थायी लेखा नम्बर", "पान नं", "पान", "मू अ कर नं", "PAN No", "PAN",
            "VAT No", "PAN VAT No", "करदाता दर्ता नं", "विक्रेताको करदाता दर्ता नं"],
    "buyer_pan": ["क्रेताको करदाता दर्ता नं", "क्रेताको स्थायी लेखा नं", "Buyer PAN", "Customer PAN"],
    "bill_number": ["बीजक नं", "बिजक नं", "बिल नं", "बिल नम्बर", "बीजक नम्बर", "Invoice No", "Bill No"],
    "date_bs": ["मिति", "बीजक मिति", "कारोबार मिति", "बिल मिति", "Date", "Miti", "Invoice Date"],
    "buyer_name": ["क्रेताको नाम", "ग्राहकको नाम", "खरिदकर्ताको नाम", "ग्राहक", "क्रेता", "Customer Name",
                   "Buyer Name", "Customer", "Name", "Received From"],
    "other": ["ठेगाना", "फोन", "फोन नं", "भुक्तानीको तरिका", "Address", "Phone",
              "Tel", "Email", "Regd", "Regd No", "Class", "Roll No", "Month", "Section",
              "Payment Mode"],
}
MONEY_LABELS = {
    "subtotal": ["जम्मा", "उप जम्मा", "जम्मा रकम", "Sub Total", "Subtotal"],
    "discount": ["छुट", "छूट", "छट", "छुट रकम", "Discount"],
    "taxable": ["करयोग्य रकम", "कर योग्य मूल्य", "Taxable Amount"],
    "vat": ["मूल्य अभिवृद्धि कर", "मू अ कर", "भ्याट", "भ्याट रकम", "VAT", "VAT Amount"],
    "total": ["कुल जम्मा", "कुल रकम", "कुल जम्मा रकम", "जम्मा भुक्तानी रकम", "कुल भुक्तानी रकम", "Grand Total",
              "Total Amount", "Net Amount", "Total"],
}
TABLE_HEADERS = ["विवरण", "सामानको विवरण", "परिमाण", "थान", "दर", "रकम", "जम्मा रकम",
                 "Particulars", "Description", "Qty", "Quantity", "Rate", "Amount"]
PRICE_HEADERS = ["परिमाण", "थान", "दर", "Qty", "Quantity", "Rate", "Unit Price"]
TITLES = ["कर बीजक", "बीजक", "Tax Invoice", "Invoice", "VAT Bill", "Receipt", "Bill"]


@dataclass(frozen=True)
class LabelHit:
    field: str
    start: int
    end: int  # index just after the label


def _best_label(text: str, labels: dict[str, list[str]]) -> tuple[str | None, float]:
    """Return the most similar label and its score (0-100)."""
    key = label_key(text)
    best: tuple[str | None, float] = (None, 0.0)
    for field, names in labels.items():
        for name in names:
            wanted = label_key(name)
            score = fuzz.ratio(key, wanted)
            # Very short labels such as "दर" or "PAN" must match almost exactly.
            if len(wanted) <= 4 and score < 85:
                continue
            if score > best[1]:
                best = (field, score)
    return best if best[1] >= MIN_SIMILARITY else (None, best[1])


def _joined(words: Sequence[Word]) -> str:
    return " ".join(word.text for word in words)


def _label_at(line: Line, position: int) -> tuple[float, LabelHit] | None:
    """The best label that starts at this word, with its score."""
    if position >= len(line) or not label_key(line[position].text):
        return None  # a number cannot start a label
    best: tuple[float, LabelHit] | None = None
    for size in range(1, min(MAX_LABEL_WORDS, len(line) - position) + 1):
        if not label_key(line[position + size - 1].text):
            continue  # and a number cannot end one either
        field, score = _best_label(_joined(line[position : position + size]), INFO_LABELS)
        # On a tie take the longer label: 'Customer Name', not 'Customer'.
        if field and (best is None or score >= best[0]):
            best = (score, LabelHit(field, position, position + size))
    return best


def find_info_labels(line: Line) -> list[LabelHit]:
    """Find every 'label: value' label in a line. One line may hold two of them."""
    hits: list[LabelHit] = []
    position = 0
    while position < len(line):
        best, following = _label_at(line, position), _label_at(line, position + 1)
        # 'राई बिल मिति' looks like a label, but 'बिल मिति' is a better one: 'राई' is a name.
        if best and following and following[0] > best[0]:
            best = None
        if best:
            hits.append(best[1])
            position = best[1].end
        else:
            position += 1
    return hits


class _Builder:
    """Collects values together with the place on the page they came from."""

    def __init__(self, width: int, height: int) -> None:
        self.bill = Bill()
        self.evidence: dict[str, Evidence] = {}
        self._width, self._height = width, height

    def set(self, field: str, value: object, words: Sequence[Word]) -> None:
        if value in (None, "") or getattr(self.bill, field) is not None or not words:
            return
        setattr(self.bill, field, value)
        self.evidence[field] = self._evidence(words)

    def add_item(self, item: Item, words: Sequence[Word], name: Sequence[Word]) -> None:
        place = f"items.{len(self.bill.items)}"
        self.evidence[place] = self._evidence(words)
        self.evidence[f"{place}.description"] = self._evidence(name)
        self.bill.items.append(item)

    def _evidence(self, words: Sequence[Word]) -> Evidence:
        left, top = min(w.x for w in words), min(w.y for w in words)
        right, bottom = max(w.x + w.w for w in words), max(w.y + w.h for w in words)
        return Evidence(
            confidence=round(min(w.confidence for w in words), 3),
            box=Box(x=left / self._width, y=top / self._height,
                    w=(right - left) / self._width, h=(bottom - top) / self._height),
        )


def _is_title(line: Line) -> bool:
    return _best_label(_joined(line), {"title": TITLES})[1] >= 85


def _is_table_header(line: Line) -> bool:
    if parse_amount(line[-1].text) is not None:
        return False  # 'जम्मा रकम  ४,५००.००' is a sum, not a heading
    headers = {"header": TABLE_HEADERS}
    return sum(_best_label(word.text, headers)[0] is not None for word in line) >= 2


def _money_line(line: Line) -> tuple[str, Word] | None:
    """Recognise lines such as 'कुल जम्मा  रु. ४,१८१.००'."""
    numbers = [i for i, word in enumerate(line) if parse_amount(word.text) is not None]
    if not numbers or numbers[-1] == 0:
        return None
    # 'Total Bill: 5000.00  Total 3075.00' has two sums. Read the last one with its own label.
    before = [i for i in numbers[:-1] if "." in line[i].text]
    start = before[-1] + 1 if before else 0
    words = [w for w in line[start : numbers[-1]] if label_key(w.text) not in {"रु", "रू", "rs", ""}]
    field, _ = _best_label(_joined(words), MONEY_LABELS)
    return (field, line[numbers[-1]]) if field else None


def _name_words(words: Line) -> Line:
    """Keep the item name; drop the serial number and marks from the next column."""
    if len(words) > 1 and (ascii_digits(words[0].text).strip(".|)").isdigit()
                           or len(label_key(words[0].text)) < 2):
        words = words[1:]
    if not words:
        return []
    # Columns are far apart, but the words of one name are close together.
    wide_gap = 1.2 * median(word.h for word in words)
    name = [words[0]]
    for word in words[1:]:
        if word.x - (name[-1].x + name[-1].w) > wide_gap:
            break
        name.append(word)
    return name


def _has_prices(header: Line) -> bool:
    """False for simple tables that have only a name and an amount."""
    return any(_best_label(word.text, {"price": PRICE_HEADERS})[0] for word in header)


def _read_item(line: Line, has_prices: bool = True) -> tuple[Item, Line] | None:
    """Read a table row from the right: amount, rate, quantity, then the name."""
    words = list(line)
    values = []
    while words and len(values) < (3 if has_prices else 1):
        value = parse_amount(words[-1].text)
        if value is None:
            break
        values.append(value)
        words.pop()
    if len(values) < (2 if has_prices else 1):
        return None
    name = _name_words(words)
    description = _joined(name).strip(" |.:")
    if not description:
        return None
    amount, rate, quantity = (values + [None, None])[:3]
    return Item(description=description, quantity=quantity, rate=rate, amount=amount), name


def _read_seller(lines: list[Line], builder: _Builder) -> None:
    """The seller's name is normally the biggest text above the first label."""
    candidates = []
    for line in lines[:8]:
        line = [word for word in line if word.confidence >= 0.3]  # marks from a logo
        if not line:
            continue
        text = _joined(line)
        if _is_title(line) or len(label_key(text)) < 4:
            continue
        if _is_table_header(line):
            break
        if find_info_labels(line):
            if candidates:
                break
            continue  # some bills print the PAN above the name
        if re.search(r"[,.]\s*(नेपाल|nepal)\W*$", text, re.IGNORECASE):
            continue  # an address, such as 'पोखरा, नेपाल'
        candidates.append((max(word.h for word in line), line))
    if candidates:
        line = max(candidates, key=lambda pair: pair[0])[1]
        builder.set("seller_name", _joined(line).strip(" |.:"), line)


def _read_info(line: Line, builder: _Builder, seen_buyer: bool) -> bool:
    hits = find_info_labels(line)
    for number, hit in enumerate(hits):
        stop = hits[number + 1].start if number + 1 < len(hits) else len(line)
        words = [w for w in line[hit.end : stop] if w.text.strip(" :.|-")]
        text = _joined(words).strip(" :|-").lstrip(". ")
        if hit.field == "buyer_name":
            seen_buyer = True
            builder.set("buyer_name", text, words)
        elif hit.field == "pan":
            builder.set("buyer_pan" if seen_buyer else "seller_pan", parse_pan(text), words)
        elif hit.field == "buyer_pan":
            builder.set("buyer_pan", parse_pan(text), words)
        elif hit.field == "date_bs":
            parsed = parse_bs_date(text)
            # Keep an impossible date as it was read, so a person can see and fix it.
            builder.set("date_bs", parsed.bs if parsed else ascii_digits(text), words)
        elif hit.field == "bill_number":
            builder.set("bill_number", ascii_digits(text).replace(" ", ""), words)
    return seen_buyer


def extract_bill(lines: list[Line], width: int, height: int) -> Extraction:
    builder = _Builder(width, height)
    _read_seller(lines, builder)

    seen_buyer = in_table = False
    has_prices = True
    for line in lines:
        if _is_table_header(line):
            in_table, has_prices = True, _has_prices(line)
            continue
        money = _money_line(line)
        if money:
            field, word = money
            in_table = False
            builder.set(field, parse_amount(word.text), [word])
            continue
        if in_table:
            row = _read_item(line, has_prices)
            if row:
                builder.add_item(row[0], line, row[1])
            continue
        if not _is_title(line):
            seen_buyer = _read_info(line, builder, seen_buyer)

    return Extraction(bill=builder.bill, evidence=builder.evidence,
                      text="\n".join(_joined(line) for line in lines))

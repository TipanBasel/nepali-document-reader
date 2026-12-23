from decimal import Decimal

from app.models import Bill, Box, Evidence, Extraction, Item
from app.ocr import Word


def make_bill(**changes) -> Bill:
    values = {
        "seller_name": "नमुना ट्रेडर्स", "seller_pan": "301234567", "buyer_name": "राम थापा",
        "buyer_pan": "201234567", "bill_number": "1045", "date_bs": "2082-09-08",
        "items": [Item(description="चामल", quantity=2, rate=1850, amount=3700),
                  Item(description="दाल", quantity=5, rate=180, amount=900)],
        "subtotal": Decimal(4600), "discount": Decimal(100), "taxable": Decimal(4500),
        "vat": Decimal(585), "total": Decimal(5085),
    }
    return Bill(**{**values, **changes})


def make_extraction(bill: Bill | None = None, confidence: float = 0.9) -> Extraction:
    bill = bill or make_bill()
    evidence = {
        name: Evidence(confidence=confidence, box=Box(x=0.1, y=0.1, w=0.2, h=0.02))
        for name in Bill.model_fields if name != "items" and getattr(bill, name) is not None
    }
    for index in range(len(bill.items)):
        box = Box(x=0.1, y=0.4 + index * 0.05, w=0.8, h=0.02)
        for name in (f"items.{index}", f"items.{index}.description"):
            evidence[name] = Evidence(confidence=confidence, box=box)
    return Extraction(bill=bill, evidence=evidence)


def make_lines(*texts: str) -> list[list[Word]]:
    """Fake text-reader output: each text is one line, each word is 100 wide and 30 high."""
    return [
        [Word(text, 0.9, column * 130, row * 50, 100, 30)
         for column, text in enumerate(line.split())]
        for row, line in enumerate(texts)
    ]

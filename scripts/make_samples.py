"""Make practice bills with known answers, so accuracy can be measured.

Every shop, person and number here is invented. Needs Microsoft Edge or Chrome, which
draws Nepali letters correctly.

    python scripts/make_samples.py

Two groups are made:
  dev   used while writing the rules
  test  has a layout and fonts that dev does not have. The first score on it was kept.
        After that its mistakes were studied, so it no longer counts as unseen.
  final new bills, made after the first rules were finished. Their mistakes were studied for
        version 2, so they no longer count as unseen either.
  holdout  other shops and items, one new font, one new layout. Its first score was kept, then
        its mistakes were studied too.
  exam  made after version 2 was finished, with one more new font. Measured once.
"""

import json
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent / "samples"
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]
SHOPS = ["श्री गणेश किराना पसल", "हिमाल इलेक्ट्रोनिक्स", "सगरमाथा स्टेशनरी", "नमुना ट्रेडर्स",
         "अन्नपूर्ण हार्डवेयर", "लुम्बिनी पुस्तक पसल", "फेवा सप्लायर्स", "जनता कपडा पसल"]
BUYERS = ["राम बहादुर थापा", "सीता शर्मा", "नमुना प्रा. लि.", "गीता गुरुङ", "हरि प्रसाद अधिकारी",
          "एभरेष्ट स्कुल"]
PLACES = ["काठमाडौं", "ललितपुर", "पोखरा", "भक्तपुर", "बुटवल"]
GOODS = [("चामल", 1850), ("दाल", 180), ("तेल", 265), ("चिनी", 95), ("कापी", 60), ("कलम", 25),
         ("किताब", 450), ("सिमेन्ट", 780), ("रङ", 1240), ("बत्ती", 150), ("पङ्खा", 2350),
         ("साबुन", 45), ("चिया पत्ती", 320), ("कम्बल", 1675), ("तार", 88)]
NEW_SHOPS = ["बागमती मेडिकल हल", "तिलिचो फर्निचर", "जानकी मिठाई भण्डार", "मेची ट्रेड सेन्टर",
             "कर्णाली अर्गानिक पसल", "शुभलाभ जुत्ता घर"]
NEW_BUYERS = ["विष्णु खड्का", "मीना राई", "दीपक चौधरी", "ज्ञानोदय विद्यालय", "सरस्वती भट्टराई"]
NEW_GOODS = [("कुर्सी", 2200), ("टेबल", 5400), ("औषधि", 135), ("जुत्ता", 1950), ("मिठाई", 640),
             ("घिउ", 1150), ("मह", 875), ("झोला", 990), ("छाता", 420), ("ऐना", 760),
             ("ढोका", 8200), ("फलामे डण्डी", 105), ("प्लास्टिक बाल्टी", 285)]
FONTS = {"dev": ["Nirmala UI", "Kokila"], "test": ["Nirmala UI", "Kokila", "Mangal", "Utsaah"]}
FONTS["final"] = FONTS["test"]
FONTS["holdout"] = ["Aparajita", "Nirmala UI", "Mangal"]
FONTS["exam"] = ["Sanskrit Text", "Nirmala UI", "Aparajita", "Kokila"]
LAYOUTS = {"dev": ["A", "B"], "test": ["A", "B", "C"], "final": ["A", "B", "C"],
           "holdout": ["A", "B", "C", "D"], "exam": ["A", "B", "C", "D"]}
CONDITIONS = ["clean", "photo", "hard"]
COUNT = {"dev": 18, "test": 36, "final": 36, "holdout": 48, "exam": 48}
NEPALI = str.maketrans("0123456789", "०१२३४५६७८९")


def ne(value: object) -> str:
    return str(value).translate(NEPALI)


def money(value: Decimal) -> str:
    """Nepali grouping: 1,23,456.00"""
    whole, cents = f"{value:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ne(",".join([*groups, tail]) + "." + cents)


def make_answer(rng: random.Random, new: bool = False) -> dict:
    items, subtotal = [], Decimal(0)
    shops, buyers, goods = ((NEW_SHOPS, NEW_BUYERS, NEW_GOODS) if new
                            else (SHOPS, BUYERS, GOODS))
    for name, price in rng.sample(goods, rng.randint(2, 6)):
        quantity, rate = rng.randint(1, 25), Decimal(price + rng.randint(-9, 9))
        items.append({"description": name, "quantity": str(quantity), "rate": f"{rate:.2f}",
                      "amount": f"{quantity * rate:.2f}"})
        subtotal += quantity * rate
    discount = Decimal(rng.choice([0, 0, 50, 100]))
    taxable = subtotal - discount
    vat = (taxable * Decimal("0.13")).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return {
        "seller_name": rng.choice(shops), "seller_pan": str(rng.randint(300000000, 619999999)),
        "buyer_name": rng.choice(buyers), "buyer_pan": str(rng.randint(100000000, 299999999)),
        "bill_number": str(rng.randint(100, 9999)),
        "date_bs": f"{rng.randint(2081, 2082)}-{rng.randint(1, 12):02d}-{rng.randint(1, 29):02d}",
        "items": items, "subtotal": f"{subtotal:.2f}",
        "discount": f"{discount:.2f}" if discount else None,
        "taxable": f"{taxable:.2f}", "vat": f"{vat:.2f}", "total": f"{taxable + vat:.2f}",
    }


def make_html(a: dict, layout: str, font: str, place: str) -> str:
    rows = "".join(
        f"<tr><td>{ne(i)}</td><td class=l>{escape(x['description'])}</td><td>{ne(x['quantity'])}"
        f"</td><td>{money(Decimal(x['rate']))}</td><td>{money(Decimal(x['amount']))}</td></tr>"
        for i, x in enumerate(a["items"], 1)
    )
    words = {
        "A": ("स्थायी लेखा नं.", "बीजक नं.", "मिति", "क्रेताको नाम", "जम्मा", "करयोग्य रकम",
              "मूल्य अभिवृद्धि कर (१३%)", "कुल जम्मा"),
        "B": ("पान नं.", "बिल नं.", "मिति", "ग्राहकको नाम", "उप जम्मा", "कर योग्य मूल्य",
              "मू.अ.कर १३%", "कुल रकम"),
        "C": ("PAN No.", "Invoice No.", "Date", "Customer Name", "Sub Total", "Taxable Amount",
              "VAT 13%", "Grand Total"),
        "D": ("पान नं.", "बिल नम्बर", "बिल मिति", "ग्राहक", "जम्मा रकम", "करयोग्य रकम",
              "भ्याट १३%", "कुल भुक्तानी रकम"),
    }[layout]
    pan, number, day, buyer, subtotal, taxable, vat, total = words
    english = layout == "C"
    head = (["S.N.", "Particulars", "Qty", "Rate", "Amount"] if english
            else ["सि.नं.", "सामानको विवरण", "थान", "दर", "जम्मा रकम"] if layout == "D"
            else ["क्र.सं.", "विवरण", "परिमाण", "दर", "रकम"])
    title = "TAX INVOICE" if english else "कर बीजक"
    date_text = ne(a["date_bs"].replace("-", "/" if layout != "B" else "-"))
    sums = [(subtotal, a["subtotal"]), ("Discount" if english else "छुट", a["discount"]),
            (taxable, a["taxable"]), (vat, a["vat"]), (total, a["total"])]
    sum_rows = "".join(f"<div class=s><span>{label}</span><span>{'रु. ' if label == total else ''}"
                       f"{money(Decimal(value))}</span></div>" for label, value in sums if value)
    top = f"<h1>{escape(a['seller_name'])}</h1><p>{place}, नेपाल</p>"
    seller = f"<p>{pan}: {ne(a['seller_pan'])}</p>"
    numbers = (f"<div class=r><span>{number}: {ne(a['bill_number'])}</span>"
               f"<span>{day}: {date_text}</span></div>")
    client = f"<p class=l>{buyer}: {escape(a['buyer_name'])}</p>"
    client += f"<p class=l>{pan}: {ne(a['buyer_pan'])}</p>"
    body = (top + seller + f"<h2>{title}</h2>" + numbers + client if layout != "B"
            else f"<h2>{title}</h2>" + top + seller + client + numbers)
    if layout == "D":  # seller on the left, bill number and date on the right
        body = (f"<h1 class=l>{escape(a['seller_name'])}</h1><p class=l>{place}, नेपाल</p>"
                f"<div class=r><span>{pan}: {ne(a['seller_pan'])}</span>"
                f"<span>{number}: {ne(a['bill_number'])}</span></div><h2>{title}</h2>"
                f"<div class=r><span>{buyer}: {escape(a['buyer_name'])}</span>"
                f"<span>{day}: {date_text}</span></div><p class=l>{pan}: {ne(a['buyer_pan'])}</p>")
    border = "1px solid #333" if layout != "B" else "0"
    size = 30 if font in ("Kokila", "Utsaah", "Aparajita") else 23
    return f"""<!doctype html><meta charset=utf-8><style>
    body{{margin:0;padding:44px 56px;width:888px;background:#fff;color:#111;
      font:{size}px '{font}'}}
    h1{{font-size:1.75em;margin:0;text-align:center}} h2{{font-size:1.2em;text-align:center;
      margin:12px 0}} p{{margin:5px 0;text-align:center}} p.l,h1.l,td.l{{text-align:left}}
    .r,.s{{display:flex;justify-content:space-between;margin:8px 0}} .s{{margin-left:46%}}
    table{{width:100%;border-collapse:collapse;margin:16px 0}}
    td,th{{border:{border};border-bottom:1px solid #333;padding:7px 12px;text-align:right}}
    td.l,th:nth-child(2){{text-align:left}}</style>{body}
    <table><tr>{''.join(f'<th>{h}</th>' for h in head)}</tr>{rows}</table>{sum_rows}"""


def draw(browser: str, html: str, target: Path) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        page = Path(folder) / "bill.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
             f"--user-data-dir={folder}/profile", "--window-size=1000,1300",
             f"--screenshot={target}", page.as_uri()],
            check=True, capture_output=True, timeout=60,
        )


def spoil(image: np.ndarray, condition: str, rng: random.Random) -> np.ndarray:
    """Imitate a phone photo: table behind the paper, tilt, shadow, blur and noise."""
    if condition == "clean":
        return image
    hard = condition == "hard"
    height, width = image.shape[:2]
    margin = 90
    shift = 34 if hard else 20
    source = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    target = np.float32([[x + margin + rng.randint(-shift, shift),
                          y + margin + rng.randint(-shift, shift)] for x, y in source])
    size = (width + 2 * margin, height + 2 * margin)
    photo = cv2.warpPerspective(image, cv2.getPerspectiveTransform(source, target), size,
                                borderValue=(52, 70, 92))
    matrix = cv2.getRotationMatrix2D((size[0] / 2, size[1] / 2), rng.uniform(-3, 3), 1)
    photo = cv2.warpAffine(photo, matrix, size, borderValue=(52, 70, 92)).astype(np.float32)
    ramp = np.linspace(1.0, 0.55 if hard else 0.75, size[0], dtype=np.float32)
    photo *= (ramp if rng.random() < 0.5 else ramp[::-1])[None, :, None]
    photo = cv2.GaussianBlur(photo, (0, 0), 1.3 if hard else 0.7)
    noise = np.random.default_rng(rng.randint(0, 10**6)).normal(0, 9 if hard else 4, photo.shape)
    return np.clip(photo + noise, 0, 255).astype(np.uint8)


def main() -> None:
    browser = next((b for b in BROWSERS if Path(b).exists()), None) or shutil.which("chromium")
    if not browser:
        sys.exit("Install Microsoft Edge or Google Chrome first.")

    def build(job: tuple[str, int]) -> None:
        group, index = job
        rng = random.Random(f"{group}-{index}")
        layout = LAYOUTS[group][index % len(LAYOUTS[group])]
        font = FONTS[group][(index // len(LAYOUTS[group])) % len(FONTS[group])]
        condition = (CONDITIONS[(index // 2) % 3] if group == "dev"
                     else CONDITIONS[index * 3 // COUNT[group]])
        answer = make_answer(rng, new=group in ("holdout", "exam"))
        name = ROOT / group / f"{index:02d}_{layout}_{condition}"
        with tempfile.TemporaryDirectory() as folder:
            picture = Path(folder) / "bill.png"
            draw(browser, make_html(answer, layout, font, rng.choice(PLACES)), picture)
            image = cv2.imread(str(picture))
        cv2.imwrite(f"{name}.jpg", spoil(image, condition, rng),
                    [cv2.IMWRITE_JPEG_QUALITY, 70 if condition == "hard" else 88])
        answer["_about"] = {"layout": layout, "font": font, "condition": condition}
        Path(f"{name}.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1),
                                        encoding="utf-8")

    for group in COUNT:
        (ROOT / group).mkdir(parents=True, exist_ok=True)
    # Bills that already exist are kept, so published scores can be repeated.
    jobs = [(group, index) for group, count in COUNT.items() for index in range(count)
            if not list((ROOT / group).glob(f"{index:02d}_*.json"))]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(build, jobs))
    print(f"Made {len(jobs)} bills in {ROOT}")


if __name__ == "__main__":
    main()

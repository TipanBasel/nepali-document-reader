# Nepali Document Reader

Turns a photo of a **printed** Nepali VAT bill (कर बीजक) into checked, structured data.
It runs on your own computer: no cloud, no paid API, and the photos stay private.

![The review page: a wrong PAN and VAT are marked in red](docs/screenshot.jpg)

## What it does

1. Straightens the photo, removes shadows and table lines.
2. Reads Nepali and English text with Tesseract.
3. Finds the seller, buyer, PAN, bill number, Bikram Sambat date, items and amounts.
4. Checks the numbers: quantity × rate, the item total, 13% VAT, the final total, 9-digit PAN, real date.
5. Shows the photo beside an editable form. Doubtful values are marked, a person fixes and approves them.
6. Exports the approved bills to CSV.

If a value cannot be read, it stays empty. The program never calculates a value and writes it in.

## How accurate is it?

Both versions were measured on the same 48 `exam` bills. These were made after version 2 was
finished, with four layouts, four fonts and three photo qualities.

| | Version 1 | Version 2 |
|---|---|---|
| **Fields correct** | 81.2% (1001/1233) | **92.3% (1138/1233)** |
| Bills with every number, date and PAN right | 12 of 48 | 27 of 48 |
| Bills with a wrong number, date or PAN that were sent for review | 36 of 36 | 20 of 21 |

Version 2 by font: Kokila 99.3%, Nirmala UI 98.1%, Sanskrit Text (never seen before) 94.4%,
Aparajita 77.5%. By photo: clean 96.0%, phone-like 92.8%, blurred and dark 88.3%.

Known weak points:

- In Aparajita, ५ looks almost like ७. The program repairs amounts when the sums prove the right
  digit, but nothing can prove a PAN or a bill number, so those are often wrong.
- One bill with a wrong total was not sent for review: the paisa were lost (159099 for 159099.48),
  which is inside the 1 rupee tolerance.
- Item names: 87.9% correct. A misspelt name is not always marked.

**Please read these numbers with care.** All bills are computer-made, with invented shops, and
the "photos" are damaged by a program. Only two real bills have been tried so far:

- A printed English school receipt: the buyer, date, all 5 items and the total were right. The bill
  number was not found, and the school name and PAN each had one wrong character (both marked).
  The program was improved with this receipt, so it is not a fair test.
- A blurred bill filled in by hand: not readable. The program says so and leaves the form empty.

Accuracy on real bills will probably be lower than in the table. Every result is saved in `samples/results_*.txt`.

### Measure it on real bills

Put photos in `my_bills/` (git ignores this folder). Beside each `bill1.jpg`, make a `bill1.json`
with the right answers, in the same form as `samples/dev/02_A_photo.json`. Then run:

```powershell
.venv\Scripts\python scripts\evaluate.py my_bills --errors
```

## Run it (Windows)

You need Python 3.11 or newer and [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki)
with the Nepali language (`nep`) and the Devanagari script chosen during installation.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000. If Tesseract is in an unusual place, set `TESSERACT_CMD` to its path.

Tests and code style:

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

## Files

| File | Job |
|---|---|
| `app/preprocess.py` | Clean the photo (OpenCV) |
| `app/ocr.py` | Read words with their positions (Tesseract) |
| `app/text.py` | Nepali digits, amounts and dates |
| `app/extract.py` | Find each field by its label |
| `app/combine.py` | Combine nine readings of one bill |
| `app/lookalike.py` | Repair ५ read as ७, only when the sums prove it |
| `app/checks.py` | Arithmetic checks; decide if a person must look |
| `app/pipeline.py` | Run the steps above in order |
| `app/store.py`, `app/main.py` | SQLite storage and the FastAPI web API |
| `app/static/` | The review page |
| `scripts/` | Make practice bills; measure accuracy |

## Limits

- **Printed text only.** Handwritten bills do not work.
- One page each. VAT bills, and simple receipts with a name and an amount column.
  Other forms need their own labels and checks.
- No login. It is for one person on one computer, not for the open internet.
- The cleaned photo is saved in `data/`; the original photo is not.

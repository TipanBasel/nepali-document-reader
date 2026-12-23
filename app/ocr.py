"""Text reading (OCR) with Tesseract. Returns words with positions, grouped into lines."""

import os
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median

import numpy as np
import pytesseract

_WINDOWS_PATH = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")

_NUMBER_PART = re.compile(r"[०-९0-9][०-९0-9,./\-]*|[,./][०-९0-9]+")


class OcrUnavailableError(RuntimeError):
    """Tesseract, or its Nepali language file, is missing."""


@dataclass(frozen=True)
class Word:
    text: str
    confidence: float  # 0 to 1
    x: int
    y: int
    w: int
    h: int

    @property
    def middle(self) -> float:
        return self.y + self.h / 2


Line = list[Word]


def _setup() -> None:
    command = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if not command and _WINDOWS_PATH.exists():
        command = str(_WINDOWS_PATH)
    if not command:
        raise OcrUnavailableError("Tesseract is not installed. See the README.")
    pytesseract.pytesseract.tesseract_cmd = command


def read_words(image: np.ndarray, languages: str) -> list[Word]:
    _setup()
    try:
        data = pytesseract.image_to_data(
            image, lang=languages, config="--psm 6", output_type=pytesseract.Output.DICT
        )
    except pytesseract.TesseractError as exc:
        raise OcrUnavailableError(f"Tesseract failed: {exc}") from exc
    words = []
    for i, text in enumerate(data["text"]):
        confidence = float(data["conf"][i])
        if text.strip() and confidence >= 0:
            word = Word(text.strip(), confidence / 100, data["left"][i], data["top"][i],
                        data["width"][i], data["height"][i])
            words.extend(split_at_colon(word))
    return words


def split_at_colon(word: Word) -> list[Word]:
    """'मिति:२०८३/०९/०८' is often read as one word. Split it into label and value."""
    label, colon, value = word.text.partition(":")
    if not (label and colon and value):
        return [word]
    cut = round(word.w * (len(label) + 1) / len(word.text))
    return [
        replace(word, text=label + colon, w=cut),
        replace(word, text=value, x=word.x + cut, w=word.w - cut),
    ]


def group_lines(words: list[Word]) -> list[Line]:
    """Put words at about the same height on one line, each line sorted left to right.

    We do this ourselves because Tesseract may split one table row into separate blocks.
    """
    if not words:
        return []
    tolerance = median(word.h for word in words) * 0.6
    lines: list[Line] = []
    for word in sorted(words, key=lambda item: item.middle):
        if lines and abs(word.middle - _line_middle(lines[-1])) <= tolerance:
            lines[-1].append(word)
        else:
            lines.append([word])
    ordered = (sorted(line, key=lambda item: item.x) for line in lines)
    return [_join_numbers(_without_repeats(line)) for line in ordered]


def _join_numbers(line: Line) -> Line:
    """Join a number that was cut in two, such as '७६,७३६' '००' or '२०८' '२/०७/०९'."""
    joined: Line = []
    for word in line:
        last = joined[-1] if joined else None
        if (last and _NUMBER_PART.fullmatch(last.text) and _NUMBER_PART.fullmatch(word.text)
                and word.x - (last.x + last.w) < 0.5 * max(last.h, word.h)):
            # In '७६,७३६' '००' the dot was lost between the two parts.
            lost_dot = "," in last.text and last.text[-1].isdigit() and len(word.text) == 2
            top, bottom = min(last.y, word.y), max(last.y + last.h, word.y + word.h)
            joined[-1] = Word(last.text + ("." if lost_dot else "") + word.text,
                              min(last.confidence, word.confidence), last.x, top,
                              word.x + word.w - last.x, bottom - top)
        else:
            joined.append(word)
    return joined


def _without_repeats(line: Line) -> Line:
    """Tesseract sometimes returns one big word twice. Keep the reading it is more sure of."""
    kept: Line = []
    for word in line:
        shared = kept[-1].x + kept[-1].w - word.x if kept else 0
        if kept and shared > 0.6 * min(word.w, kept[-1].w):
            kept[-1] = max(kept[-1], word, key=lambda item: item.confidence)
        else:
            kept.append(word)
    return kept


def use_digits_from(words: list[Word], digit_words: list[Word]) -> list[Word]:
    """Keep `words`, but take each number from `digit_words` at the same place.

    On bills with English labels, 'nep+eng' reads the labels and 'nep' the Nepali digits.
    """
    numbers = [word for word in digit_words if any(c in "०१२३४५६७८९" for c in word.text)]

    def pick(word: Word) -> Word:
        if not any(c.isdigit() for c in word.text):
            return word
        for number in numbers:
            shared_x = min(word.x + word.w, number.x + number.w) - max(word.x, number.x)
            shared_y = min(word.y + word.h, number.y + number.h) - max(word.y, number.y)
            if shared_x > 0.7 * max(word.w, number.w) and shared_y > 0.5 * min(word.h, number.h):
                return number
        return word

    return [pick(word) for word in words]


def _line_middle(line: Line) -> float:
    return sum(word.middle for word in line) / len(line)


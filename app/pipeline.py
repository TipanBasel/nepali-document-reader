"""The whole journey: photo bytes -> clean image -> words -> bill.

Each bill is cleaned in three ways and each version is read by three readers. The nine
readings make different mistakes, so together they are better than any one of them.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from statistics import median

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.combine import combine
from app.extract import extract_bill
from app.models import Bill, Extraction
from app.ocr import Word, group_lines, read_words, use_digits_from
from app.preprocess import prepare

MAX_PIXELS = 50_000_000
# Three readers with different strengths. "nep" reads Nepali digits well, "nep+eng" reads
# English labels, and the general Devanagari reader makes different mistakes from both.
NEPALI, BOTH, SCRIPT = "nep", "nep+eng", "script/Devanagari"
ENGLISH = "eng"  # used instead of "nep" when the page has English digits
FORMATS = ("JPEG", "PNG", "WEBP")


class BadImageError(ValueError):
    """The upload is not a usable photo."""


def load_image(data: bytes) -> np.ndarray:
    try:
        with Image.open(BytesIO(data), formats=FORMATS) as image:
            if image.width * image.height > MAX_PIXELS:
                raise BadImageError("The photo has too many pixels.")
            if min(image.size) < 200:
                raise BadImageError("The photo is too small to read.")
            upright = ImageOps.exif_transpose(image).convert("RGB")  # phones store rotation apart
            return cv2.cvtColor(np.asarray(upright), cv2.COLOR_RGB2BGR)
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise BadImageError("Please upload a JPG, PNG or WEBP photo.") from exc


def _extract(words: list[Word], image: np.ndarray) -> Extraction:
    height, width = image.shape[:2]
    return extract_bill(group_lines(words), width, height)


def _heading(image: np.ndarray) -> np.ndarray:
    """The top quarter of the page at half size. Tesseract sometimes skips very big letters."""
    top = image[: image.shape[0] // 4]
    return cv2.resize(top, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def read_document(data: bytes) -> tuple[Extraction, np.ndarray]:
    """Return what was read, and the cleaned image that the positions refer to."""
    versions = prepare(load_image(data))
    heading = _heading(versions[0])
    jobs = [(image, reader) for image in versions for reader in (NEPALI, BOTH, SCRIPT)]
    jobs += [(heading, reader) for reader in (NEPALI, SCRIPT)]
    with ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        words = list(pool.map(lambda job: read_words(*job), jobs))
        if not _is_readable(words[:9]):
            # Guesses would only mislead, so return an empty bill for a person to fill in.
            return Extraction(bill=Bill(), readable=False), versions[0]
        if _is_english(words[1]):
            english = list(pool.map(lambda image: read_words(image, ENGLISH),
                                    [*versions, heading]))
            readings = [_extract(reading, image) for reading, image in
                        zip([*english[:3], *words[1:9:3]], [*versions, *versions], strict=True)]
            return combine(readings, _headings([english[3]], heading)), versions[0]
    return combine_words(versions, heading, words), versions[0]


def _is_readable(readings: list[list[Word]]) -> bool:
    """On printed pages the typical word confidence was 0.9 or more; on a handwritten one 0.5."""
    return any(median(word.confidence for word in words) >= 0.7 for words in readings if words)


def _is_english(words: list[Word]) -> bool:
    """True when nearly all clearly read digits on the page are 0-9 and not ०-९."""
    text = "".join(word.text for word in words if word.confidence > 0.6)
    english = sum(c in "0123456789" for c in text)
    return english > 9 * sum(c in "०१२३४५६७८९" for c in text)


def _headings(readings: list[list[Word]], heading: np.ndarray) -> list[Extraction]:
    extractions = [_extract(reading, heading) for reading in readings]
    for extraction in extractions:  # positions must refer to the whole page
        for evidence in extraction.evidence.values():
            evidence.box.y /= 4
            evidence.box.h /= 4
    return extractions


def combine_words(versions: list[np.ndarray], heading: np.ndarray,
                  words: list[list[Word]]) -> Extraction:
    """`words` holds three readings of each version, then two readings of the heading."""
    readings = []
    for index, image in enumerate(versions):
        nepali, both, script = words[3 * index : 3 * index + 3]
        for reading in (nepali, use_digits_from(both, nepali), script):
            readings.append(_extract(reading, image))
    return combine(readings, _headings(words[-2:], heading))

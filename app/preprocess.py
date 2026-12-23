"""Clean up a phone photo so the text reader has an easier job."""

import cv2
import numpy as np

MAX_SKEW_DEGREES = 8


def _order_corners(points: np.ndarray) -> np.ndarray:
    """Order four points: top-left, top-right, bottom-right, bottom-left."""
    total, diff = points.sum(axis=1), np.diff(points, axis=1).ravel()
    return np.array(
        [points[total.argmin()], points[diff.argmin()], points[total.argmax()],
         points[diff.argmax()]],
        dtype=np.float32,
    )


def crop_page(image: np.ndarray) -> np.ndarray:
    """If the paper is clearly visible on a darker table, cut it out and flatten it."""
    height, width = image.shape[:2]
    scale = 600 / max(height, width)
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (7, 7), 0)
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image
    page = max(contours, key=cv2.contourArea)
    share = cv2.contourArea(page) / (small.shape[0] * small.shape[1])
    outline = cv2.approxPolyDP(page, 0.02 * cv2.arcLength(page, True), True)
    # Only crop when we are sure: four corners, and neither tiny nor the whole photo.
    if len(outline) != 4 or not 0.35 < share < 0.97 or not cv2.isContourConvex(outline):
        return image

    corners = _order_corners(outline.reshape(4, 2).astype(np.float32) / scale)
    top_left, top_right, bottom_right, bottom_left = corners
    new_width = int(max(np.linalg.norm(top_right - top_left),
                        np.linalg.norm(bottom_right - bottom_left)))
    new_height = int(max(np.linalg.norm(bottom_left - top_left),
                         np.linalg.norm(bottom_right - top_right)))
    target = np.array(
        [[0, 0], [new_width - 1, 0], [new_width - 1, new_height - 1], [0, new_height - 1]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(corners, target)
    return cv2.warpPerspective(image, matrix, (new_width, new_height))


def even_light(gray: np.ndarray) -> np.ndarray:
    """Remove shadows: divide the photo by a very blurred copy of its background."""
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((9, 9), np.uint8)), 41)
    return cv2.divide(gray, background, scale=255)


def remove_table_lines(gray: np.ndarray) -> np.ndarray:
    """Erase the ruled lines of a table, which otherwise hide the text between them.

    Nepali letters hang from a line of their own, so only lines much longer than a word
    are erased.
    """
    height, width = gray.shape
    # Blurred photos have pale lines, so smooth the noise first and then accept light grey.
    ink = (cv2.GaussianBlur(gray, (0, 0), 1.5) < 225).astype(np.uint8) * 255
    erase = np.zeros_like(ink)
    across = cv2.dilate(ink, np.ones((3, 1), np.uint8))  # tolerate a slightly sloping line
    across = cv2.morphologyEx(across, cv2.MORPH_OPEN, np.ones((1, 90), np.uint8))
    down = cv2.dilate(ink, np.ones((1, 3), np.uint8))
    down = cv2.morphologyEx(down, cv2.MORPH_OPEN, np.ones((70, 1), np.uint8))
    for mask, side, minimum in ((across, cv2.CC_STAT_WIDTH, width * 0.35),
                                (down, cv2.CC_STAT_HEIGHT, 85)):
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for index in range(1, count):
            if stats[index, side] >= minimum:
                erase[labels == index] = 255
    cleaned = gray.copy()
    cleaned[cv2.dilate(erase, np.ones((3, 3), np.uint8)) > 0] = 255
    return cleaned


def find_skew(gray: np.ndarray) -> float:
    """Find the tilt. When text is level, rows of ink and empty rows differ the most."""
    scale = 700 / gray.shape[1]
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ink = (small < 170).astype(np.uint8) * 255

    def sharpness(angle: float) -> float:
        rows = _rotate(ink, angle, fill=0).sum(axis=1, dtype=np.float64)
        return float(np.square(np.diff(rows)).sum())

    best = max(np.arange(-MAX_SKEW_DEGREES, MAX_SKEW_DEGREES + 0.1, 1.0), key=sharpness)
    return float(max(np.arange(best - 0.8, best + 0.81, 0.2), key=sharpness))


def _rotate(image: np.ndarray, angle: float, fill: int) -> np.ndarray:
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(image, matrix, (width, height), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=fill)


def boost_contrast(gray: np.ndarray) -> np.ndarray:
    """Make ink black and paper white. Helps pale, blurred photos."""
    darkest = min(int(np.percentile(gray, 1)), 200)
    return cv2.convertScaleAbs(cv2.max(gray, darkest), alpha=255 / (235 - darkest),
                               beta=-darkest * 255 / (235 - darkest))


def _version(page: np.ndarray, width: int, blur: float, boost: bool) -> np.ndarray:
    scale = width / page.shape[1]
    method = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    page = cv2.resize(page, None, fx=scale, fy=scale, interpolation=method)
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
    if blur:
        gray = cv2.GaussianBlur(gray, (0, 0), blur)
    gray = even_light(gray)
    return boost_contrast(gray) if boost else gray


def prepare(image: np.ndarray) -> list[np.ndarray]:
    """Return three cleaned versions of a colour photo (BGR): plain, medium and strong.

    They show the same page area, so positions given as fractions fit both.
    """
    page = crop_page(image)
    plain = _version(page, width=1800, blur=0, boost=False)
    strong = _version(page, width=1400, blur=1.2, boost=True)
    angle = find_skew(plain)
    medium = _version(page, width=1600, blur=0.7, boost=True)
    versions = [plain, medium, strong]
    if abs(angle) >= 0.2:
        versions = [_rotate(version, angle, fill=255) for version in versions]
    return [remove_table_lines(version) for version in versions]

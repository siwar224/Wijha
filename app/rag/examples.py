"""Take the pictures out of a PDF page, each one with its own caption.

A PDF does not say which caption belongs to which picture: it only stores where each
one is on the page. So the code compares positions, as a reader does. Nothing here is
made for one document: the rules use distances, never the words of a caption.
"""

from io import BytesIO
from typing import Literal

import pypdfium2 as pdfium
from pypdfium2.raw import FPDF_PAGEOBJ_IMAGE

from app.rag.cleaning import clean_text
from app.rag.pdf import Box, Piece
from app.rag.schemas import Example

# Distances in a PDF are in points: 72 points are 2.54 cm.
MIN_SIDE = 36  # Smaller pictures are icons or bullets.
MAX_GAP = 30  # A text further away than this is not a caption.
MAX_CAPTION = 200  # In characters.
# A picture that covers the whole page is its background.
BACKGROUND = 0.9
# 72 points per inch x 2.5 = 180 pixels per inch, sharp enough for a screen.
SCALE = 2.5
# In order of preference when a page does not show clearly where its captions are.
SIDES = ("below", "above", "right", "left")
# Ticks and crosses are often characters of a special font, placed on the photo.
TICKS = "\u2713\u2714\u2611\u2705"  # ✓ ✔ ☑ ✅
CROSSES = "\u2717\u2718\u2715\u2716\u2612\u274c"  # ✗ ✘ ✕ ✖ ☒ ❌


def take_examples(
    page: pdfium.PdfPage, pieces: list[Piece], source: str, page_number: int
) -> tuple[list[Example], list[Piece]]:
    """Return the examples of the page, and the pieces of text that are not part of one."""
    pictures = find_pictures(page)
    marks = [find_marks(picture, pieces) for picture in pictures]
    used = [piece for found in marks for piece in found]
    captions = find_captions(pictures, [piece for piece in pieces if piece not in used])
    used += [piece for caption in captions for piece in caption]

    examples = []
    for number, (picture, on_photo, caption) in enumerate(
        zip(pictures, marks, captions), start=1
    ):
        area = picture
        for piece in on_photo + caption:
            area = area.join(piece.box)
        examples.append(
            Example(
                source=source,
                page=page_number,
                number=number,
                verdict=read_verdict(on_photo),
                caption=clean_text(" ".join(piece.text for piece in caption)),
                image=draw(page, area),
            )
        )
    return examples, [piece for piece in pieces if piece not in used]


def find_pictures(page: pdfium.PdfPage) -> list[Box]:
    page_box = Box(*page.get_bbox())
    boxes: list[Box] = []
    for picture in page.get_objects(filter=[FPDF_PAGEOBJ_IMAGE]):
        box = position(picture)
        if box.shared_width(page_box) * box.shared_height(page_box) >= (
            BACKGROUND * page_box.width * page_box.height
        ):
            continue
        # A tick placed on top of a photo is a second picture: keep them together.
        for other in [other for other in boxes if other.overlaps(box)]:
            boxes.remove(other)
            box = box.join(other)
        boxes.append(box)

    boxes = [
        box for box in boxes if min(box.width, box.height) >= MIN_SIDE and box.overlaps(page_box)
    ]
    return reading_order(boxes)


def position(picture: pdfium.PdfObject) -> Box:
    left, bottom, right, top = picture.get_bounds()
    corners = [(left, bottom), (left, top), (right, bottom), (right, top)]
    # A picture inside a group has its position relative to the group.
    group = picture.container
    while group is not None:
        matrix = group.get_matrix()
        corners = [matrix.on_point(x, y) for x, y in corners]
        group = group.container
    xs, ys = zip(*corners)
    return Box(min(xs), min(ys), max(xs), max(ys))


def reading_order(boxes: list[Box]) -> list[Box]:
    """Rows from top to bottom, and each row from left to right."""
    rows: list[list[Box]] = []
    for box in sorted(boxes, key=lambda box: -box.top):
        # Same row: at least half of the height is shared with the first picture.
        if rows and box.shared_height(rows[-1][0]) > box.height / 2:
            rows[-1].append(box)
        else:
            rows.append([box])
    return [box for row in rows for box in sorted(row)]


def find_marks(picture: Box, pieces: list[Piece]) -> list[Piece]:
    return [
        piece
        for piece in pieces
        if piece.text.strip() in (*TICKS, *CROSSES) and piece.box.overlaps(picture)
    ]


def read_verdict(marks: list[Piece]) -> Literal["correct", "not correct"] | None:
    verdicts = {mark.text.strip() in TICKS for mark in marks}
    if len(verdicts) != 1:
        return None  # No mark, or a tick and a cross together: do not guess.
    return "correct" if verdicts.pop() else "not correct"


def find_captions(pictures: list[Box], pieces: list[Piece]) -> list[list[Piece]]:
    """For each picture, the pieces of text that form its caption."""
    by_side = {
        side: [caption_on(side, picture, pictures, pieces) for picture in pictures]
        for side in SIDES
    }
    # In a grid, the text above a photo can be the caption of the photo higher up. A page
    # normally puts all its captions on the same side, so use the side that works most.
    best = max(SIDES, key=lambda side: sum(map(bool, by_side[side])))
    captions: list[list[Piece]] = [[] for _ in pictures]
    used: list[Piece] = []
    # Then the other sides, for pictures that are different, with the text still free.
    for side in sorted(SIDES, key=lambda side: side != best):
        for index, caption in enumerate(by_side[side]):
            if not captions[index] and not any(piece in used for piece in caption):
                captions[index] = caption
                used += caption
    return captions


def caption_on(
    side: str, picture: Box, pictures: list[Box], pieces: list[Piece]
) -> list[Piece]:
    if side in ("below", "above"):
        # At least 70% of the text must be under (or over) the picture. A paragraph that
        # runs across the whole page is not a caption.
        area = with_free_space(picture, pictures)
        aligned = [
            piece for piece in pieces if piece.box.shared_width(area) >= 0.7 * piece.box.width
        ]
    else:
        aligned = [
            piece
            for piece in pieces
            if piece.box.shared_height(picture) >= 0.7 * piece.box.height
        ]

    # Start at the picture and move away, line after line, until there is a big space.
    edge, allowed = picture, MAX_GAP
    caption = []
    for piece in sorted(aligned, key=lambda piece: distance(side, picture, piece.box)):
        text = piece.box
        if distance(side, picture, text) < -text.height / 2:
            continue  # On the other side, or on top of the picture.
        if side in ("below", "above"):
            if distance(side, edge, text) > allowed:
                break
            edge, allowed = text, text.height
        elif distance(side, picture, text) > MAX_GAP:
            break
        # Another picture in between: the text belongs to that one.
        if any(other != picture and other.overlaps(picture.join(text)) for other in pictures):
            break
        caption.append(piece)

    # A long text is an ordinary paragraph that happens to be near the picture.
    if sum(len(piece.text) for piece in caption) > MAX_CAPTION:
        return []
    return sorted(caption, key=lambda piece: (-round(piece.box.top), piece.box.left))


def with_free_space(picture: Box, pictures: list[Box]) -> Box:
    """A caption can be a little wider than its picture: add half the space beside it."""
    left, right = MAX_GAP, MAX_GAP
    for other in pictures:
        if other != picture and other.shared_height(picture) > 0:
            if other.left >= picture.right:
                right = min(right, (other.left - picture.right) / 2)
            elif other.right <= picture.left:
                left = min(left, (picture.left - other.right) / 2)
    return picture._replace(left=picture.left - left, right=picture.right + right)


def distance(side: str, start: Box, text: Box) -> float:
    return {
        "below": start.bottom - text.top,
        "above": text.bottom - start.top,
        "right": text.left - start.right,
        "left": start.left - text.right,
    }[side]


def draw(page: pdfium.PdfPage, area: Box) -> bytes:
    """Draw this part of the page, so that everything placed on the photo is kept."""
    page.set_rotation(0)  # The positions do not follow the page when it is turned.
    page_box = Box(*page.get_bbox())
    margin = 3
    crop = (
        max(0, area.left - page_box.left - margin),
        max(0, area.bottom - page_box.bottom - margin),
        max(0, page_box.right - area.right - margin),
        max(0, page_box.top - area.top - margin),
    )
    output = BytesIO()
    page.render(scale=SCALE, crop=crop).to_pil().convert("RGB").save(output, "JPEG", quality=90)
    return output.getvalue()

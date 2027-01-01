"""Cut a document into chunks: the pieces that the search will find.

    chunks = chunk_pages(load_document(Path("documents/italy/visa-tourism.pdf")))

The cuts follow the structure of the document:
1. A new title or a new language starts a new chunk.
2. A numbered list or a table has its own chunk, with the sentence that introduces it
   and the short note that follows it.
3. The rest is grouped, without cutting a paragraph or a list.
4. Only what is longer than max_characters is cut: between two points or two rows
   first, then between two sentences.
5. Each point of a long numbered list also has its own small chunk. The whole list is
   kept too: one is for "do I need insurance?", the other for "which papers do I need?".
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.rag.blocks import NUMBER, Block, Line, find_blocks
from app.rag.language import Language
from app.rag.schemas import Chunk, Page

# About 500 tokens in English, one page of text. To review once the embedding model is
# chosen: each model has its own limit, and Arabic needs more tokens for the same length.
MAX_CHARACTERS = 2000
# A text this short is hard to understand alone: it stays with the list or table beside it.
SHORT = 300
# From this number of points, a numbered list mixes too many subjects for one vector.
LONG_LIST = 5

SENTENCE_END = re.compile(r"(?<=[.!?;؟؛])\s+")


@dataclass
class Group:
    """The lines of a future chunk."""

    title: str
    language: Language | None
    lines: list[Line] = field(default_factory=list)
    # Lines to write again at the start of the next parts, if the group has to be cut.
    repeated: list[Line] = field(default_factory=list)
    # It holds a numbered list or a table: only a short note can still be added.
    closed: bool = False
    # The length of the notes added after that list or table.
    notes: int = 0
    # The points of a long list, to write again one by one after the whole list.
    points: list[list[Line]] = field(default_factory=list)


def chunk_pages(pages: list[Page], max_characters: int = MAX_CHARACTERS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for group in group_blocks(find_blocks(pages), max_characters):
        for note, lines in pieces(group, max_characters):
            heading = f"{group.title} {note}".strip()
            text = "\n".join(line.text for line in lines)
            numbers = [line.page for line in lines if line.page is not None]
            chunks.append(
                Chunk(
                    source=pages[0].source,
                    number=len(chunks) + 1,
                    title=group.title,
                    text=f"{heading}\n\n{text}" if heading else text,
                    first_page=min(numbers, default=None),
                    last_page=max(numbers, default=None),
                    language=group.language,
                    images=[line.image for line in lines if line.image],
                )
            )
    return chunks


def pieces(group: Group, max_characters: int) -> Iterator[tuple[str, list[Line]]]:
    """The chunks of a group. The note says when one is not the whole list, or 6
    documents out of 10 would look like all of them."""
    parts = cut_group(group, max_characters)
    for index, lines in enumerate(parts, start=1):
        yield (f"(part {index} of {len(parts)})" if len(parts) > 1 else ""), lines

    for index, lines in enumerate(group.points, start=1):
        note = f"(point {index} of {len(group.points)})"
        # A point longer than a chunk is only in the parts above: nothing is lost.
        if len(group.title) + len(note) + 3 + length(lines) <= max_characters:
            yield note, lines


def group_blocks(blocks: list[Block], max_characters: int) -> list[Group]:
    groups: list[Group] = []
    # The titles above the current block, from the main one to the most precise.
    titles: list[Block] = []
    group: Group | None = None

    for block in blocks:
        if titles and titles[0].language != block.language:
            titles, group = [], None
        if group and group.language != block.language:
            group = None

        if block.kind == "title":
            # The same title again is only the top of a new page.
            if block.text not in [title.text for title in titles]:
                titles = [title for title in titles if title.level < block.level] + [block]
                group = None
            continue

        title = " > ".join(title.text for title in titles)
        if block.kind == "pictures" and (shared := titles_of_page(blocks, block)):
            # The page has several titles, and nothing says which one a picture goes with.
            groups.append(Group(shared, block.language, block.lines, closed=True))
            group = None
            continue

        if group is None or not can_join(group, block, max_characters):
            group = Group(title, block.language)
            groups.append(group)
        add_to_group(group, block)
    return groups


def titles_of_page(blocks: list[Block], pictures: Block) -> str:
    """The titles that the text of this page is under, or "" if there is only one."""
    page = pictures.lines[0].page
    titles: list[str] = []
    title = ""
    for block in blocks:
        if block.kind == "title":
            title = block.text
        elif block.kind != "pictures" and any(line.page == page for line in block.lines):
            if title and title not in titles:
                titles.append(title)
    return " / ".join(titles) if len(titles) > 1 else ""


def stands_alone(block: Block) -> bool:
    return block.kind == "table" or (block.kind == "list" and block.last_number > 0)


def all_lines(block: Block) -> list[Line]:
    return ([block.intro] if block.intro else []) + block.lines


def length(lines: list[Line]) -> int:
    return sum(len(line.text) + 1 for line in lines)


def can_join(group: Group, block: Block, max_characters: int) -> bool:
    size = length(all_lines(block))
    if len(group.title) + 2 + length(group.lines) + size > max_characters:
        return False
    if stands_alone(block):
        return not group.closed and length(group.lines) <= SHORT
    if group.closed:
        return block.kind == "paragraph" and group.notes + size <= SHORT
    return True


def add_to_group(group: Group, block: Block) -> None:
    if group.closed:
        group.notes += length(block.lines)
    elif stands_alone(block):
        group.closed = True
        group.points = points_of(block)
    if not group.lines and block.kind in ("list", "table"):
        repeated = [block.intro] if block.intro else []
        if block.kind == "table":
            repeated.append(block.lines[0])  # The names of the columns.
        # Repeating a long paragraph would leave too little room for the rest.
        group.repeated = [line for line in repeated if len(line.text) <= SHORT]
    group.lines += all_lines(block)


def points_of(block: Block) -> list[list[Line]]:
    """The points of a long numbered list, each with the sentence that introduces the
    list. Empty for a short list or a table."""
    points: list[list[Line]] = []
    for line in block.lines:
        if NUMBER.match(line.text):
            points.append([line])
        elif points:
            # "a)", or the rest of a sentence: it belongs to the point above.
            points[-1].append(line)
    if block.kind != "list" or len(points) < LONG_LIST:
        return []
    # A long sentence would weigh more than the point itself.
    intro = block.intro if block.intro and len(block.intro.text) <= SHORT else None
    # The sentence is written again, so the page to show is the page of the point.
    return [
        ([intro._replace(page=point[0].page)] if intro else []) + point for point in points
    ]


def cut_group(group: Group, max_characters: int) -> list[list[Line]]:
    title_room = len(group.title) + 2 if group.title else 0
    if title_room + length(group.lines) - 1 <= max_characters:
        return [group.lines]

    # Keep room for " (part 10 of 12)".
    room = max_characters - title_room - 20
    repeated = group.repeated
    if length(repeated) > room / 2:
        repeated = []
    room = max(room - length(repeated), 1)

    parts: list[list[Line]] = [[]]
    for line in group.lines:
        for piece in cut_line(line, room):
            if parts[-1] and length(parts[-1]) + len(piece.text) > room:
                parts.append([])
            parts[-1].append(piece)
    return [parts[0]] + [repeated + part for part in parts[1:]]


def cut_line(line: Line, room: int) -> Iterator[Line]:
    """Cut a very long line between sentences, or between words if there is no choice."""
    if len(line.text) <= room:
        yield line
        return
    current = ""
    for sentence in SENTENCE_END.split(line.text):
        for piece in [sentence] if len(sentence) <= room else cut_words(sentence, room):
            if current and len(current) + 1 + len(piece) > room:
                yield line._replace(text=current)
                current = piece
            else:
                current = f"{current} {piece}".strip()
    yield line._replace(text=current)


def cut_words(sentence: str, room: int) -> Iterator[str]:
    while len(sentence) > room:
        space = sentence.rfind(" ", 0, room + 1)
        end = space if space > 0 else room
        yield sentence[:end]
        sentence = sentence[end:].strip()
    if sentence:
        yield sentence

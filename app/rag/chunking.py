"""Cut a document into chunks: the pieces that the search will find.

    chunks = chunk_pages(load_document(Path("documents/italy/visa-tourism.pdf")))

The cuts follow the structure of the document:
1. A new title or a new language starts a new chunk.
2. A numbered list or a table stays with the sentence that introduces it, the short note
   that follows it, and the description above it if everything fits in one chunk.
3. The rest is grouped, without cutting a paragraph or a list.
4. Only what is longer than max_characters is cut: between two points or two rows
   first, then between two sentences. A point is cut only if it is too long alone.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.rag.blocks import Block, Line, find_blocks
from app.rag.language import Language
from app.rag.schemas import Chunk, Page

# About 500 tokens in English, one page of text. To review once the embedding model is
# chosen: each model has its own limit, and Arabic needs more tokens for the same length.
MAX_CHARACTERS = 2000
# A text this short is hard to understand alone: it stays with the list or table beside it.
SHORT = 300

# Less text than this under a title is often the sign of a wrong cut.
VERY_SHORT = 100
# An e-mail, a link, a phone number, an hour such as 8h or 14:30, or "113, Green Street".
NOT_A_TITLE = re.compile(
    r"@|https?://|www\.|\d{5,}|\b\d{1,2} ?h\b|\b\d{1,2}[h:]\d{2}\b|^\d+,? ", re.IGNORECASE
)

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


def chunk_pages(pages: list[Page], max_characters: int = MAX_CHARACTERS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for group in group_blocks(find_blocks(pages), max_characters):
        parts = cut_group(group, max_characters)
        for index, lines in enumerate(parts, start=1):
            # Say that a list is not complete, or 6 documents out of 10 look like all.
            part = f"(part {index} of {len(parts)})" if len(parts) > 1 else ""
            heading = f"{group.title} {part}".strip()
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


def find_problems(chunk: Chunk) -> list[str]:
    """What looks like a wrong cut, for a person to check. Nothing is changed."""
    problems = []
    title = chunk.title.split(" > ")[-1]
    if NOT_A_TITLE.search(title):
        problems.append(f'the title looks like an address, a contact or a time: "{title}"')
    body = chunk.text.split("\n\n", 1)[-1] if title else chunk.text
    if len(body) < VERY_SHORT:
        problems.append(f"very short: {len(body)} characters")
    return problems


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
    # Even if the list is too long and will be cut: its first part keeps the short text.
    if stands_alone(block) and not group.closed and length(group.lines) <= SHORT:
        return True
    if len(group.title) + 2 + length(group.lines) + size > max_characters:
        return False
    if stands_alone(block):
        return not group.closed
    if group.closed:
        return block.kind == "paragraph" and group.notes + size <= SHORT
    return True


def add_to_group(group: Group, block: Block) -> None:
    if group.closed:
        group.notes += length(block.lines)
    elif stands_alone(block):
        group.closed = True
    if stands_alone(block) or (not group.lines and block.kind == "list"):
        repeated = [block.intro] if block.intro else []
        if block.kind == "table":
            repeated.append(block.lines[0])  # The names of the columns.
        # Repeating a long paragraph would leave too little room for the rest.
        group.repeated = [line for line in repeated if len(line.text) <= SHORT]
    group.lines += all_lines(block)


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
    for point in join_points(group.lines):
        whole = length(point) - 1 <= room
        pieces = [point] if whole else [[part] for line in point for part in cut_line(line, room)]
        for piece in pieces:
            if parts[-1] and length(parts[-1]) + length(piece) - 1 > room:
                parts.append([])
            parts[-1] += piece
    return [parts[0]] + [repeated + part for part in parts[1:]]


def join_points(lines: list[Line]) -> list[list[Line]]:
    """Put each point of a list with the lines that continue it. Other lines stay alone."""
    points: list[list[Line]] = []
    for line in lines:
        if line.continues and points:
            points[-1].append(line)
        else:
            points.append([line])
    return points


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

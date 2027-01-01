"""Find the structure of a document: its titles, paragraphs, lists, tables and pictures.

Only general signs are used, such as "1)" or " | ", never the words of one document.
"""

import re
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal, NamedTuple

from app.rag.cleaning import LIST_POINT, SENTENCE_END
from app.rag.language import Language, find_language
from app.rag.schemas import Page

NUMBER = re.compile(r"([0-9]{1,2})[.)]\s")
HEADING = re.compile(r"(#+)\s+(.+)")
# A PDF does not say which lines are titles, so short lines are considered.
LONGEST_TITLE = 80
# A title can end with a long reference: "INTERNSHIP VISA (Article 39-bis, ...)". It does
# not count in those 80 characters, but the whole line still has a limit.
IN_BRACKETS = re.compile(r"\s*\([^()]*\)")
LONGEST_TITLE_LINE = 200
# Titles found that way are placed below the real ones, which have levels 1 to 9.
GUESSED_LEVEL = 10


class Line(NamedTuple):
    text: str
    page: int | None
    # The file name, if the line refers to a picture.
    image: str | None = None
    # It continues the point of a list above it: the two must not be cut apart.
    continues: bool = False


@dataclass
class Block:
    kind: Literal["title", "paragraph", "list", "table", "pictures"]
    lines: list[Line]
    language: Language | None = None
    # For titles: 1 is the most important.
    level: int = 0
    # The sentence that introduces a list or a table: "You must submit:".
    intro: Line | None = None

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def last_number(self) -> int:
        """The last number of a list: 6 if it stops at "6)". 0 if it has no numbers."""
        numbers = [int(match[1]) for line in self.lines if (match := NUMBER.match(line.text))]
        return numbers[-1] if numbers else 0


def find_blocks(pages: list[Page]) -> list[Block]:
    blocks: list[Block] = []
    lines = [line.strip() for page in pages for line in page.text.split("\n")]
    # One title can be only the name of the page. From two, the author marks the titles,
    # and a guess would only add wrong ones, such as an address.
    guess = sum(bool(HEADING.fullmatch(line)) for line in lines) < 2
    for page in pages:
        for block in page_blocks(page, guess):
            add_block(blocks, block)
    blocks = keep_lonely_titles(blocks)
    set_languages(blocks)
    return attach_intros(blocks)


def page_blocks(page: Page, guess: bool = True) -> list[Block]:
    """One block per line. add_block then joins the points of a list, and so on.

    guess: look for titles that are not marked.
    """
    pictures = {example.line: example for example in page.examples}
    lines = [line.strip() for line in page.text.split("\n") if line.strip()]

    blocks = []
    # A title beside a logo is read as the caption of the logo. Put it back on top.
    logo = None
    if len(page.examples) == 1:
        only = page.examples[0]
        if only.verdict is None and only.caption.isupper():
            logo = only.line
            blocks.append(Block("title", [Line(only.caption, page.number)], level=1))

    for index, text in enumerate(lines):
        line = Line(text, page.number)
        if text == logo:
            continue
        if text in pictures:
            blocks.append(Block("pictures", [line._replace(image=pictures[text].file_name)]))
        elif heading := HEADING.fullmatch(text):
            title = Line(heading[2], page.number)
            blocks.append(Block("title", [title], level=len(heading[1])))
        elif " | " in text:
            blocks.append(Block("table", [line]))
        elif LIST_POINT.match(text):
            blocks.append(Block("list", [line]))
        else:
            above = lines[index - 1] if index else ""
            below = lines[index + 1] if index + 1 < len(lines) else ""
            if guess and below not in pictures and is_title(above, text, below):
                blocks.append(Block("title", [line], level=GUESSED_LEVEL))
            else:
                blocks.append(Block("paragraph", [line]))
    return blocks


def is_title(above: str, text: str, below: str) -> bool:
    """A short line without final punctuation, with some text under it."""
    return (
        looks_like_title(text)
        and not above.endswith(":")
        and bool(below)
        # Several short lines in a row are more likely an address.
        and not looks_like_title(below)
        and " | " not in below
    )


def looks_like_title(text: str) -> bool:
    short = IN_BRACKETS.sub("", text)
    return (
        0 < len(short) <= LONGEST_TITLE
        and len(text) <= LONGEST_TITLE_LINE
        and not text[0].islower()
        and text[-1] not in ".,;:!?؟،؛"
        and not LIST_POINT.match(text)
        and " | " not in text
    )


def add_block(blocks: list[Block], new: Block) -> None:
    """Add the block, or join it to the one it continues."""
    if new.kind == "list":
        start = list_to_continue(blocks, new)
        if start is not None:
            # Whatever is between two points belongs to the list, except the pictures:
            # they are always written at the end of their page.
            between = blocks[start + 1 :]
            del blocks[start + 1 :]
            for block in between:
                if block.kind != "pictures":
                    continue_list(blocks[start], block.lines)
            continue_list(blocks[start], new.lines)
            blocks += [block for block in between if block.kind == "pictures"]
            return
    elif new.kind in ("table", "pictures") and blocks and blocks[-1].kind == new.kind:
        blocks[-1].lines += new.lines
        return
    elif new.kind == "paragraph":
        cut = list_cut_by_page(blocks, new)
        if cut is not None:
            continue_list(cut, new.lines)
            return
    blocks.append(new)


def continue_list(block: Block, lines: list[Line]) -> None:
    """Add lines to a list. In a numbered list, a line without a number goes with its point."""
    numbered = block.last_number > 0
    for line in lines:
        block.lines.append(line._replace(continues=numbered and not NUMBER.match(line.text)))


def list_cut_by_page(blocks: list[Block], new: Block) -> Block | None:
    """The numbered list whose last sentence stops at the end of the page above new."""
    # The pictures are always written at the end of their page.
    above = next((block for block in reversed(blocks) if block.kind != "pictures"), None)
    page = new.lines[0].page
    if above is None or above.kind != "list" or not above.last_number or page is None:
        return None
    if above.lines[-1].page != page - 1 or above.lines[-1].text.endswith(SENTENCE_END):
        return None
    # Some lists have no final punctuation at all: then its absence says nothing.
    others = above.lines[:-1]
    return above if all(line.text.endswith(SENTENCE_END) for line in others) else None


def list_to_continue(blocks: list[Block], new: Block) -> int | None:
    """The position of the list that this point continues, even from the page before."""
    number = new.last_number
    page = new.lines[0].page
    just_before = True
    for index in range(len(blocks) - 1, -1, -1):
        block = blocks[index]
        if block.kind == "list":
            follows = number == block.last_number + 1 and number > 1
            if number and block.last_number:
                # 12) after 11) is the same list, even if it quotes another language.
                return index if follows else None
            # Points without numbers: "a)", "-" or a bullet.
            return index if just_before and same_language(block, new) else None
        if block.kind == "title":
            # The header of a new page looks like a title, but does not end the list.
            header = block.level == GUESSED_LEVEL and block.lines[0].page == page
            if not header or any(b.lines[0].page == page for b in blocks[:index]):
                return None
        if block.kind != "pictures":
            just_before = False
    return None


def same_language(one: Block, other: Block) -> bool:
    languages = {find_language(one.text), find_language(other.text)} - {None}
    return len(languages) < 2


def keep_lonely_titles(blocks: list[Block]) -> list[Block]:
    """A title with nothing under it becomes a paragraph, so that no text is lost."""
    kept = []
    for block, below in pairwise([*blocks, None]):
        nothing_under = below is None or (below.kind == "title" and below.level <= block.level)
        if block.kind == "title" and nothing_under:
            block = Block("paragraph", block.lines)
        kept.append(block)
    return kept


def set_languages(blocks: list[Block]) -> None:
    """When a block has too few words, use the language of its neighbours."""
    for block in blocks:
        block.language = find_language(block.text)
    # A title goes with what is under it. The rest goes with what is above it.
    for block, below in reversed(list(pairwise(blocks))):
        if block.kind == "title":
            block.language = block.language or below.language
    for above, block in pairwise(blocks):
        block.language = block.language or above.language
    # Only the start of the document can still be unknown.
    for block, below in reversed(list(pairwise(blocks))):
        block.language = block.language or below.language


def attach_intros(blocks: list[Block]) -> list[Block]:
    """Give each list and table the paragraph that introduces it."""
    result: list[Block] = []
    for block in blocks:
        above = result[-1] if result else None
        if (
            above
            and above.kind == "paragraph"
            and above.language == block.language
            # Before a table, the paragraph usually explains it, even without ":".
            and (block.kind == "table" or (block.kind == "list" and above.text.endswith(":")))
        ):
            block.intro = result.pop().lines[0]
        result.append(block)
    return result

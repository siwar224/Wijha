"""What each step of the RAG produces: pages after parsing, then chunks after chunking."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Text that must contain something: "" and "   " are rejected. trips/ has the same
# line: repeating it keeps the two modules independent.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Example(BaseModel):
    """One picture of a PDF with the words that explain it, such as "too close"."""

    model_config = ConfigDict(extra="forbid")

    source: Text
    page: int = Field(ge=1)
    # 1, 2, 3... on each page, from top to bottom and from left to right.
    number: int = Field(ge=1)
    # From a tick or a cross on the picture. None if there is no mark.
    verdict: Literal["correct", "not correct"] | None = None
    # Empty when no text was found next to the picture. Never guessed.
    caption: str
    # A JPEG file, showing the picture together with its caption.
    image: bytes

    @property
    def file_name(self) -> str:
        return f"page-{self.page:02}-example-{self.number}.jpg"

    @property
    def line(self) -> str:
        """How the page text refers to the picture.

        "Not correct: too close [image: page-01-example-1.jpg]"
        """
        words = ": ".join(filter(None, [(self.verdict or "").capitalize(), self.caption]))
        return f"{words} [image: {self.file_name}]".strip()


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The file name, so that an answer can say where it comes from.
    source: Text
    # Starts at 1, as in a PDF reader. None for web pages and Word files, which
    # have no fixed pages.
    number: int | None = Field(default=None, ge=1)
    # Text refuses an empty string, so a page can never be silently empty.
    text: Text
    # The pictures of this page. The text ends with one line for each of them.
    examples: list[Example] = Field(default_factory=list)


class Chunk(BaseModel):
    """A piece of a document, small enough to search and complete enough to understand."""

    model_config = ConfigDict(extra="forbid")

    source: Text
    # 1, 2, 3... in the order of the document.
    number: int = Field(ge=1)
    # "Title > Subtitle". Empty when the document has no title.
    title: str
    # What will be searched. It starts with the title, so that it makes sense alone.
    text: Text
    # Both None for web pages and Word files. The same number if it is all on one page.
    first_page: int | None = Field(default=None, ge=1)
    last_page: int | None = Field(default=None, ge=1)
    # None when the words are not enough to know.
    language: Literal["fr", "en", "ar"] | None = None
    # File names of the pictures the text refers to.
    images: list[str] = Field(default_factory=list)

"""What parsing produces: the text of a document, page by page."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Text that must contain something: "" and "   " are rejected. trips/ has the same
# line: repeating it keeps the two modules independent.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The file name, so that an answer can say where it comes from.
    source: Text
    # Starts at 1, as in a PDF reader. None for web pages and Word files, which
    # have no fixed pages.
    number: int | None = Field(default=None, ge=1)
    # Text refuses an empty string, so a page can never be silently empty.
    text: Text

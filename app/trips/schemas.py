"""The data contract: what a valid trip brief looks like.

None means "the customer did not say it". An incomplete brief is still valid;
listing what is missing is the job of completeness.py.
"""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Text that must contain something: "" and "   " are rejected.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# [0-9] and not \d, because \d also accepts Arabic digits such as ٤.
YearMonth = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class TripBrief(BaseModel):
    # Reject any field that is not listed here, instead of silently ignoring it.
    model_config = ConfigDict(extra="forbid")

    destination: Text | None = None
    departure_city: Text | None = None

    start_date: date | None = None
    end_date: date | None = None
    travel_month: YearMonth | None = None
    nights: int | None = Field(default=None, ge=1, le=90)
    # True only when the customer says they are not coming back: "one way".
    # Nights can still be filled: they are the stay, not the return.
    one_way: bool = False

    adults: int | None = Field(default=None, ge=1)
    # True as soon as the customer mentions children, even without a number:
    # "with my kids" gives children_mentioned=True and children=None.
    children_mentioned: bool = False
    # None: the customer gave no number. 0: they said there are none.
    children: int | None = Field(default=None, ge=0)
    child_ages: list[Annotated[int, Field(ge=0)]] = Field(default_factory=list)

    budget_amount: float | None = Field(default=None, gt=0)
    budget_currency: Literal["EUR", "TND", "MAD", "SAR", "USD"] | None = None

    constraints: list[Text] = Field(default_factory=list)
    # The only required field: every message is written in some language.
    language: Literal["fr", "ar", "en"]

    @model_validator(mode="after")
    def check_dates(self) -> Self:
        """Check the rules that involve more than one field."""
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")

        if self.travel_month and (self.start_date or self.end_date):
            raise ValueError("travel_month must be empty when an exact date is given")

        return self


class Message(BaseModel):
    """One line of the conversation, sent back by the page each time."""

    role: Literal["customer", "app"]
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class TripRequest(BaseModel):
    # Oldest first.
    messages: list[Message]

    @model_validator(mode="after")
    def check_customer_wrote(self) -> Self:
        if not any(message.role == "customer" for message in self.messages):
            raise ValueError("at least one customer message is needed")
        return self


class TripResponse(BaseModel):
    status: Literal["complete", "needs_info"]
    brief: TripBrief
    missing: list[str]
    question: str | None


class TranscriptionResponse(BaseModel):
    """What the customer said. Empty if no words were heard."""

    text: str

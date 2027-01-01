"""The three models that can write the answers, with their limits and prices.

All three get the same texts, the same prompt and the same settings, so that they can be
compared. The values below come from the official pages in "sources", read on READ_ON.
Limits that the provider sends with its answers are more exact: the pages use those first.
"""

from datetime import date
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from app.config import Settings
from app.llm.base import LLMClient
from app.llm.hosted import create_hosted_client

READ_ON = date(2027, 1, 1)
# The same limit as app/llm/hosted.py, so that no model may write more than another.
MAX_OUTPUT_TOKENS = 2000


class Link(BaseModel):
    label: str
    url: str


class FirstTest(BaseModel):
    """The same 6 questions to each model on 1 January 2027, before the rule about fees.

    Claude gave the points, at most 48. The numbers are the real ones of that day.
    """

    points: int
    # The average for one question.
    seconds: float
    # For the 6 questions together. The cost is an estimate, in dollars.
    input_tokens: int
    output_tokens: int
    cost: float


class AnswerModel(BaseModel):
    # The name in the address of its page.
    key: str
    name: str
    # The exact name that the provider expects.
    id: str
    provider: Literal["Groq", "Cloudflare"]
    # "Preview" models can be withdrawn at short notice.
    stage: str | None
    thinking: str

    # None: the official pages give no such limit.
    requests_per_minute: int | None
    requests_per_day: int | None
    tokens_per_minute: int | None
    tokens_per_day: int | None
    neurons_per_day: int | None = None
    limits_note: str

    # In US dollars per million tokens, on the paid plan.
    input_price: float
    output_price: float
    # None: no lower price for repeated text.
    cached_price: float | None = None
    # Cloudflare counts its free limit in neurons, per million tokens.
    input_neurons: int | None = None
    output_neurons: int | None = None

    sources: list[Link]

    # siwar's choice, with its reason. An inactive model keeps its page but takes no question.
    choice: Literal["chosen", "not chosen", "kept"]
    active: bool
    choice_note: str
    first_test: FirstTest

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int) -> float:
        """The price in dollars, as it would be on the paid plan."""
        cached_price = self.input_price if self.cached_price is None else self.cached_price
        return (
            (input_tokens - cached_tokens) * self.input_price
            + cached_tokens * cached_price
            + output_tokens * self.output_price
        ) / 1_000_000

    def neurons(self, input_tokens: int, output_tokens: int) -> float | None:
        if self.input_neurons is None or self.output_neurons is None:
            return None
        used = input_tokens * self.input_neurons + output_tokens * self.output_neurons
        return used / 1_000_000


GROQ_NOTE = (
    "Groq's table calls these the base limits of the Developer plan and gives no separate "
    "table for the free plan. Another Groq page gives higher numbers. Your own limits are on "
    "console.groq.com/settings/limits. Groq also sends two of them with each answer, and this "
    "page then uses those."
)
GROQ_LIMITS = Link(label="Groq: rate limits", url="https://console.groq.com/docs/rate-limits")

MODELS = {
    model.key: model
    for model in [
        AnswerModel(
            key="qwen",
            name="Qwen 3.8 27B",
            id="qwen/qwen3.8-27b",
            provider="Groq",
            stage="Preview",
            thinking="Off",
            requests_per_minute=10,
            requests_per_day=100,
            tokens_per_minute=8_000,
            tokens_per_day=200_000,
            limits_note=GROQ_NOTE,
            input_price=0.80,
            output_price=4.00,
            sources=[
                GROQ_LIMITS,
                Link(
                    label="Groq: price",
                    url="https://console.groq.com/docs/model/qwen/qwen3.8-27b",
                ),
            ],
            choice="kept",
            active=True,
            choice_note="Same points as GPT-OSS 120B in the first test, but about 2.5 times the "
            "price, and only a preview model.",
            first_test=FirstTest(
                points=46, seconds=1.9, input_tokens=14024, output_tokens=518, cost=0.01329
            ),
        ),
        AnswerModel(
            key="gpt-oss",
            name="GPT-OSS 120B",
            id="openai/gpt-oss-120b",
            provider="Groq",
            stage="Production",
            thinking="Low. This model cannot turn it off, and its thinking counts as output tokens",
            requests_per_minute=10,
            requests_per_day=100,
            tokens_per_minute=8_000,
            tokens_per_day=200_000,
            limits_note=GROQ_NOTE,
            input_price=0.33,
            output_price=0.71,
            cached_price=0.17,
            sources=[
                GROQ_LIMITS,
                Link(
                    label="Groq: price",
                    url="https://console.groq.com/docs/model/openai/gpt-oss-120b",
                ),
            ],
            choice="chosen",
            active=True,
            choice_note="By siwar on 1 January 2027: first with Qwen in the first test, cheaper, "
            "and a production model.",
            first_test=FirstTest(
                points=46, seconds=1.7, input_tokens=14102, output_tokens=1113, cost=0.00528
            ),
        ),
        AnswerModel(
            key="gemma",
            name="Gemma 4 26B",
            id="@cf/google/gemma-4-26b-a4b-it",
            provider="Cloudflare",
            stage=None,
            thinking="Off",
            requests_per_minute=300,
            requests_per_day=None,
            tokens_per_minute=None,
            tokens_per_day=None,
            neurons_per_day=10_000,
            limits_note="Cloudflare has no daily limit in questions or tokens. It counts "
            "neurons, its own unit of work: 10,000 are free each day, for all its models "
            "together. They start again at 00:00 UTC.",
            input_price=0.10,
            output_price=0.30,
            input_neurons=9_091,
            output_neurons=27_273,
            sources=[
                Link(
                    label="Cloudflare: limits",
                    url="https://developers.cloudflare.com/workers-ai/platform/limits/",
                ),
                Link(
                    label="Cloudflare: price and neurons",
                    url="https://developers.cloudflare.com/workers-ai/platform/pricing/",
                ),
            ],
            choice="not chosen",
            active=False,
            choice_note="Turned off by siwar on 1 January 2027, after trying it and after the "
            "first test: it had the fewest points and lost them on prices. The page "
            "stays for the report.",
            first_test=FirstTest(
                points=43, seconds=2.2, input_tokens=14056, output_tokens=560, cost=0.00157
            ),
        ),
    ]
}


def find_missing_keys(model: AnswerModel, settings: Settings) -> list[str]:
    """The names that are not filled in .env. The values are never shown."""
    if model.provider == "Groq":
        needed: dict[str, Any] = {"GROQ_API_KEY": settings.groq_api_key}
    else:
        needed = {
            "CLOUDFLARE_ACCOUNT_ID": settings.cloudflare_account_id,
            "CLOUDFLARE_API_TOKEN": settings.cloudflare_api_token,
        }
    return [name for name, value in needed.items() if value is None]


def create_client(
    model: AnswerModel, settings: Settings, transport: httpx.BaseTransport
) -> LLMClient:
    """Check find_missing_keys first: the keys must be there."""
    if model.provider == "Groq":
        effort = "none" if model.key == "qwen" else "low"
        changes = {"groq_model": model.id, "groq_reasoning_effort": effort}
        return create_hosted_client(settings.model_copy(update=changes), transport)

    account = settings.cloudflare_account_id
    return LLMClient(
        base_url=f"{settings.cloudflare_base_url}/accounts/{account}/ai/v1",
        model=model.id,
        timeout=settings.llm_timeout_seconds,
        api_key=settings.cloudflare_api_token.get_secret_value(),
        options={
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
            # Without this, Gemma thinks first, which costs many more tokens.
            "chat_template_kwargs": {"enable_thinking": False},
        },
        transport=transport,
    )

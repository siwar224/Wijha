"""Check that Cloudflare answers, and see what vectors are good for.

    python -m scripts.try_embeddings

It compares one question with three invented sentences. The sentence that answers the
question should get the highest score. None of your documents are sent.
"""

import math
import sys

from app.config import Settings
from app.llm.base import LLMError, LLMRateLimited, LLMRejected
from app.rag.embeddings import CloudflareEmbedder, Vector

QUESTION = "Combien de bagages puis-je prendre ?"
SENTENCES = [
    "Each passenger can take one suitcase of 23 kg.",
    "The visa application costs 90 euros.",
    "يمكنك إلغاء الرحلة قبل 24 ساعة.",
]


def similarity(a: Vector, b: Vector) -> float:
    """Cosine similarity: close to 1 for the same meaning, lower for other subjects."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def explain(error: LLMError) -> str:
    if isinstance(error, LLMRejected) and error.status in (400, 401, 403, 404):
        return f"{error}. Check the account ID and the token in .env."
    if isinstance(error, LLMRateLimited):
        return f"{error}. Cloudflare is busy, or today's free limit is used up."
    return str(error)


def main() -> int:
    try:
        question, *sentences = CloudflareEmbedder(Settings()).embed([QUESTION, *SENTENCES])
    except (LLMError, ValueError) as error:
        print("FAILED  ", explain(error) if isinstance(error, LLMError) else error)
        return 1

    print(f"OK       each text became {len(question)} numbers")
    print(f"Question: {QUESTION}")
    for text, vector in zip(SENTENCES, sentences, strict=True):
        print(f"{similarity(question, vector):.2f}     {text}")
    return 0


if __name__ == "__main__":
    # An older Windows terminal cannot print Arabic: show "?" instead of stopping.
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())

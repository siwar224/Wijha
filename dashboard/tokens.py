"""Count the tokens of a text, as the embedding model cuts it.

Each model has its own way to cut words, so the count uses the official file of BGE-M3.
It is downloaded once (17 MB), then read from this computer. The texts are never sent.
"""

from collections.abc import Callable
from functools import lru_cache

from tokenizers import Tokenizer

# The same model as app/rag/embeddings.py. The revision is fixed, so that a count
# never changes, and so that the saved file is used without asking the network.
REPOSITORY = "BAAI/bge-m3"
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"

# None when the file could not be downloaded: the page then says so.
TokenCounter = Callable[[str], int | None]


@lru_cache
def load_counter() -> TokenCounter:
    tokenizer = Tokenizer.from_pretrained(REPOSITORY, revision=REVISION)
    # Count the whole text, even if the file asks to cut or to fill it.
    tokenizer.truncation = None
    tokenizer.padding = None
    compiled = tokenizer.compile()
    # The two marks that the model adds, for the start and the end, are included.
    return lambda text: len(compiled.encode(text).ids)


def get_token_counter() -> TokenCounter:
    try:
        return load_counter()
    except Exception:
        # No network on the first use, for example. An error is not kept, so the next
        # request tries again.
        return lambda text: None

"""Open a page to try the document search with your own questions.

    python -m scripts.search_page

Then open http://127.0.0.1:8001. Press Ctrl+C here to stop.

The page is only for the developer. It is not part of the app: 127.0.0.1 can only be
reached from this computer, and Docker does not copy the scripts folder. The question is
sent to Cloudflare, which makes its vector. It is neither saved nor logged.
"""

import sys
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import Settings
from app.llm.base import LLMError
from app.rag.embeddings import MODEL, CloudflareEmbedder
from app.rag.schemas import Text
from app.rag.search import SearchResult, search
from app.rag.store import IndexNotReady, load_index
from scripts.build_index import INDEX
from scripts.parse_documents import ROOT
from scripts.try_embeddings import explain

# The app itself uses 8000, so both can run at the same time.
PORT = 8001

app = FastAPI(title="Wijha document search")
# The logo and the fonts of the customer page.
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"))


class SearchRequest(BaseModel):
    # The same limit as a customer message.
    question: Annotated[Text, Field(max_length=2000)]


@lru_cache
def get_embedder() -> CloudflareEmbedder:
    return CloudflareEmbedder(Settings())


def get_index_file() -> Path:
    return INDEX


@app.get("/", include_in_schema=False)
def show_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("search_page.html"))


# POST and not GET: with GET, the question would be in the address, and the server
# prints every address.
@app.post("/searches")
def create_search(
    request: SearchRequest,
    embedder: Annotated[CloudflareEmbedder, Depends(get_embedder)],
    index_file: Annotated[Path, Depends(get_index_file)],
) -> list[SearchResult]:
    try:
        # Read each time, so that a new index is used without restarting.
        return search(request.question, embedder, load_index(index_file, MODEL))
    except IndexNotReady as error:
        raise HTTPException(503, str(error)) from None
    except LLMError as error:
        raise HTTPException(502, f"Cloudflare: {explain(error)}") from None


def main() -> int:
    try:
        get_embedder()
    except ValueError as error:
        print(f"NOT STARTED: {error}")
        return 1
    print(f"Open http://127.0.0.1:{PORT} in your browser. Ctrl+C stops the page.")
    uvicorn.run(app, host="127.0.0.1", port=PORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())

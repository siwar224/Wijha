"""Open the dashboard that shows every step of the document search.

    python -m dashboard.server

Then open http://127.0.0.1:8002. Press Ctrl+C here to stop.

It is only for the developer and is not part of the customer app: 127.0.0.1 can only be
reached from this computer, and Docker does not copy this folder.
"""

from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from dashboard import exam, generation, ground_truth
from dashboard.api import router
from scripts.parse_documents import ROOT

# 8000 is the customer app and 8001 the search test page, so all three can run together.
PORT = 8002
PAGES = Path(__file__).parent / "pages"
# Address -> page. The page itself reads the IDs in its address.
ROUTES = {
    "/documents": "documents.html",
    "/documents/{document_id}": "document.html",
    "/parsing": "parsing.html",
    "/documents/{document_id}/parsing": "parsing.html",
    "/chunking": "chunks.html",
    "/documents/{document_id}/chunks": "chunks.html",
    "/retrieval": "retrieval.html",
    "/evaluation": "evaluation.html",
    "/evaluation/{question_id}": "question.html",
    "/models/{key}": "model.html",
    "/settings": "settings.html",
}

app = FastAPI(title="Wijha RAG dashboard")
# Another website could point its own name at this computer to read the documents.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.include_router(router)
app.include_router(ground_truth.router)
app.include_router(generation.router)
app.include_router(exam.router)


@app.get("/", include_in_schema=False)
def go_to_documents() -> RedirectResponse:
    return RedirectResponse("/documents")


def add_page(address: str, file: str) -> None:
    app.add_api_route(address, lambda: FileResponse(PAGES / file), include_in_schema=False)


for address, file in ROUTES.items():
    add_page(address, file)

app.mount("/assets", StaticFiles(directory=Path(__file__).parent / "assets"))
# The logo and the fonts of the customer page.
app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"))


if __name__ == "__main__":
    print(f"Open http://127.0.0.1:{PORT} in your browser. Ctrl+C stops the dashboard.")
    uvicorn.run(app, host="127.0.0.1", port=PORT)

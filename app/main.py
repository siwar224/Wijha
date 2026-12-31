"""The web server: it puts the endpoints and the page together.

The work itself is in the folders next to this file. trips/ and rag/ never import
each other. Both may use llm/ and config.py.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.trips.api import router as trips_router

STATIC_FOLDER = Path(__file__).parent / "static"

app = FastAPI(title="Wijha")
app.include_router(trips_router)


@app.get("/", include_in_schema=False)
def show_test_page() -> FileResponse:
    return FileResponse(STATIC_FOLDER / "index.html")


# The files the page needs, such as the logo.
app.mount("/static", StaticFiles(directory=STATIC_FOLDER))

import logging
import math

import pytest
from fastapi.testclient import TestClient

from app.llm.base import LLMRejected
from app.rag.embeddings import MODEL
from app.rag.schemas import Chunk
from app.rag.search import SearchResult, complete_lists, search
from app.rag.store import Entry, Index, IndexNotReady, load_index, save_index
from scripts.search_page import app, get_embedder, get_index_file

ENGLISH, FRENCH, ARABIC = "What is the price of it?", "Quel est le prix ?", "كم السعر؟"


def direction(degrees):
    """A vector as an arrow on paper: the smaller the angle, the closer the meaning."""
    return [math.cos(math.radians(degrees)), math.sin(math.radians(degrees))]


class FakeEmbedder:
    """Every question points to 0 degrees."""

    def __init__(self, error=None):
        self.error = error

    def embed(self, texts):
        if self.error:
            raise self.error
        return [direction(0) for _ in texts]


def entry(name, degrees, language="en", source="visa.pdf"):
    chunk = Chunk(source=source, number=1, title="", text=name, language=language)
    return Entry(chunk=chunk, vector=direction(degrees))


def find(question, *entries):
    index = Index(model=MODEL, entries=list(entries))
    return [result.chunk.text for result in search(question, FakeEmbedder(), index)]


def test_gives_the_five_closest_chunks_in_order():
    degrees = {"far": 80, "second": 20, "first": 5, "fifth": 70, "third": 40, "fourth": 60}
    entries = [entry(name, angle) for name, angle in degrees.items()]

    assert find(ENGLISH, *entries) == ["first", "second", "third", "fourth", "fifth"]


def test_the_score_is_the_cosine_similarity():
    index = Index(model=MODEL, entries=[entry("a", 60)])

    [result] = search(ENGLISH, FakeEmbedder(), index)

    assert result.score == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("question", "expected"),
    # No Arabic copy exists: the closest one stays. The same for a question too short
    # to know its language.
    [(ENGLISH, "english"), (FRENCH, "french"), (ARABIC, "english"), ("Visa ?", "english")],
)
def test_keeps_one_translation_the_best_for_the_question(question, expected):
    entries = [entry("english", 10, "en"), entry("french", 20, "fr"), entry("other", 70, "en")]

    assert find(question, *entries) == [expected, "other"]


def test_a_document_in_another_language_is_still_found():
    entries = [entry("photo", 10, "en", "photo.pdf"), entry("visa", 60, "fr")]

    assert find(FRENCH, *entries) == ["photo", "visa"]


def test_close_chunks_that_are_not_translations_all_stay():
    entries = [
        entry("a", 10),
        entry("same language", 12),
        entry("other document", 14, "fr", "fees.html"),
    ]

    assert find(ENGLISH, *entries) == ["a", "same language", "other document"]


def test_a_cut_list_is_given_with_all_its_parts_in_order():
    def chunk(number, first_line, language="en", source="visa.pdf"):
        text = f"{first_line}\n\ntext"
        return Chunk(source=source, number=number, title="", text=text, language=language)

    chunks = [
        chunk(1, "Papers (part 1 of 3)"), chunk(2, "Papers (part 2 of 3)"),
        chunk(3, "Papers (part 3 of 3)"), chunk(4, "Papiers (part 1 of 3)", "fr"),
        chunk(5, "Papiers (part 2 of 3)", "fr"), chunk(6, "Papiers (part 3 of 3)", "fr"),
        chunk(7, "Fees"), chunk(1, "Papers (part 1 of 3)", source="other.pdf"),
    ]  # fmt: skip
    index = Index(model=MODEL, entries=[Entry(chunk=item, vector=[1.0]) for item in chunks])
    # The search found part 3, its translation, another chunk, then part 1.
    found = [SearchResult(chunk=chunks[place], score=0.9 - place / 10) for place in (2, 3, 6, 0)]

    given = complete_lists(found, index)

    assert [text.chunk for text in given] == [chunks[0], chunks[1], chunks[2], chunks[6]]
    assert [text.score is None for text in given] == [False, True, False, False]


def test_loads_what_was_saved(tmp_path):
    saved = entry("a", 10)
    save_index([saved.chunk], [saved.vector], MODEL, tmp_path / "index.json")

    assert load_index(tmp_path / "index.json", MODEL).entries == [saved]


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "no index"),
        ('{"private words', "cannot be read"),
        ('{"model": "other", "entries": []}', "another model"),
    ],
)
def test_an_unusable_index_says_what_to_do(tmp_path, content, reason):
    file = tmp_path / "index.json"
    if content:
        file.write_text(content, "utf-8")

    with pytest.raises(IndexNotReady, match=f"{reason}.*scripts.build_index") as error:
        load_index(file, MODEL)

    assert "private words" not in str(error.value)


@pytest.fixture
def ask(tmp_path):
    """Send a question to the page's server, with a small index and a fake Cloudflare."""

    def ask(question, error=None, saved=True):
        file = tmp_path / "index.json"
        if saved:
            save_index([entry("a", 0).chunk], [direction(0)], MODEL, file)
        app.dependency_overrides[get_embedder] = lambda: FakeEmbedder(error)
        app.dependency_overrides[get_index_file] = lambda: file
        return TestClient(app).post("/searches", json={"question": question})

    yield ask
    app.dependency_overrides.clear()


def test_the_page_gets_the_chunk_and_its_score(ask):
    [result] = ask(ENGLISH).json()

    assert result["chunk"]["source"] == "visa.pdf"
    assert result["score"] == pytest.approx(1)


@pytest.mark.parametrize("question", ["", "   ", "a" * 2001])
def test_refuses_an_empty_or_long_question(ask, question):
    assert ask(question).status_code == 422


@pytest.mark.parametrize(
    ("options", "status", "reason"),
    [({"error": LLMRejected(401)}, 502, "token"), ({"saved": False}, 503, "build_index")],
)
def test_failures_are_explained_without_logging_the_question(
    ask, caplog, options, status, reason
):
    with caplog.at_level(logging.DEBUG):
        response = ask("my private words", **options)

    assert response.status_code == status
    assert reason in response.json()["detail"]
    assert "my private words" not in caplog.text


def test_serves_the_page():
    assert "Document search" in TestClient(app).get("/").text


def test_the_customer_app_does_not_have_the_test_page():
    from app.main import app as customer_app

    client = TestClient(customer_app)
    assert client.post("/searches", json={"question": "hello"}).status_code == 404
    assert client.get("/static/search_page.html").status_code == 404

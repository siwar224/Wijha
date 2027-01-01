import json
from pathlib import Path

import pytest

from app.rag.embeddings import MODEL
from app.rag.schemas import Chunk
from app.rag.search import SearchResult, choose_best, search
from app.rag.store import Entry, Index
from app.rag.visas import DOCUMENT_VISAS, find_label_problem, find_visas

QUESTIONS = [
    json.loads(line)
    for line in Path("evals/visa_questions.jsonl").read_text(encoding="utf-8").splitlines()
]
CLEAR = [question for question in QUESTIONS if "known_miss" not in question]
MISSED = [question for question in QUESTIONS if "known_miss" in question]


@pytest.mark.parametrize("item", CLEAR, ids=lambda item: item["question"])
def test_finds_the_visa_of_the_question(item):
    assert find_visas(item["question"]) == set(item["visas"])


@pytest.mark.parametrize("item", MISSED, ids=lambda item: item["known_miss"])
def test_the_known_limits(item):
    """Looking for words is not enough here. If one of these starts to work, move it up."""
    assert find_visas(item["question"]) != set(item["visas"])


@pytest.mark.parametrize("source", DOCUMENT_VISAS)
def test_every_label_is_a_known_visa(source):
    assert find_label_problem(source) is None


@pytest.fixture
def find(monkeypatch):
    """Search five documents. The study one is the closest to every question."""
    labels = {"study.pdf": "study", "tourism.pdf": "tourist", "photo.pdf": "all", "typo.pdf": "studdy"}
    for source, label in labels.items():
        monkeypatch.setitem(DOCUMENT_VISAS, source, label)
    sources = [*labels, "new.pdf"]
    entries = [
        Entry(chunk=Chunk(source=source, number=1, title="", text="text"), vector=[1.0, place / 10])
        for place, source in enumerate(sources)
    ]

    class FakeEmbedder:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

    def find(question):
        found = search(question, FakeEmbedder(), Index(model=MODEL, entries=entries))
        return [result.chunk.source for result in found]

    return find


# A missing label or a typing mistake never hides a document.
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Which papers?", ["tourism.pdf", "photo.pdf", "typo.pdf", "new.pdf"]),
        ("Which papers for a student visa?", ["study.pdf", "photo.pdf", "typo.pdf", "new.pdf"]),
        ("Student or tourist visa?", ["study.pdf", "tourism.pdf", "photo.pdf", "typo.pdf", "new.pdf"]),
    ],
)
def test_searches_only_the_documents_of_the_visa(find, question, expected):
    assert find(question) == expected


@pytest.mark.parametrize(
    ("source", "problem"), [("typo.pdf", '"studdy" is not in'), ("new.pdf", "no visa label")]
)
def test_a_bad_label_says_what_to_do(find, source, problem):
    assert problem in find_label_problem(source)
    assert "app/rag/visas.py" in find_label_problem(source)


def test_a_question_about_two_visas_gets_the_best_texts_of_each(monkeypatch):
    for source, label in {"study.pdf": "study", "tourism.pdf": "tourist", "fees.pdf": "all"}.items():
        monkeypatch.setitem(DOCUMENT_VISAS, source, label)
    # The study document has the best places, as in the real one.
    sources = ["study.pdf"] * 9 + ["fees.pdf"] + ["tourism.pdf"] * 6
    found = [
        SearchResult(chunk=Chunk(source=source, number=n, title="", text="text"), score=1 - n / 100)
        for n, source in enumerate(sources, start=1)
    ]

    def numbers(*visas):
        return [item.chunk.number for item in choose_best(found, set(visas))]

    # Text 10 is for every visa. It takes one of the four places of the tourist visa.
    assert numbers("study", "tourist") == [1, 2, 3, 4, 10, 11, 12, 13]
    assert numbers("study") == [1, 2, 3, 4, 5]

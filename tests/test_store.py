import pytest

from app.llm.base import LLMRejected
from app.rag.embeddings import MODEL
from app.rag.schemas import Chunk
from app.rag.store import Index, save_index
from app.rag.visas import DOCUMENT_VISAS
from scripts.build_index import build

CHUNKS = [
    Chunk(source="visa.pdf", number=1, title="Visa", text="Le visa coûte 90 €", first_page=2),
    Chunk(source="visa.pdf", number=2, title="", text="سعر التأشيرة", language="ar"),
]


class FakeEmbedder:
    """Gives each text its own vector, or fails like Cloudflare does."""

    def __init__(self, error=None):
        self.error = error
        self.texts = []

    def embed(self, texts):
        if self.error:
            raise self.error
        self.texts += texts
        return [[float(number), 0.5] for number in range(len(texts))]


def read(file):
    return Index.model_validate_json(file.read_text(encoding="utf-8"))


@pytest.fixture
def documents(tmp_path):
    folder = tmp_path / "documents"
    folder.mkdir()
    for name in ("a", "b"):
        (folder / f"{name}.html").write_text(f"<h1>{name}</h1><p>Text {name}.</p>", "utf-8")
    return folder


def test_saves_each_chunk_with_its_vector(tmp_path):
    file = tmp_path / "index" / "index.json"

    save_index(CHUNKS, [[0.1, -0.2], [0.3, 0.4]], "a-model", file)

    index = read(file)
    assert index.model == "a-model"
    assert [entry.chunk for entry in index.entries] == CHUNKS
    assert [entry.vector for entry in index.entries] == [[0.1, -0.2], [0.3, 0.4]]
    assert [path.name for path in file.parent.iterdir()] == ["index.json"]


def test_a_missing_vector_keeps_the_old_index(tmp_path):
    file = tmp_path / "index.json"
    file.write_text("the old index", "utf-8")

    with pytest.raises(ValueError):
        save_index(CHUNKS, [[0.1]], "a-model", file)

    assert file.read_text("utf-8") == "the old index"


def test_the_script_indexes_every_document(documents, tmp_path):
    file, embedder = tmp_path / "index.json", FakeEmbedder()

    assert build(embedder, documents, file) == 0

    index = read(file)
    assert index.model == MODEL
    assert [entry.chunk.source for entry in index.entries] == ["a.html", "b.html"]
    assert embedder.texts == [entry.chunk.text for entry in index.entries]


def test_a_document_without_a_visa_label_is_indexed_with_a_warning(documents, tmp_path, capsys):
    file = tmp_path / "index.json"
    (documents / "a.html").rename(documents / "Annex_A-Photograph_Guidelines.html")

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(DOCUMENT_VISAS, "Annex_A-Photograph_Guidelines.html", "all")
        assert build(FakeEmbedder(), documents, file) == 0

    [warning] = [line for line in capsys.readouterr().out.splitlines() if "WARNING" in line]
    assert "b.html: it has no visa label" in warning
    assert len(read(file).entries) == 2


def test_running_again_replaces_the_index(documents, tmp_path):
    file = tmp_path / "index.json"
    build(FakeEmbedder(), documents, file)
    (documents / "a.html").unlink()

    build(FakeEmbedder(), documents, file)

    assert [entry.chunk.source for entry in read(file).entries] == ["b.html"]


@pytest.mark.parametrize("problem", ["broken document", "no document", "Cloudflare refuses"])
def test_a_failure_keeps_the_old_index(documents, tmp_path, capsys, problem):
    file = tmp_path / "index.json"
    file.write_text("the old index", "utf-8")
    embedder = FakeEmbedder(LLMRejected(401) if problem == "Cloudflare refuses" else None)
    if problem == "broken document":
        (documents / "broken.pdf").write_bytes(b"not a PDF")
    if problem == "no document":
        for document in documents.iterdir():
            document.unlink()

    assert build(embedder, documents, file) == 1

    assert file.read_text("utf-8") == "the old index"
    assert embedder.texts == []
    assert "NOT SAVED" in capsys.readouterr().out

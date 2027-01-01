import json
import logging
import math
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.llm.base import LLMRejected
from app.rag.chunking import chunk_pages
from app.rag.embeddings import MODEL
from app.rag.loaders import load_document
from app.rag.schemas import Chunk
from app.rag.store import save_index
from app.rag.visas import DOCUMENT_VISAS
from dashboard import api, evaluation, ground_truth
from dashboard.documents import Folders
from dashboard.server import ROUTES, app
from dashboard.tokens import get_token_counter, load_counter
from dashboard.visa import VisaStep, find_with_words, get_visa_finder
from evals.run_ground_truth import TruthFiles, sha256
from evals.run_search import Label, Labels, Question, fingerprint, load_questions

PAGE = "<html><body><h1>Visa</h1><p>The visa costs 90 euros for an adult.</p></body></html>"


def direction(degrees):
    return [math.cos(math.radians(degrees)), math.sin(math.radians(degrees))]


class FakeEmbedder:
    """Every question points to 0 degrees."""

    def __init__(self, error=None):
        self.error = error

    def embed(self, texts):
        if self.error:
            raise self.error
        return [direction(0) for _ in texts]


@pytest.fixture
def folders(tmp_path):
    made = Folders(*(tmp_path / name for name in ("documents", "parsed", "chunks")),
                   tmp_path / "index.json")  # fmt: skip
    made.documents.mkdir()
    return made


@pytest.fixture
def client(folders, tmp_path):
    app.dependency_overrides = {
        api.get_folders: lambda: folders,
        api.get_embedder: lambda: FakeEmbedder(),
        get_visa_finder: lambda: find_with_words,
        api.get_run_file: lambda: tmp_path / "run.json",
        api.get_history_file: lambda: tmp_path / "history.json",
        ground_truth.get_truth_files: lambda: TruthFiles.in_folder(
            tmp_path / "truth.json", tmp_path
        ),
        # One token per word, so that the tests never use the network.
        get_token_counter: lambda: lambda text: len(text.split()),
    }
    yield TestClient(app)
    app.dependency_overrides = {}


def write(folders, name="visa.html", content=PAGE):
    file = folders.documents / name
    file.write_text(content, "utf-8")
    return file


def upload(client, name, content=PAGE.encode()):
    return client.post("/api/documents", content=content, headers={"X-File-Name": quote(name)})


def chunk(number, language="en", text="text"):
    return Chunk(source="visa.html", number=number, title="", text=text, language=language)


@pytest.mark.parametrize("address", [*ROUTES, "/assets/common.js", "/static/icon.png"])
def test_every_page_opens(client, address):
    assert client.get(address).status_code == 200


def test_another_name_for_this_computer_is_refused(client):
    assert client.get("/api/documents", headers={"Host": "evil.example"}).status_code == 400


def test_another_site_cannot_start_a_run(client):
    answer = client.post("/api/evaluation/runs", headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403


def test_no_document(client):
    assert client.get("/api/documents").json() == []


def test_the_status_compares_the_document_with_the_index(client, folders):
    def status():
        [document] = client.get("/api/documents").json()
        return document["status"]

    file = write(folders)
    assert status() == "not_indexed"

    chunks = chunk_pages(load_document(file))
    save_index(chunks, [direction(0)] * len(chunks), MODEL, folders.index)
    assert status() == "indexed"

    write(folders, content=PAGE.replace("90", "100 or more"))
    assert status() == "outdated"


def test_a_document_that_fails_says_why(client, folders):
    write(folders, "bad.pdf", "not a pdf")

    [document] = client.get("/api/documents").json()
    report = client.get(f"/api/documents/{document['id']}/parsing").json()

    assert document["status"] == "failed"
    assert report["errors"] == [document["error"]]
    assert report["pages"] == []


def test_parsing_and_chunks_are_the_real_output(client, folders):
    pages = load_document(write(folders))
    [document] = client.get("/api/documents").json()
    address = f"/api/documents/{document['id']}"

    parsing = client.get(f"{address}/parsing").json()
    chunks = client.get(f"{address}/chunks").json()

    assert [page["text"] for page in parsing["pages"]] == [page.text for page in pages]
    assert [view["chunk"] for view in chunks["chunks"]] == [
        chunk.model_dump() for chunk in chunk_pages(pages)
    ]
    assert len(chunks["strategy"]["rules"]) == 4
    assert [view["tokens"] for view in chunks["chunks"]] == [
        len(chunk.text.split()) for chunk in chunk_pages(pages)
    ]


def test_without_the_tokenizer_the_count_is_empty_and_not_zero(client, folders, monkeypatch):
    def fail(*args, **options):
        raise OSError("no network")

    monkeypatch.setattr("dashboard.tokens.Tokenizer.from_pretrained", fail)
    monkeypatch.setattr("dashboard.tokens.load_counter", load_counter.__wrapped__)
    del app.dependency_overrides[get_token_counter]
    write(folders)
    [document] = client.get("/api/documents").json()

    answer = client.get(f"/api/documents/{document['id']}/chunks")

    assert answer.status_code == 200
    assert {view["tokens"] for view in answer.json()["chunks"]} == {None}


def test_the_original_web_page_cannot_run_code(client, folders):
    write(folders)
    [document] = client.get("/api/documents").json()

    answer = client.get(f"/api/documents/{document['id']}/original")

    assert answer.headers["content-security-policy"].startswith("sandbox; default-src 'none'")


@pytest.mark.parametrize("address", ["/api/documents/abc", "/api/documents/..%2F.env/original"])
def test_only_known_documents_can_be_read(client, address):
    assert client.get(address).status_code == 404


def test_upload(client, folders):
    answer = upload(client, "تأشيرة.html")

    assert answer.status_code == 201
    assert answer.json()["status"] == "not_indexed"
    assert (folders.documents / "uploads" / "تأشيرة.html").read_bytes() == PAGE.encode()


@pytest.mark.parametrize("name", ["", "../a.html", "a\\b.html", "C:a.html", ".a.html", "a.exe"])
def test_refuses_a_bad_name(client, folders, name):
    assert upload(client, name).status_code == 422
    assert list(folders.documents.rglob("*.*")) == []


def test_an_upload_never_replaces_a_document(client, folders):
    file = write(folders)
    assert upload(client, "VISA.html", b"<p>other</p>").status_code == 422
    assert file.read_text("utf-8") == PAGE


@pytest.mark.parametrize("name", ["bad.pdf", "bad.docx"])
def test_an_unreadable_upload_is_not_kept(client, folders, name):
    assert upload(client, name, b"nothing").status_code == 422
    assert list(folders.documents.rglob("bad*")) == []


def test_refuses_an_empty_or_large_upload(client, monkeypatch):
    assert upload(client, "a.html", b"").status_code == 400
    monkeypatch.setattr("dashboard.documents.MAX_UPLOAD_BYTES", 10)
    assert upload(client, "a.html").status_code == 413


def test_the_search_shows_every_chunk_and_what_was_left_out(client, folders):
    # Chunk 2 says the same as chunk 1 in French. The question is in English.
    chunks = [chunk(1), chunk(2, "fr"), *(chunk(number) for number in range(3, 8))]
    vectors = [direction(degrees) for degrees in (10, 5, 40, 50, 60, 70, 80)]
    save_index(chunks, vectors, MODEL, folders.index)

    report = client.post("/api/searches", json={"question": "What is the price of it?"}).json()

    ranks = [(item["chunk"]["number"], item["returned"]) for item in report["results"]]
    assert report["question_tokens"] == 6
    assert report["tokens"] == [1] * 6
    assert ranks == [(1, True), (3, True), (4, True), (5, True), (6, True), (7, False)]
    [hidden] = report["results"][0]["hidden_translations"]
    assert hidden["chunk"]["number"] == 2
    assert hidden["score"] == pytest.approx(math.cos(math.radians(5)))


def test_the_search_shows_the_chunks_about_another_visa(client, folders, monkeypatch):
    monkeypatch.setitem(DOCUMENT_VISAS, "study.html", "study")
    study = [chunk(n).model_copy(update={"source": "study.html"}) for n in (1, 2)]
    vectors = [direction(degrees) for degrees in (40, 20, 10)]
    save_index([chunk(1), *study], vectors, MODEL, folders.index)

    report = client.post("/api/searches", json={"question": "How much is it?"}).json()

    assert report["visas"] == ["tourist"]
    assert [item["chunk"]["source"] for item in report["results"]] == ["visa.html"]
    assert [item["chunk"]["number"] for item in report["other_visas"]] == [2, 1]
    [problem] = report["label_problems"]
    assert problem.startswith("visa.html: it has no visa label")


def test_the_search_uses_the_visa_that_the_model_found(client, folders, monkeypatch):
    for source, visa in {"study.html": "study", "visa.html": "tourist"}.items():
        monkeypatch.setitem(DOCUMENT_VISAS, source, visa)
    study = chunk(1).model_copy(update={"source": "study.html"})
    save_index([chunk(1), study], [direction(10), direction(40)], MODEL, folders.index)
    # No study word here: the words alone would choose tourist.
    step = VisaStep(answer="study", visas=["study"], decided_by="model", requests_left=40)
    app.dependency_overrides[get_visa_finder] = lambda: lambda question: step

    report = client.post("/api/searches", json={"question": "I start in October"}).json()

    assert [item["chunk"]["source"] for item in report["results"]] == ["study.html"]
    assert report["visas"] == ["study"]
    assert report["visa_step"]["decided_by"] == "model"


def test_the_documents_page_says_when_a_visa_label_is_missing(client, folders, monkeypatch):
    monkeypatch.setitem(DOCUMENT_VISAS, "study.html", "study")
    write(folders)
    write(folders, "study.html")

    documents = {item["name"]: item for item in client.get("/api/documents").json()}

    assert (documents["study.html"]["visa"], documents["study.html"]["visa_problem"]) == ("study", None)
    assert documents["visa.html"]["visa"] is None
    assert "no visa label" in documents["visa.html"]["visa_problem"]


def test_a_failed_search_says_why_and_does_not_log_the_question(client, folders, caplog):
    save_index([chunk(1)], [direction(0)], MODEL, folders.index)
    app.dependency_overrides[api.get_embedder] = lambda: FakeEmbedder(LLMRejected(401))

    with caplog.at_level(logging.DEBUG):
        answer = client.post("/api/searches", json={"question": "my private words"})

    assert answer.status_code == 502
    assert "token" in answer.json()["detail"]
    assert "my private words" not in caplog.text


@pytest.fixture
def small_test(folders, monkeypatch):
    """Two questions: the right chunk is second for q1, and q2 has no answer."""

    def prepare(degrees=(10, 50)):
        from app.rag.store import load_index

        chunks = [chunk(n, text=f"text {n} {degrees}") for n in range(1, len(degrees) + 1)]
        save_index(chunks, [direction(d) for d in degrees], MODEL, folders.index)
        labels = Labels(
            labelled_by="me",
            rule="a rule",
            chunks_fingerprint=fingerprint(load_index(folders.index, MODEL)),
            documents={"visa": "visa.html"},
            labels=[Label(id="q1", right=["visa 2"]), Label(id="q2", right=[])],
        )
        monkeypatch.setattr(api, "load_labels", lambda: labels)

    questions = [
        Question(id=id, language="en", topic="visa", question="How much?") for id in ("q1", "q2")
    ]
    monkeypatch.setattr(api, "load_questions", lambda: questions)
    prepare()
    return prepare


def test_before_the_first_run_there_is_no_score(client, small_test):
    report = client.get("/api/evaluation").json()

    assert report["summary"] is None
    assert [question["verdict"] for question in report["questions"]] == [None, None]


def test_a_run_gives_the_scores_and_the_mistakes(client, small_test):
    assert client.post("/api/evaluation/runs").status_code == 204
    report = client.get("/api/evaluation").json()
    details = client.get("/api/evaluation/q1").json()

    assert report["summary"]["all"] == {
        "questions": 1, "hit_1": 0, "hit_3": 1, "hit_5": 1, "mrr": 0.5
    }
    assert [question["verdict"] for question in report["questions"]] == ["in_top", "no_answer"]
    assert [(found["name"], found["label"]) for found in details["found"]] == [
        ("visa 1", None),
        ("visa 2", "right"),
    ]


def test_runs_are_compared_when_the_chunks_change(client, small_test):
    client.post("/api/evaluation/runs")
    client.post("/api/evaluation/runs")  # The same chunks: not a new version.
    small_test(degrees=(50, 10))
    client.post("/api/evaluation/runs")

    history = client.get("/api/evaluation").json()["history"]

    assert [run["all"]["hit_1"] for run in history["runs"]] == [0, 1]
    assert [(c["id"], c["before"], c["after"]) for c in history["changes"]] == [("q1", 2, 1)]


def test_runs_are_compared_when_only_the_search_changes(client, small_test, monkeypatch):
    client.post("/api/evaluation/runs")
    monkeypatch.setattr("app.rag.search.similarity", lambda a, b: -a[0] * b[0])
    client.post("/api/evaluation/runs")

    history = client.get("/api/evaluation").json()["history"]

    assert [(c["id"], c["before"], c["after"]) for c in history["changes"]] == [("q1", 2, 1)]


def test_labels_made_for_other_chunks_stop_the_run(client, folders, small_test):
    save_index([chunk(1, text="new")], [direction(0)], MODEL, folders.index)

    answer = client.post("/api/evaluation/runs")

    assert answer.status_code == 409
    assert "check every label" in answer.json()["detail"]


def test_the_saved_history_gives_the_published_scores():
    """evals/search_history.json was made from the two reports that Git keeps."""
    history = evaluation.compare(evaluation.load_history(api.HISTORY), load_questions())
    scores = [(run.all.hit_1, run.all.hit_3, round(run.all.mrr, 2)) for run in history.runs[:2]]
    assert scores == [(16, 22, 0.85), (18, 22, 0.89)]


def test_another_site_cannot_run_the_ground_truth(client):
    answer = client.post("/api/ground-truth/runs", headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403


def test_without_ground_truth_the_page_still_works(client):
    assert client.post("/api/ground-truth/runs").status_code == 404
    answer = client.get("/api/ground-truth")

    assert (answer.status_code, answer.json()) == (200, None)


def test_the_ground_truth_shows_the_missing_facts(client, folders, tmp_path):
    save_index([chunk(1), chunk(2)], [direction(10), direction(50)], MODEL, folders.index)
    relevant = [{"chunk_id": "visa.html#2", "role": "answers"}]
    facts = [{"says": name, "any_of_chunk_ids": [f"visa.html#{n}"]} for name, n in [("price", 2), ("age", 9)]]
    question = {
        "id": "GT-01", "question": "How much?", "language": "en", "kind": "multi",
        "answerable_from_originals": "yes", "answerable_from_chunks": "yes",
        "expected_answer": "90", "required_facts": facts, "relevant_chunks": relevant,
        "multiple_chunks_necessary": True, "annotator_note": "",
    }  # fmt: skip
    truth = tmp_path / "truth.json"
    collection = {"chunks": 2, "index_sha256": sha256(folders.index)}
    truth.write_text(json.dumps({"collection": collection, "questions": [question]}), "utf-8")
    assert client.post("/api/ground-truth/runs").status_code == 204

    report = client.get("/api/ground-truth").json()

    [item] = report["questions"]
    assert (item["verdict"], item["position"], item["missing"]) == ("in_top", 2, ["age"])
    assert report["summary"]["several_chunks"] == {"questions": 1, "complete": 0, "complete_5": 0}
    assert (report["outdated"], report["edited"]) == (False, False)

    # New labels are for the next run: the scores of this one must not move.
    relevant[0]["chunk_id"] = "visa.html#1"
    truth.write_text(json.dumps({"collection": collection, "questions": [question]}), "utf-8")
    later = client.get("/api/ground-truth").json()
    assert later["edited"] is True
    assert later["summary"] == report["summary"]


def test_settings_never_show_a_key(client, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "secret-token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "secret-account")

    answer = client.get("/api/settings")

    assert answer.json()["cloudflare_ready"] is True
    assert "secret" not in answer.text

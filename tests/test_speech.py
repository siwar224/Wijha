import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.trips.api import MAX_RECORDING_BYTES, get_transcriber
from app.trips.speech import GroqTranscriber

WEBM = "audio/webm;codecs=opus"


@pytest.fixture
def send(monkeypatch):
    """Send a recording to the app, with Groq replaced by the handler function."""
    monkeypatch.setattr("app.llm.retries.RETRY_DELAYS", (0, 0))

    def send(handler, recording=b"my voice", content_type=WEBM):
        settings = Settings(_env_file=None, groq_api_key="not-a-real-key")
        transcriber = GroqTranscriber(settings, httpx.MockTransport(handler))
        app.dependency_overrides[get_transcriber] = lambda: transcriber
        return TestClient(app).post(
            "/transcriptions", content=recording, headers={"content-type": content_type}
        )

    yield send
    app.dependency_overrides.clear()


def hears(text):
    return lambda request: httpx.Response(200, json={"text": text})


def must_not_be_called(request):
    raise AssertionError("Groq was called")


@pytest.mark.parametrize("text", ["Deux adultes à Rome", "شخصان إلى إسطنبول", ""])
def test_gives_back_the_text(send, text):
    response = send(hears(f" {text} "))

    assert response.status_code == 200
    assert response.json() == {"text": text}


@pytest.mark.parametrize(
    ("content_type", "file_name"),
    [(WEBM, b"recording.webm"), ("audio/mp4", b"recording.mp4"), ("audio/ogg", b"recording.ogg")],
)
def test_sends_the_recording_to_groq_without_forcing_a_language(send, content_type, file_name):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"text": "hello"})

    send(handler, content_type=content_type)

    assert str(seen[0].url) == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert seen[0].headers["authorization"] == "Bearer not-a-real-key"
    body = seen[0].content
    assert file_name in body
    assert b"my voice" in body
    assert b"whisper-large-v3" in body
    assert b'name="language"' not in body


@pytest.mark.parametrize(
    ("recording", "content_type", "status"),
    [
        (b"", WEBM, 400),
        (b"a" * (MAX_RECORDING_BYTES + 1), WEBM, 413),
        (b"hello", "text/plain", 415),
    ],
)
def test_refuses_what_is_not_a_short_recording(send, recording, content_type, status):
    response = send(must_not_be_called, recording, content_type)

    assert response.status_code == status
    assert response.json()["detail"]


@pytest.mark.parametrize(
    ("answer", "status", "calls"),
    [
        (httpx.Response(429, headers={"retry-after": "3600"}), 503, 1),
        (httpx.Response(401, text="private words"), 502, 1),
        (httpx.Response(500, text="private words"), 502, 3),
        (httpx.Response(200, json={"private words": 1}), 502, 3),
        (httpx.ReadTimeout("too slow"), 504, 3),
    ],
)
def test_failures_become_clear_errors_without_logging_words(
    send, caplog, answer, status, calls
):
    seen = []

    def handler(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    with caplog.at_level(logging.DEBUG):
        response = send(handler)

    assert response.status_code == status
    assert len(seen) == calls
    assert "Transcription failed" in caplog.text
    assert "private words" not in caplog.text + response.text
    assert "my voice" not in caplog.text


def test_tries_again_after_a_short_failure(send):
    answers = [httpx.Response(503), httpx.Response(200, json={"text": "hello"})]

    assert send(lambda request: answers.pop(0)).json() == {"text": "hello"}


def test_missing_key_is_explained(monkeypatch):
    monkeypatch.setattr("app.trips.api.Settings", lambda: Settings(_env_file=None))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    get_transcriber.cache_clear()

    response = TestClient(app).post(
        "/transcriptions", content=b"my voice", headers={"content-type": WEBM}
    )

    assert response.status_code == 500
    assert "GROQ_API_KEY" in response.json()["detail"]

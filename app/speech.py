"""Turn a recording into text, with Whisper on Groq.

This is the only file that knows which service does it. To change service, write
another class with the same transcribe() method and create it in main.py.

The recording stays in memory: it is never saved and never logged.
"""

import httpx

from app.config import Settings
from app.llm.base import LLMUnavailable, send_request

# What browsers record, and the file ending that tells Groq the format.
FILE_ENDINGS = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg"}


class GroqTranscriber:
    def __init__(
        self, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> None:
        if settings.groq_api_key is None:
            raise ValueError("GROQ_API_KEY is missing: add it to your .env file")

        self._model = settings.groq_whisper_model
        # Tests pass a fake transport, so they never use the network.
        self._http = httpx.Client(
            base_url=settings.groq_base_url,
            headers={"Authorization": f"Bearer {settings.groq_api_key.get_secret_value()}"},
            timeout=settings.llm_timeout_seconds,
            transport=transport,
        )

    def transcribe(self, recording: bytes, media_type: str) -> str:
        """Make one attempt. The text is empty if no words were heard."""
        # No "language" here: the customer may speak French, Arabic or English, and
        # Whisper recognizes the language by itself.
        response = send_request(
            self._http,
            "audio/transcriptions",
            data={"model": self._model, "temperature": "0", "response_format": "json"},
            files={"file": (f"recording.{FILE_ENDINGS[media_type]}", recording, media_type)},
        )
        try:
            return response.json()["text"].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise LLMUnavailable("the server's answer has an unexpected shape") from None

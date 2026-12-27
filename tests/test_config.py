from app.config import Settings


def test_reads_the_key_and_hides_it(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key")

    settings = Settings(_env_file=None)

    assert settings.groq_api_key.get_secret_value() == "not-a-real-key"
    assert "not-a-real-key" not in repr(settings)


def test_empty_key_counts_as_missing(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")

    assert Settings(_env_file=None).groq_api_key is None

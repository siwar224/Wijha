import json
from pathlib import Path

from app.schemas import TripBrief

PROMPT = Path("app/prompts/extract_v1.txt").read_text(encoding="utf-8")


def test_examples_follow_the_schema():
    """If the schema changes, this fails until the prompt is updated too."""
    examples = [json.loads(line) for line in PROMPT.splitlines() if line.startswith("{")]

    assert len(examples) == 5
    for example in examples:
        assert set(example) == set(TripBrief.model_fields)
        TripBrief(**example)


def test_has_one_place_for_the_date():
    assert PROMPT.count("{today}") == 1

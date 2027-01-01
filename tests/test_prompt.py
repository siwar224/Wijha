import json
from pathlib import Path

import pytest

from app.trips.schemas import TripBrief
from evals.run import load_examples

PROMPT = Path("app/trips/prompts/extract_v1.txt").read_text(encoding="utf-8")


def test_examples_follow_the_schema():
    """If the schema changes, this fails until the prompt is updated too."""
    examples = [json.loads(line) for line in PROMPT.splitlines() if line.startswith('{"')]

    assert len(examples) == 6
    for example in examples:
        assert set(example) == set(TripBrief.model_fields)
        TripBrief(**example)


@pytest.mark.parametrize("name", ["{today}", "{calendar}"])
def test_has_one_place_for_each_value_from_the_code(name):
    assert PROMPT.count(name) == 1


@pytest.mark.parametrize("example", load_examples(), ids=lambda e: e.id)
def test_no_labelled_message_is_in_the_prompt(example):
    """The model could copy the answer, and the score would mean nothing."""
    # Replies such as "one way" are too short to give an answer away.
    texts = [m.text for m in example.messages if m.role == "customer" and len(m.text) > 20]
    assert not any(text in PROMPT for text in texts)

"""Compare the LLM that finds the visa (dashboard/visa.py) with the search for words.

    python -m experiments.visa_llm                        try your own questions
    python -m experiments.visa_llm visa_practice_both     compare on evals/visa_practice_both.jsonl

Each question is one request to Groq, which allows 100 per day for this model. The answers to
the practice questions are saved, so they are not asked again. Your own are never saved.
"""

import json
import sys
import time
from pathlib import Path

from app.config import Settings
from app.rag.visas import find_visas
from dashboard.visa import QWEN, find_with_model, to_visas

ROOT = Path(__file__).parent.parent
RESULTS = Path(__file__).parent / "results"
# Groq allows 10 requests per minute.
SECONDS_BETWEEN_CALLS = 6.5


def load_practice(name: str) -> list[dict]:
    lines = (ROOT / "evals" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def collect(name: str) -> dict[str, dict]:
    """Ask the model each question once."""
    file = RESULTS / f"{name}.json"
    saved = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    for item in load_practice(name):
        if item["question"] in saved:
            continue
        step = find_with_model(item["question"], Settings())
        if step.failure:
            print(f"STOPPED  {step.failure}: {len(saved)} answers saved. Run it again later.")
            break
        saved[item["question"]] = step.model_dump()
        file.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(saved)} saved, {step.requests_left} requests left today")
        time.sleep(SECONDS_BETWEEN_CALLS)
    return saved


def compare(name: str) -> None:
    saved = collect(name)
    items = [item for item in load_practice(name) if item["question"] in saved]
    if not items:
        return
    right = {"words": 0, "model": 0}
    exact = 0
    for item in items:
        answer = saved[item["question"]]
        exact += answer["answer"] == item["visa"]
        expected = to_visas(item["visa"])
        found = {"words": sorted(find_visas(item["question"])), "model": answer["visas"]}
        for who, visas in found.items():
            right[who] += visas == expected
            if visas != expected:
                print(f"{who.upper()} WRONG  {item['visa']:8} found {visas}  {item['question']}")
    print(f"\nRight visa for the search: words {right['words']}, model {right['model']}, of {len(items)}")
    print(f"Exact answer of the model (study, tourist, both, unclear): {exact} of {len(items)}")
    answers = [saved[item["question"]] for item in items]
    tokens_in, tokens_out, seconds = (
        sum(answer[field] for answer in answers) / len(answers)
        for field in ("input_tokens", "output_tokens", "seconds")
    )
    cost = QWEN.cost(tokens_in, tokens_out, 0) * 1000
    print(f"Per question: {tokens_in:.0f} + {tokens_out:.0f} tokens, {seconds:.2f} s")
    print(f"1,000 questions would cost ${cost:.2f} on the paid plan (estimate)")


def talk() -> None:
    print("Write a question, then Enter. An empty line stops.")
    while question := input("\n> ").strip():
        step = find_with_model(question, Settings())
        print(f"Words: {' + '.join(sorted(find_visas(question)))}")
        why = f" (the words decided: {step.failure})" if step.failure else ""
        print(f"Model: {step.answer}, so the search uses {' + '.join(step.visas)}{why}")
        print(f"       {step.input_tokens} + {step.output_tokens} tokens, {step.requests_left} requests left today")


if __name__ == "__main__":
    # A Windows terminal does not always use UTF-8, which Arabic needs.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    compare(sys.argv[1]) if sys.argv[1:] else talk()

"""The documents here are invented, so no real document is in the repository."""

import pytest

from app.rag.chunking import chunk_pages
from app.rag.language import find_language
from app.rag.schemas import Chunk, Example, Page
from scripts.chunk_documents import chunk_all


def page(text: str, number: int | None = 1, pictures: list[tuple] = ()) -> Page:
    """pictures: a list of (verdict, caption). Their lines end the text, as after parsing."""
    examples = [
        Example(
            source="guide.pdf", page=number, number=index, verdict=verdict, caption=caption,
            image=b"jpeg",
        )
        for index, (verdict, caption) in enumerate(pictures, start=1)
    ]  # fmt: skip
    text = "\n\n".join([text, "\n".join(example.line for example in examples)])
    return Page(source="guide.pdf", number=number, text=text, examples=examples)


def points(first: int, last: int) -> str:
    return "\n\n".join(f"{n}) the document number {n};" for n in range(first, last + 1))


def without_points(chunks: list[Chunk]) -> list[Chunk]:
    """Leave out the small chunks that repeat one point of a long list."""
    return [chunk for chunk in chunks if "(point " not in chunk.text]


# About 370 characters: too long to be a note beside a list.
LONG = "The pass is for the visitors of the city. " * 9


def test_a_numbered_list_stays_whole_across_two_pages():
    chunks = chunk_pages(
        [
            page(f"{LONG}\n\nYou must submit:\n\n{points(1, 6)}", 1, [(None, "CITY PASS FOR ALL")]),
            page(f"{points(7, 10)}\n\n{LONG}", 2),
        ]
    )
    chunks = without_points(chunks)

    assert [(chunk.first_page, chunk.last_page) for chunk in chunks] == [(1, 1), (1, 2), (2, 2)]
    lines = chunks[1].text.splitlines()
    assert lines[:3] == ["CITY PASS FOR ALL", "", "You must submit:"]
    assert [line.split(")")[0] for line in lines[3:]] == [str(n) for n in range(1, 11)]


def test_each_chunk_starts_with_the_title_written_beside_the_logo():
    chunks = chunk_pages([page(f"{LONG}\n\n{points(1, 3)}", 1, [(None, "CITY PASS FOR ALL")])])

    assert len(chunks) == 2
    assert all(chunk.text.startswith("CITY PASS FOR ALL\n\n") for chunk in chunks)
    # The logo is not a picture that explains something.
    assert all(chunk.images == [] for chunk in chunks)


def test_a_short_note_stays_with_its_list():
    chunks = chunk_pages([page(f"{points(1, 3)}\n\nThis list is not complete.\n\n{LONG}")])

    assert len(chunks) == 2
    assert chunks[0].text.endswith("This list is not complete.")


def test_a_page_header_does_not_cut_a_list():
    chunks = chunk_pages(
        [page(points(1, 3), 1), page(f"City of Tunis\n\n{points(4, 5)}", 2)]
    )

    assert len(without_points(chunks)) == 1
    assert "5) the document" in chunks[0].text


def test_two_numbered_lists_are_two_chunks():
    chunks = chunk_pages([page(f"For the pass:\n{points(1, 3)}\nFor the card:\n{points(1, 2)}")])

    assert [chunk.text.splitlines()[0] for chunk in chunks] == ["For the pass:", "For the card:"]


def test_languages_never_share_a_chunk_nor_a_title():
    chunks = chunk_pages(
        [
            page(
                "# Price of the pass\n"
                "The price is for one person.\n"
                "Prix de la carte\n"
                "Le prix est pour une personne et pour une semaine.\n"
                "سعر البطاقة لشخص واحد.",
                None,
            )
        ]
    )

    assert [(chunk.language, chunk.title) for chunk in chunks] == [
        ("en", "Price of the pass"),
        ("fr", "Prix de la carte"),
        ("ar", ""),
    ]
    assert chunks[0].first_page is None


def test_titles_are_nested():
    chunks = chunk_pages(
        [page("# Pass\nFor the visitors.\n## Price\nIt is free.\n# Card\nFor the residents.", None)]
    )

    assert [chunk.title for chunk in chunks] == ["Pass", "Pass > Price", "Card"]


def test_a_table_keeps_what_explains_it():
    chunks = chunk_pages(
        [page(f"# Price\n{LONG}\nPaid in cash.\nAge | Price\nAdult | 10\nPlus 2 for the card.", None)]
    )

    assert len(chunks) == 2
    assert chunks[1].text == (
        "Price\n\nPaid in cash.\nAge | Price\nAdult | 10\nPlus 2 for the card."
    )


def test_pictures_stay_with_the_rules_of_their_page():
    chunks = chunk_pages(
        [page("Quality\n\nThe photo must be:\n■ clear", 1, [("not correct", "too dark")])]
    )

    assert len(chunks) == 1
    assert chunks[0].images == ["page-01-example-1.jpg"]
    assert "Not correct: too dark [image: page-01-example-1.jpg]" in chunks[0].text


def test_pictures_are_not_given_to_one_title_when_the_page_has_two():
    text = "Glasses\n\nThe eyes must be visible.\n\nHats\n\nThe hats are not allowed."
    chunks = chunk_pages([page(text, 1, [("not correct", "too dark"), ("correct", "")])])

    assert [chunk.title for chunk in chunks] == ["Glasses", "Hats", "Glasses / Hats"]
    assert len(chunks[2].images) == 2


def test_a_list_that_is_too_long_is_cut_between_points_and_says_so():
    text = f"# Pass\nYou must submit:\n{points(1, 30)}"
    chunks = without_points(chunk_pages([page(text, None)], max_characters=400))

    assert len(chunks) > 1
    for index, chunk in enumerate(chunks, start=1):
        assert len(chunk.text) <= 400
        assert chunk.text.startswith(
            f"Pass (part {index} of {len(chunks)})\n\nYou must submit:\n"
        )
    found = [line for chunk in chunks for line in chunk.text.splitlines() if ")" in line[:3]]
    assert found == points(1, 30).split("\n\n")


def test_each_point_of_a_long_list_also_has_its_own_chunk():
    text = f"# Pass\nYou must submit:\n{points(1, 5)}\nThis list is not complete."
    whole, *small = chunk_pages([page(text, None)])

    assert whole.text.endswith("5) the document number 5;\nThis list is not complete.")
    assert [chunk.text for chunk in small] == [
        f"Pass (point {n} of 5)\n\nYou must submit:\n{n}) the document number {n};"
        for n in range(1, 6)
    ]
    assert [chunk.number for chunk in small] == [2, 3, 4, 5, 6]


def test_a_short_list_has_no_small_chunks():
    assert len(chunk_pages([page(f"You must submit:\n{points(1, 4)}")])) == 1


def test_a_small_chunk_keeps_its_own_page_and_the_lines_under_its_point():
    pages = [page(f"You must submit:\n{points(1, 4)}", 1), page(f"5) the card\na) for a child\n{points(6, 6)}", 2)]
    small = chunk_pages(pages)[1:]

    pages_of = [(chunk.first_page, chunk.last_page) for chunk in small]
    assert pages_of == [(1, 1)] * 4 + [(2, 2)] * 2
    assert small[4].text.endswith("5) the card\na) for a child")


def test_a_table_that_is_too_long_repeats_its_column_names():
    rows = "\n".join(f"Zone {n} | {n} TND" for n in range(40))
    chunks = chunk_pages([page(f"Zone | Price\n{rows}", None)], max_characters=200)

    assert len(chunks) > 1
    assert all(chunk.text.splitlines()[2] == "Zone | Price" for chunk in chunks)


@pytest.mark.parametrize("text", [LONG * 5, "word " * 500, "x" * 1000])
def test_a_long_paragraph_is_cut_without_losing_anything(text):
    chunks = chunk_pages([page(text, None)], max_characters=300)

    assert all(len(chunk.text) <= 300 for chunk in chunks)
    rebuilt = "".join(chunk.text.split("\n\n", 1)[1] for chunk in chunks)
    assert "".join(rebuilt.split()) == "".join(text.split())


def test_a_title_with_nothing_under_it_is_kept():
    chunks = chunk_pages([page("# Pass\nFor the visitors.\n# Closed on Monday", None)])

    assert "Closed on Monday" in chunks[-1].text


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("The price of the visa", "en"),
        ("Le prix du visa", "fr"),
        ("سعر التأشيرة", "ar"),
        ("90 €", None),
        ("Tunis", None),
    ],
)
def test_find_language(text, language):
    assert find_language(text) == language


def test_the_script_saves_the_chunks(tmp_path, capsys):
    documents = tmp_path / "documents"
    (documents / "italy").mkdir(parents=True)
    (documents / "italy" / "price.html").write_text(
        "<h1>Price</h1><p>The price is 10 TND.</p>", encoding="utf-8"
    )
    (documents / "broken.pdf").write_bytes(b"not a PDF")

    assert chunk_all(documents, documents, tmp_path / "chunks") == 1

    saved = (tmp_path / "chunks" / "italy" / "price.html.txt").read_text(encoding="utf-8")
    assert "===== chunk 1, en, 27 characters =====" in saved
    assert "FAILED   broken.pdf" in capsys.readouterr().out

"""The documents here are invented, so no real document is in the repository."""

import pytest

from app.rag.chunking import chunk_pages, find_problems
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


# About 370 characters: too long to be a note beside a list.
LONG = "The pass is for the visitors of the city. " * 9
# About 1,900 characters: almost a whole chunk, so nothing else fits with it.
FULL = LONG * 5 + "It is not for the residents of the city or of the small towns near it."


def test_a_numbered_list_stays_whole_across_two_pages():
    chunks = chunk_pages(
        [
            page(f"{FULL}\n\nYou must submit:\n\n{points(1, 6)}", 1, [(None, "CITY PASS FOR ALL")]),
            page(f"{points(7, 10)}\n\n{LONG}", 2),
        ]
    )

    assert [(chunk.first_page, chunk.last_page) for chunk in chunks] == [(1, 1), (1, 2), (2, 2)]
    lines = chunks[1].text.splitlines()
    assert lines[:3] == ["CITY PASS FOR ALL", "", "You must submit:"]
    assert [line.split(")")[0] for line in lines[3:]] == [str(n) for n in range(1, 11)]


def test_each_chunk_starts_with_the_title_written_beside_the_logo():
    chunks = chunk_pages([page(f"{FULL}\n\n{points(1, 3)}", 1, [(None, "CITY PASS FOR ALL")])])

    assert len(chunks) == 2
    assert all(chunk.text.startswith("CITY PASS FOR ALL\n\n") for chunk in chunks)
    # The logo is not a picture that explains something.
    assert all(chunk.images == [] for chunk in chunks)


def test_a_short_note_stays_with_its_list():
    chunks = chunk_pages([page(f"{points(1, 3)}\n\nThis list is not complete.\n\n{LONG}")])

    assert len(chunks) == 2
    assert chunks[0].text.endswith("This list is not complete.")


def test_a_description_stays_with_its_list_when_both_fit():
    chunks = chunk_pages([page(f"# Pass\n{LONG}\nYou must submit:\n{points(1, 3)}", None)])

    assert len(chunks) == 1
    assert chunks[0].text.startswith("Pass\n\nThe pass is for")
    assert "3) the document" in chunks[0].text


def test_a_short_description_stays_with_the_first_part_of_a_long_list():
    text = f"# Pass\nFor the visitors.\nYou must submit:\n{points(1, 30)}"
    chunks = chunk_pages([page(text, None)], max_characters=400)

    assert "\n\nFor the visitors.\nYou must submit:\n1) " in chunks[0].text
    assert all("\n\nYou must submit:\n" in chunk.text for chunk in chunks[1:])
    assert all("For the visitors." not in chunk.text for chunk in chunks[1:])


def test_a_point_is_never_cut_from_the_lines_that_continue_it():
    details = "This must come from the bank of the visitor. " * 2
    lines = [f"{n}) the document number {n}:\n{details}\n{details}" for n in range(1, 8)]
    chunks = chunk_pages([page("\n".join([*lines, "8) the photo."]), None)], max_characters=500)

    assert len(chunks) > 1
    for number in range(1, 8):
        chunk = next(c.text for c in chunks if f"number {number}:" in c.text)
        after = chunk.split(f"number {number}:\n")[1].split("\n")
        assert after[:2] == [details.strip()] * 2


def test_a_point_cut_by_the_end_of_a_page_is_put_back_together():
    first = f"{points(1, 2)}\n\n3) a paper of the bank, with the amount that is on the website"
    rest = "Museum of Tunis on the page of the prices. It is free for the students."
    chunks = chunk_pages([page(first, 1), page(f"{rest}\n\n{FULL}", 2)])

    assert len(chunks) == 2
    assert chunks[0].text.endswith(f"on the website\n{rest}")


def test_a_new_page_after_a_finished_point_is_not_part_of_the_list():
    finished = chunk_pages([page(points(1, 3), 1), page(FULL, 2)])
    # No point of this list has final punctuation, so the last one may be complete.
    bare = chunk_pages([page("1) the form\n\n2) the photo\n\n3) the card", 1), page(FULL, 2)])

    assert [len(finished), len(bare)] == [2, 2]
    assert finished[0].text.endswith("number 3;")
    assert bare[0].text.endswith("3) the card")


def test_a_page_header_does_not_cut_a_list():
    chunks = chunk_pages(
        [page(points(1, 3), 1), page(f"City of Tunis\n\n{points(4, 5)}", 2)]
    )

    assert len(chunks) == 1
    assert "5) the document" in chunks[0].text


def test_a_point_that_quotes_another_language_keeps_the_list_and_the_title():
    quote = "3) proof of money (le montant est celui de la table du décret et de la loi);"
    first = "1) the form for the pass, signed by the visitor and by the owner of the house;"
    text = f"{first}\n\n2) the photo of the visitor;\n\n{quote}\n\n{points(4, 5)}\n\n{LONG}"
    chunks = chunk_pages([page(text, 1, [(None, "CITY PASS FOR ALL")])])

    assert [(chunk.language, chunk.title) for chunk in chunks] == [("en", "CITY PASS FOR ALL")] * 2
    assert quote in chunks[0].text
    assert "5) the document" in chunks[0].text


def test_a_long_reference_in_brackets_does_not_hide_a_title():
    title = "PASS FOR THE WORKERS (Article 12-bis, paragraph 3 of the Consolidated Law 123/45 of 1998)"
    sentence = title.replace("(", "").replace(")", "")
    chunks = chunk_pages([page(f"PASS FOR THE STUDENTS\n{LONG}\n{title}\n{LONG}")])
    without_title = chunk_pages([page(f"PASS FOR THE STUDENTS\n{LONG}\n{sentence}\n{LONG}")])

    assert len(title) > 80
    assert [chunk.title for chunk in chunks] == ["PASS FOR THE STUDENTS", title]
    assert {chunk.title for chunk in without_title} == {"PASS FOR THE STUDENTS"}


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


def test_titles_are_not_guessed_when_the_page_marks_them():
    text = "# Contacts\n## Museum\n1, Green Street\nOpen on Monday.\n## Library\nClosed today."
    chunks = chunk_pages([page(text, None)])

    assert [chunk.title for chunk in chunks] == ["Contacts > Museum", "Contacts > Library"]
    assert "1, Green Street\nOpen on Monday." in chunks[0].text


def test_a_table_keeps_what_explains_it():
    chunks = chunk_pages(
        [page(f"# Price\n{FULL}\nPaid in cash.\nAge | Price\nAdult | 10\nPlus 2 for the card.", None)]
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
    chunks = chunk_pages([page(text, None)], max_characters=400)

    assert len(chunks) > 1
    for index, chunk in enumerate(chunks, start=1):
        assert len(chunk.text) <= 400
        assert chunk.text.startswith(
            f"Pass (part {index} of {len(chunks)})\n\nYou must submit:\n"
        )
    found = [line for chunk in chunks for line in chunk.text.splitlines() if ")" in line[:3]]
    assert found == points(1, 30).split("\n\n")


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
        ("info@visa.it https://visa.it/from www.visa.it", None),
    ],
)
def test_find_language(text, language):
    assert find_language(text) == language


@pytest.mark.parametrize(
    ("title", "is_strange"),
    [
        ("Visa office", False),
        ("1. Documents for a stay of 90 days", False),
        ("Contacts > 113, Green Street", True),
        ("Open from 8h to 18h", True),
        ("Passports: 14:30 to 15:00", True),
        ("Fax. 00216/71000000", True),
        ("info@visa.it", True),
    ],
)
def test_warns_about_a_strange_title(title, is_strange):
    chunk = Chunk(source="a.html", number=1, title=title, text=f"{title}\n\n{LONG}")

    assert bool(find_problems(chunk)) == is_strange


def test_warns_about_a_very_short_chunk():
    chunk = Chunk(source="a.html", number=1, title="Visa", text="Visa\n\nClosed.")

    assert find_problems(chunk) == ["very short: 7 characters"]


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

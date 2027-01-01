"""The documents here are invented and built by the tests, so no real file is needed."""

import zipfile

import pytest

from app.rag.cleaning import clean_text, join_cut_lines
from app.rag.loaders import DocumentError, load_document
from scripts.parse_documents import parse_all


def make_pdf(path, *pages):
    """A PDF with text only. An empty string gives a page without text."""
    streams = []
    for text in pages:
        lines = " T* ".join(f"({line}) Tj" for line in text.splitlines())
        streams.append(f"BT /F1 12 Tf 14 TL 50 700 Td {lines} ET" if text else "")
    return write_pdf(path, *streams)


def put_text(text, x, y, font="F1"):
    return f"BT /{font} 10 Tf {x} {y} Td ({text}) Tj ET\n"


def put_mark(mark, x, y):
    """In the font ZapfDingbats, "4" is drawn as a tick and "8" as a cross."""
    return put_text({"tick": "4", "cross": "8"}[mark], x, y, "F2")


def put_picture(x, y, width=100, height=120):
    """A grey rectangle, stored as a picture of one pixel."""
    pixel = "BI /W 1 /H 1 /BPC 8 /CS /G ID z EI"
    return f"q {width} 0 0 {height} {x} {y} cm\n{pixel}\nQ\n"


def write_pdf(path, *streams):
    """Write a small PDF by hand, from the drawing commands of each page."""
    count = len(streams)
    kids = " ".join(f"{5 + 2 * index} 0 R" for index in range(count))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /ZapfDingbats >>",
    ]
    for index, stream in enumerate(streams):
        objects += [
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * index} 0 R >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        ]

    content, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(content))
        content += f"{number} 0 obj\n{body}\nendobj\n".encode("cp1252")
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    content += (
        f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{len(content)}\n%%EOF\n"
    ).encode()
    path.write_bytes(content)
    return path


def make_word(path, body, styles=""):
    word = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(path, "w") as file:
        file.writestr(
            "word/document.xml", f"<w:document {word}><w:body>{body}</w:body></w:document>"
        )
        file.writestr("word/styles.xml", f"<w:styles {word}>{styles}</w:styles>")
    return path


def paragraph(text, properties=""):
    return f"<w:p><w:pPr>{properties}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


def web_text(tmp_path, html):
    path = tmp_path / "page.html"
    path.write_text(html, encoding="utf-8")
    return load_document(path)[0].text


def test_cleaning_changes_the_form_and_not_the_words():
    raw = "  Visa\u00a0fee:   90 € \r\n\n\n\n of\ufb01cial cafe\u0301 \x00"

    assert clean_text(raw) == "Visa fee: 90 €\n\nofficial café"


@pytest.mark.parametrize(
    ("cut", "joined"),
    [
        # A title, then a sentence cut in two, then a new sentence.
        (
            "VISA\nThe embassy asks each traveller for a passport and\na photo.\nIt is free.",
            "VISA\nThe embassy asks each traveller for a passport and a photo.\nIt is free.",
        ),
        # Each point of a list keeps its own line, even without punctuation.
        (
            "1) a passport that is valid for the whole\nstay\n2) a photo\na) in colour",
            "1) a passport that is valid for the whole stay\n2) a photo\na) in colour",
        ),
        # A link and a word cut after a hyphen are joined without a space.
        (
            "une photo (https://example.org/Annex_A-\nPhoto_Guide.pdf) et un aller-\nretour",
            "une photo (https://example.org/Annex_A-Photo_Guide.pdf) et un aller-retour",
        ),
        # Paragraphs stay separate.
        ("First paragraph\n\nSecond paragraph", "First paragraph\n\nSecond paragraph"),
        ("", ""),
    ],
)
def test_cut_lines_are_joined(cut, joined):
    assert join_cut_lines(cut) == joined


def test_pdf_words_and_links_cut_after_a_hyphen_are_joined(tmp_path):
    text = "une photo \\(https://example.org/Annex_A-\nPhoto_Guide.pdf\\)"
    text += " et un billet aller-\nretour"

    assert load_document(make_pdf(tmp_path / "a.pdf", text))[0].text == (
        "une photo (https://example.org/Annex_A-Photo_Guide.pdf) et un billet aller-retour"
    )


def test_pdf_keeps_paragraphs(tmp_path):
    lines = [("Title", 700), ("One sentence that is", 670), ("cut", 656), ("Next part", 630)]
    drawing = "".join(put_text(text, 50, y) for text, y in lines)

    text = load_document(write_pdf(tmp_path / "a.pdf", drawing))[0].text

    assert text == "Title\n\nOne sentence that is cut\n\nNext part"


def test_pdf_sentences_are_joined(tmp_path):
    path = make_pdf(tmp_path / "visa.pdf", "A passport valid for three\nmonths")

    assert load_document(path)[0].text == "A passport valid for three months"


def test_pdf_keeps_page_numbers_and_order(tmp_path):
    path = make_pdf(tmp_path / "visa.PDF", "1. Passport\n2. Photo", "3. Réservation")

    pages = load_document(path)

    assert [(page.source, page.number) for page in pages] == [("visa.PDF", 1), ("visa.PDF", 2)]
    assert pages[0].text == "1. Passport\n2. Photo"
    assert pages[1].text == "3. Réservation"


def test_pdf_with_empty_pages_is_refused_with_their_numbers(tmp_path):
    path = make_pdf(tmp_path / "scan.pdf", "Text", "", "Text", "")

    with pytest.raises(DocumentError, match="scan.pdf: no text on page 2, 4"):
        load_document(path)


@pytest.mark.parametrize("name", ["broken.pdf", "broken.docx", "empty.html", "notes.odt"])
def test_unreadable_files_give_a_clear_error(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"" if name == "empty.html" else b"not a real document")

    with pytest.raises(DocumentError, match=name):
        load_document(path)


def test_missing_file_gives_a_clear_error(tmp_path):
    with pytest.raises(DocumentError, match="does not exist"):
        load_document(tmp_path / "visa.pdf")


def captions(path):
    return [example.caption for page in load_document(path) for example in page.examples]


def test_each_picture_has_its_own_caption_verdict_and_reference(tmp_path):
    path = write_pdf(
        tmp_path / "photos.pdf",
        "".join(put_picture(x, 600) for x in (50, 200, 350))
        # Side by side and written together, as in many real files.
        + put_text("too close", 50, 588)
        + put_text("too far away", 200, 588)
        + put_mark("cross", 135, 605)
        + put_mark("cross", 285, 605)
        + put_mark("tick", 435, 605)
        + put_picture(50, 450)
        + put_text("mouth open and", 50, 438)
        + put_text("eyes closed", 50, 426)
        + put_text("The face must not be too close.", 50, 300),
    )

    page = load_document(path)[0]

    assert page.text.splitlines() == [
        "The face must not be too close.",
        "",
        "Not correct: too close [image: page-01-example-1.jpg]",
        "Not correct: too far away [image: page-01-example-2.jpg]",
        "Correct [image: page-01-example-3.jpg]",
        "mouth open and eyes closed [image: page-01-example-4.jpg]",
    ]
    assert [example.file_name for example in page.examples] == [
        f"page-01-example-{number}.jpg" for number in (1, 2, 3, 4)
    ]
    assert all(example.image.startswith(b"\xff\xd8") for example in page.examples)


def test_tick_and_cross_on_the_same_picture_give_no_verdict(tmp_path):
    drawing = put_picture(50, 600) + put_mark("tick", 60, 610) + put_mark("cross", 120, 610)

    assert load_document(write_pdf(tmp_path / "a.pdf", drawing))[0].examples[0].verdict is None


def test_captions_above_pictures(tmp_path):
    drawing = "".join(
        put_text(text, 50, y + 125) + put_picture(50, y)
        for text, y in (("first", 600), ("second", 450), ("third", 300))
    )

    assert captions(write_pdf(tmp_path / "a.pdf", drawing)) == ["first", "second", "third"]


def test_caption_beside_the_picture(tmp_path):
    drawing = put_picture(50, 600) + put_text("looking away", 160, 660)

    assert captions(write_pdf(tmp_path / "a.pdf", drawing)) == ["looking away"]


def test_paragraph_is_not_a_caption_and_the_picture_is_still_referenced(tmp_path):
    sentence = "This long sentence runs across the page and does not describe the photo above it"
    drawing = put_picture(50, 600) + put_text(sentence, 50, 588)

    page = load_document(write_pdf(tmp_path / "a.pdf", drawing))[0]

    assert page.examples[0].caption == ""
    assert page.text == f"{sentence}\n\n[image: page-01-example-1.jpg]"


def test_icons_and_backgrounds_are_not_examples(tmp_path):
    drawing = put_picture(0, 0, 595, 842) + put_picture(50, 700, 12, 12)
    drawing += put_text("Text", 50, 690)

    assert captions(write_pdf(tmp_path / "a.pdf", drawing)) == []


def test_small_picture_on_a_photo_stays_with_the_photo(tmp_path):
    drawing = put_picture(50, 600) + put_picture(130, 610, 12, 12) + put_text("wrong", 50, 588)

    assert captions(write_pdf(tmp_path / "a.pdf", drawing)) == ["wrong"]


def test_web_page_keeps_only_the_useful_text(tmp_path):
    text = web_text(
        tmp_path,
        """<html><head><title>Embassy</title><style>p {}</style></head><body>
        <nav><ul><li>Home</li></ul></nav><p>Cookies</p>
        <main><h2>Visa fees</h2><script>track()</script>
        <p>The fee is <b>90</b>&nbsp;&euro;,<br>paid in dinars.</p>
        <ul><li>Adults</li><li>Children</li></ul></main>
        <footer>Contact</footer></body></html>""",
    )

    assert text == "## Visa fees\nThe fee is 90 €,\npaid in dinars.\n- Adults\n- Children"


def test_a_short_line_in_bold_is_a_title(tmp_path):
    page = tmp_path / "contacts.html"
    page.write_text(
        "<h1>Contacts</h1><p><strong>CITY MUSEUM</strong></p><p>1, Green Street</p>"
        "<p><b>Opening hours:</b></p><p><b>Note</b>: closed today.</p>"
        "<ul><li><b>Ticket</b></li></ul><p><b>City Library<p>Open today</p><p>Free</p>",
        encoding="utf-8",
    )
    assert load_document(page)[0].text.split("\n") == [
        "# Contacts",
        "####### CITY MUSEUM",
        "1, Green Street",
        "Opening hours:",
        "Note: closed today.",
        "- Ticket",
        "####### City Library",
        "Open today",
        "Free",
    ]


def test_web_page_without_main_is_still_read(tmp_path):
    assert web_text(tmp_path, "<nav>Menu</nav><div>Rules</div>") == "Rules"


@pytest.mark.parametrize(
    "buttons",
    [
        "Partager sur Facebook Partager sur Twitter Partager sur WhatsApp",
        "Partager Partager sur les réseaux sociaux",
        "Share on LinkedIn Share via email",
        "Condividi su Facebook",
    ],
)
def test_share_buttons_are_removed(tmp_path, buttons):
    assert web_text(tmp_path, f"<main><div>{buttons}</div><p>Fees</p></main>") == "Fees"


@pytest.mark.parametrize(
    "sentence",
    [
        "Share on Facebook only what is public.",
        "Partager sur Facebook votre numéro de passeport est dangereux.",
        "Shared room: 40 EUR",
    ],
)
def test_sentences_about_sharing_are_kept(tmp_path, sentence):
    assert web_text(tmp_path, f"<p>{sentence}</p>") == sentence


def test_table_keeps_each_amount_with_its_row_and_column(tmp_path):
    text = web_text(
        tmp_path,
        """<table>
        <tr><th rowspan="2">Stay<th colspan="2">Amount
        <tr><th>One person<th>Two people
        <tr><td>1 to 5 days<td><p>100</p><p>EUR</p><td>80 EUR
        <tr><td>6 days<td><td>70 EUR
        </table>""",
    )

    assert text.splitlines() == [
        "Stay | Amount | Amount",
        "Stay | One person | Two people",
        "1 to 5 days | 100 EUR | 80 EUR",
        "6 days | | 70 EUR",
    ]


def test_table_inside_a_layout_table_keeps_the_reading_order(tmp_path):
    text = web_text(
        tmp_path,
        "<table><tr><td>Before<table><tr><td>A</td><td>1</td></tr></table>After</td></tr></table>",
    )

    assert text.splitlines() == ["Before", "A | 1", "After"]


@pytest.mark.parametrize(
    ("head", "encoding"),
    [("", "utf-8"), ("", "cp1252"), ('<meta charset="windows-1256">', "windows-1256")],
)
def test_web_page_encodings(tmp_path, head, encoding):
    words = "تأشيرة" if encoding == "windows-1256" else "Durée du séjour"
    path = tmp_path / "page.htm"
    path.write_bytes(f"{head}<p>{words}</p>".encode(encoding))

    assert load_document(path)[0].text == words


def test_word_keeps_titles_lists_and_tables(tmp_path):
    def cell(text, properties=""):
        return f"<w:tc><w:tcPr>{properties}</w:tcPr>{paragraph(text)}</w:tc>"

    path = make_word(
        tmp_path / "agency.docx",
        paragraph("Annulation", '<w:pStyle w:val="Titre1"/>')
        + paragraph("Par écrit", "<w:numPr/>")
        + "<w:p><w:r><w:t>Frais</w:t></w:r><w:del><w:r><w:delText>old</w:delText></w:r></w:del>"
        "<w:r><w:tab/><w:t>fixes</w:t></w:r></w:p>"
        + "<w:tbl><w:tr>"
        + cell("30 jours", '<w:vMerge w:val="restart"/>')
        + cell("10 %")
        + "</w:tr><w:tr>"
        + cell("", "<w:vMerge/>")
        + cell("20 %")
        + "</w:tr></w:tbl>",
        '<w:style w:styleId="Titre1"><w:name w:val="heading 1"/></w:style>',
    )

    page = load_document(path)[0]

    assert page.number is None
    assert page.text.splitlines() == [
        "# Annulation",
        "- Par écrit",
        "Frais fixes",
        "30 jours | 10 %",
        "30 jours | 20 %",
    ]


def test_word_table_inside_a_cell_is_read_once(tmp_path):
    inner = f"<w:tbl><w:tr><w:tc>{paragraph('inner')}</w:tc></w:tr></w:tbl>"
    table = f"<w:tbl><w:tr><w:tc>{paragraph('outer')}{inner}</w:tc></w:tr></w:tbl>"

    assert load_document(make_word(tmp_path / "a.docx", table))[0].text == "outer inner"


def test_script_saves_the_text_and_continues_after_a_failure(tmp_path, capsys):
    documents, parsed = tmp_path / "documents", tmp_path / "parsed"
    (documents / "italy" / "fees_files").mkdir(parents=True)
    make_pdf(documents / "italy" / "a-scan.pdf", "")
    make_pdf(documents / "italy" / "visa.pdf", "Passport", "Photo")
    (documents / "italy" / "notes.txt").write_text("hello")
    (documents / "italy" / "fees_files" / "advert.html").write_text("<p>Advert</p>")
    # Left by an earlier run: it must not survive the failure.
    (parsed / "italy").mkdir(parents=True)
    (parsed / "italy" / "a-scan.pdf.txt").write_text("old")

    failed = parse_all(documents, documents, parsed)

    assert failed == 1
    assert [file.name for file in parsed.rglob("*.txt")] == ["visa.pdf.txt"]
    text = (parsed / "italy" / "visa.pdf.txt").read_text(encoding="utf-8")
    assert "visa.pdf, page 1 =====\n\nPassport" in text
    assert "visa.pdf, page 2 =====\n\nPhoto" in text
    output = capsys.readouterr().out
    assert "FAILED   a-scan.pdf" in output
    assert "SKIPPED  notes.txt" in output
    assert "advert" not in output


def test_script_saves_the_pictures_of_the_last_run_only(tmp_path):
    documents, parsed = tmp_path / "documents", tmp_path / "parsed"
    documents.mkdir()
    write_pdf(documents / "a.pdf", put_picture(50, 600) + put_text("correct", 50, 588))
    folder = parsed / "a.pdf.images"
    folder.mkdir(parents=True)
    (folder / "page-09-example-1.jpg").write_text("old")

    assert parse_all(documents, documents, parsed) == 0

    assert [file.name for file in folder.iterdir()] == ["page-01-example-1.jpg"]
    assert "[image: page-01-example-1.jpg]" in (parsed / "a.pdf.txt").read_text(encoding="utf-8")


def test_script_explains_when_there_is_no_document(tmp_path, capsys):
    assert parse_all(tmp_path / "documents") == 1
    assert "No document found" in capsys.readouterr().out

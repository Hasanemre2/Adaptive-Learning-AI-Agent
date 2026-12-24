import docx
import pymupdf
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app.services.document_parser import DocumentParseError, file_type_for, parse_document


def test_pdf_has_one_section_per_page_with_toc_headings(sample_pdf):
    sections = parse_document(sample_pdf, "pdf").sections
    assert [s.page_number for s in sections] == [1, 2, 3]
    assert [s.heading for s in sections] == ["Photosynthesis", "Cellular Respiration", "Enzymes"]
    assert "chloroplasts" in sections[0].text


def test_docx_is_split_by_headings_and_keeps_tables(sample_docx):
    sections = parse_document(sample_docx, "docx").sections
    assert [s.heading for s in sections] == ["Photosynthesis", "Cellular Respiration", "Enzymes"]
    assert all(s.page_number is None for s in sections)
    assert "ATP | energy currency" in sections[-1].text


def test_unsupported_file_type_is_rejected():
    with pytest.raises(DocumentParseError):
        file_type_for("notes.txt")


BODY = "Plants turn light energy into chemical energy and store it as glucose in their leaves. " * 3


def make_pdf(path, draw_pages, **save_options):
    doc = pymupdf.open()
    for draw in draw_pages:
        draw(doc.new_page())
    doc.save(path, **save_options)
    doc.close()
    return path


def test_pdf_columns_headers_hyphens_and_font_headings(tmp_path):
    def draw(title):
        def _draw(page):
            page.insert_text((72, 40), "Biology Course 2025", fontsize=8)
            page.insert_text((290, 820), f"Page {page.number + 1}", fontsize=8)
            page.insert_text((72, 100), title, fontsize=20)
            page.insert_textbox((310, 130, 530, 500), "RIGHT " + BODY, fontsize=11)
            page.insert_textbox((72, 130, 290, 400), "LEFT " + BODY, fontsize=11)
            page.insert_text((72, 600), ["The process is called photo-", "synthesis in plants."], fontsize=11)
        return _draw

    sections = parse_document(make_pdf(tmp_path / "a.pdf", [draw(t) for t in ("Light", "Water", "Sugar")]), "pdf").sections
    assert [s.heading for s in sections] == ["Light", "Water", "Sugar"]
    for s in sections:
        assert "Biology Course" not in s.text and "Page " not in s.text
        assert s.text.index("LEFT") < s.text.index("photosynthesis in plants") < s.text.index("RIGHT")


def test_pdf_tables_become_rows(tmp_path):
    def draw(page):
        page.insert_textbox((72, 72, 500, 200), BODY, fontsize=11)
        for y in (300, 325, 350):
            page.draw_line((72, y), (400, y))
        for x in (72, 236, 400):
            page.draw_line((x, 300), (x, 350))
        for (x, y), value in {(80, 317): "Organ", (244, 317): "Role", (80, 342): "Leaf", (244, 342): "Sugar"}.items():
            page.insert_text((x, y), value, fontsize=10)

    parsed = parse_document(make_pdf(tmp_path / "t.pdf", [draw]), "pdf")
    assert parsed.num_tables == 1
    assert "Organ | Role\n--- | ---\nLeaf | Sugar" in parsed.sections[0].text
    assert parsed.sections[0].text.count("Organ") == 1


def test_scanned_pages_are_reported_and_blank_pages_ignored(tmp_path, scanned_pdf):
    assert parse_document(scanned_pdf, "pdf").scanned_pages == [2]


def test_encrypted_pdf_and_page_limit(tmp_path, sample_pdf):
    path = make_pdf(tmp_path / "e.pdf", [lambda p: None], encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x")
    with pytest.raises(DocumentParseError, match="password"):
        parse_document(path, "pdf")
    with pytest.raises(DocumentParseError, match="limit is 2"):
        parse_document(sample_pdf, "pdf", max_pages=2)


@pytest.mark.parametrize("content", [b"", b"plain text", b"PK\x03\x04 broken", b"\xd0\xcf\x11\xe0 old word"])
@pytest.mark.parametrize("file_type", ["pdf", "docx"])
def test_files_with_wrong_content_are_rejected(tmp_path, content, file_type):
    path = tmp_path / f"x.{file_type}"
    path.write_bytes(content)
    with pytest.raises(DocumentParseError):
        parse_document(path, file_type)


def test_docx_nested_headings_and_long_sections(tmp_path):
    document = docx.Document()
    document.add_heading("Book", level=0)
    document.add_heading("Cells", level=1)
    document.add_heading("Enzymes", level=2)
    document.add_paragraph("Enzymes speed up reactions. " * 400)  # one paragraph of 11,000 characters
    document.add_heading("Plants", level=1)
    document.add_paragraph("Plants need light.")
    document.save(tmp_path / "n.docx")
    sections = parse_document(tmp_path / "n.docx", "docx").sections
    assert [s.heading for s in sections] == [
        "Cells › Enzymes", "Cells › Enzymes (part 2)", "Cells › Enzymes (part 3)", "Plants"
    ]
    assert sum(s.text.count("Enzymes") for s in sections) == 400  # nothing lost by splitting


def test_docx_text_that_python_docx_skips(tmp_path):
    document = docx.Document()
    document.add_paragraph().add_run("Bold Title").bold = True
    paragraph = document.add_paragraph("Kept.")
    ns = nsdecls("w")
    paragraph._p.append(parse_xml(f'<w:ins {ns} w:id="1" w:author="a"><w:r><w:t> Inserted.</w:t></w:r></w:ins>'))
    paragraph._p.append(parse_xml(f'<w:del {ns} w:id="2" w:author="a"><w:r><w:delText>Deleted.</w:delText></w:r></w:del>'))
    document.element.body.insert(2, parse_xml(
        f"<w:sdt {ns}><w:sdtContent><w:p><w:r><w:t>Content control.</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    ))
    table = document.add_table(2, 3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Merged"
    document.save(tmp_path / "s.docx")
    [section] = parse_document(tmp_path / "s.docx", "docx").sections
    assert section.heading == "Bold Title"
    assert "Kept. Inserted." in section.text and "Content control." in section.text
    assert "Deleted" not in section.text and section.text.count("Merged") == 1

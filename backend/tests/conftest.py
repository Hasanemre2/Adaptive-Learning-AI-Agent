import os
import tempfile
from pathlib import Path

import pytest

# Isolated data folder and the offline LLM for every test run (set before the app is imported).
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="adaptive-agent-test-")
os.environ["LLM_PROVIDER"] = "mock"

PAGES = {
    "Photosynthesis": (
        "Photosynthesis is the process by which green plants convert light energy into chemical energy. "
        "It takes place mainly in the chloroplasts of leaf cells, which contain the pigment chlorophyll. "
        "The light-dependent reactions split water molecules and release oxygen as a by-product. "
        "The Calvin cycle uses carbon dioxide and ATP to build glucose molecules for the plant."
    ),
    "Cellular Respiration": (
        "Cellular respiration releases the energy stored in glucose so that cells can do work. "
        "Glycolysis happens in the cytoplasm and splits one glucose molecule into two pyruvate molecules. "
        "The Krebs cycle runs inside the mitochondria and produces electron carriers such as NADH. "
        "Most ATP is made by the electron transport chain, which needs oxygen as the final electron acceptor."
    ),
    "Enzymes": (
        "Enzymes are proteins that speed up chemical reactions by lowering the activation energy. "
        "Each enzyme has an active site whose shape fits a specific substrate molecule. "
        "High temperatures can denature an enzyme, which changes the shape of its active site. "
        "Competitive inhibitors block the active site and slow down the reaction rate considerably."
    ),
}


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    import pymupdf

    doc = pymupdf.open()
    for title, text in PAGES.items():
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(72, 72, 520, 760), f"{title}\n\n{text}", fontsize=11)
    doc.set_toc([[1, title, i] for i, title in enumerate(PAGES, start=1)])
    path = tmp_path / "biology.pdf"
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def sample_docx(tmp_path: Path) -> Path:
    import docx

    document = docx.Document()
    document.add_heading("Biology Notes", level=0)
    for title, text in PAGES.items():
        document.add_heading(title, level=1)
        document.add_paragraph(text)
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "ATP"
    table.rows[0].cells[1].text = "energy currency"
    path = tmp_path / "biology.docx"
    document.save(path)
    return path


@pytest.fixture
def scanned_pdf(tmp_path: Path) -> Path:
    """Page 1 has text, page 2 is only a picture of text, page 3 is blank."""
    import pymupdf

    source = pymupdf.open()
    source.new_page().insert_textbox((72, 72, 520, 760), PAGES["Enzymes"], fontsize=11)
    doc = pymupdf.open()
    doc.new_page().insert_textbox((72, 72, 520, 760), PAGES["Photosynthesis"], fontsize=11)
    page = doc.new_page()
    page.insert_image(page.rect, pixmap=source[0].get_pixmap(dpi=100))
    doc.new_page()
    path = tmp_path / "scanned.pdf"
    doc.save(path)
    return path

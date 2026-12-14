"""OCR for scanned PDF pages: the cross-check between Gemini and Tesseract,
the fallbacks, and scan detection. Gemini is replaced by a fake client."""

from types import SimpleNamespace

import fitz
import pytest

from app.core.config import settings
from app.services import ocr_service as ocr_module
from app.services.ocr_service import (
    ENGINE_GEMINI,
    ENGINE_TESSERACT,
    OcrService,
    compare_readings,
    looks_degenerate,
    words_of,
    strip_fences,
)
from app.services.parser_service import ParserService


PAGE = (
    "Agenda Item No. BM 90.08 : To maintain the Corpus Fund of Rs. 100 Crore "
    "and to use the accumulated funds beyond Rs. 100 Crore for capital expenditure. "
    "The Board considered the proposal and approved the same."
)


class FakeModels:

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        reply = self.replies.pop(0) if self.replies else PAGE
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            text=reply,
            candidates=[SimpleNamespace(finish_reason="FinishReason.STOP")],
        )


def fake_client(*replies):
    return SimpleNamespace(models=FakeModels(replies))


@pytest.fixture(autouse=True)
def gemini_on(monkeypatch):
    monkeypatch.setattr(settings, "OCR_MODE", "auto")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "OCR_GEMINI_MODELS", "model-a,model-b")
    monkeypatch.setattr(settings, "OCR_RETRIES", 0)
    monkeypatch.setattr(settings, "OCR_REREADS", 1)


# ---------------------------------------------------------- comparisons

def test_normalise_ignores_markdown_tables_and_quotes():
    text = "| Clause | “Existing” |\n|---|---|\n| 12.1 | **Rs. 100** – Crore |"
    assert words_of(text) == words_of('Clause "Existing" 12.1 Rs. 100 - Crore')


def test_readings_that_match_agree():
    tesseract = PAGE.replace("Crore", "Crorc", 1)  # one OCR slip
    result = compare_readings(PAGE, tesseract)
    assert result["agreement"] >= 0.9


def test_missing_half_the_page_disagrees():
    half = PAGE[: len(PAGE) // 2]
    result = compare_readings(half, PAGE)
    assert result["recall"] < 0.75
    assert result["agreement"] < 0.9


def test_numbers_only_gemini_saw_are_listed():
    result = compare_readings(PAGE.replace("100 Crore", "150 Crore", 1), PAGE)
    assert "150" in result["numbers_only_in_gemini"]


def test_short_pages_are_not_compared():
    # Nearly nothing for Tesseract to go by (a signature page, say).
    assert OcrService()._compare("Signed by the Registrar", "Sigmed")["agreement"] is None


def test_hindi_pages_are_not_compared():
    assert OcrService()._compare("विश्वविद्यालय की कार्य परिषद की बैठक", PAGE)["agreement"] is None


def test_loops_are_caught():
    assert looks_degenerate("the same line\n" * 30)
    assert not looks_degenerate(PAGE)


def test_code_fences_are_removed():
    assert strip_fences("```markdown\nHello\n```") == "Hello"


# ------------------------------------------------------- choosing a text

def test_gemini_text_is_used_when_both_agree():
    service = OcrService(gemini_client=fake_client(PAGE))
    reading = service.read_image(b"png", PAGE)
    assert reading.engine == ENGINE_GEMINI
    assert reading.text == PAGE
    assert reading.note is None


def test_disagreement_reads_again_with_the_next_model():
    client = fake_client("Completely different words about nothing at all " * 3, PAGE)
    reading = OcrService(gemini_client=client).read_image(b"png", PAGE)
    assert reading.engine == ENGINE_GEMINI
    assert reading.text == PAGE
    assert client.models.calls == ["model-a", "model-b"]


def test_incomplete_gemini_reading_falls_back_to_tesseract():
    half = PAGE[:40]
    reading = OcrService(gemini_client=fake_client(half, half)).read_image(b"png", PAGE)
    assert reading.engine == ENGINE_TESSERACT
    assert reading.text == PAGE
    assert reading.note


def test_gemini_failure_falls_back_to_tesseract(monkeypatch):
    client = fake_client(RuntimeError("network down"), RuntimeError("network down"))
    reading = OcrService(gemini_client=client).read_image(b"png", PAGE)
    assert reading.engine == ENGINE_TESSERACT
    assert reading.text == PAGE
    assert "unavailable" in reading.note


def test_tesseract_only_when_gemini_is_off(monkeypatch):
    monkeypatch.setattr(settings, "OCR_MODE", "tesseract")
    service = OcrService(gemini_client=fake_client())
    reading = service.read_page(page=None, tesseract_text=PAGE)
    assert reading.engine == ENGINE_TESSERACT
    assert service.client.models.calls == []


def test_off_means_off(monkeypatch):
    monkeypatch.setattr(settings, "OCR_MODE", "off")
    assert not OcrService.enabled()


# ------------------------------------------------------------- scans

def scanned_pdf(tmp_path, pages=2):
    """A PDF whose pages are only pictures of text (like a scanner makes)."""

    picture = fitz.open()
    page = picture.new_page(width=595, height=842)
    page.insert_textbox(fitz.Rect(50, 60, 545, 800), PAGE, fontsize=14)
    image = page.get_pixmap(dpi=150).tobytes("png")

    pdf = fitz.open()
    for _ in range(pages):
        target = pdf.new_page(width=595, height=842)
        target.insert_image(target.rect, stream=image)
    path = tmp_path / "scan.pdf"
    pdf.save(path)
    return str(path)


def test_picture_pages_count_as_scanned(tmp_path):
    pdf = fitz.open(scanned_pdf(tmp_path, pages=1))
    page = pdf[0]
    assert ParserService.is_scanned(page, ParserService()._page_text(page))


def test_text_pages_are_not_scanned(tmp_path):
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_textbox(fitz.Rect(50, 60, 545, 800), PAGE, fontsize=12)
    assert not ParserService.is_scanned(page, ParserService()._page_text(page))


def test_saved_page_texts_are_used(tmp_path):
    path = scanned_pdf(tmp_path, pages=2)
    parser = ParserService()
    pages = parser.extract_pages(path, ocr_texts={1: PAGE, 2: "Second page text"})
    assert [p["text"] if isinstance(p, dict) else p.text for p in pages][:2] == [PAGE, "Second page text"]
    assert any("read with OCR" in w for w in parser.warnings)


def test_unread_scanned_pages_are_reported(tmp_path):
    path = scanned_pdf(tmp_path, pages=2)
    parser = ParserService()
    parser.extract_pages(path, ocr_texts={1: PAGE})
    assert any("could not be read yet" in w for w in parser.warnings)


def test_tesseract_reads_a_scanned_page(tmp_path, monkeypatch):
    """The bundled English data and MuPDF's built-in Tesseract work."""

    monkeypatch.setattr(settings, "OCR_MODE", "tesseract")
    pdf = fitz.open(scanned_pdf(tmp_path, pages=1))
    text = OcrService().read_with_tesseract(pdf[0])
    result = compare_readings(PAGE, text)
    assert result["recall"] >= 0.9


def test_rate_limit_wait_uses_the_delay_gemini_gives():
    from app.services.ocr_service import rate_limit_wait

    error = Exception("429 RESOURCE_EXHAUSTED ... 'retryDelay': '22s'")
    assert rate_limit_wait(error, 0) == 23.0
    assert rate_limit_wait(Exception("429 too many requests"), 0) == 15.0
    assert rate_limit_wait(Exception("429 too many requests"), 5) == 45.0
    assert rate_limit_wait(Exception("Please retry in 90.5s."), 0) == 45.0


def test_long_agenda_item_titles_start_their_own_sections():
    from app.services.chunking_service import ChunkingService

    long_title = (
        "Agenda Item No. BM 90.09 : To consider and approve Final Demand-cum-Allotment "
        "Letter (DAL) of Rs. 44,56,27,796/- for purchase of 160 Flats in Narela Campus and "
        "apprise about the handing over/taking over of land measuring 22.43 acres on "
        "permanent basis for setting up of Narela Campus. (Approved by the Finance "
        "Committee vide Agenda Item No. 72.05)"
    )
    assert len(long_title) > 300
    pages = [
        {"page_number": 9, "page_index": 9, "text": "Agenda Item No. BM 90.07 : To approve the Budget.\n\nThe Board approved the budget, as proposed in the agenda item."},
        {"page_number": 10, "page_index": 10, "text": long_title + "\n\nThe Board of Management considered and approved the final DAL, as proposed in the agenda item."},
    ]
    chunks = ChunkingService().chunk_pages(pages)
    titles = [c["section_title"] for c in chunks]
    assert any(t and t.startswith("Agenda Item No. BM 90.09") for t in titles)
    dal = next(c for c in chunks if c["section_title"].startswith("Agenda Item No. BM 90.09"))
    assert dal["page_start"] == 10
    # A reference inside a sentence is still not a heading.
    refs = ChunkingService().chunk_pages([{"page_number": 1, "page_index": 1, "text": "The Board noted it (approved\nvide Agenda Item No. AC 61.04) as reported."}])
    assert not any((c["section_title"] or "").startswith("Agenda Item No. AC") for c in refs)


class Declined:
    """A Gemini reply that stops for RECITATION."""


def declining_client(*replies):
    models = FakeModels(replies)
    original = models.generate_content

    def generate_content(model, contents, config):
        models.calls.append(model)
        reply = models.replies.pop(0) if models.replies else PAGE
        if reply is Declined:
            return SimpleNamespace(text="", candidates=[SimpleNamespace(finish_reason="FinishReason.RECITATION")])
        return SimpleNamespace(text=reply, candidates=[SimpleNamespace(finish_reason="FinishReason.STOP")])

    models.generate_content = generate_content
    return SimpleNamespace(models=models)


def test_a_declined_page_is_read_by_the_backup_model(monkeypatch):
    monkeypatch.setattr(settings, "OCR_BACKUP_GEMINI_MODELS", "model-z")
    client = declining_client(Declined, Declined, PAGE)
    reading = OcrService(gemini_client=client).read_image(b"png", PAGE)
    assert reading.engine == ENGINE_GEMINI
    assert reading.model == "model-z"
    assert client.models.calls == ["model-a", "model-b", "model-z"]


def test_a_page_every_model_declines_falls_back_to_tesseract(monkeypatch):
    monkeypatch.setattr(settings, "OCR_BACKUP_GEMINI_MODELS", "model-z")
    client = declining_client(Declined, Declined, Declined)
    reading = OcrService(gemini_client=client).read_image(b"png", PAGE)
    assert reading.engine == ENGINE_TESSERACT
    assert "would not copy" in reading.note


def test_rate_limits_do_not_use_the_backup_model(monkeypatch):
    from google.genai import errors

    monkeypatch.setattr(settings, "OCR_BACKUP_GEMINI_MODELS", "model-z")
    busy = errors.APIError(500, {"error": {"message": "internal"}})
    client = fake_client(busy, busy)
    reading = OcrService(gemini_client=client).read_image(b"png", PAGE)
    assert reading.engine == ENGINE_TESSERACT
    assert "model-z" not in client.models.calls

import logging
import re
import unicodedata
from pathlib import Path

import fitz

from app.core.config import settings

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

# Unicode categories that only ever carry PDF extraction junk:
#   Cc control chars, Cf format chars, Co private-use glyphs
#   (embedded subset fonts), Cn unassigned, Cs surrogates.
JUNK_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cn", "Cs"})

KEEP_CONTROL = frozenset({"\n", "\t"})

REPLACEMENT_CHARACTER = "�"

# NFKC flattens superscripts and subscripts into ordinary digits, which
# would silently turn x² into x2. Translate them to caret/underscore
# notation first so exponents survive normalization.
SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
SUBSCRIPT_DIGITS = "₀₁₂₃₄₅₆₇₈₉"

SCRIPT_DIGIT_MAP = {
    **{ord(char): f"^{index}" for index, char in enumerate(SUPERSCRIPT_DIGITS)},
    **{ord(char): f"_{index}" for index, char in enumerate(SUBSCRIPT_DIGITS)},
}

# NFKC expands vulgar fractions (½) using this slash; plain "/" reads
# better and survives every downstream encoding.
FRACTION_SLASH = "⁄"


class ParserService:
    """Text extraction for PDF, Word (.docx) and plain text / Markdown.

    Every format returns a list of pages:

        {"page_number": printed page (or None), "page_index": 1-based
         physical page (or None), "text": cleaned text}

    plus warnings collected in self.warnings (for example scanned pages
    that could not be OCR'd), which ingestion stores on the document.
    """

    def __init__(self):

        self.warnings: list[str] = []

    def extract(self, file_path: str) -> list[dict]:

        self.warnings = []
        extension = Path(file_path).suffix.lower()

        if extension == ".pdf":
            return self.extract_pages(file_path)

        if extension == ".docx":
            return self._extract_docx(file_path)

        if extension in {".txt", ".md"}:
            return self._extract_text_file(file_path)

        raise ValueError(
            f"Unsupported file type '{extension}'. Upload PDF, Word (.docx), TXT or Markdown."
        )

    # ------------------------------------------------------------------ PDF

    def extract_pages(self, file_path: str) -> list[dict]:

        document = fitz.open(file_path)

        pages = []
        scanned_without_ocr = 0
        ocr_pages = 0

        try:
            for position, page in enumerate(document, start=1):

                text = self._page_text(page)

                # Little or no text layer but images present: a scan.
                if len(text.strip()) < settings.OCR_MIN_TEXT_CHARS and page.get_images():

                    ocr_text = self._ocr_page(page) if settings.OCR_ENABLED else None

                    if ocr_text is None:
                        scanned_without_ocr += 1
                    else:
                        ocr_pages += 1
                        text = ocr_text

                pages.append(
                    {
                        "page_number": self._page_number(page, position),
                        "page_index": position,
                        "text": self._clean_text(text),
                    }
                )

        finally:
            document.close()

        if ocr_pages:
            self.warnings.append(f"{ocr_pages} scanned page(s) were read with OCR; check quotes from them.")

        if scanned_without_ocr:
            self.warnings.append(
                f"{scanned_without_ocr} page(s) look scanned and have no text. Install Tesseract OCR "
                "and re-index this document to make them searchable."
            )

        return pages

    def _page_text(self, page) -> str:
        """Plain text in reading order, with tables rendered as Markdown so
        rows and columns stay together instead of dissolving into a word
        soup. Pages without tables use PyMuPDF's plain extraction
        unchanged (the heading detection is tuned on it)."""

        if not settings.EXTRACT_TABLES:
            return page.get_text()

        try:
            tables = [t for t in page.find_tables().tables if t.row_count >= 2 and t.col_count >= 2]

        except Exception:
            tables = []

        if not tables:
            return page.get_text()

        boxes = [fitz.Rect(table.bbox) for table in tables]
        items = []

        for x0, y0, x1, y1, text, *_ in page.get_text("blocks"):

            centre = fitz.Point((x0 + x1) / 2, (y0 + y1) / 2)

            if not any(centre in box for box in boxes):
                items.append((y0, x0, text.rstrip()))

        for table, box in zip(tables, boxes):

            try:
                markdown = table.to_markdown(clean=True)
            except Exception:
                continue

            items.append((box.y0, box.x0, "\n" + markdown.strip() + "\n"))

        items.sort(key=lambda item: (round(item[0]), item[1]))

        return "\n".join(text for _, _, text in items)

    def _ocr_page(self, page) -> str | None:
        """OCR one page with Tesseract through PyMuPDF. None when Tesseract
        is not installed (logged once per document)."""

        try:
            textpage = page.get_textpage_ocr(language=settings.OCR_LANGUAGE, dpi=300, full=True)
            return page.get_text(textpage=textpage)

        except Exception as error:
            logger.info("OCR unavailable for page %s: %s", page.number + 1, error)
            return None

    def _page_number(self, page, position: int) -> int:
        """The number printed on the page, falling back to its position.

        A PDF with a cover and front matter puts printed page 1 several
        physical pages in, so the physical index cites a page the reader
        cannot find. When the document defines /PageLabels we use those.

        Only numeric labels are usable: page_start/page_end are integer
        columns, so roman front matter ("iv") and compound labels ("A-3")
        keep their physical position instead.
        """

        try:
            label = page.get_label()

        except Exception:
            # Malformed or absent /PageLabels — position is still correct.
            return position

        if label:
            label = label.strip()

            if label.isdigit():
                return int(label)

        return position

    def _clean_text(self, text: str) -> str:
        """Normalize PDF extraction artifacts.

        NFKC folds ligatures (ﬁ) and styled math glyphs (𝑥) down to
        plain characters; the category filter then drops glyphs that
        cannot render as text at all.
        """

        text = text.translate(SCRIPT_DIGIT_MAP)

        text = unicodedata.normalize("NFKC", text)

        text = text.replace(FRACTION_SLASH, "/")

        return "".join(
            character
            for character in text
            if character in KEEP_CONTROL
            or (
                character != REPLACEMENT_CHARACTER
                and unicodedata.category(character) not in JUNK_CATEGORIES
            )
        )

    # ----------------------------------------------------------------- Word

    def _extract_docx(self, file_path: str) -> list[dict]:
        """Paragraphs and tables in document order. Word files carry no
        fixed pages, so citations name the section only."""

        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        document = docx.Document(file_path)
        parts = []

        for element in document.element.body.iterchildren():

            tag = element.tag.rsplit("}", 1)[-1]

            if tag == "p":
                text = Paragraph(element, document).text.strip()

                if text:
                    parts.append(text)

            elif tag == "tbl":
                parts.append(self._docx_table_markdown(Table(element, document)))

        text = "\n".join(parts)

        return [{"page_number": None, "page_index": None, "text": self._clean_text(text)}]

    @staticmethod
    def _docx_table_markdown(table) -> str:

        rows = []

        for row in table.rows:
            cells = [" ".join(cell.text.split()).replace("|", "/") for cell in row.cells]
            rows.append("| " + " | ".join(cells) + " |")

        if len(rows) > 1:
            width = rows[0].count("|") - 1
            rows.insert(1, "|" + "---|" * width)

        return "\n" + "\n".join(rows) + "\n"

    # ---------------------------------------------------------- Plain text

    def _extract_text_file(self, file_path: str) -> list[dict]:

        raw = Path(file_path).read_bytes()

        for encoding in ("utf-8-sig", "cp1252", "latin-1"):

            try:
                text = raw.decode(encoding)
                break

            except UnicodeDecodeError:
                continue

        text = self._clean_text(text.replace("\r\n", "\n").replace("\r", "\n"))

        return self._split_text_pages(text)

    # A line holding only a page number, as left behind when a PDF is
    # saved as text ("151").
    PAGE_LINE_RE = re.compile(r"^[ \t]*(\d{1,4})[ \t]*$", re.MULTILINE)
    MIN_TEXT_PAGES = 3
    MAX_PAGE_GAP = 3

    def _split_text_pages(self, text: str) -> list[dict]:
        """Recover printed page numbers from text saved out of a PDF.

        Page numbers survive as lines holding only a number that goes up
        by one from page to page. They count only as a rising run (so a
        stray "2" in a list is ignored), and only when there are a few of
        them; otherwise the file stays one unnumbered page.
        """

        lines = text.split("\n")
        markers = []  # (line index, page number)

        for index, line in enumerate(lines):

            match = self.PAGE_LINE_RE.match(line)

            if not match:
                continue

            number = int(match.group(1))
            previous_blank = index == 0 or not lines[index - 1].strip()

            if not markers:
                if number <= 5 and previous_blank:
                    markers.append((index, number))
                continue

            gap = number - markers[-1][1]

            if 1 <= gap <= self.MAX_PAGE_GAP and previous_blank:
                markers.append((index, number))

        if len(markers) < self.MIN_TEXT_PAGES:
            return [{"page_number": None, "page_index": None, "text": text}]

        # Numbers at the top of each page ("1" on the first line) open
        # their page; numbers at the bottom close it.
        numbers_on_top = markers[0][0] <= 2

        pages = []

        if numbers_on_top:
            if markers[0][0] > 0:
                pages.append((None, lines[:markers[0][0]]))

            for position, (index, number) in enumerate(markers):
                end = markers[position + 1][0] if position + 1 < len(markers) else len(lines)
                pages.append((number, lines[index + 1:end]))

        else:
            start = 0

            for index, number in markers:
                pages.append((number, lines[start:index]))
                start = index + 1

            if start < len(lines):
                pages.append((markers[-1][1] + 1, lines[start:]))

        return [
            {"page_number": number, "page_index": None, "text": "\n".join(body).strip("\n")}
            for number, body in pages
            if "\n".join(body).strip()
        ]

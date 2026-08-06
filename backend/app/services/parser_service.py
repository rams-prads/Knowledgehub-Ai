import unicodedata

import fitz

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

    def extract_pages(self, file_path: str) -> list[dict]:

        document = fitz.open(file_path)

        pages = []

        for position, page in enumerate(document, start=1):

            pages.append(
                {
                    "page_number": self._page_number(page, position),
                    "text": self._clean_text(page.get_text()),
                }
            )

        document.close()

        return pages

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

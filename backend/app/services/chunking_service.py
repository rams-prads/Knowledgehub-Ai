import re
from bisect import bisect_right

from app.core.config import settings
from app.services.clause_splitter import ClauseSplitter


# Heading tails must look like titles (punctuation or Uppercase/digit
# continuation), not sentences ("SCHEDULE A provides that..." is body text).
HEADING_RE = re.compile(
    r"^[ \t]*(?:"
    r"(?:CHAPTER|ARTICLE|PART|SCHEDULE|APPENDIX|ANNEXURE)\s+(?:[IVXLCDM]+|\d+[A-Z]?|[A-Z])\b(?:\s*(?:[-:–—.]|[A-Z0-9])[^\n]{0,80})?"
    r"|(?:STATUTES?|ORDINANCES?|ACTS?|REGULATIONS?)\b(?:\s*(?:[-:–—.]|[A-Z0-9])[^\n]{0,80})?"
    r"|(?:Statute|Ordinance|Section|Regulation|Rule|Clause)\s+\d+[A-Za-z]?(?:[.\-]\d+)*(?:\s*\([A-Za-z0-9]+\))?(?:[.:]\s*[^\n]{0,100})?"
    # A numbered line is a clause heading, but not a numbered list of
    # people ("4. Dr. Harsh Mahajan, ..." in a list of members).
    r"|\d{1,3}\.\s+(?!(?:Prof|Dr|Shri|Smt|Sh|Mr|Mrs|Ms|Km|Kum|Justice)\b\.?)[A-Z][^\n]{2,110}"
    # Meeting minutes: "Agenda Item No. BM 90.08 : To maintain ..." (not a
    # reference inside a sentence, like "vide Agenda Item No. AC 61.04)").
    # Agenda titles often run to 200-400 characters on one line.
    r"|Agenda\s+Item\s+No\.?\s*(?:[A-Z]{1,5}\s*)?\d+(?:\.\d+)*\.?(?!\s*\))(?:\s*[:\-–—][^\n]{0,600}|\s*)"
    r")\s*$",
    re.MULTILINE,
)

# Headings that open a whole instrument or part (an Ordinance, a Statute,
# a Chapter). Numbered clauses under them ("9. Attendance") repeat from
# one ordinance to the next, so their titles carry this parent.
# Only whole instruments are parents; a Chapter or Part inside one
# restarts the clause count but keeps the instrument's name.
TOP_LEVEL_RE = re.compile(
    r"^(?:CHAPTER|ARTICLE|PART|SCHEDULE|APPENDIX|ANNEXURE|STATUTES?|ORDINANCES?|ACTS?|REGULATIONS?"
    r"|Statute|Ordinance|Regulation|Agenda\s+Item)\b",
)
INSTRUMENT_RE = re.compile(
    r"^(?:STATUTES?|ORDINANCES?|ACTS?|REGULATIONS?|Statute|Ordinance|Regulation)\b",
)

TITLE_JOIN = " \u203a "  # " › "
MAX_PARENT_CHARS = 90


class ChunkingService:

    MAX_CHUNK_CHARS = 1800
    WINDOW = 1200
    OVERLAP = 200
    MIN_CHUNK_CHARS = 250
    MIN_BANNER_BODY_CHARS = 50

    def __init__(self, style: str | None = None):
        """style: "windows" cuts long sections every WINDOW characters,
        "clauses" at their sub-clauses and sentences. Default: the
        CHUNK_STYLE setting."""

        self.style = style or settings.CHUNK_STYLE

    def chunk_pages(self, pages: list[dict]) -> list[dict]:
        """Structure-aware chunking of per-page text.

        Splits on legal heading boundaries (chapters, articles, sections,
        ordinances, numbered clauses), keeps each heading attached to its
        section text, and tracks the page range of every chunk.
        """

        text, page_offsets = self._join_pages(pages)

        if not text.strip():
            return []

        sections = self._split_sections(text)

        chunks = []
        chunk_index = 0
        pending_prefix = ""

        for section in sections:

            raw = text[section["start"]:section["end"]]
            stripped = raw.strip()

            if not stripped:
                continue

            # A structural banner — a heading with no real body, like
            # "CHAPTER I / DEFINITIONS" right before its first section —
            # belongs with the content that follows it. Short sections
            # WITH body text stay their own chunks.
            if section is not sections[-1] and self._is_banner(
                stripped, section["section_title"]
            ):
                pending_prefix += stripped + "\n"
                continue

            first_piece = True

            split = self._split_clauses if self.style == "clauses" else self._split_oversized

            for piece_offset, piece, piece_length in split(raw, section["section_title"]):

                piece_text = piece.strip()

                if not piece_text:
                    continue

                if first_piece and pending_prefix:
                    piece_text = pending_prefix + piece_text

                first_piece = False

                span_start = section["start"] + piece_offset
                span_end = min(
                    span_start + piece_length,
                    section["end"],
                )

                page_start, page_index = self._page_at(page_offsets, span_start)
                page_end, _ = self._page_at(page_offsets, span_end - 1)

                chunks.append(
                    {
                        "chunk_index": chunk_index,
                        "text": piece_text,
                        "section_title": section["section_title"],
                        "page_start": page_start,
                        "page_end": page_end,
                        # Physical page, for opening the file at the right
                        # place (printed numbers can differ).
                        "page_index": page_index,
                    }
                )

                chunk_index += 1

            pending_prefix = ""

        return chunks

    def chunk_text(
        self,
        text: str,
        chunk_size: int = 1000,
        chunk_overlap: int = 200,
        min_chunk_size: int = 200,
    ):
        chunks = []

        start = 0
        chunk_index = 0

        while start < len(text):

            end = start + chunk_size

            chunk = text[start:end]

            chunks.append(
                {
                    "chunk_index": chunk_index,
                    "text": chunk,
                }
            )

            start += chunk_size - chunk_overlap
            chunk_index += 1

        if len(chunks) > 1:

            last_chunk = chunks[-1]

            if len(last_chunk["text"]) < min_chunk_size:

                previous_chunk = chunks[-2]

                previous_chunk["text"] += " " + last_chunk["text"]

                chunks.pop()
                                                              
        return chunks

    def _join_pages(self, pages: list[dict]):

        parts = []
        page_offsets = []
        offset = 0

        for page in pages:

            page_offsets.append((offset, page.get("page_number"), page.get("page_index")))
            parts.append(page["text"])
            offset += len(page["text"]) + 1  # +1 for the joining "\n"

        return "\n".join(parts), page_offsets

    def _page_at(self, page_offsets, char_offset: int):
        """(printed page, physical page) holding char_offset."""

        starts = [entry[0] for entry in page_offsets]
        index = bisect_right(starts, char_offset)
        entry = page_offsets[max(index - 1, 0)]

        return entry[1], entry[2]

    def _is_banner(self, stripped: str, section_title: str | None) -> bool:

        if section_title is None:
            # Stray text before the first heading (page furniture)
            return len(stripped) < self.MIN_BANNER_BODY_CHARS

        parts = stripped.split("\n", 1)
        body = parts[1].strip() if len(parts) > 1 else ""

        return len(body) < self.MIN_BANNER_BODY_CHARS

    def _split_sections(self, text: str) -> list[dict]:

        matches = self._heading_matches(text)

        sections = []

        if not matches or matches[0].start() > 0:

            # Preamble before the first heading (or no headings at all)
            end = matches[0].start() if matches else len(text)

            sections.append(
                {
                    "start": 0,
                    "end": end,
                    "section_title": None,
                }
            )

        parent = None

        for i, match in enumerate(matches):

            end = (
                matches[i + 1].start()
                if i + 1 < len(matches)
                else len(text)
            )

            title = self._clean_title(match.group())

            if INSTRUMENT_RE.match(title):
                parent = self._short_parent(title)
                section_title = title

            elif TOP_LEVEL_RE.match(title):
                section_title = title

            elif parent:
                section_title = f"{parent}{TITLE_JOIN}{title}"

            else:
                section_title = title

            sections.append(
                {
                    "start": match.start(),
                    "end": end,
                    "section_title": section_title[:300],
                }
            )

        return sections

    CLAUSE_NUMBER_RE = re.compile(r"^\s*(\d{1,3})\.\s")
    MAX_CLAUSE_JUMP = 5

    def _heading_matches(self, text: str) -> list:
        """Heading lines, minus look-alikes: a cross-reference that
        continues a sentence, and a numbered list item inside a clause
        ("1. Who are detained..." under clause 11). Numbered clauses
        under one parent count up, so a number that goes back down, or
        jumps far ahead, is a list item or a table row."""

        matches = []
        last_clause = 0

        for match in HEADING_RE.finditer(text):

            if self._continues_sentence(text, match.start()):
                continue

            title = self._clean_title(match.group())

            if TOP_LEVEL_RE.match(title):
                last_clause = 0
                matches.append(match)
                continue

            number = self.CLAUSE_NUMBER_RE.match(title)

            if number:
                value = int(number.group(1))

                # The first clause under a heading may start anywhere
                # (an extract can begin mid-instrument).
                if last_clause and not last_clause < value <= last_clause + self.MAX_CLAUSE_JUMP:
                    continue

                last_clause = value

            matches.append(match)

        return matches

    @staticmethod
    def _clean_title(raw: str) -> str:
        """One line, single spaces, no trailing colon or dash."""

        title = " ".join(raw.split())

        return title.rstrip(" :-–—")

    @staticmethod
    def _short_parent(title: str) -> str:

        if len(title) <= MAX_PARENT_CHARS:
            return title

        cut = title[:MAX_PARENT_CHARS].rsplit(" ", 1)[0]

        return cut.rstrip(" ,;:-") + "..."

    @staticmethod
    def _continues_sentence(text: str, start: int) -> bool:
        """True when the heading-like line is really the middle of a
        sentence: the line just above it (no blank line between) is body
        prose that stops without closing punctuation, as in
        "...as defined in\nOrdinance 35. Wherever the term BOS is used"."""

        if start == 0:
            return False

        above_end = start - 1  # the newline before the match

        if above_end <= 0:
            return False

        above_start = text.rfind("\n", 0, above_end) + 1
        above = text[above_start:above_end].rstrip()

        if not above:
            return False

        # A heading right above (a wrapped title) is not prose.
        if HEADING_RE.fullmatch(above):
            return False

        return len(above) >= 40 and (above[-1].isalpha() or above[-1] == ",")

    def _split_oversized(self, section_text: str, section_title: str | None):
        """Yield (offset_in_section, chunk_text, length in the source).

        Sections within the size limit stay whole; larger ones are split
        with a sliding window, each continuation carrying the heading.
        """

        if len(section_text) <= self.MAX_CHUNK_CHARS:
            yield 0, section_text, len(section_text)
            return

        start = 0

        while start < len(section_text):

            # A trailing remainder shorter than the overlap is already
            # fully contained in the previous window.
            if start > 0 and len(section_text) - start <= self.OVERLAP:
                break

            piece = section_text[start:start + self.WINDOW]

            if start > 0 and section_title:
                piece = f"{section_title} (continued)\n{piece}"

            yield start, piece, len(piece)

            start += self.WINDOW - self.OVERLAP

    def _split_clauses(self, section_text: str, section_title: str | None):
        """The same, cut at sub-clauses and sentences. A continuation is
        headed by the section and the clause it starts inside."""

        if len(section_text) <= ClauseSplitter().limit:
            yield 0, section_text, len(section_text)
            return

        for start, end, where in ClauseSplitter().split(section_text):

            piece = section_text[start:end]
            # Page text can start with spaces; the page is that of the
            # first word, not of the gap before it.
            lead = len(piece) - len(piece.lstrip())
            body = piece.strip()

            if not body:
                continue

            if start > 0 and section_title:
                clause = f", clause {where}" if where else ""
                body = f"{section_title}{clause} (continued)\n{body}"

            yield start + lead, body, len(piece.strip())

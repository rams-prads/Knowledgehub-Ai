import re
from bisect import bisect_right


# Heading tails must look like titles (punctuation or Uppercase/digit
# continuation), not sentences ("SCHEDULE A provides that..." is body text).
HEADING_RE = re.compile(
    r"^[ \t]*(?:"
    r"(?:CHAPTER|ARTICLE|PART|SCHEDULE|APPENDIX|ANNEXURE)\s+(?:[IVXLCDM]+|\d+[A-Z]?|[A-Z])\b(?:\s*(?:[-:–—.]|[A-Z0-9])[^\n]{0,80})?"
    r"|(?:STATUTES?|ORDINANCES?|ACTS?|REGULATIONS?)\b(?:\s*(?:[-:–—.]|[A-Z0-9])[^\n]{0,80})?"
    r"|(?:Statute|Ordinance|Section|Regulation|Rule|Clause)\s+\d+[A-Za-z]?(?:[.\-]\d+)*(?:\s*\([a-z0-9]+\))?(?:[.:]\s*[^\n]{0,100})?"
    r"|\d{1,3}\.\s+[A-Z][^\n]{2,110}"
    r")\s*$",
    re.MULTILINE,
)


class ChunkingService:

    MAX_CHUNK_CHARS = 1800
    WINDOW = 1200
    OVERLAP = 200
    MIN_CHUNK_CHARS = 250
    MIN_BANNER_BODY_CHARS = 50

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

            for piece_offset, piece in self._split_oversized(
                raw, section["section_title"]
            ):

                piece_text = piece.strip()

                if not piece_text:
                    continue

                if first_piece and pending_prefix:
                    piece_text = pending_prefix + piece_text

                first_piece = False

                span_start = section["start"] + piece_offset
                span_end = min(
                    span_start + len(piece),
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

        matches = list(HEADING_RE.finditer(text))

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

        for i, match in enumerate(matches):

            end = (
                matches[i + 1].start()
                if i + 1 < len(matches)
                else len(text)
            )

            sections.append(
                {
                    "start": match.start(),
                    "end": end,
                    "section_title": match.group().strip()[:300],
                }
            )

        return sections

    def _split_oversized(self, section_text: str, section_title: str | None):
        """Yield (offset_in_section, chunk_text) pieces.

        Sections within the size limit stay whole; larger ones are split
        with a sliding window, each continuation carrying the heading.
        """

        if len(section_text) <= self.MAX_CHUNK_CHARS:
            yield 0, section_text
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

            yield start, piece

            start += self.WINDOW - self.OVERLAP

"""Check an answer against the passages it was written from.

No extra LLM call: every quoted provision (Markdown blockquote or a long
"double-quoted" passage) is matched word for word against the retrieved
text, and every cited page number is checked against the pages that were
actually retrieved. The UI shows the result next to the answer, so a
misquote or an invented page is visible instead of silently trusted.
"""

import re
import unicodedata

QUOTE_LINE_RE = re.compile(r"^\s*>\s?(.*)$")
INLINE_QUOTE_RE = re.compile(r"[\"“]([^\"”]{40,})[\"”]")
# "p. 12", "pp. 12-14", "Page 12", "Pages 3–4"
PAGE_RE = re.compile(r"\b(?:pp?\.|pages?)\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?", re.IGNORECASE)
CITATION_TAIL_RE = re.compile(r"^\s*[—–-]{1,2}\s")
ELLIPSIS_RE = re.compile(r"\s*(?:\.\s?\.\s?\.|…|\[\.\.\.\])\s*")

SHINGLE = 6
VERIFIED_AT = 0.9
PARTIAL_AT = 0.6


def normalise(text: str) -> list[str]:
    """Lower-cased words with typographic quotes, dashes and Markdown
    emphasis folded away, so formatting differences don't count."""

    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    # "CGPA × 10" and "CGPA x 10" are the same words.
    text = text.replace("×", " x ")
    text = re.sub(r"\\(?:times|%)", lambda m: " x " if m.group(0) == "\\times" else "%", text)
    text = re.sub(r"[*_`$]", "", text)

    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower())


def shingles(words: list[str], size: int = SHINGLE) -> set[tuple]:

    if len(words) < size:
        return {tuple(words)} if words else set()

    return {tuple(words[i:i + size]) for i in range(len(words) - size + 1)}


def extract_quotes(answer: str) -> list[str]:

    quotes = []
    block: list[str] = []

    for line in answer.splitlines():

        match = QUOTE_LINE_RE.match(line)

        if match:
            content = match.group(1).strip()

            # A citation line inside the blockquote is not quoted text.
            if content and not CITATION_TAIL_RE.match(content):
                block.append(content)

            continue

        if block:
            quotes.append(" ".join(block))
            block = []

    if block:
        quotes.append(" ".join(block))

    # Long inline quotations outside blockquotes count too.
    outside = "\n".join(line for line in answer.splitlines() if not QUOTE_LINE_RE.match(line))
    quotes.extend(match.group(1) for match in INLINE_QUOTE_RE.finditer(outside))

    return [q for q in quotes if len(normalise(q)) >= 4]


def cited_pages(answer: str) -> set[int]:

    pages = set()

    for match in PAGE_RE.finditer(answer):

        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start

        if 0 <= end - start <= 50:
            pages.update(range(start, end + 1))
        else:
            pages.add(start)

    return pages


class VerificationService:

    def verify(self, answer: str, hits) -> dict:

        chunks = [getattr(hit, "chunk", hit) for hit in hits]

        indexed = []

        for chunk in chunks:
            words = normalise(chunk.text)
            indexed.append((chunk, words, shingles(words), " ".join(words)))

        # A quote can straddle two adjacent chunks; index each adjacent
        # pair as one passage too (attributed to the first chunk).
        ordered = sorted(chunks, key=lambda c: (c.document_id, c.chunk_index))

        for first, second in zip(ordered, ordered[1:]):

            if first.document_id == second.document_id and second.chunk_index == first.chunk_index + 1:
                words = normalise(first.text + " " + second.text)
                indexed.append((first, words, shingles(words), " ".join(words)))

        quote_results = [self._check_quote(quote, indexed) for quote in extract_quotes(answer)]

        retrieved_pages = set()

        for chunk in chunks:

            if chunk.page_start is not None:
                retrieved_pages.update(range(chunk.page_start, (chunk.page_end or chunk.page_start) + 1))

        pages = cited_pages(answer)
        ungrounded = sorted(pages - retrieved_pages) if retrieved_pages else []

        verified = sum(1 for q in quote_results if q["status"] == "verified")

        if not quote_results and not pages:
            status = "none"
        elif verified == len(quote_results) and not ungrounded:
            status = "verified"
        else:
            status = "warning"

        return {
            "status": status,
            "quotes_total": len(quote_results),
            "quotes_verified": verified,
            "quotes": quote_results,
            "cited_pages": sorted(pages),
            "ungrounded_pages": ungrounded,
        }

    def _check_quote(self, quote: str, indexed) -> dict:

        # "text ... more text": each fragment must match on its own.
        fragments = [f for f in ELLIPSIS_RE.split(quote) if len(normalise(f)) >= 3]

        best_chunk = None
        best_coverage = 0.0

        for chunk, words, chunk_shingles, joined in indexed:

            coverage = self._coverage(fragments, chunk_shingles, joined)

            if coverage > best_coverage:
                best_chunk, best_coverage = chunk, coverage

        status = (
            "verified" if best_coverage >= VERIFIED_AT
            else "partial" if best_coverage >= PARTIAL_AT
            else "unverified"
        )

        result = {
            "text": quote if len(quote) <= 160 else quote[:157] + "…",
            "status": status,
            "coverage": round(best_coverage, 3),
        }

        if best_chunk is not None and status != "unverified":
            result.update(
                {
                    "document_id": best_chunk.document_id,
                    "chunk_index": best_chunk.chunk_index,
                    "section_title": best_chunk.section_title,
                    "page_start": best_chunk.page_start,
                    "page_end": best_chunk.page_end,
                }
            )

        return result

    @staticmethod
    def _coverage(fragments, chunk_shingles, joined) -> float:

        total = 0
        matched = 0

        for fragment in fragments:

            words = normalise(fragment)

            # Short fragments: exact phrase match.
            if len(words) < SHINGLE:
                total += 1
                matched += 1 if " ".join(words) in joined else 0
                continue

            grams = shingles(words)
            total += len(grams)
            matched += len(grams & chunk_shingles)

        return matched / total if total else 0.0

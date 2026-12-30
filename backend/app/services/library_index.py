"""An in-memory index of the library's passages: keyword search that knows
which words are rare, and a register of every instrument.

Why it exists next to the database search:

- PostgreSQL's ts_rank does not weigh rare words, so in a rule book
  "student" counts as much as "migration", and the database's text index
  leaves out section titles. Here passages are ranked with BM25 over their
  text, their section title and their instrument's full title.
- Overview questions ("how many ordinances are there", "summarise
  Ordinance 3") need the whole list, or the whole instrument, not the six
  most similar passages.

It only reads the database. The passages are kept in memory per server
copy and read again when the library changes.
"""

import logging
import math
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# BM25's usual constants.
K1 = 1.4
B = 0.6
# A word in the section title says more than one in the text.
TITLE_WEIGHT = 2.5
INSTRUMENT_WEIGHT = 0.8

STOP_WORDS = frozenset("""
a an the of to in on at by for from with without and or not no nor is are was were be been being do does did can could
may might shall should will would must i me my we our you your he she they them their his her it its this that these
those what which who whom whose when where why how if then than there here any all some such as about into under over
after before between also have has had get gets got give given per etc please tell show want need know
""".split())

ABBREVIATION_DOTS = re.compile(r"\b(?:[A-Za-z]{1,3}\.){1,}[A-Za-z]{1,5}\b\.?")
WORD_RE = re.compile(r"[a-z0-9]+")

INSTRUMENT_RE = re.compile(
    r"^\s*(statute|ordinance|regulation)\s*[-–]?\s*(\d+)\s*(\([A-Za-z]\)|[A-Za-z]\b)?\s*[:.\-–]?\s*(.*)$",
    re.IGNORECASE | re.DOTALL,
)
# Where a heading's own words end and the instrument's text begins.
TITLE_END_RE = re.compile(
    r"^\s*(applicability|in pursuance|objective|section\b|the |this |every |whereas|preamble|chapter|part\b"
    r"|\(?(?:\d+|[ivx]+|[a-z])[).]|\d+\.\d|[A-Z]\.\s|I+\.\s)",
    re.IGNORECASE,
)
APPLIES_RE = re.compile(r"applicability\s*:?\s*(.{15,420}?)(?:\.\s*(?:\n|$)|\.\s+[A-Z]|\n\s*\d+[.)]|$)", re.IGNORECASE | re.DOTALL)


def stem(word: str) -> str:
    """A light stemmer: enough to join plurals and -ed/-ing forms."""

    if len(word) <= 3 or word.isdigit():
        return word

    for ending, replacement in (
        ("ations", "ate"), ("ation", "ate"), ("ments", "ment"), ("ies", "y"), ("sses", "ss"),
        ("ingly", ""), ("edly", ""), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""),
    ):
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not (ending == "s" and word.endswith("ss")):
            word = word[: len(word) - len(ending)] + replacement
            break

    if word.endswith("e") and len(word) > 4:
        word = word[:-1]

    return word


def tokens(text: str) -> list[str]:
    """Lower-cased, stemmed words; "Ph.D." and "PhD" become one word."""

    text = ABBREVIATION_DOTS.sub(lambda m: m.group(0).replace(".", ""), text)
    text = text.lower().replace("’", "'").replace("'s", "")

    return [stem(w) for w in WORD_RE.findall(text) if w not in STOP_WORDS and (len(w) > 1 or w.isdigit())]


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Entry:
    id: str
    document_id: str
    chunk_index: int
    section_title: str | None
    page_start: int | None
    text: str
    filename: str = ""
    instrument: tuple | None = None


@dataclass
class Instrument:
    document_id: str
    filename: str
    kind: str  # "Ordinance"
    number: str  # "10", "3 (A)"
    title: str
    applies: str | None
    page: int | None
    entries: list[Entry] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"{self.kind} {self.number}"

    @property
    def base(self) -> tuple[str, str]:
        """("ordinance", "3") for "Ordinance 3" and "Ordinance 3 (A)"."""

        return self.kind.lower(), re.match(r"\d+", self.number).group(0)

    @property
    def size(self) -> int:
        return sum(len(e.text) for e in self.entries)


def heading_title(text: str, fallback: str) -> str:
    """The instrument's full heading. Section titles are cut to one line
    when a document is indexed, so the rest is read from the text."""

    lines = [line.strip() for line in text.splitlines() if line.strip()]

    if not lines or not INSTRUMENT_RE.match(lines[0]):
        return squash(fallback)

    heading = [lines[0]]

    for line in lines[1:6]:

        if TITLE_END_RE.match(line):
            break

        heading.append(line)

    match = INSTRUMENT_RE.match(" ".join(heading))

    title = squash(match.group(4) if match else fallback)
    # A heading that runs straight into its first sentence.
    title = re.split(r"(?<=[a-z]{5})\.\s+(?=[A-Z])", title)[0]

    return title.rstrip(".:’'")


class LibraryIndex:

    def __init__(self, entries: list[Entry]):

        self.entries = sorted(entries, key=lambda e: (e.document_id, e.chunk_index))
        self.instruments: dict[tuple, Instrument] = {}
        self._register()
        # Passage id → the instrument it belongs to.
        self.instrument_of = {e.id: e.instrument for e in self.entries if e.instrument}
        self._build()

    # ----------------------------------------------------------- building

    def _register(self):

        for entry in self.entries:

            parent = (entry.section_title or "").split(" › ")[0]
            match = INSTRUMENT_RE.match(parent)

            if not match:
                continue

            kind = match.group(1).capitalize()
            suffix = (match.group(3) or "").strip()
            number = match.group(2) + (f" {suffix}" if suffix.startswith("(") else suffix.upper())
            key = (entry.document_id, kind, number)
            entry.instrument = key
            item = self.instruments.get(key)

            if item is None:
                applies = APPLIES_RE.search(entry.text[:1500])
                item = self.instruments[key] = Instrument(
                    document_id=entry.document_id,
                    filename=entry.filename,
                    kind=kind,
                    number=number,
                    title=heading_title(entry.text, match.group(4)),
                    applies=squash(applies.group(1)) if applies else None,
                    page=entry.page_start,
                )

            item.entries.append(entry)

    def _build(self):

        self._postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        self._lengths: list[float] = []
        title_cache: dict[tuple, Counter] = {}

        for position, entry in enumerate(self.entries):

            counts: Counter = Counter()
            words = tokens(entry.text)

            for word in words:
                counts[word] += 1

            for word in tokens((entry.section_title or "").split(" › ")[-1]):
                counts[word] += TITLE_WEIGHT

            if entry.instrument:
                if entry.instrument not in title_cache:
                    item = self.instruments[entry.instrument]
                    title_cache[entry.instrument] = Counter(set(tokens(f"{item.name} {item.title}")))

                for word in title_cache[entry.instrument]:
                    counts[word] += INSTRUMENT_WEIGHT

            self._lengths.append(max(len(words), 1))

            for word, count in counts.items():
                self._postings[word].append((position, count))

        self._mean = sum(self._lengths) / len(self._lengths) if self._lengths else 1.0

    # ------------------------------------------------------------- search

    def scores(self, query: str) -> dict[int, float]:

        total = len(self.entries)
        result: dict[int, float] = defaultdict(float)

        for word, times in Counter(tokens(query)).items():

            postings = self._postings.get(word)

            if not postings:
                continue

            rarity = math.log(1 + (total - len(postings) + 0.5) / (len(postings) + 0.5))

            for position, count in postings:
                norm = K1 * (1 - B + B * self._lengths[position] / self._mean)
                result[position] += rarity * count * (K1 + 1) / (count + norm) * min(times, 2)

        return result

    def _ranked(self, scores: dict[int, float], limit: int, allowed=None) -> list[Entry]:

        ordered = sorted(scores, key=lambda p: (-scores[p], p))
        chosen = []

        for position in ordered:

            entry = self.entries[position]

            if allowed is not None and entry.document_id not in allowed:
                continue

            chosen.append(entry)

            if len(chosen) >= limit:
                break

        return chosen

    def search(self, query: str, limit: int = 30, allowed: set[str] | None = None) -> list[Entry]:
        """The best passages for these words. allowed limits the documents."""

        return self._ranked(self.scores(query), limit, allowed)

    def within(self, items: list[Instrument], query: str, limit: int = 10) -> list[Entry]:
        """The best passages inside the given instruments."""

        scores = self.scores(query)
        positions = {
            position: scores.get(position, 0.0)
            for position, entry in enumerate(self.entries)
            if any(entry.instrument == (i.document_id, i.kind, i.number) for i in items)
        }

        return self._ranked(positions, limit)

    def titled(self, pattern: str, query: str, limit: int = 30, allowed: set[str] | None = None) -> list[Entry]:
        """Passages whose section title matches, best for the query first."""

        regex = re.compile(pattern, re.IGNORECASE)
        scores = self.scores(query)
        positions = {
            position: scores.get(position, 0.0)
            for position, entry in enumerate(self.entries)
            if entry.section_title and regex.search(entry.section_title)
        }

        return self._ranked(positions, limit, allowed)

    # ----------------------------------------------------------- register

    def find(self, name: str, allowed: set[str] | None = None) -> list[Instrument]:
        """"Ordinance 3" → that ordinance (every part of it), from the
        document that holds the fullest copy."""

        match = INSTRUMENT_RE.match(name)

        if not match:
            return []

        base = (match.group(1).lower(), match.group(2))
        found = [
            item for item in self.instruments.values()
            if item.base == base and (allowed is None or item.document_id in allowed)
        ]

        if not found:
            return []

        sizes: Counter = Counter()

        for item in found:
            sizes[item.document_id] += item.size

        best = sizes.most_common(1)[0][0]

        return [item for item in found if item.document_id == best]

    def listed(self, allowed: set[str] | None = None) -> list[Instrument]:
        """Every instrument once: the fullest copy when two documents hold
        the same one, in the order Statutes then Ordinances, by number."""

        best: dict[tuple, Instrument] = {}

        for item in self.instruments.values():

            if allowed is not None and item.document_id not in allowed:
                continue

            key = (item.kind, item.number)

            if key not in best or item.size > best[key].size:
                best[key] = item

        order = {"Statute": 0, "Ordinance": 1}

        return sorted(best.values(), key=lambda i: (order.get(i.kind, 2), int(i.base[1]), i.number))

    def contents(self, allowed: set[str] | None = None, title_chars: int = 110) -> str:
        """A short contents list, for the model that prepares the search."""

        return "\n".join(f"{i.name}: {i.title[:title_chars]}" for i in self.listed(allowed))


# --------------------------------------------------------------- loading

_lock = threading.Lock()
_index: LibraryIndex | None = None
_signature = None


def load(db) -> LibraryIndex:
    """The index for the library as it is now (built once per change)."""

    global _index, _signature

    from sqlalchemy import func

    from app.models.chunk import Chunk
    from app.models.document import Document

    signature = tuple(
        db.query(func.count(Chunk.id), func.max(Chunk.created_at)).filter(Chunk.embedding.isnot(None)).one()
    )

    if _index is not None and signature == _signature:
        return _index

    with _lock:

        if _index is not None and signature == _signature:
            return _index

        rows = (
            db.query(
                Chunk.id, Chunk.document_id, Chunk.chunk_index, Chunk.section_title,
                Chunk.page_start, Chunk.text, Document.original_filename,
            )
            .join(Document, Document.id == Chunk.document_id)
            .filter(Chunk.embedding.isnot(None))
            .all()
        )
        _index = LibraryIndex([Entry(*row) for row in rows])
        _signature = signature
        logger.info("Library index built: %s passages, %s instruments", len(rows), len(_index.instruments))

    return _index

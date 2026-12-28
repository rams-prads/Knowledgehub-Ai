"""Answers about a whole instrument, or about the library itself.

A question such as "summarise Ordinance 3" cannot be answered from the six
passages closest to its wording: it needs the whole ordinance. And "how
many ordinances are there" is not written in any passage at all. This
module lays out the instrument's full text, or as much of every part of it
as fits, and the register of everything in the library.
"""

import re

from app.services.library_index import Instrument, LibraryIndex

# A part is never cut shorter than this, or its rule is lost.
SMALLEST_PART = 220
CUT_MARK = " […]"


def cut_at_sentence(text: str, size: int) -> str:
    """The start of text, at most size characters, ending on a sentence or
    clause where there is one."""

    if len(text) <= size:
        return text

    piece = text[: max(size - len(CUT_MARK), 0)]
    ends = [m.end() for m in re.finditer(r"[.;:](?=\s)", piece)]

    if ends and ends[-1] > len(piece) * 0.5:
        piece = piece[: ends[-1]]
    else:
        piece = piece.rsplit(" ", 1)[0]

    return piece.rstrip() + CUT_MARK


def shares(sizes: list[int], room: int, smallest: int = SMALLEST_PART) -> list[int]:
    """Split room between parts: short parts are kept whole and what they
    leave over goes to the long ones."""

    result = [0] * len(sizes)
    left = room
    order = sorted(range(len(sizes)), key=lambda i: sizes[i])

    for done, i in enumerate(order):

        fair = max(left // (len(order) - done), smallest)
        result[i] = min(sizes[i], fair)
        left = max(left - result[i], 0)

    return result


def group_parts(hits, render) -> list[list]:
    """The hits, in document order, one group per clause heading (or one per
    passage when the instrument has hardly any headings)."""

    titles = {hit.chunk.section_title for hit in hits}

    if len(titles) < 4:
        return [[hit] for hit in hits]

    groups: list[list] = []

    for hit in hits:

        if groups and groups[-1][-1].chunk.section_title == hit.chunk.section_title:
            groups[-1].append(hit)
        else:
            groups.append([hit])

    return groups


def whole_context(hits, render, max_chars: int) -> tuple[str, bool]:
    """(context, was anything cut) for every part of an instrument. render
    turns a list of chunks into one block with its header."""

    blocks = [render([hit.chunk for hit in group]).strip() for group in group_parts(hits, render)]
    room = max_chars - 2 * len(blocks)

    if sum(map(len, blocks)) <= room:
        return "\n\n".join(blocks), False

    # When even the smallest cut of every part does not fit, the parts get
    # what there is rather than the last ones being dropped.
    smallest = min(SMALLEST_PART, max(room // max(len(blocks), 1), 40))
    sized = shares([len(b) for b in blocks], room, smallest)

    return "\n\n".join(cut_at_sentence(b, size) for b, size in zip(blocks, sized))[:max_chars], True


def register_text(index: LibraryIndex, allowed: set[str] | None = None, filenames: list[str] | None = None) -> str:
    """The list of everything in the library, with counts."""

    items = index.listed(allowed)
    lines = ["[Document: Register of the library, made from the documents' own headings]"]

    for kind in dict.fromkeys(item.kind for item in items):

        group = [item for item in items if item.kind == kind]
        numbers = sorted({int(item.base[1]) for item in group})
        lines.append(f"\n{kind}s in the library: {len(numbers)}, numbered {numbers[0]} to {numbers[-1]}.")
        missing = sorted(set(range(numbers[0], numbers[-1] + 1)) - set(numbers))

        if missing:
            lines.append(f"Numbers with no text in the library: {', '.join(map(str, missing))}.")

        lines += [
            f"- {item.name}: {item.title}" + (f" (p. {item.page})" if item.page is not None else "")
            for item in group
        ]

    names = list(dict.fromkeys(
        filenames or [e.filename for e in index.entries if allowed is None or e.document_id in allowed]
    ))
    lines.append(f"\nDocuments in the library ({len(names)}): " + "; ".join(names) + ".")

    return "\n".join(lines)


def instrument_notes(index: LibraryIndex | None, chunks, limit: int = 10) -> str:
    """What each instrument behind these passages is and who it covers.
    Headings are cut short when a document is indexed, so without this the
    model cannot tell the ordinance for B.H.M.S. from the one for B.Tech."""

    if index is None:
        return ""

    wanted: dict[tuple, Instrument] = {}
    known = {entry.id: entry.instrument for entry in index.entries}

    for chunk in chunks:

        key = known.get(chunk.id)

        if key and key not in wanted:
            wanted[key] = index.instruments[key]

    # Two documents can hold the same instrument; say it once.
    seen = {}

    for item in wanted.values():
        seen.setdefault((item.kind, item.number), item)

    lines = []

    for item in list(seen.values())[:limit]:
        line = f"- {item.name}: {item.title}."

        if item.applies:
            applies = re.sub(r"^this ordinance shall apply to\s*", "", item.applies, flags=re.IGNORECASE)
            line += f" Applies to {cut_at_sentence(applies, 260)}."

        lines.append(line)

    return "\n".join(lines)

"""Cut a long section where the rules themselves pause.

The first version of the index cut long sections every 1,000 characters,
so nearly half of the passages began in the middle of a sentence. Here a
section is read as a list of units (a sub-clause, a paragraph, a sentence),
and units are packed into passages. A passage starts at a sub-clause when
it can, at a sentence when it must, and never in the middle of a word.

Each piece is an exact slice of the section, given by its offsets, so the
page a passage came from can still be worked out. A piece that starts
inside a clause also says which one ("11.3 (v)"), because "(ii) All such
students" means little on its own.
"""

import re
from dataclasses import dataclass

# "11.3", "4.6.3.", "10.10The" (a missing space in the source)
DOTTED = r"\d{1,2}(?:\.\d{1,2}){1,3}\.?(?![\d%])"
# "(a)", "(iv)", "(12)", "a)", "iv)", "3)"
BRACKETED = r"\((?:[a-zA-Z]|[ivxlc]{1,6}|\d{1,2})\)|(?:[a-zA-Z]|[ivxlc]{1,6}|\d{1,2})\)"
# "3. Those who", "a. Theory", "iv. The"
POINTED = r"(?:\d{1,2}|[a-zA-Z]|[ivxlc]{2,6})\.(?=\s+[A-Z(“\"])"
MARKER = rf"(?:{DOTTED}|{BRACKETED}|{POINTED})"

MARKER_RE = re.compile(rf"^[ \t]*({MARKER})[ \t]*((?:{BRACKETED})[ \t]*)?", re.MULTILINE)
DOTTED_RE = re.compile(DOTTED)
ROMAN_RE = re.compile(r"^[ivxlc]+$")

# A sentence ends at . ; : ? ! before a space and a new start, unless the
# dot belongs to a short form ("Prof. ", "No. ", "i.e. ", "Rs. ").
SENTENCE_END_RE = re.compile(r"[.;:?!][\"”’)]*(?=\s+[A-Z0-9(“\"•])")
SHORT_FORM_RE = re.compile(
    r"(?:\b(?:Prof|Dr|Shri|Smt|Sh|Mr|Mrs|Ms|No|Nos|Rs|Govt|Deptt?|Dept|viz|vs|etc|Sr|Jr|St|Art|Sec|Cl|Vol|pp?|i\.e|e\.g|Ph|Hon)"
    r"|\b[A-Z](?:\.[A-Z])*)\.$"
)
LEAD_IN_RE = re.compile(r"(?::|[-–—]|\b(?:following|namely|if|and|or|that|by|of|the))\s*$", re.IGNORECASE)


@dataclass
class Unit:
    start: int
    end: int
    # How good a place its start is for a cut: 3 a numbered clause (11.3),
    # 2 a sub-clause ((a), (iv)), 1 a sentence or paragraph, 0 a line.
    rank: int
    path: tuple = ()
    # How many of the path's last steps are written at its start: two for
    # "11.3 (i) A student".
    own: int = 0


def _level(marker: str) -> str:
    """The kind of numbering, so "(ii)" is known to sit under "(b)"."""

    bare = marker.strip("(). \t")

    if DOTTED_RE.match(marker):
        return "dotted"
    if bare.isdigit():
        return "number"
    if ROMAN_RE.match(bare):
        return "roman"
    if bare.islower():
        return "letter"
    return "capital"


ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def _value(marker: str, level: str) -> int:
    """Its place in the count: "(b)" is 2, "(iv)" is 4."""

    bare = marker.strip("(). \t").lower()

    if level == "number":
        return int(bare)

    if level == "roman":
        numbers = [ROMAN_VALUES[c] for c in bare]
        return sum(-n if n < m else n for n, m in zip(numbers, numbers[1:] + [0]))

    return ord(bare[0]) - ord("a") + 1


def _place(path: list[tuple[str, int, str]], marker: str) -> list[tuple[str, int, str]]:
    """The path once this marker is read. Lists restart inside lists
    ("(v) Promotion ... (i) A student ... (ii) All such ... (vi) Final
    year"), so a marker continues the innermost count it is next in, opens
    a new list when it is a first one, and otherwise the count is lost and
    only the numbered clause is kept."""

    shown = f"({marker.strip('(). ')})"
    level = _level(marker)
    readings = [(level, _value(marker, level))]

    # "(i)", "(v)", "(c)" can be a letter or a roman number.
    if level == "roman" and len(marker.strip("(). \t")) == 1:
        readings.append(("letter", _value(marker, "letter")))

    for depth in range(len(path) - 1, -1, -1):

        for reading, value in readings:

            if path[depth][0] == reading and path[depth][1] + 1 == value:
                return path[:depth] + [(reading, value, shown)]

    for reading, value in readings:

        if value == 1:
            return path + [(reading, value, shown)]

    return [step for step in path[:1] if step[0] == "dotted"] + [("lost", 0, "")]


class ClauseSplitter:

    def __init__(self, target: int = 1100, limit: int = 1500, least: int = 250):

        self.target = target
        self.limit = limit
        self.least = least

    # ------------------------------------------------------------- units

    def units(self, text: str) -> list[Unit]:

        cuts: dict[int, Unit] = {0: Unit(0, 0, 3)}
        path: list[tuple[str, int, str]] = []

        for match in MARKER_RE.finditer(text):

            if not self._opens_line(text, match):
                continue

            markers = [m for m in (match.group(1), (match.group(2) or "").strip()) if m]

            for marker in markers:

                if _level(marker) == "dotted":
                    path = [("dotted", 0, marker.rstrip("."))]
                else:
                    path = _place(path, marker)

            top = 3 if DOTTED_RE.match(match.group(1)) else 2
            cuts[match.start()] = Unit(match.start(), match.start(), top, tuple(shown for _, _, shown in path), len(markers))

        ordered = sorted(cuts.values(), key=lambda u: u.start)
        units: list[Unit] = []

        for i, unit in enumerate(ordered):
            unit.end = ordered[i + 1].start if i + 1 < len(ordered) else len(text)
            units.extend(self._sentences(text, unit))

        return [u for u in units if u.end > u.start]

    @staticmethod
    def _opens_line(text: str, match) -> bool:
        """Not a marker when the line above runs on into it: "as defined in
        clause\\n4.3. The student" or "maximum of\\n(5) days"."""

        above = text[: match.start()].rstrip("\n").rsplit("\n", 1)[-1].rstrip() if match.start() else ""

        if not above or text[: match.start()].endswith("\n\n"):
            return True

        return not re.search(
            r"\b(clause|clauses|sub-clause|section|statute|ordinance|rule|para|paragraph|item|no|of|under|in|to|and|or|at|than)\.?$",
            above, re.IGNORECASE,
        ) or bool(re.search(r"[;:.]$", above)) or len(above) < 45 and not re.search(r"\b(clause|section)$", above, re.I)

    def _sentences(self, text: str, unit: Unit) -> list[Unit]:
        """The unit whole, or cut at sentence ends when it is long."""

        if unit.end - unit.start <= self.target:
            return [unit]

        body = text[unit.start:unit.end]
        points = [(0, unit.rank)]

        for match in SENTENCE_END_RE.finditer(body):

            if match.group(0)[0] == "." and SHORT_FORM_RE.search(body[: match.start() + 1][-12:]):
                continue

            after = match.end() + len(body[match.end():]) - len(body[match.end():].lstrip())
            points.append((after, 1))

        for match in re.finditer(r"\n\s*\n", body):
            points.append((match.end(), 1))

        points = sorted({p: r for p, r in reversed(points)}.items())
        pieces = []

        for i, (start, rank) in enumerate(points):

            end = points[i + 1][0] if i + 1 < len(points) else len(body)

            # A sentence or a table with no full stops: cut at line ends,
            # then at spaces.
            while end - start > self.limit:
                window = body[start:start + self.target]
                at = window.rfind("\n")
                at = at if at > self.target // 2 else window.rfind(" ")
                at = at + 1 if at > 0 else self.target
                pieces.append(Unit(unit.start + start, unit.start + start + at, rank, unit.path))
                start, rank = start + at, 0

            pieces.append(Unit(unit.start + start, unit.start + end, rank, unit.path))

        pieces[0].own = unit.own

        return pieces

    # ----------------------------------------------------------- packing

    def split(self, text: str) -> list[tuple[int, int, str]]:
        """(start, end, where): slices that cover the whole text in order.
        where is the clause a slice starts inside ("11.3 (v)"), or ""."""

        units = self.units(text)
        groups: list[list[Unit]] = []
        current: list[Unit] = []

        def size(items):
            return items[-1].end - items[0].start if items else 0

        for unit in units:

            if current and size(current) + (unit.end - unit.start) > self.limit:
                current, moved = self._best_cut(text, current)
                groups.append(current)
                current = moved

            elif current and size(current) >= self.target and unit.rank >= 2 and not self._lead_in(text, current):
                groups.append(current)
                current = []

            current.append(unit)

        if current:
            # A short tail joins the passage before it.
            if groups and size(current) < self.least and size(groups[-1]) + size(current) <= self.limit + self.least:
                groups[-1].extend(current)
            else:
                groups.append(current)

        return [
            (group[0].start, group[-1].end, self._where(group[0]))
            for group in groups
        ]

    def _best_cut(self, text: str, units: list[Unit]) -> tuple[list[Unit], list[Unit]]:
        """End the passage at its best break in the second half: before a
        numbered clause rather than before a sentence, and never right
        after a lead-in ("the following:")."""

        full = units[-1].end - units[0].start
        best, score = len(units), (0 if self._lead_in(text, units) else 1.5)

        for i in range(1, len(units)):

            kept = units[i].start - units[0].start

            if kept < max(self.least, full * 0.45) or self._lead_in(text, units[:i]):
                continue

            value = units[i].rank + 0.8 * kept / full

            if value > score and (units[i].rank >= 2 or score == 0):
                best, score = i, value

        return units[:best], units[best:]

    @staticmethod
    def _lead_in(text: str, units: list[Unit]) -> bool:

        return bool(LEAD_IN_RE.search(text[max(units[-1].end - 40, units[0].start): units[-1].end]))

    @staticmethod
    def _where(unit: Unit) -> str:
        """The clause the slice starts in, two steps deep at most: deeper
        than that, plain paragraphs after a list can no longer be told
        from the list. A slice that opens with its own number needs only
        what stands above it."""

        path = unit.path[: len(unit.path) - unit.own]
        steps = []

        for step in path[:2]:

            if not step:
                break

            steps.append(step)

        # "(iii)" right under "(ii)" may be the next of the outer list or
        # the next of a list inside it; say only what is certain.
        own = unit.path[len(path)] if unit.own and len(path) < len(unit.path) else ""

        if own and len(steps) > 1 and _level(own) == _level(steps[-1]):
            steps.pop()

        return " ".join(steps)

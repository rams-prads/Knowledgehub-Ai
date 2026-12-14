"""Reading scanned pages (OCR).

A scanned PDF page is a picture with no text layer. Each such page is read
by two independent readers:

- Gemini vision (the main reader): reads layout, tables, superscripts and
  Hindi far better than classic OCR, and writes tables as Markdown so a
  row stays together ("Existing clause | Approved amendment").
- Tesseract (built into PyMuPDF; only its language files ship with the
  app): runs on the server, free and unlimited. It is the cross-check for
  Gemini and the fallback when Gemini is out of free quota.

Vision models can misread in a different way from classic OCR: instead of
garbling a word they may smooth over it, skip a row, or loop. So every
Gemini page is compared with Tesseract's reading of the same page. When the
two agree, Gemini's text is kept. When they disagree, Gemini reads the page
again; if they still disagree, the safer text is kept and the page is
flagged in the document's warnings so its quotes can be checked.
"""

from __future__ import annotations

import logging
import os
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

TESSDATA_DIR = Path(__file__).resolve().parent.parent / "ocr" / "tessdata"

ENGINE_GEMINI = "gemini"
ENGINE_TESSERACT = "tesseract"

OCR_PROMPT = """You are an OCR engine. Transcribe this scanned page of an official university document exactly as printed.

Rules:
- Copy every printed word, number, date, reference number and punctuation mark exactly. Do not correct spelling, grammar or typos, do not expand abbreviations, do not summarise, and do not add anything that is not on the page.
- Keep the reading order of the page: header line, then the body from top to bottom. Text in two columns side by side (a label on the left, its text on the right) goes on one line: left text, then the right text.
- Keep numbered and lettered items (1., 2., (a), (i), 5(m)) and clause numbers exactly as printed, each item on its own line.
- Write every table as a Markdown table with a header row. Keep each table row as one Markdown row, join the lines inside a cell with spaces, and keep empty cells empty.
- Write superscripts inline as plain text: 90th, 61st.
- Headings stay plain text on their own line. Do not use bold, italics or # headings.
- Handwritten text: write it as [handwritten: text] when you can read it, and [handwritten] when you cannot. A signature is [signature]. A stamp or seal: transcribe its printed words, if any.
- Pictures and logos: transcribe only the words printed in them.
- Hindi or other scripts: transcribe in the original script.
- If the page is blank, answer with nothing.

Answer with the transcription only, without code fences or comments."""

WORD_RE = re.compile(r"[0-9a-z]+(?:[.,/-][0-9a-z]+)*")
DIGITS_RE = re.compile(r"\d")
DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
REPEATED_LINE_LIMIT = 6


class OcrUnavailableError(RuntimeError):
    pass


class OcrDeclinedError(OcrUnavailableError):
    """Gemini answered but would not write the page out (for example
    RECITATION: the page matches text it has seen published)."""


@dataclass
class PageReading:
    text: str
    engine: str
    model: str | None = None
    # Share of the two readers' words that match (None when not compared).
    agreement: float | None = None
    # Set when the page needs a human look (shown in the document warnings).
    note: str | None = None
    # Seconds spent on the page.
    seconds: float = 0.0
    details: dict = field(default_factory=dict)


# ------------------------------------------------------------------ helpers


def normalise_for_compare(text: str) -> str:

    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[‐-―−]", "-", text)
    # Markdown table rules and cell bars are layout, not words.
    text = re.sub(r"^\s*\|?\s*:?-{2,}.*$", " ", text, flags=re.M)
    text = text.replace("|", " ")
    text = re.sub(r"\[(?:handwritten|signature)[^\]]*\]", " ", text)
    # Words broken across lines with a hyphen.
    text = re.sub(r"-[ \t]*\n\s*", "-", text)
    return text


def words_of(text: str) -> list[str]:

    return WORD_RE.findall(normalise_for_compare(text))


def _close(a: str, b: str) -> bool:
    """Same word allowing one wrong character in five (OCR slips)."""

    if a == b:
        return True

    if abs(len(a) - len(b)) > max(1, len(a) // 5):
        return False

    return _edit_distance(a, b) <= max(1, len(a) // 5)


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance (words are short, so the plain table is fine)."""

    previous = list(range(len(b) + 1))

    for i, ca in enumerate(a, start=1):
        current = [i]

        for j, cb in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))

        previous = current

    return previous[-1]


def _coverage(source: list[str], target: list[str]) -> float:
    """Share of the meaningful words of source found in target (allowing
    small OCR slips). Short words carry little signal and are skipped."""

    wanted = [w for w in source if len(w) >= 4 or DIGITS_RE.search(w)]

    if not wanted:
        return 1.0

    pool = Counter(target)
    by_length: dict[int, list[str]] = {}

    for word in pool:
        by_length.setdefault(len(word), []).append(word)

    found = 0

    for word in wanted:

        if pool.get(word, 0) > 0:
            pool[word] -= 1
            found += 1
            continue

        candidates = (
            candidate
            for length in range(len(word) - 2, len(word) + 3)
            for candidate in by_length.get(length, [])
            if pool[candidate] > 0
        )

        for candidate in candidates:
            if _close(word, candidate):
                pool[candidate] -= 1
                found += 1
                break

    return found / len(wanted)


def compare_readings(gemini_text: str, tesseract_text: str) -> dict:
    """How well two readings of one page agree.

    recall: share of Tesseract's words that Gemini also has (low means
            Gemini skipped something).
    precision: share of Gemini's words that Tesseract also has (low means
            Gemini wrote something that is not on the page).
    numbers_only_in_gemini: numbers Gemini read that Tesseract did not see
            in any close form (worth a look; numbers matter most in rules).
    """

    gemini_words = words_of(gemini_text)
    tesseract_words = words_of(tesseract_text)

    recall = _coverage(tesseract_words, gemini_words)
    precision = _coverage(gemini_words, tesseract_words)

    tesseract_numbers = {w for w in tesseract_words if DIGITS_RE.search(w)}
    odd_numbers = [
        w for w in dict.fromkeys(gemini_words)
        if sum(c.isdigit() for c in w) >= 3
        and w not in tesseract_numbers
        and not any(w in t or t in w for t in tesseract_numbers if len(t) >= 3)
    ]

    return {
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "agreement": round(min(recall, precision), 4),
        "numbers_only_in_gemini": odd_numbers[:20],
        "gemini_words": len(gemini_words),
        "tesseract_words": len(tesseract_words),
    }


def looks_degenerate(text: str) -> bool:
    """A vision model stuck in a loop repeats the same line over and over."""

    lines = [line.strip() for line in text.splitlines() if len(line.strip()) > 8]

    if not lines:
        return False

    most = Counter(lines).most_common(1)[0][1]
    return most > REPEATED_LINE_LIMIT


def strip_fences(text: str) -> str:

    text = text.strip()

    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)

    return text.strip()


def mostly_devanagari(text: str) -> bool:

    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if DEVANAGARI_RE.match(c)) / len(letters) > 0.3


# ------------------------------------------------------------------ service



RETRY_DELAY_RE = re.compile(r"retry(?:Delay|\s+in)['\"]?\s*[:=]?\s*['\"]?(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def rate_limit_wait(error: Exception, attempt: int) -> float:
    """Seconds to wait after a per-minute rate limit: the delay Gemini
    gives when it gives one, else 15, 30, 45 s; never over 45 s."""

    match = RETRY_DELAY_RE.search(str(error))
    if match:
        return min(45.0, float(match.group(1)) + 1.0)
    return min(45.0, 15.0 * (attempt + 1))


class OcrService:
    """Reads scanned PDF pages. Thread-safe for the Gemini calls; Tesseract
    runs on the calling thread (MuPDF pages are not shared across threads)."""

    def __init__(self, gemini_client=None):

        self._client = gemini_client

    # ------------------------------------------------------------- config

    @staticmethod
    def mode() -> str:

        return (settings.OCR_MODE or "auto").strip().lower()

    @classmethod
    def enabled(cls) -> bool:

        return cls.mode() != "off"

    @classmethod
    def gemini_enabled(cls) -> bool:

        return cls.mode() in {"auto", "gemini"} and bool(settings.GEMINI_API_KEY)

    @staticmethod
    def gemini_models() -> list[str]:

        return [m.strip() for m in settings.OCR_GEMINI_MODELS.split(",") if m.strip()]

    @staticmethod
    def backup_gemini_models() -> list[str]:
        """Models tried only when the usual ones decline a page."""

        return [m.strip() for m in settings.OCR_BACKUP_GEMINI_MODELS.split(",") if m.strip()]

    @property
    def client(self):

        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=settings.GEMINI_API_KEY,
                http_options=types.HttpOptions(timeout=settings.OCR_TIMEOUT_SECONDS * 1000),
            )

        return self._client

    # ---------------------------------------------------------- Tesseract

    @classmethod
    def tessdata_dir(cls) -> str:

        configured = settings.OCR_TESSDATA_DIR or os.environ.get("TESSDATA_PREFIX") or ""

        if configured and Path(configured, "eng.traineddata").is_file():
            return configured

        return str(TESSDATA_DIR)

    def read_with_tesseract(self, page) -> str:
        """Tesseract through PyMuPDF (MuPDF has Tesseract built in; it only
        needs the language files, which ship in app/ocr/tessdata)."""

        tessdata = self.tessdata_dir()

        textpage = page.get_textpage_ocr(
            language=settings.OCR_LANGUAGE,
            dpi=settings.OCR_DPI,
            full=True,
            tessdata=tessdata,
        )
        return page.get_text(textpage=textpage)

    # -------------------------------------------------------------- Gemini

    @staticmethod
    def page_image(page) -> bytes:
        """The page as a grayscale PNG for the vision model."""

        import fitz

        pixmap = page.get_pixmap(dpi=settings.OCR_IMAGE_DPI, colorspace=fitz.csGRAY)
        return pixmap.tobytes("png")

    def read_with_gemini(self, image: bytes, model: str) -> str:
        """One page through one Gemini model. Raises on any failure."""

        from google.genai import types

        options = dict(
            temperature=0,
            max_output_tokens=settings.OCR_MAX_OUTPUT_TOKENS,
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
        )

        thinking = (settings.OCR_THINKING_LEVEL or "").strip().upper()

        if thinking:
            options["thinking_config"] = types.ThinkingConfig(thinking_level=thinking)

        contents = [
            types.Part.from_bytes(data=image, mime_type="image/png"),
            types.Part(text=OCR_PROMPT),
        ]

        try:
            response = self.client.models.generate_content(
                model=model, contents=contents, config=types.GenerateContentConfig(**options)
            )

        except Exception as error:
            # Some models take no thinking level: ask again without one.
            if "thinking" in str(error).lower() and "thinking_config" in options:
                options.pop("thinking_config")
                response = self.client.models.generate_content(
                    model=model, contents=contents, config=types.GenerateContentConfig(**options)
                )
            else:
                raise

        candidate = (response.candidates or [None])[0]
        reason = str(getattr(candidate, "finish_reason", "") or "")

        if "MAX_TOKENS" in reason:
            raise OcrUnavailableError(f"{model} ran out of room on this page")

        if reason and not any(ok in reason for ok in ("STOP", "UNSPECIFIED")):
            raise OcrDeclinedError(f"{model} stopped reading: {reason}")

        return strip_fences(response.text or "")

    def _gemini_with_retries(self, image: bytes, models: list[str]) -> tuple[str, str]:
        """Text and model name, trying each model in turn with backoff on
        rate limits. Raises OcrUnavailableError when every model failed."""

        from google.genai import errors

        last_error: Exception | None = None

        for model in models:

            for attempt in range(settings.OCR_RETRIES + 1):

                try:
                    return self.read_with_gemini(image, model), model

                except OcrUnavailableError as error:
                    last_error = error
                    break

                except errors.APIError as error:
                    last_error = error
                    out_of_quota = error.code == 429 and "quota" in str(error).lower() and "day" in str(error).lower()

                    if error.code in {400, 401, 403, 404} or out_of_quota:
                        break

                    if error.code == 429 and attempt < settings.OCR_RETRIES:
                        # Per-minute limit: wait as long as Gemini asks
                        # (or most of a minute), then try again.
                        time.sleep(rate_limit_wait(error, attempt))
                        continue

                    if error.code in {500, 502, 503, 504} and attempt < settings.OCR_RETRIES:
                        time.sleep(min(20, 3 * (2 ** attempt)))
                        continue

                    break

                except Exception as error:  # network trouble
                    last_error = error

                    if attempt < settings.OCR_RETRIES:
                        time.sleep(2 * (attempt + 1))
                        continue

                    break

            logger.warning("OCR with %s failed: %s", model, last_error)

        if isinstance(last_error, OcrDeclinedError):
            raise OcrDeclinedError(f"Gemini would not write this page out: {last_error}")

        raise OcrUnavailableError(f"Gemini could not read the page: {last_error}")

    # ------------------------------------------------------------ the page

    def read_page(self, page, image: bytes | None = None, tesseract_text: str | None = None) -> PageReading:
        """Read one scanned page: Tesseract, then Gemini cross-checked
        against it. Never raises for a Gemini problem; Tesseract's text is
        the fallback."""

        started = time.monotonic()

        if tesseract_text is None:
            tesseract_text = self.read_with_tesseract(page) if self.mode() != "gemini" else ""

        if not self.gemini_enabled():
            return PageReading(
                text=tesseract_text,
                engine=ENGINE_TESSERACT,
                seconds=time.monotonic() - started,
            )

        if image is None:
            image = self.page_image(page)

        return self.read_image(image, tesseract_text, started=started)

    def read_image(self, image: bytes, tesseract_text: str, started: float | None = None) -> PageReading:
        """The Gemini half of read_page: safe to run on a worker thread."""

        started = started if started is not None else time.monotonic()
        models = self.gemini_models()
        readings = []  # (text, model, comparison)

        for attempt in range(1 + settings.OCR_REREADS):

            try:
                text, model = self._gemini_with_retries(image, models)

            except OcrDeclinedError as error:

                # The usual model declined this page; a backup model
                # (kept for this case only, as its free limit is small)
                # may still read it.
                backup = [m for m in self.backup_gemini_models() if m not in models]
                try:
                    if not backup:
                        raise error
                    text, model = self._gemini_with_retries(image, backup)
                except OcrUnavailableError as backup_error:
                    if readings:
                        break
                    return PageReading(
                        text=tesseract_text,
                        engine=ENGINE_TESSERACT,
                        note="read by the backup OCR because Gemini would not copy this page out; check quotes from it",
                        seconds=time.monotonic() - started,
                        details={"gemini_error": str(error)[:300], "backup_error": str(backup_error)[:300]},
                    )

            except OcrUnavailableError as error:

                if readings:
                    break

                return PageReading(
                    text=tesseract_text,
                    engine=ENGINE_TESSERACT,
                    note="read by the backup OCR because Gemini was unavailable; check quotes from it",
                    seconds=time.monotonic() - started,
                    details={"gemini_error": str(error)[:300]},
                )

            comparison = self._compare(text, tesseract_text)
            comparison["degenerate"] = looks_degenerate(text)
            readings.append((text, model, comparison))

            agreement = comparison["agreement"]

            if not comparison["degenerate"] and (agreement is None or agreement >= settings.OCR_MIN_AGREEMENT):
                return PageReading(
                    text=text,
                    engine=ENGINE_GEMINI,
                    model=model,
                    agreement=agreement,
                    seconds=time.monotonic() - started,
                    details={"attempts": [r[2] for r in readings]},
                )

            # Disagreement: read again, with the next model first if any.
            if len(models) > 1:
                models = models[1:] + models[:1]

        return self._pick_after_disagreement(readings, tesseract_text, started)

    def _compare(self, gemini_text: str, tesseract_text: str) -> dict:

        # Tesseract is set up for English; on a Hindi page, or when it read
        # almost nothing, there is nothing to compare against.
        if mostly_devanagari(gemini_text) or len(words_of(tesseract_text)) < 15:
            return {"agreement": None, "recall": None, "precision": None, "numbers_only_in_gemini": []}

        return compare_readings(gemini_text, tesseract_text)

    def _pick_after_disagreement(self, readings, tesseract_text, started) -> PageReading:
        """Every Gemini reading disagreed with Tesseract. Keep Gemini's best
        reading unless it looks broken (a loop, or a large part of the page
        missing); then Tesseract's reading is the safer text."""

        usable = [r for r in readings if not r[2]["degenerate"]]
        details = {"attempts": [r[2] for r in readings]}

        if usable:
            text, model, comparison = max(usable, key=lambda r: r[2]["agreement"] or 0)

            if (comparison["recall"] or 0) >= settings.OCR_MIN_RECALL:
                return PageReading(
                    text=text,
                    engine=ENGINE_GEMINI,
                    model=model,
                    agreement=comparison["agreement"],
                    note="the two OCR readers disagree on parts of this page; check quotes from it",
                    seconds=time.monotonic() - started,
                    details=details,
                )

        return PageReading(
            text=tesseract_text,
            engine=ENGINE_TESSERACT,
            agreement=max((r[2]["agreement"] or 0) for r in readings) if readings else None,
            note="Gemini's reading looked incomplete, so the backup OCR's reading is used; check quotes from it",
            seconds=time.monotonic() - started,
            details=details,
        )

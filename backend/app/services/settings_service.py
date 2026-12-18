"""Settings an administrator can change from the app, without a redeploy.

The server reads its settings from the environment at start-up. A handful
of them are safe to change while it runs (how many passages are read, the
order the answer models are tried in, OCR on or off, ...). Those are listed
in FIELDS. A change is saved in the app_settings table and laid over the
environment value on every copy of the server: each copy re-reads the
table at most every REFRESH_SECONDS, so a change reaches all of them within
that time. Keys, passwords and model names are never in FIELDS.

The table is made with CREATE TABLE IF NOT EXISTS rather than a migration:
the test copy and the live site share one database, and a migration run by
the test copy would move the database ahead of the live site's code.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.app_setting import AppSetting

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 20

ANSWER_ORDERS = [
    ("gemini,groq,lite", "Gemini, then Groq, then Gemini Lite"),
    ("groq,gemini,lite", "Groq, then Gemini, then Gemini Lite"),
    ("gemini,lite,groq", "Gemini, then Gemini Lite, then Groq"),
    ("lite,groq,gemini", "Gemini Lite, then Groq, then Gemini"),
]

FIELDS: list[dict[str, Any]] = [
    # ------------------------------------------------------------ answers
    {
        "key": "ANSWER_CHAIN", "group": "answers", "type": "choice",
        "label": "Answer models",
        "help": "The order the AI models are tried in. The next one answers when one is busy or out of its free daily limit.",
        "choices": [{"value": v, "label": l} for v, l in ANSWER_ORDERS],
    },
    {
        "key": "GEMINI_THINKING_LEVEL", "group": "answers", "type": "choice",
        "label": "Gemini thinking",
        "help": "How long Gemini thinks before it writes. Less thinking answers sooner; more can help on hard disputes.",
        "choices": [
            {"value": "", "label": "Model default"},
            {"value": "low", "label": "Low (faster)"},
            {"value": "medium", "label": "Medium"},
            {"value": "high", "label": "High (slower)"},
        ],
    },
    {
        "key": "HISTORY_MESSAGES", "group": "answers", "type": "int", "min": 0, "max": 20, "step": 1,
        "label": "Conversation memory",
        "help": "Earlier messages sent with each question, so follow-ups such as \"and for PhD students?\" make sense. 0 treats every question on its own.",
        "unit": "messages",
    },
    # ------------------------------------------------------------- search
    {
        "key": "TOP_K", "group": "search", "type": "int", "min": 3, "max": 12, "step": 1,
        "label": "Provisions read per answer",
        "help": "How many passages the model reads for a normal question. More covers more ground but answers more slowly.",
        "unit": "passages",
    },
    {
        "key": "DISPUTE_TOP_K", "group": "search", "type": "int", "min": 6, "max": 20, "step": 1,
        "label": "Provisions read in dispute mode",
        "help": "Dispute mode weighs both sides, so it reads more passages.",
        "unit": "passages",
    },
    {
        "key": "RERANKER_ENABLED", "group": "search", "type": "bool",
        "label": "Re-rank search results",
        "help": "A second model reads each candidate passage with the question and puts the best first. Slower to start, much more accurate.",
    },
    {
        "key": "RERANK_MIN_SCORE", "group": "search", "type": "float", "min": 0.0, "max": 0.3, "step": 0.01,
        "label": "\"Not in the documents\" threshold",
        "help": "When the best passage scores below this, the app says the rule books don't cover the question instead of asking the AI. Raise it for stricter answers. Applies only with re-ranking on.",
    },
    {
        "key": "QUERY_REWRITE_ENABLED", "group": "search", "type": "bool",
        "label": "Rewrite questions before searching",
        "help": "Turns follow-ups into full questions and adds phrasings in the rule books' own words.",
    },
    {
        "key": "MULTI_QUERY_COUNT", "group": "search", "type": "int", "min": 1, "max": 4, "step": 1,
        "label": "Search phrasings",
        "help": "How many wordings of each question are searched. Needs question rewriting on.",
        "unit": "phrasings",
    },
    {
        "key": "NEIGHBOR_CHUNKS", "group": "search", "type": "int", "min": 0, "max": 2, "step": 1,
        "label": "Surrounding text",
        "help": "Passages added on each side of a match, so a clause is read with what comes just before and after it.",
        "unit": "each side",
    },
    # ---------------------------------------------------------- documents
    {
        "key": "OCR_MODE", "group": "documents", "type": "choice",
        "label": "Reading scanned pages",
        "help": "How pages that are pictures (scans with no text) are read when a document is indexed.",
        "choices": [
            {"value": "auto", "label": "Gemini, checked by Tesseract"},
            {"value": "gemini", "label": "Gemini only"},
            {"value": "tesseract", "label": "Tesseract only (offline)"},
            {"value": "off", "label": "Skip scanned pages"},
        ],
    },
    {
        "key": "MAX_UPLOAD_MB", "group": "documents", "type": "int", "min": 5, "max": 100, "step": 5,
        "label": "Largest upload",
        "help": "The biggest file the library accepts.",
        "unit": "MB",
    },
    # ----------------------------------------------------------- accounts
    {
        "key": "SESSION_HOURS", "group": "accounts", "type": "int", "min": 1, "max": 168, "step": 1,
        "label": "Stay signed in for",
        "help": "How long a sign-in lasts without use. Using the app renews it.",
        "unit": "hours",
    },
]

BY_KEY = {field["key"]: field for field in FIELDS}

# The environment's values, kept so a reset can put them back.
DEFAULTS: dict[str, Any] = {key: getattr(settings, key) for key in BY_KEY}


class SettingsError(ValueError):
    pass


def _clean(key: str, value: Any) -> Any:
    """Check one value against its field; raise SettingsError if it doesn't fit."""

    field = BY_KEY.get(key)

    if field is None:
        raise SettingsError(f"Unknown setting: {key}")

    kind = field["type"]
    label = field["label"]

    if kind == "bool":
        if not isinstance(value, bool):
            raise SettingsError(f"{label} must be on or off.")
        return value

    if kind == "choice":
        allowed = [choice["value"] for choice in field["choices"]]
        if value not in allowed:
            raise SettingsError(f"{label} must be one of the listed options.")
        return value

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"{label} must be a number.")

    if kind == "int":
        if float(value) != int(value):
            raise SettingsError(f"{label} must be a whole number.")
        value = int(value)
    else:
        value = round(float(value), 4)

    if not field["min"] <= value <= field["max"]:
        raise SettingsError(f"{label} must be between {field['min']} and {field['max']}.")

    return value


class SettingsService:

    _lock = threading.Lock()
    _loaded_at = 0.0
    _table_ready = False
    # Saved values currently laid over the environment, with who and when.
    _saved: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------- table

    def _ensure_table(self, db: Session) -> None:

        if SettingsService._table_ready:
            return

        AppSetting.__table__.create(bind=db.get_bind(), checkfirst=True)
        SettingsService._table_ready = True

    # ------------------------------------------------------------ apply

    @staticmethod
    def _apply(saved: dict[str, Any]) -> None:

        for key, default in DEFAULTS.items():
            value = saved.get(key, default)

            try:
                value = _clean(key, value) if key in saved else default
            except SettingsError:
                logger.warning("Ignoring a saved value for %s that no longer fits", key)
                value = default

            setattr(settings, key, value)

    def refresh(self, db: Session, force: bool = False) -> None:
        """Lay the saved settings over the environment, at most every
        REFRESH_SECONDS. A database hiccup keeps the last values."""

        now = time.monotonic()

        if not force and now - SettingsService._loaded_at < REFRESH_SECONDS:
            return

        with SettingsService._lock:

            if not force and time.monotonic() - SettingsService._loaded_at < REFRESH_SECONDS:
                return

            try:
                self._ensure_table(db)
                rows = db.query(AppSetting).all()
            except Exception:
                db.rollback()
                logger.exception("Could not read saved settings; keeping the current ones")
                SettingsService._loaded_at = time.monotonic()
                return

            SettingsService._saved = {
                row.key: {
                    "value": row.value,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                    "updated_by": row.updated_by,
                }
                for row in rows
                if row.key in BY_KEY
            }
            self._apply({key: item["value"] for key, item in SettingsService._saved.items()})
            SettingsService._loaded_at = time.monotonic()

    # ------------------------------------------------------------- read

    def describe(self) -> list[dict[str, Any]]:

        out = []

        for field in FIELDS:
            key = field["key"]
            saved = SettingsService._saved.get(key)
            out.append({
                **field,
                "value": getattr(settings, key),
                "default": DEFAULTS[key],
                "changed": saved is not None,
                "updated_at": saved["updated_at"] if saved else None,
                "updated_by": saved["updated_by"] if saved else None,
            })

        return out

    # ------------------------------------------------------------ write

    def save(self, db: Session, values: dict[str, Any], who: str | None) -> list[dict[str, Any]]:
        """Save the given values. A value equal to the environment's is
        stored as "not changed". All values are checked before any is saved."""

        cleaned = {key: _clean(key, value) for key, value in values.items()}

        if cleaned.get("TOP_K", settings.TOP_K) > settings.MAX_TOP_K:
            raise SettingsError(f"Provisions read per answer can be at most {settings.MAX_TOP_K}.")

        self._ensure_table(db)

        for key, value in cleaned.items():
            row = db.get(AppSetting, key)

            if value == DEFAULTS[key]:
                if row is not None:
                    db.delete(row)
                continue

            if row is None:
                row = AppSetting(key=key)
                db.add(row)

            row.value = value
            row.updated_at = datetime.utcnow()
            row.updated_by = who

        db.commit()
        self.refresh(db, force=True)

        return self.describe()

    def reset(self, db: Session, keys: list[str] | None = None) -> list[dict[str, Any]]:
        """Put the given settings (or all of them) back to the environment's values."""

        self._ensure_table(db)
        query = db.query(AppSetting)

        if keys:
            query = query.filter(AppSetting.key.in_(keys))

        query.delete(synchronize_session=False)
        db.commit()
        self.refresh(db, force=True)

        return self.describe()


def refresh_saved_settings() -> None:
    """Refresh from a short-lived session of its own, only when due."""

    if time.monotonic() - SettingsService._loaded_at < REFRESH_SECONDS:
        return

    from app.database.database import SessionLocal

    db = SessionLocal()

    try:
        SettingsService().refresh(db)
    finally:
        db.close()

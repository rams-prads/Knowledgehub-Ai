"""The admin Settings page's store, against a throwaway SQLite database."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.services import settings_service as module
from app.services.settings_service import DEFAULTS, SettingsError, SettingsService


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    session = sessionmaker(bind=engine)()
    SettingsService._table_ready = False
    SettingsService._loaded_at = 0.0
    SettingsService._saved = {}
    yield session
    session.close()
    SettingsService._apply({})
    SettingsService._table_ready = False
    SettingsService._loaded_at = 0.0
    SettingsService._saved = {}


def field(fields, key):
    return next(item for item in fields if item["key"] == key)


def test_save_applies_and_reset_restores(db):
    service = SettingsService()
    fields = service.save(db, {"TOP_K": 9, "RERANKER_ENABLED": False, "OCR_MODE": "tesseract"}, "admin")

    assert settings.TOP_K == 9
    assert settings.RERANKER_ENABLED is False
    assert settings.OCR_MODE == "tesseract"
    assert field(fields, "TOP_K")["changed"] is True
    assert field(fields, "TOP_K")["updated_by"] == "admin"
    assert field(fields, "TOP_K")["default"] == DEFAULTS["TOP_K"]

    fields = service.reset(db, ["TOP_K"])
    assert settings.TOP_K == DEFAULTS["TOP_K"]
    assert settings.OCR_MODE == "tesseract"
    assert field(fields, "TOP_K")["changed"] is False

    service.reset(db)
    assert settings.OCR_MODE == DEFAULTS["OCR_MODE"]
    assert settings.RERANKER_ENABLED == DEFAULTS["RERANKER_ENABLED"]


def test_saving_the_default_clears_the_change(db):
    service = SettingsService()
    service.save(db, {"HISTORY_MESSAGES": 3}, None)
    fields = service.save(db, {"HISTORY_MESSAGES": DEFAULTS["HISTORY_MESSAGES"]}, None)
    assert field(fields, "HISTORY_MESSAGES")["changed"] is False


@pytest.mark.parametrize(
    "values",
    [
        {"TOP_K": 99},
        {"TOP_K": 4.5},
        {"TOP_K": True},
        {"RERANKER_ENABLED": "yes"},
        {"OCR_MODE": "magic"},
        {"GEMINI_API_KEY": "x"},
        {"RERANK_MIN_SCORE": -1},
    ],
)
def test_bad_values_are_refused_and_nothing_is_saved(db, values):
    service = SettingsService()
    with pytest.raises(SettingsError):
        service.save(db, {"NEIGHBOR_CHUNKS": 2, **values}, None)
    assert settings.NEIGHBOR_CHUNKS == DEFAULTS["NEIGHBOR_CHUNKS"]


def test_other_copies_pick_up_a_change(db):
    SettingsService().save(db, {"DISPUTE_TOP_K": 15}, None)
    # Another server copy starts with nothing applied...
    SettingsService._apply({})
    SettingsService._loaded_at = 0.0
    assert settings.DISPUTE_TOP_K == DEFAULTS["DISPUTE_TOP_K"]
    # ...and reads the table on its next request.
    SettingsService().refresh(db)
    assert settings.DISPUTE_TOP_K == 15


def test_no_secret_is_offered():
    keys = {item["key"] for item in module.FIELDS}
    assert not any("KEY" in key or "PASSWORD" in key or "SECRET" in key for key in keys)

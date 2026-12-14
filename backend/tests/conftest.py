"""Shared test setup.

Unit tests need no database, no model download and no API key. Tests
marked ``db`` run against a real PostgreSQL + pgvector database named by
TEST_DATABASE_URL and are skipped when it is unset, e.g.

    TEST_DATABASE_URL=postgresql://kh:kh@localhost:5432/knowledgehub_test pytest
"""

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Settings are read at import time, so pin them before any app import.
# The test database wins over whatever .env holds, so a test run can never
# touch the real data.
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

os.environ.setdefault("GEMINI_API_KEY", "")

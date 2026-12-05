import os
import tempfile

import pytest

# Use a throwaway database so tests never touch data/catalogue.db.
os.environ["CATALOGUE_DB_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["CATALOGUE_FETCH_PICTURES"] = "0"  # no internet requests during tests

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c

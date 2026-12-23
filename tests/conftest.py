"""Test setup: every test run uses its own empty data folder and never touches the real keychain."""

import os
import shutil
import tempfile
from pathlib import Path

_DATA = Path(tempfile.mkdtemp(prefix="clipmaker-test-"))
os.environ["CLIPMAKER_DATA"] = str(_DATA)
os.environ["CLIPMAKER_NO_KEYRING"] = "1"
os.environ["CLIPMAKER_NO_BROWSER"] = "1"
os.environ.pop("ANTHROPIC_API_KEY", None)

import pytest  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return _DATA


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from backend.main import create_app

    app = create_app(port=None, extra_hosts=("testserver",))
    with TestClient(app) as c:
        yield c


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_DATA, ignore_errors=True)

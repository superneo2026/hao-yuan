from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_DATA = tempfile.mkdtemp(prefix="haoyuan-test-")
os.environ["HAOYUAN_DATA_DIR"] = _DATA
os.environ["HAOYUAN_CONFIG"] = os.path.join(_DATA, "config.json")
os.environ["HAOYUAN_AUTO_APPROVE"] = "0"
os.environ["HAOYUAN_AUTO_RESUME"] = "0"
os.environ["HAOYUAN_SUPERVISOR_INTERVAL"] = "3600"
os.environ["HAOYUAN_SUPERVISOR_AUTO_CANCEL_SEC"] = "0"
os.environ["HAOYUAN_FORCE_MOCK"] = "1"

# Connectors are shipped from the cloud catalog, not bundled with the engine.
# Stage the test fixtures into the temp "installed" directory so discovery,
# tool registration and connector API tests keep exercising real connectors.
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "connectors"
if _FIXTURES.is_dir():
    _installed = Path(_DATA) / "connectors" / "installed"
    _installed.mkdir(parents=True, exist_ok=True)
    for _dir in _FIXTURES.iterdir():
        if _dir.is_dir():
            shutil.copytree(_dir, _installed / _dir.name, dirs_exist_ok=True)

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture(scope="session")
def client():
    with TestClient(main.app) as test_client:
        yield test_client

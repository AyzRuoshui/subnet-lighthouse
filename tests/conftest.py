import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "examples"))

from mock_fleet import start_fleet  # noqa: E402


@pytest.fixture(scope="session")
def fleet():
    server = start_fleet()
    yield server
    server.stop()


@pytest.fixture()
def registry_file(fleet, tmp_path):
    import json

    path = tmp_path / "registry.json"
    path.write_text(json.dumps(fleet.registry), encoding="utf-8")
    return path

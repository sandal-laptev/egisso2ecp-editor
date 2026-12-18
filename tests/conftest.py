"""Общая изоляция тестов: dev-режим, аутентификация выключена, временные хранилища."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

# корень проекта на sys.path — чтобы работали `import app` и `from src import ...`
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["EGISSO2ECP_DEV"] = "1"
os.environ["EGISSO2ECP_AUTH"] = "off"
os.environ["EGISSO2ECP_SECRET"] = "test-secret-key-for-tests"


@pytest.fixture(autouse=True)
def _isolated_stores(monkeypatch):
    import app as webapp

    store_dir = Path(tempfile.mkdtemp(prefix="egisso2ecp-test-"))
    formations_dir = Path(tempfile.mkdtemp(prefix="egisso2ecp-formations-"))
    webapp.ECP_STORE = store_dir / "ecp_store.json"
    webapp.SCENARIOS_DIR = formations_dir
    webapp.FORMATION_REGISTRY = formations_dir / "index.json"
    monkeypatch.setenv("EGISSO2ECP_GLOBAL_STORE", str(store_dir / "global_store.json"))
    monkeypatch.setenv("EGISSO2ECP_HISTORY", str(store_dir / "history"))
    yield

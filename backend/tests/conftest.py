"""
Shared setup. pytest reads this file before the tests, and gives each test the
fixtures it names as arguments.
"""

import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from fakes import FakeClaude, FakeCollection, FakeEmbedder  # noqa: E402

CHUNKS = {
    "p501-0001": "Filing status. There are five filing statuses.",
    "p501-0002": "Head of household. You must be considered unmarried.",
    "p554-0001": "Enhanced deduction for seniors. The maximum amount is $6,000.",
}

# ask.py loads the model and the database as soon as it's imported, so the fakes must
# be in place first. The made-up key means a call that slipped past them couldn't be billed.
os.environ["ANTHROPIC_API_KEY"] = "not-a-real-key"
os.environ["ANTHROPIC_WORKSPACE_ID"] = "not-a-real-workspace"
collection = FakeCollection(CHUNKS, found_by_meaning=["p501-0001", "p501-0002"])
sys.modules["sentence_transformers"] = SimpleNamespace(SentenceTransformer=lambda name: FakeEmbedder())
sys.modules["chromadb"] = SimpleNamespace(
    PersistentClient=lambda path: SimpleNamespace(get_collection=lambda name: collection))


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """A new fake Claude, plugged into the app for one test, with a small keyword index."""
    import ask

    index = tmp_path / "keyword.sqlite"
    with sqlite3.connect(index) as db:      # same table as build_keyword_index() in ingest.py
        db.execute("CREATE VIRTUAL TABLE chunks USING fts5("
                   "id UNINDEXED, text, toc_path, tokenize='porter unicode61')")
        db.executemany("INSERT INTO chunks VALUES (?, ?, '')", CHUNKS.items())
    monkeypatch.setattr(ask, "KEYWORD_DB", str(index))

    fake = FakeClaude()
    monkeypatch.setattr(ask, "llm", fake)
    return fake


@pytest.fixture
def client(claude, monkeypatch):
    """The API, using the fake Claude and a rate limiter that starts empty."""
    import api
    from fastapi.testclient import TestClient
    from ratelimit import RateLimiter

    monkeypatch.setattr(api, "limiter", RateLimiter(api.RATE_LIMITS))
    return TestClient(api.app)

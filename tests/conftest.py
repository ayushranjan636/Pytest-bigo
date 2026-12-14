import sys

import pytest


@pytest.fixture(autouse=True)
def _no_stale_bytecode(monkeypatch):
    """Several tests rewrite a module (e.g. a fast impl, then a slow one) and
    re-run pytest in-process. Python's .pyc cache is keyed on mtime (1 s
    resolution) and file size, so a same-size rewrite within one second would
    silently re-run the old code. Never write bytecode during tests."""
    monkeypatch.setattr(sys, "dont_write_bytecode", True)

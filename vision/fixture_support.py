"""Resolve local-only regression data without importing or downloading it."""
import os
from pathlib import Path
import unittest


def require_fixture(name):
    path = Path(__file__).resolve().parent / "local-fixtures" / name
    if path.is_file():
        return path
    message = f"Private regression fixture unavailable: {name}"
    if os.environ.get("GUIDEVAULT_REQUIRE_LOCAL_FIXTURES") == "1":
        raise FileNotFoundError(message)
    raise unittest.SkipTest(message)

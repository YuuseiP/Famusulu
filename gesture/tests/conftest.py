import pytest


@pytest.fixture(autouse=True)
def isolate_temp(tmp_path, monkeypatch):
    """Never read or write the running game's state / command files in %TEMP% from a test."""
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setenv("TMP", str(tmp_path))

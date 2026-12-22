"""EDGE_URL y EDGE_SECRET van juntas: a medias, el buzón fallaría en silencio."""

import pytest

from config.settings.env import Env


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("EDGE_URL", "EDGE_SECRET", "SCHEDULE_MIN_MINUTES"):
        monkeypatch.delenv(name, raising=False)


def test_edge_settings_go_together(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Env().edge_url == ""  # type: ignore[call-arg]
    monkeypatch.setenv("EDGE_URL", "https://edge.test")
    with pytest.raises(ValueError, match="van juntas"):
        Env()  # type: ignore[call-arg]
    monkeypatch.setenv("EDGE_SECRET", "corto")
    with pytest.raises(ValueError, match="32 caracteres"):
        Env()  # type: ignore[call-arg]
    monkeypatch.setenv("EDGE_SECRET", "x" * 32)
    assert Env().edge_url == "https://edge.test"  # type: ignore[call-arg]

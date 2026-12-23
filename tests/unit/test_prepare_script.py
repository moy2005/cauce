"""La dirección de Neon que se copia para `infra/despliegue/preparar.py`."""

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "despliegue" / "preparar.py"
ADDRESS = "postgresql://dueno:clave@ep-uno.us-east-2.aws.neon.tech/neondb?sslmode=require"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("preparar", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.delenv("NEON_OWNER_URL", raising=False)
    monkeypatch.setattr(module.sys, "platform", "win32")
    return module


@pytest.mark.parametrize(
    "copied", [ADDRESS, f"  {ADDRESS}\r\n", f"psql '{ADDRESS}'", f'"{ADDRESS}"']
)
def test_finds_the_address_in_what_neon_copies(script: ModuleType, copied: str) -> None:
    assert script.find_address(copied) == (ADDRESS, "")


@pytest.mark.parametrize(
    ("copied", "hint"),
    [
        ("", "postgresql://"),
        ("\x16", "postgresql://"),
        ("uv run python infra/despliegue/preparar.py base", "postgresql://"),
        (ADDRESS.replace("ep-uno", "ep-uno-pooler"), "pooler"),
        (ADDRESS.replace("clave", "*****"), "asteriscos"),
    ],
)
def test_says_what_is_wrong(script: ModuleType, copied: str, hint: str) -> None:
    address, problem = script.find_address(copied)
    assert address == ""
    assert hint in problem


def test_ctrl_v_reads_the_clipboard_and_waits_until_it_is_there(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    copied: Iterator[str] = iter(["otra cosa", ADDRESS])
    monkeypatch.setattr(script.getpass, "getpass", lambda _prompt: "\x16")
    monkeypatch.setattr(script, "clipboard", lambda: next(copied))
    assert script.ask_address() == ADDRESS
    shown = capsys.readouterr().out
    assert "vuelve a presionar Enter" in shown
    assert "clave" not in shown

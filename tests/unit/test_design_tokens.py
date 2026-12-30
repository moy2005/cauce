"""El sistema de diseño cumple sus propias reglas (DESIGN.md, PLAN.md §9)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CSS = ROOT / "ui" / "static" / "css"
TEMPLATES = ROOT / "ui" / "templates"
TOKENS = CSS / "tokens.css"
TOKEN = re.compile(r"--color-([\w-]+):\s*(#[0-9A-Fa-f]{6})\s*;")
HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")
# El color de la barra del navegador móvil no admite variables CSS.
HEX_ALLOWED = re.compile(r'<meta name="theme-color" content="#[0-9A-Fa-f]{6}">')


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


PALETTE = dict(TOKEN.findall(TOKENS.read_text(encoding="utf-8")))


def test_contrast_formula_matches_wcag() -> None:
    assert round(contrast("#000000", "#FFFFFF"), 1) == 21.0


@pytest.mark.parametrize("ground", ["canvas", "surface", "panel"])
@pytest.mark.parametrize("text", ["ink", "ink-2", "accent", "ok", "run", "fail", "idle", "info"])
def test_text_colors_reach_aa(ground: str, text: str) -> None:
    assert contrast(PALETTE[text], PALETTE[ground]) >= 4.5


@pytest.mark.parametrize("state", ["ok", "run", "fail", "idle", "info"])
def test_state_text_reaches_aa_on_its_own_soft_background(state: str) -> None:
    assert contrast(PALETTE[state], PALETTE[f"{state}-soft"]) >= 4.5


@pytest.mark.parametrize("state", ["ok", "run", "fail", "idle", "info"])
def test_ink_reads_on_state_backgrounds(state: str) -> None:
    assert contrast(PALETTE["ink"], PALETTE[f"{state}-soft"]) >= 4.5


@pytest.mark.parametrize("ground", ["canvas", "surface", "panel"])
def test_control_borders_reach_3_to_1(ground: str) -> None:
    assert contrast(PALETTE["control"], PALETTE[ground]) >= 3


@pytest.mark.parametrize(
    ("text", "ground"),
    [
        ("on-accent", "accent"),
        ("on-accent", "accent-hover"),
        ("on-ink", "ink"),
        ("on-rail", "rail"),
        ("on-rail-2", "rail"),
        ("on-rail", "rail-hover"),
        ("on-rail-2", "rail-hover"),
        ("on-rail", "rail-current"),
        ("on-hero", "hero"),
        ("on-hero-2", "hero"),
        ("on-hero", "hero-control"),
        ("on-hero", "hero-control-hover"),
        ("hero", "on-hero-2"),
        ("ink-2", "hover"),
        ("accent", "accent-soft"),
    ],
)
def test_text_on_filled_backgrounds(text: str, ground: str) -> None:
    assert contrast(PALETTE[text], PALETTE[ground]) >= 4.5


def test_focus_ring_is_visible() -> None:
    for ground in ("canvas", "surface"):
        assert contrast(PALETTE["accent"], PALETTE[ground]) >= 3


def _pages() -> list[Path]:
    """Sin los correos: sus programas no entienden variables ni hojas de estilo."""
    return [p for p in TEMPLATES.rglob("*.html") if p.parent.name != "email"]


def _files() -> list[Path]:
    return [*CSS.glob("*.css"), *_pages()]


def test_mail_uses_the_same_palette() -> None:
    mails = [p.read_text(encoding="utf-8") for p in TEMPLATES.rglob("email/*.html")]
    assert mails
    assert set(HEX.findall("".join(mails))) <= set(PALETTE.values())


def test_colors_live_only_in_tokens() -> None:
    offenders = []
    for path in _files():
        if path == TOKENS:
            continue
        text = HEX_ALLOWED.sub("", path.read_text(encoding="utf-8"))
        offenders += [f"{path.relative_to(ROOT)}: {m}" for m in HEX.findall(text)]
    assert offenders == []


def test_templates_have_no_inline_styles_or_scripts() -> None:
    """Preparan la política CSP estricta de la fase 10: sin style=, on…= ni <script> en línea."""
    inline = re.compile(r"\sstyle=|\son[a-z]+=|<script(?![^>]*\ssrc=)|<style")
    offenders = [
        str(p.relative_to(ROOT)) for p in _pages() if inline.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_every_var_used_in_css_is_defined() -> None:
    defined = set(
        re.findall(
            r"(--[\w-]+)\s*:", "".join(p.read_text(encoding="utf-8") for p in CSS.glob("*.css"))
        )
    )
    used = set(
        re.findall(
            r"var\((--[\w-]+)", "".join(p.read_text(encoding="utf-8") for p in CSS.glob("*.css"))
        )
    )
    assert used - defined == set()

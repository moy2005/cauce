"""Los componentes de plantilla producen HTML accesible."""

from datetime import timedelta

import pytest
from django.template import Context, Template
from django_cotton.compiler_regex import CottonCompiler  # type: ignore[import-untyped]

from cauce.shared.templatetags.ui import STATUSES


def render(source: str, **context: object) -> str:
    """Compila las etiquetas <c-…> igual que el cargador de plantillas de cotton."""
    return Template(CottonCompiler().process(source)).render(Context(context))


def test_button_defaults_to_type_button() -> None:
    html = render('<c-button variant="primary" icon="plus">Nuevo</c-button>')
    assert 'type="button"' in html
    assert "btn btn--primary" in html
    assert "Nuevo" in html


def test_button_with_href_is_a_link() -> None:
    html = render('<c-button href="/flujos/">Flujos</c-button>')
    assert '<a href="/flujos/"' in html
    assert "<button" not in html


def test_icon_only_button_has_accessible_name() -> None:
    html = render('<c-button class="btn--icon" icon="settings" label="Configuración" />')
    assert 'aria-label="Configuración"' in html


def test_field_links_error_to_input() -> None:
    html = render('<c-field label="URL" name="url" required error="No permitida." />')
    assert 'aria-invalid="true"' in html
    assert 'aria-describedby="url-desc"' in html
    assert 'id="url-desc"' in html
    assert "No permitida." in html


def test_optional_field_says_so() -> None:
    assert "(opcional)" in render('<c-field label="Notas" name="notes" />')
    assert "(opcional)" not in render('<c-field label="Nombre" name="name" required />')


def test_select_marks_the_chosen_option() -> None:
    html = render(
        '<c-select label="Plugin" name="plugin" :options="options" value="b" required />',
        options=[("a", "Uno"), ("b", "Dos")],
    )
    assert '<option value="b" selected>Dos</option>' in html


@pytest.mark.parametrize("state", list(STATUSES))
def test_status_shows_icon_and_text_never_only_color(state: str) -> None:
    meta = STATUSES[state]
    html = render('<c-status :state="state" />', state=state)
    assert f"status--{meta.tone}" in html
    assert "<svg" in html
    assert meta.label in html


def test_unknown_status_does_not_break() -> None:
    assert "Desconocido" in render('<c-status state="otro" />')


def test_error_notice_is_announced() -> None:
    assert 'role="alert"' in render('<c-notice tone="err">Falló</c-notice>')
    assert 'role="status"' in render('<c-notice tone="ok">Listo</c-notice>')


def test_dialog_is_labelled_and_closable() -> None:
    html = render('<c-dialog id="d1" title="¿Seguro?">Texto</c-dialog>')
    assert 'aria-labelledby="d1-title"' in html
    assert 'commandfor="d1" command="close"' in html


def test_decorative_icons_are_hidden_from_screen_readers() -> None:
    assert 'aria-hidden="true"' in render('<c-icon name="check" />')
    assert 'aria-label="Listo"' in render('<c-icon name="check" label="Listo" />')


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (None, "—"),
        (0, "0 ms"),
        (420, "420 ms"),
        (1500, "1.5 s"),
        (12_400, "12 s"),
        (59_900, "1 min 0 s"),
        (timedelta(minutes=3, seconds=5), "3 min 5 s"),
        (timedelta(hours=1, minutes=2), "1 h 2 min"),
    ],
)
def test_duration_is_short_and_readable(value: object, text: str) -> None:
    assert render("{% load ui %}{{ value|duration }}", value=value) == text

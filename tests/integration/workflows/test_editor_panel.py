"""El editor: el diagrama con un panel al lado."""

import re
from html import unescape

import pytest

from cauce.workflows.infrastructure.models import Edge, Node, Workflow
from tests.integration.workflows.conftest import Editor

pytestmark = pytest.mark.django_db


def edges(workflow: Workflow) -> set[tuple[str, str, str, str]]:
    found = Edge.objects.filter(version__workflow=workflow)
    return set(found.values_list("source_key", "target_key", "kind", "condition"))


def page(editor: Editor, workflow: Workflow, path: str = "") -> str:
    response = editor.client.get(editor.flow_url(workflow, path))
    assert response.status_code == 200
    return unescape(response.content.decode())


def test_a_step_is_named_like_a_person_would(editor: Editor) -> None:
    workflow = editor.create()
    editor.add_step(workflow, "Envío de recibo", after="inicio")
    assert Node.objects.filter(version__workflow=workflow, key="envio_de_recibo").exists()
    html = page(editor, workflow, "pasos/envio_de_recibo/")
    assert 'value="Envio de recibo"' in html
    assert 'aria-current="true"' in html  # queda señalado en el diagrama
    offered = page(editor, workflow, "pasos/nuevo/?tipo=wait")
    assert 'value="Esperar"' in offered
    editor.add_step(workflow, "Esperar", plugin="wait", **{"cfg-seconds": "5"})
    assert 'value="Esperar 2"' in page(editor, workflow, "pasos/nuevo/?tipo=wait")
    nameless = editor.add_step(workflow, "¿?")
    assert "Escribe un nombre con letras o números" in nameless.content.decode()


def test_saving_without_touching_the_name_keeps_the_key(editor: Editor) -> None:
    workflow = editor.create()
    editor.add_step(workflow, "a__b", after="inicio")
    data = {
        "plugin": "transform",
        "key": "A  b",
        "cfg-output-dato": ["total", ""],
        "cfg-output-valor": ["{{ trigger.body.total }}", ""],
        "on_error": "stop",
        "retry_max": "3",
        "timeout_s": "30",
    }
    assert editor.client.post(editor.flow_url(workflow, "pasos/a__b/"), data).status_code == 302
    node = Node.objects.get(version__workflow=workflow, key="a__b")
    assert node.config == {"output": {"total": "{{ trigger.body.total }}"}}
    twice = data | {"cfg-output-dato": ["x", "x"], "cfg-output-valor": ["1", "2"]}
    response = editor.client.post(editor.flow_url(workflow, "pasos/a__b/"), twice)
    assert response.status_code == 422
    assert "«x» está dos veces." in response.content.decode()


def test_plus_inserts_between_two_steps_and_removing_joins_them_again(editor: Editor) -> None:
    workflow = editor.create()
    editor.add_step(workflow, "fin", after="inicio")
    link = re.search(r'class="graph-add" href="([^"]+)"', page(editor, workflow))
    assert link
    assert "despues=inicio&antes=fin&si=success" in link.group(1)
    picker = editor.client.get(link.group(1)).content.decode()
    form = re.search(r'href="(\?tipo=transform[^"]+)"', picker)
    assert form
    html = page(editor, workflow, "pasos/nuevo/" + unescape(form.group(1)))
    assert 'name="before" value="fin"' in html
    editor.add_step(
        workflow, "medio", after="inicio", before="fin", before_kind="success", fixed="1"
    )
    assert edges(workflow) == {
        ("inicio", "medio", "success", ""),
        ("medio", "fin", "success", ""),
    }
    editor.client.post(editor.flow_url(workflow, "pasos/medio/borrar/"))
    assert edges(workflow) == {("inicio", "fin", "success", "")}


def test_after_a_question_you_pick_the_answer(editor: Editor) -> None:
    workflow = editor.create()
    question = {"plugin": "condition", "cfg-value": "{{ trigger.body.total > 100 }}"}
    editor.add_step(workflow, "es_grande", after="inicio", **question)
    html = page(editor, workflow, "pasos/nuevo/?tipo=wait&despues=es_grande")
    assert "Si la respuesta es sí" in html
    editor.add_step(workflow, "revisar", after="es_grande", fixed="1", when="yes")
    editor.add_step(workflow, "aprobar")
    editor.connect(workflow, "es_grande", "aprobar", kind="no")
    answer = "nodes.es_grande.output.result"
    assert {e for e in edges(workflow) if e[0] == "es_grande"} == {
        ("es_grande", "revisar", "success", answer),
        ("es_grande", "aprobar", "success", f"not {answer}"),
    }
    html = page(editor, workflow, "pasos/es_grande/")
    assert "Si la respuesta es sí" in html
    assert '<text x="' in html
    assert ">sí</text>" in html
    assert ">no</text>" in html


def test_data_from_previous_steps_is_offered(editor: Editor) -> None:
    workflow = editor.create()
    url = editor.flow_url(workflow, "pasos/inicio/")
    data = {
        "plugin": "trigger",
        "key": "Inicio",
        "cfg-sample-dato": ["body.cliente", "body.total"],
        "cfg-sample-valor": ["Ana", "120"],
        "on_error": "stop",
        "retry_max": "0",
        "timeout_s": "30",
    }
    assert editor.client.post(url, data).status_code == 302
    root = Node.objects.get(version__workflow=workflow, key="inicio")
    assert root.config == {"sample": {"body": {"cliente": "Ana", "total": 120}}}
    editor.add_step(workflow, "armar", after="inicio", config='{"saludo": "Hola"}')
    editor.add_step(workflow, "suelto")
    html = page(editor, workflow, "pasos/nuevo/?tipo=wait&despues=armar")
    assert 'data-insert="trigger.body.cliente"' in html
    assert 'data-insert="nodes.armar.output.saludo"' in html
    assert "nodes.suelto" not in html
    assert "data-insert" not in page(editor, workflow, "pasos/inicio/")


def test_a_rejected_connection_stays_on_the_step(editor: Editor) -> None:
    workflow = editor.create()
    editor.add_step(workflow, "a", after="inicio")
    editor.add_step(workflow, "b", after="a")
    html = editor.connect(workflow, "b", "a").content.decode()
    assert "No pudimos aplicar ese cambio" in html
    assert 'id="despues"' in html
    assert editor.connect(workflow, "nadie", "a").status_code == 400
    response = editor.connect(workflow, "inicio", "b")
    assert response["Location"].endswith("/pasos/inicio/#despues")


def test_tabs_keep_the_flow_at_hand(editor: Editor) -> None:
    workflow = editor.create("Pedidos")
    for path in (f"ejecuciones/?flujo={workflow.id}", f"disparadores/?flujo={workflow.id}"):
        html = editor.client.get(f"/e/{editor.workspace.slug}/{path}").content.decode()
        assert "<h1>Pedidos</h1>" in html
        assert 'aria-current="page">' in html
    assert "<h1>Pedidos</h1>" in page(editor, workflow, "versiones/")


def test_the_diagram_goes_down_so_a_plain_flow_fits(editor: Editor) -> None:
    workflow = editor.create()
    for key, after in (("a", "inicio"), ("b", "a"), ("c", "b")):
        editor.add_step(workflow, key, after=after)
    size = re.search(
        r'viewBox="0 0 (\d+) (\d+)" width="\d+" height="\d+" role="group"', page(editor, workflow)
    )
    assert size
    width, height = map(int, size.groups())
    assert width < 300 < height


def test_the_menu_stays_on_flows_in_every_tab(editor: Editor) -> None:
    workflow = editor.create()
    base = f"/e/{editor.workspace.slug}"
    for path in (
        f"{base}/flujos/{workflow.id}/ejecutar/",
        f"{base}/disparadores/?flujo={workflow.id}",
        f"{base}/ejecuciones/?flujo={workflow.id}",
    ):
        response = editor.client.get(path)
        assert [i["label"] for i in response.context["navigation"] if i["current"]] == ["Flujos"]


def test_a_question_without_condition_is_not_saved(editor: Editor) -> None:
    workflow = editor.create()
    response = editor.add_step(workflow, "duda", plugin="condition", **{"cfg-value": ""})
    assert response.status_code == 422
    assert not Node.objects.filter(version__workflow=workflow, key="duda").exists()

"""Pantallas de ejecuciones: lista con filtros, detalle, fragmentos en vivo y acciones."""

import re
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from django.test import Client
from django.utils import timezone

from cauce.engine.domain.runs import StepInfo
from cauce.engine.infrastructure.models import Run
from cauce.engine.interface import deps
from cauce.engine.interface.views import _poll_ms
from cauce.workspaces.domain.policy import Role
from tests.conftest import MakeUser, add_member
from tests.integration.engine.conftest import SECRET, Harness, edge, node, reply

pytestmark = pytest.mark.django_db


@pytest.fixture
def screen(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Client:
    monkeypatch.setattr(deps, "engine", lambda: harness.engine)
    client = Client()
    client.force_login(harness.owner)
    return client


def url(harness: Harness, path: UUID | str = "", extra: str = "") -> str:
    return f"/e/{harness.workspace.slug}/ejecuciones/{f'{path}/' if path else ''}{extra}"


def html(response: Any) -> str:
    assert response.status_code == 200, response.content.decode()[:300]
    return str(response.content.decode())


def rows(page: str) -> list[str]:
    return re.findall(r'<a class="row-link" href="[^"]*/ejecuciones/([0-9a-f-]{36})/"', page)


def node_class(page: str, key: str) -> str:
    match = re.search(rf'id="nodo-{key}".*?<g class="([^"]+)"', page, re.DOTALL)
    assert match, f"no está el paso {key}"
    return match.group(1)


class TestList:
    def test_empty_states(self, harness: Harness, screen: Client) -> None:
        assert "Tus flujos aún no han trabajado" in html(screen.get(url(harness)))
        filtered = html(screen.get(url(harness, extra="?estado=failed")))
        assert "Ninguna ejecución coincide" in filtered

    def test_filters_by_status_workflow_and_day(self, harness: Harness, screen: Client) -> None:
        good = harness.run(node("a"))
        bad = harness.run(node("b", config={"output": {"x": "{{ trigger.falta }}"}}))
        harness.clock.advance(3 * 86400)
        late = harness.run(node("c"))

        def shown(query: str) -> list[str]:
            return rows(html(screen.get(url(harness, extra=query))))

        assert shown("") == [str(late.id), str(bad.id), str(good.id)]
        assert shown("?estado=failed") == [str(bad.id)]
        assert shown(f"?flujo={good.version.workflow_id}") == [str(good.id)]
        first = harness.clock() - timedelta(days=3)
        assert shown(f"?hasta={first:%Y-%m-%d}") == [str(bad.id), str(good.id)]
        assert shown(f"?desde={first + timedelta(days=1):%Y-%m-%d}") == [str(late.id)]

    def test_bad_filters_say_so_and_do_not_apply(self, harness: Harness, screen: Client) -> None:
        run = harness.run(node("a"))
        page = html(
            screen.get(url(harness, extra="?estado=nada&flujo=x&desde=ayer&hasta=9999-12-31"))
        )
        assert rows(page) == [str(run.id)]
        assert "Elige un estado de la lista." in page
        assert "Elige un flujo de la lista." in page
        assert page.count("Escribe una fecha válida.") == 2
        upside_down = html(screen.get(url(harness, extra="?desde=2026-12-10&hasta=2026-12-01")))
        assert "igual o posterior" in upside_down

    def test_pages_do_not_repeat_or_lose_runs(
        self, harness: Harness, screen: Client, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("cauce.engine.interface.views.PAGE", 2)
        version = harness.publish(node("a"))
        # Todas con la misma hora: el desempate es el id.
        expected = {str(harness.start(version)) for _ in range(5)}
        seen: list[str] = []
        address = url(harness, extra="?estado=running")
        for _ in range(3):
            page = html(screen.get(address))
            seen += rows(page)
            older = re.search(r'href="(\?[^"]*antes=[^"]*)"', page)
            address = url(harness, extra=older.group(1).replace("&amp;", "&")) if older else ""
        assert address == ""
        assert len(seen) == 5
        assert set(seen) == expected
        assert screen.get(url(harness, extra="?antes=x")).status_code == 404
        assert rows(html(screen.get(url(harness, extra=f"?antes={uuid4()}")))) == []


class TestDetail:
    def test_colors_paths_and_text(self, harness: Harness, screen: Client) -> None:
        run = harness.run(
            node("si"),
            node("no"),
            edges=(
                edge("inicio", "si", condition="trigger.total > 10"),
                edge("inicio", "no", condition="trigger.total <= 10"),
            ),
            data={"total": 50},
        )
        page = html(screen.get(url(harness, run.id)))
        assert "graph-node--ok" in node_class(page, "si")
        assert "graph-node--idle" in node_class(page, "no")
        assert re.search(r'graph-edge--taken" [^>]*><title>inicio → si', page)
        assert re.search(r'graph-edge--skipped" [^>]*><title>inicio → no', page)
        # El color nunca va solo: el estado también está escrito.
        assert re.search(r'aria-label="Ver el paso No: [^"]*, Saltado"', page)
        assert "hx-get" not in page  # terminó: no sondea

    def test_failed_step_opens_by_itself(self, harness: Harness, screen: Client) -> None:
        harness.http.responses = [reply(503), reply(401)]
        run = harness.run(
            node(
                "llamar",
                "http_request",
                config={"method": "GET", "url": "https://api.ejemplo.com/{{ trigger.id }}"},
                credential_id=harness.credential.id,
            ),
            data={"id": 7},
        )
        page = html(screen.get(url(harness, run.id)))
        assert "graph-node--fail" in node_class(page, "llamar")
        assert "El flujo se detuvo" in page
        assert "<h2>Llamar</h2>" in page
        assert "https://api.ejemplo.com/7" in page  # la entrada, con su plantilla resuelta
        assert "Falló; se reintenta" in page
        assert "HTTP 503" in page
        assert "HTTP 401" in page
        assert "Reintentar desde el fallo" in page
        assert SECRET not in page

    def test_step_panel_by_state(self, harness: Harness, screen: Client) -> None:
        version = harness.publish(node("a", config={"output": {"v": "{{ trigger.v }}"}}), node("b"))
        run_id = harness.start(version, {"v": "<b>hola</b>"})

        def panel(key: str) -> str:
            return html(screen.get(url(harness, run_id, f"?paso={key}")))

        waiting = panel("a")
        assert "Este paso no ha empezado" in waiting
        assert "{{ trigger.v }}" in waiting
        assert "Nada todavía." in waiting
        harness.drain()
        done = panel("a")
        assert "&lt;b&gt;hola&lt;/b&gt;" in done
        assert "<b>hola</b>" not in done
        assert "{{ trigger.v }}" not in done
        assert "&lt;b&gt;hola" in panel("inicio")
        assert screen.get(url(harness, run_id, "?paso=otro")).status_code == 404

    def test_huge_output_is_cut_on_screen(self, harness: Harness, screen: Client) -> None:
        run = harness.run(node("a"), data={"texto": "x" * 200_000})
        page = html(screen.get(url(harness, run.id, "?paso=inicio")))
        assert "primeros 64 KB" in page
        assert len(page) < 150_000

    def test_waiting_and_retrying_say_when_they_continue(
        self, harness: Harness, screen: Client
    ) -> None:
        waiting = harness.start(harness.publish(node("pausa", "wait", config={"seconds": 60})))
        harness.http.responses = [reply(503)]
        call = node("llamar", "http_request", config={"method": "GET", "url": "https://a.mx"})
        retrying = harness.start(harness.publish(call))
        for run_id in (waiting, retrying):
            for _ in range(2):  # el inicio y luego el paso
                step = Run.objects.get(id=run_id).steps.get(status="queued")
                harness.engine.execute(step.id, "prueba")
        page = html(screen.get(url(harness, waiting, "?paso=pausa")))
        assert "Sigue a las 06:01:00" in page
        assert 'hx-trigger="every 5000ms"' in page  # nada corre: se mira con calma
        assert "se intentará de nuevo a las" in html(
            screen.get(url(harness, retrying, "?paso=llamar"))
        )


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ([("succeeded", None), ("pending", None)], 1500),  # el instante entre dos pasos
        ([("running", None), ("waiting", 60)], 1500),
        ([("waiting", 60), ("pending", None)], 5000),
        ([("retrying", 3)], 3000),  # se acerca a la hora de continuar
        ([("waiting", -1)], 1500),
    ],
)
def test_how_often_the_page_looks(steps: list[tuple[str, int | None]], expected: int) -> None:
    now = timezone.now()
    infos = [
        StepInfo(
            id=uuid4(),
            run_id=uuid4(),
            node_key="a",
            status=status,
            attempts=1,
            output=None,
            stopped=False,
            error_code="",
            error_message="",
            started_at=now,
            finished_at=now if status == "succeeded" else None,
            next_attempt_at=now + timedelta(seconds=wait) if wait else None,
        )
        for status, wait in steps
    ]
    assert _poll_ms(infos, now) == expected


class TestLive:
    def poll(self, page: str) -> str:
        match = re.search(r'hx-get="([^"]+)" hx-trigger="every \d+ms"', page)
        assert match, "la página no sondea"
        return match.group(1).replace("&amp;", "&")

    def test_nothing_new_is_204_and_changes_bring_fragments(
        self, harness: Harness, screen: Client
    ) -> None:
        run_id = harness.start(harness.publish(node("a"), node("b")))
        address = self.poll(html(screen.get(url(harness, run_id, "?paso=a"))))
        assert screen.get(address).status_code == 204

        first = Run.objects.get(id=run_id).steps.get(node_key="inicio")
        harness.engine.execute(first.id, "prueba")
        partial = html(screen.get(address))
        assert "<html" not in partial
        assert "graph-node--ok" in node_class(partial, "inicio")
        assert "2 de 3" not in partial
        assert "1 de 3 pasos terminados" in partial
        assert "ejecucion-acciones" not in partial  # no cierra el diálogo de cancelar
        address = self.poll(partial)
        assert "paso=a" in address

        harness.drain()
        final = html(screen.get(address))
        assert "hx-get" not in final  # terminó: el sondeo se detiene
        assert 'id="ejecucion-acciones"' in final

    def test_expired_session_reloads_the_page(self, harness: Harness, screen: Client) -> None:
        run_id = harness.start(harness.publish(node("a")))
        address = self.poll(html(screen.get(url(harness, run_id))))
        screen.logout()
        fragment = screen.get(address, headers={"HX-Request": "true"})
        assert (fragment.status_code, fragment["HX-Refresh"]) == (200, "true")
        assert fragment.content == b""
        assert screen.get(address).status_code == 302


class TestActions:
    def test_cancel_then_retry_reuses_what_worked(self, harness: Harness, screen: Client) -> None:
        run_id = harness.start(harness.publish(node("a"), node("b")))
        first = Run.objects.get(id=run_id).steps.get(node_key="inicio")
        harness.engine.execute(first.id, "prueba")
        assert screen.post(url(harness, run_id, "cancelar/")).status_code == 302
        page = html(screen.get(url(harness, run_id)))
        assert "Cancelado" in page
        again = html(screen.post(url(harness, run_id, "cancelar/"), follow=True))
        assert "ya terminó" in again

        response = screen.post(url(harness, run_id, "reintentar/"))
        harness.drain()
        child = Run.objects.get(parent_run_id=run_id)
        assert response["Location"] == url(harness, child.id)
        page = html(screen.get(url(harness, child.id, "?paso=inicio")))
        assert "Reutilizado" in page
        assert "no se repitió" in page
        assert str(run_id) in page
        assert "Solo se reintenta" in html(
            screen.post(url(harness, child.id, "reintentar/"), follow=True)
        )

    def test_viewer_sees_no_buttons(
        self, harness: Harness, screen: Client, make_user: MakeUser
    ) -> None:
        viewer = make_user()
        add_member(harness.workspace, viewer, Role.VIEWER)
        run_id = harness.start(harness.publish(node("a")))
        assert "Cancelar ejecución" in html(screen.get(url(harness, run_id)))
        screen.force_login(viewer)
        assert "Cancelar ejecución" not in html(screen.get(url(harness, run_id)))


class TestApi:
    def api(self, harness: Harness, screen: Client, *scopes: str) -> Client:
        page = f"/e/{harness.workspace.slug}/tokens/"
        screen.post(page, {"name": "CI", "scopes": scopes, "days": "30"})
        token = re.search(r"cau_[a-z0-9]{8}_[\w-]{43}", screen.get(page).content.decode())
        assert token
        return Client(headers={"Authorization": f"Bearer {token.group(0)}"})

    def test_list_cancel_and_retry(self, harness: Harness, screen: Client) -> None:
        api = self.api(harness, screen, "runs.view", "runs.cancel", "runs.retry")
        done = harness.run(node("a"))
        run_id = harness.start(harness.publish(node("b")))
        listed = [item["id"] for item in api.get("/api/v1/runs/").json()]
        assert set(listed) == {str(run_id), str(done.id)}
        only = api.get("/api/v1/runs/?status=running").json()
        assert [item["id"] for item in only] == [str(run_id)]
        assert api.get("/api/v1/runs/?status=nada").status_code in {400, 422}
        base = f"/api/v1/runs/{run_id}/"
        assert api.post(base + "retry/").status_code == 409
        assert api.post(base + "cancel/").json()["status"] == "cancelled"
        assert api.post(base + "cancel/").status_code == 409
        child = api.post(base + "retry/")
        assert child.status_code == 202
        assert child.json()["parent_id"] == str(run_id)
        assert api.post(f"/api/v1/runs/{uuid4()}/cancel/").status_code == 404

    def test_scopes(self, harness: Harness, screen: Client) -> None:
        api = self.api(harness, screen, "runs.view")
        run_id = harness.start(harness.publish(node("a")))
        for action in ("cancel", "retry"):
            assert api.post(f"/api/v1/runs/{run_id}/{action}/").status_code == 403

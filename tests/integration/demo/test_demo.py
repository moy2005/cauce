"""La demostración sin cuenta: un espacio por visita, limitado y con fecha de borrado."""

from datetime import timedelta

import pytest
from django.conf import LazySettings
from django.core import mail
from django.test import Client
from django.utils import timezone

from cauce.demo.application.demo import purge_expired
from cauce.engine.infrastructure.dispatch import InlineDispatcher
from cauce.engine.infrastructure.models import Run
from cauce.engine.interface import deps
from cauce.identity.infrastructure.models import User
from cauce.workflows.infrastructure.models import Workflow
from cauce.workspaces.infrastructure.models import Workspace
from tests.conftest import PASSWORD, MakeUser, MakeWorkspace

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def dispatcher(monkeypatch: pytest.MonkeyPatch) -> InlineDispatcher:
    inline = InlineDispatcher()
    engine = deps.build_engine(inline)
    monkeypatch.setattr(deps, "engine", lambda: engine)
    return inline


def _open(client: Client) -> str:
    answer = client.post("/demo/")
    assert answer.status_code == 302, answer.content.decode()
    return answer.headers["Location"]


def test_opens_a_private_workspace_with_examples(
    client: Client, dispatcher: InlineDispatcher
) -> None:
    assert "Probar sin cuenta" in client.get("/").content.decode()
    assert client.get("/demo/").status_code == 200
    panel = _open(client)
    dispatcher.drain(deps.execute, wait=lambda _s: None)
    page = client.get(panel)
    assert page.status_code == 200
    assert "Se borra el" in page.content.decode()
    assert Workflow.objects.filter(status="active").count() == 3
    assert sorted(Run.objects.values_list("status", flat=True)) == ["failed", "succeeded"]
    other = Client()
    _open(other)
    slugs = list(Workspace.objects.values_list("slug", flat=True))
    assert len(set(slugs)) == 2
    seen = [other.get(f"/e/{slug}/").status_code for slug in slugs]
    assert sorted(seen) == [200, 404]  # nadie entra a la de otra visita


def test_expires_with_everything_it_had(
    client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    keeper = make_user()
    make_workspace(keeper, "Se queda")
    _open(client)
    assert purge_expired(timezone.now()) == 0
    left = client.session.get_expiry_age()
    assert 23 * 3600 < left <= 24 * 3600  # la sesión vence con la cuenta
    assert purge_expired(timezone.now() + timedelta(hours=25)) == 1
    assert client.get("/espacios/").status_code == 302
    assert list(User.objects.all()) == [keeper]
    assert [w.name for w in Workspace.objects.all()] == ["Se queda"]
    assert not Run.objects.exists()


def test_guests_send_no_mail(client: Client) -> None:
    slug = _open(client).strip("/").split("/")[1]
    data = {"email": "eva@ejemplo.com", "role": "editor"}
    page = client.post(f"/e/{slug}/miembros/invitar/", data, follow=True).content.decode()
    assert "La demostración no envía invitaciones" in page
    client.post("/cuenta/correo/")
    guest = User.objects.get()
    Client().post("/recuperar/", {"email": guest.email})
    assert not mail.outbox


def test_shares_the_signup_limit_and_the_captcha(client: Client, settings: LazySettings) -> None:
    for _ in range(5):
        _open(Client())
    assert client.post("/demo/").status_code == 429
    settings.TURNSTILE_SITE_KEY, settings.TURNSTILE_SECRET_KEY = "k", "s"
    page = client.get("/demo/")
    assert "cf-turnstile" in page.content.decode()
    assert "challenges.cloudflare.com" in page.headers["Content-Security-Policy"]
    rejected = client.post("/demo/", REMOTE_ADDR="10.9.8.7")
    assert rejected.status_code == 400
    assert User.objects.count() == 5


def test_a_guest_can_sign_up(client: Client) -> None:
    page = client.get(_open(client)).content.decode()
    assert 'href="/registro/"' in page
    assert client.get("/registro/").status_code == 200
    data = {"full_name": "Ana", "email": "ana@ejemplo.com"}
    answer = client.post("/registro/", {**data, "password1": PASSWORD, "password2": PASSWORD})
    assert answer.headers["Location"] == "/cuenta/correo/codigo/"
    assert client.get("/cuenta/").context["account"].email == "ana@ejemplo.com"
    assert client.session.get_expiry_age() > 7 * 24 * 3600  # ya no vence con la demo


def test_can_be_turned_off(client: Client, settings: LazySettings) -> None:
    settings.DEMO_ENABLED = False
    assert client.get("/demo/").status_code == 404
    assert "Probar sin cuenta" not in client.get("/").content.decode()


def test_signed_in_people_go_to_their_spaces(client: Client, make_user: MakeUser) -> None:
    client.force_login(make_user())
    assert client.post("/demo/").headers["Location"] == "/espacios/"
    assert User.objects.count() == 1

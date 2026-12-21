import re
from dataclasses import dataclass

import pytest
from django.test import Client

from cauce.identity.infrastructure.models import User
from cauce.workspaces.infrastructure.models import Workspace
from tests.conftest import MakeUser, MakeWorkspace

# Valor «canario»: si aparece en cualquier respuesta o log, la bóveda tiene una fuga.
CANARY = "xoxb-CANARIO-7f3a9c2e1d"
SLACK_URL = f"https://hooks.slack.com/services/T000/B000/{CANARY}"


@dataclass
class Owner:
    client: Client
    user: User
    workspace: Workspace

    def url(self, path: str = "") -> str:
        return f"/e/{self.workspace.slug}/credenciales/{path}"

    def create(self, name: str = "Slack de ventas", url: str = SLACK_URL) -> None:
        response = self.client.post(
            self.url("nueva/"), {"provider": "slack", "name": name, "webhook_url": url}
        )
        assert response.status_code == 302, response.content.decode()[:500]

    def api_token(self, scopes: list[str]) -> str:
        response = self.client.post(
            f"/e/{self.workspace.slug}/tokens/", {"name": "CI", "scopes": scopes, "days": "30"}
        )
        assert response.status_code == 302
        page = self.client.get(f"/e/{self.workspace.slug}/tokens/").content.decode()
        match = re.search(r"cau_[a-z0-9]{8}_[\w-]{43}", page)
        assert match
        return match.group(0)


@pytest.fixture
def owner(make_user: MakeUser, make_workspace: MakeWorkspace) -> Owner:
    user = make_user()
    client = Client()
    client.force_login(user)
    return Owner(client, user, make_workspace(user))

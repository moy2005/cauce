import re
from dataclasses import dataclass
from typing import Any

import pytest
from django.test import Client

from cauce.identity.infrastructure.models import User
from cauce.workflows.infrastructure.models import Workflow
from cauce.workspaces.infrastructure.models import Workspace
from tests.conftest import MakeUser, MakeWorkspace


@dataclass
class Editor:
    client: Client
    user: User
    workspace: Workspace

    def url(self, path: str = "") -> str:
        return f"/e/{self.workspace.slug}/flujos/{path}"

    def create(self, name: str = "Alta de clientes") -> Workflow:
        response = self.client.post(self.url("nuevo/"), {"name": name})
        assert response.status_code == 302, response.content.decode()[:500]
        return Workflow.objects.get(workspace=self.workspace, name=name)

    def flow_url(self, workflow: Workflow, path: str = "") -> str:
        return self.url(f"{workflow.id}/{path}")

    def add_step(self, workflow: Workflow, key: str, **fields: Any) -> Any:
        # `config` es el «Resultado» (JSON) de un paso Transformar; otros campos de la
        # configuración van con su nombre de formulario, por ejemplo `cfg-text`.
        data = {
            "plugin": "transform",
            "key": key,
            "cfg-output": fields.pop("config", "{}"),
            "on_error": "stop",
            "retry_max": "3",
            "timeout_s": "30",
            **fields,
        }
        return self.client.post(self.flow_url(workflow, "pasos/nuevo/"), data)

    def connect(self, workflow: Workflow, source: str, target: str, **fields: str) -> Any:
        data = {"source": source, "target": target, "kind": "success", **fields}
        return self.client.post(self.flow_url(workflow, "conexiones/nueva/"), data)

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
def editor(make_user: MakeUser, make_workspace: MakeWorkspace) -> Editor:
    user = make_user()
    client = Client()
    client.force_login(user)
    return Editor(client, user, make_workspace(user))

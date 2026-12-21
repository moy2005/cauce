"""Raíz de composición: une los casos de uso con sus implementaciones."""

from cauce.workspaces.infrastructure.store import DjangoMailer, DjangoWorkspaceStore

store = DjangoWorkspaceStore()
mailer = DjangoMailer()

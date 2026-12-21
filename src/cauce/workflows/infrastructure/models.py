"""Flujos y sus versiones (PLAN.md §4).

- Un flujo tiene a lo sumo un **borrador** (versión sin `published_at`) y sus versiones
  publicadas, numeradas. Una versión publicada no cambia nunca: lo garantiza un trigger
  de PostgreSQL (migración 0002), no solo el código.
- Nodos y aristas pertenecen a la versión, con llaves compuestas. Las aristas apuntan a sus
  nodos con llaves foráneas compuestas, creadas en SQL porque Django aún no las modela.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from cauce.shared.api import uuid7
from cauce.workflows.domain.definition import (
    EDGE_KINDS,
    MAX_RETRIES,
    MAX_TIMEOUT_S,
    ON_ERROR,
)
from cauce.workflows.domain.workflows import STATUSES
from cauce.workspaces.api import TenantQuerySet


class Workflow(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="workflows"
    )
    name = models.CharField(max_length=100)
    status = models.CharField(max_length=10, default="draft")
    # Desnormalización documentada (PLAN.md §4): acelera la lista de flujos.
    current_version = models.ForeignKey(
        "WorkflowVersion", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    max_concurrency = models.PositiveSmallIntegerField(default=5)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet["Workflow"].as_manager()

    class Meta:
        db_table = "workflow"
        verbose_name = "flujo"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                "workspace", Lower("name"), name="workflow_unique_name_per_workspace"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=STATUSES), name="workflow_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(max_concurrency__gte=1, max_concurrency__lte=50),
                name="workflow_max_concurrency_range",
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=r"\S"), name="workflow_name_not_blank"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class WorkflowVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    definition_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "workflow_version"
        verbose_name = "versión de flujo"
        verbose_name_plural = "versiones de flujo"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["workflow", "number"], name="workflow_version_unique_number"
            ),
            models.UniqueConstraint(
                fields=["workflow"],
                condition=models.Q(published_at__isnull=True),
                name="workflow_version_one_draft",
            ),
            # Publicada ⇔ tiene número y huella.
            models.CheckConstraint(
                condition=(
                    models.Q(published_at__isnull=True, number__isnull=True, definition_hash="")
                    | models.Q(
                        published_at__isnull=False,
                        number__isnull=False,
                        definition_hash__regex=r"^[0-9a-f]{64}$",
                    )
                ),
                name="workflow_version_published_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"v{self.number}" if self.number else "borrador"


class Node(models.Model):
    pk = models.CompositePrimaryKey("version_id", "key")
    version = models.ForeignKey(WorkflowVersion, on_delete=models.CASCADE, related_name="nodes")
    key = models.CharField(max_length=40)
    plugin = models.CharField(max_length=40)
    plugin_version = models.PositiveSmallIntegerField(default=1)
    config = models.JSONField(default=dict)
    # RESTRICT: no se puede borrar una credencial que use un paso, salvo que el paso se
    # borre en la misma operación (al borrar el espacio o el flujo).
    credential = models.ForeignKey(
        "vault.Credential", on_delete=models.RESTRICT, null=True, blank=True, related_name="+"
    )
    on_error = models.CharField(max_length=10, default="stop")
    retry_max = models.PositiveSmallIntegerField(default=3)
    timeout_s = models.PositiveIntegerField(default=30)
    position = models.PositiveSmallIntegerField(default=0, help_text="Orden en que se agregó.")

    class Meta:
        db_table = "workflow_node"
        verbose_name = "paso"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(key__regex=r"^[a-z][a-z0-9_]{0,39}$"), name="node_key_format"
            ),
            models.CheckConstraint(
                condition=models.Q(on_error__in=ON_ERROR), name="node_on_error_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(retry_max__lte=MAX_RETRIES), name="node_retry_max_range"
            ),
            models.CheckConstraint(
                condition=models.Q(timeout_s__gte=1, timeout_s__lte=MAX_TIMEOUT_S),
                name="node_timeout_range",
            ),
        ]

    def __str__(self) -> str:
        return self.key


class Edge(models.Model):
    pk = models.CompositePrimaryKey("version_id", "source_key", "target_key", "kind")
    version = models.ForeignKey(WorkflowVersion, on_delete=models.CASCADE, related_name="edges")
    source_key = models.CharField(max_length=40)
    target_key = models.CharField(max_length=40)
    kind = models.CharField(max_length=10, default="success")
    condition = models.TextField(blank=True)

    class Meta:
        db_table = "workflow_edge"
        verbose_name = "conexión"
        verbose_name_plural = "conexiones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~models.Q(source_key=models.F("target_key")),
                name="edge_not_self_loop",
            ),
            models.CheckConstraint(condition=models.Q(kind__in=EDGE_KINDS), name="edge_kind_valid"),
        ]

    def __str__(self) -> str:
        return f"{self.source_key} → {self.target_key}"

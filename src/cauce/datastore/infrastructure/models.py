from typing import ClassVar

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from cauce.shared.api import uuid7
from cauce.workspaces.api import TenantQuerySet


class DataTable(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="data_tables"
    )
    name = models.CharField(max_length=60)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet["DataTable"].as_manager()

    class Meta:
        db_table = "data_table"
        verbose_name = "tabla"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                "workspace", Lower("name"), name="data_table_unique_name_per_workspace"
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=r"^[a-z][a-z0-9_]{0,59}$"),
                name="data_table_name_format",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class DataRow(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    table = models.ForeignKey(DataTable, on_delete=models.CASCADE, related_name="rows")
    values = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "data_row"
        verbose_name = "fila"
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["table", "-created_at"], name="data_row_table_recent"),
            GinIndex(fields=["values"], name="data_row_values_gin", opclasses=["jsonb_path_ops"]),
        ]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(values__isnull=False), name="data_row_values_present"
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)

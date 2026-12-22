from typing import ClassVar
from uuid import UUID

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from cauce.shared.domain.ids import uuid7
from cauce.workspaces.domain.policy import TOKEN_SCOPES, Role
from cauce.workspaces.domain.workspaces import DEFAULT_RETENTION, RETENTION_CHOICES

ROLE_CHOICES = [(role.value, role.label) for role in Role]


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    name = models.CharField("nombre", max_length=80)
    slug = models.SlugField(max_length=40, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    retention_days = models.PositiveSmallIntegerField(default=DEFAULT_RETENTION)

    class Meta:
        db_table = "workspace"
        verbose_name = "espacio de trabajo"
        verbose_name_plural = "espacios de trabajo"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(retention_days__in=RETENTION_CHOICES),
                name="workspace_retention_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class TenantQuerySet[M: models.Model](models.QuerySet[M]):
    """Toda consulta de un modelo con inquilino empieza por aquí (PLAN.md §7)."""

    def for_workspace(self, workspace_id: UUID) -> "TenantQuerySet[M]":
        return self.filter(workspace_id=workspace_id)


class Membership(models.Model):
    """Rol de una persona en un espacio. Llave primaria compuesta (espacio, persona)."""

    pk = models.CompositePrimaryKey("workspace_id", "user_id")
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    role = models.CharField(max_length=16, choices=ROLE_CHOICES)
    joined_at = models.DateTimeField(default=timezone.now)

    objects = TenantQuerySet["Membership"].as_manager()

    class Meta:
        db_table = "membership"
        verbose_name = "membresía"
        verbose_name_plural = "membresías"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(role__in=[role.value for role in Role]),
                name="membership_role_valid",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user"], name="membership_user_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} en {self.workspace_id} ({self.role})"


class Invitation(models.Model):
    """Invitación de un solo uso que vence a los 7 días. Solo se guarda el hash del enlace."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField(max_length=254)
    role = models.CharField(max_length=16, choices=ROLE_CHOICES)
    token_sha256 = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    objects = TenantQuerySet["Invitation"].as_manager()

    class Meta:
        db_table = "invitation"
        verbose_name = "invitación"
        verbose_name_plural = "invitaciones"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(role__in=[role.value for role in Role]),
                name="invitation_role_valid",
            ),
            # Una sola invitación abierta por correo y espacio.
            models.UniqueConstraint(
                "workspace",
                Lower("email"),
                condition=models.Q(accepted_at__isnull=True, revoked_at__isnull=True),
                name="invitation_one_open_per_email",
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="invitation_expires_after_creation",
            ),
        ]

    def __str__(self) -> str:
        return f"Invitación a {self.email}"


class ApiToken(models.Model):
    """Token de API de un espacio. Actúa con sus alcances, sin pasar del rol de quien lo creó."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="api_tokens")
    name = models.CharField(max_length=80)
    prefix = models.CharField(max_length=8)
    token_sha256 = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    objects = TenantQuerySet["ApiToken"].as_manager()

    class Meta:
        db_table = "api_token"
        verbose_name = "token de API"
        verbose_name_plural = "tokens de API"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="api_token_expires_after_creation",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} (cau_{self.prefix}_…)"


class ApiTokenScope(models.Model):
    """Un alcance por fila (1FN) en lugar de un arreglo en `api_token`."""

    pk = models.CompositePrimaryKey("token_id", "scope")
    token = models.ForeignKey(ApiToken, on_delete=models.CASCADE, related_name="scopes")
    scope = models.CharField(max_length=32)

    class Meta:
        db_table = "api_token_scope"
        verbose_name = "alcance de token"
        verbose_name_plural = "alcances de token"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(scope__in=[scope.value for scope in TOKEN_SCOPES]),
                name="api_token_scope_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.scope

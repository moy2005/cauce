from django import forms

from cauce.workspaces.application.tokens import LIFETIME_DAYS
from cauce.workspaces.domain.policy import TOKEN_SCOPES, Role
from cauce.workspaces.domain.workspaces import RETENTION_CHOICES

ROLE_CHOICES = [(role.value, role.label) for role in Role]
SCOPE_CHOICES = [(scope.value, scope.value) for scope in TOKEN_SCOPES]
DAYS_CHOICES = [(str(days), f"{days} días") for days in LIFETIME_DAYS]


class WorkspaceForm(forms.Form):
    name = forms.CharField(label="Nombre del espacio", min_length=2, max_length=80)


class SettingsForm(WorkspaceForm):
    retention = forms.TypedChoiceField(
        label="Guardar las ejecuciones",
        choices=[(str(days), f"{days} días") for days in RETENTION_CHOICES],
        coerce=int,
    )


class DeleteWorkspaceForm(forms.Form):
    confirmation = forms.CharField(label="Nombre del espacio", max_length=80)


class InviteForm(forms.Form):
    email = forms.EmailField(label="Correo", max_length=254)
    role = forms.ChoiceField(label="Rol", choices=ROLE_CHOICES, initial=Role.EDITOR.value)


class RoleForm(forms.Form):
    role = forms.ChoiceField(label="Rol", choices=ROLE_CHOICES)


class TokenForm(forms.Form):
    name = forms.CharField(label="Nombre", min_length=2, max_length=80)
    scopes = forms.MultipleChoiceField(label="Permisos", choices=SCOPE_CHOICES)
    days = forms.TypedChoiceField(label="Vence en", choices=DAYS_CHOICES, coerce=int, initial="90")

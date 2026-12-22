from typing import Any

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from cauce.identity.infrastructure.models import User


class LoginForm(forms.Form):
    email = forms.EmailField(label="Correo", max_length=254)
    password = forms.CharField(label="Contraseña", strip=False, max_length=200)


class EmailForm(forms.Form):
    email = forms.EmailField(label="Correo", max_length=254)


class CodeForm(forms.Form):
    code = forms.CharField(label="Código", max_length=20)


class PasswordConfirmForm(forms.Form):
    password = forms.CharField(label="Contraseña actual", strip=False, max_length=200)


class NewPasswordMixin(forms.Form):
    """Contraseña nueva escrita dos veces, con las reglas de `AUTH_PASSWORD_VALIDATORS`."""

    password1 = forms.CharField(label="Contraseña", strip=False, max_length=200)
    password2 = forms.CharField(label="Repite la contraseña", strip=False, max_length=200)

    def person(self) -> User:
        """Para la regla que rechaza contraseñas parecidas al correo o al nombre."""
        raise NotImplementedError

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        first, second = data.get("password1"), data.get("password2")
        if first and second and first != second:
            self.add_error("password2", "Las contraseñas no coinciden.")
        elif first:
            try:
                validate_password(first, self.person())
            except ValidationError as error:
                self.add_error("password1", error)
        return data


class SignupForm(NewPasswordMixin):
    full_name = forms.CharField(label="Nombre", min_length=2, max_length=150)
    email = forms.EmailField(label="Correo", max_length=254)

    def person(self) -> User:
        return User(
            email=self.cleaned_data.get("email", ""),
            full_name=self.cleaned_data.get("full_name", ""),
        )


class ResetPasswordForm(NewPasswordMixin):
    def __init__(self, *args: Any, email: str, full_name: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._person = User(email=email, full_name=full_name)

    def person(self) -> User:
        return self._person


class ChangePasswordForm(ResetPasswordForm):
    current = forms.CharField(label="Contraseña actual", strip=False, max_length=200)

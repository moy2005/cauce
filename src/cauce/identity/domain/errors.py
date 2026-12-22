"""Errores de identidad. Los mensajes no revelan si una cuenta existe."""

from cauce.shared.domain.errors import ConflictError, DomainError


class InvalidCredentialsError(DomainError):
    code = "invalid_credentials"
    title = "El correo o la contraseña no son correctos."


class TooManyAttemptsError(DomainError):
    code = "too_many_attempts"
    title = "Demasiados intentos. Espera 15 minutos e inténtalo de nuevo."
    status = 429


class NotHumanError(DomainError):
    code = "not_human"
    title = "No pudimos comprobar que eres una persona. Marca la casilla e inténtalo de nuevo."


class InvalidSecondFactorError(DomainError):
    code = "invalid_second_factor"
    title = "El código no es válido o ya se usó."


class AccountExistsError(ConflictError):
    code = "account_exists"
    title = "Ya existe una cuenta con ese correo."


class InvalidLinkError(DomainError):
    code = "invalid_link"
    title = "El enlace ya se usó, venció o está incompleto. Pide uno nuevo."


class SecondFactorAlreadyEnabledError(ConflictError):
    code = "second_factor_enabled"
    title = "La verificación en dos pasos ya está activa."

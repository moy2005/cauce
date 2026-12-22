from cauce.shared.domain.errors import ConflictError, DomainError


class PermissionDeniedError(DomainError):
    """Para miembros sin permiso. A quien no es miembro se le responde 404 (NotFoundError)."""

    code = "permission_denied"
    title = "Tu rol en este espacio no permite esta acción."
    status = 403


class LastOwnerError(ConflictError):
    code = "last_owner"
    title = "El espacio necesita al menos un propietario."


class AlreadyMemberError(ConflictError):
    code = "already_member"
    title = "Esa persona ya es miembro del espacio."


class InvalidInvitationError(DomainError):
    code = "invalid_invitation"
    title = "La invitación no es válida, ya se usó o venció. Pide una nueva."
    status = 404


class InvitationEmailMismatchError(DomainError):
    code = "invitation_email_mismatch"
    title = "Esta invitación es para otro correo. Entra con la cuenta a la que llegó."
    status = 403


class InvalidScopesError(DomainError):
    code = "invalid_scopes"
    title = "Elige al menos un permiso que tu rol tenga."


class NameMismatchError(DomainError):
    code = "name_mismatch"
    title = "Escribe el nombre exacto del espacio para confirmar."


class EmailNotVerifiedError(DomainError):
    code = "email_not_verified"
    title = "Confirma tu correo antes de invitar personas."
    status = 403


class GuestLimitError(DomainError):
    code = "guest_limit"
    title = "La demostración no envía invitaciones. Crea una cuenta para trabajar en equipo."
    status = 403


class TooManyWorkspacesError(DomainError):
    code = "too_many_workspaces"
    title = "Llegaste al máximo de espacios propios. Borra alguno que ya no uses."
    status = 422

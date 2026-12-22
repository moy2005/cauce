from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Account:
    id: UUID
    email: str
    full_name: str
    has_second_factor: bool


class Actions:
    """Acciones de la bitácora que registra este módulo."""

    ACCOUNT_CREATED = "identity.account_created"
    LOGIN_SUCCEEDED = "identity.login_succeeded"
    LOGIN_FAILED = "identity.login_failed"
    LOGIN_BLOCKED = "identity.login_blocked"
    PASSWORD_VERIFIED = "identity.password_verified"  # noqa: S105
    SECOND_FACTOR_FAILED = "identity.second_factor_failed"
    PASSWORD_CHECK_FAILED = "identity.password_check_failed"  # noqa: S105
    LOGOUT = "identity.logout"
    PASSWORD_CHANGED = "identity.password_changed"  # noqa: S105
    TWO_FACTOR_ENABLED = "identity.two_factor_enabled"
    TWO_FACTOR_DISABLED = "identity.two_factor_disabled"
    BACKUP_CODES_REGENERATED = "identity.backup_codes_regenerated"

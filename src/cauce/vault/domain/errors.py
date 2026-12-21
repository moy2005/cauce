from cauce.shared.domain.errors import ConflictError, DomainError


class InvalidCredentialError(DomainError):
    code = "invalid_credential"
    title = "Revisa los datos de la credencial."
    status = 422

    def __init__(self, fields: dict[str, str]) -> None:
        self.fields = fields
        super().__init__("; ".join(f"{name}: {message}" for name, message in fields.items()))


class UnknownProviderError(DomainError):
    code = "unknown_provider"
    title = "Ese proveedor no existe."
    status = 422


class CredentialNameTakenError(ConflictError):
    code = "credential_name_taken"
    title = "Ya hay una credencial con ese nombre en este espacio."

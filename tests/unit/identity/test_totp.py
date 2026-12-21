import pytest

from cauce.identity.domain import totp

# Vectores del RFC 6238 (SHA-1) con la clave "12345678901234567890", recortados a 6 dígitos.
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(
    ("unix_time", "code"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_matches_rfc_6238_vectors(unix_time: int, code: str) -> None:
    assert totp.code_at(RFC_SECRET, unix_time // totp.STEP_SECONDS) == code


def test_accepts_neighbor_steps_for_clock_drift() -> None:
    now = 1_700_000_000.0
    step = int(now // 30)
    previous = totp.code_at(RFC_SECRET, step - 1)
    assert totp.matching_step(RFC_SECRET, previous, now, after_step=None) == step - 1
    too_old = totp.code_at(RFC_SECRET, step - 2)
    assert totp.matching_step(RFC_SECRET, too_old, now, after_step=None) is None


def test_code_cannot_be_reused() -> None:
    now = 1_700_000_000.0
    step = int(now // 30)
    code = totp.code_at(RFC_SECRET, step)
    assert totp.matching_step(RFC_SECRET, code, now, after_step=step) is None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef"])
def test_rejects_malformed_codes(code: str) -> None:
    assert totp.matching_step(RFC_SECRET, code, 1_700_000_000.0, after_step=None) is None


def test_accepts_spaces_inside_the_code() -> None:
    now = 1_700_000_000.0
    code = totp.code_at(RFC_SECRET, int(now // 30))
    assert totp.matching_step(RFC_SECRET, f"{code[:3]} {code[3:]}", now, after_step=None)


def test_provisioning_uri_has_issuer_and_secret() -> None:
    uri = totp.provisioning_uri("ABC", account="ana@empresa.mx", issuer="Docta")
    assert uri.startswith("otpauth://totp/Docta%3Aana%40empresa.mx?")
    assert "secret=ABC" in uri
    assert "issuer=Docta" in uri


def test_new_secret_is_valid_base32_of_160_bits() -> None:
    secret = totp.new_secret()
    assert len(secret) == 32
    assert totp.code_at(secret, 1).isdigit()

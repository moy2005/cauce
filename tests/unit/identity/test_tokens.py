import pytest

from cauce.identity.domain import throttling
from cauce.identity.domain.tokens import (
    email_key,
    new_backup_codes,
    normalize_backup_code,
)


def test_backup_codes_are_unique_and_readable() -> None:
    codes = new_backup_codes()
    assert len(codes) == len(set(codes)) == 10
    for code in codes:
        assert len(code) == 11
        assert code[5] == "-"
        assert not set(code) & set("01ilo")


@pytest.mark.parametrize("typed", ["abcde-fghjk", "ABCDE FGHJK", " abcdefghjk ", "abcde—fghjk"])
def test_backup_code_input_is_normalized(typed: str) -> None:
    assert normalize_backup_code(typed) == "abcde-fghjk"


def test_incomplete_backup_code_is_rejected() -> None:
    assert normalize_backup_code("abcde") == ""


def test_email_key_ignores_case_and_spaces() -> None:
    assert email_key(" Ana@Empresa.MX ") == email_key("ana@empresa.mx")
    assert "ana" not in email_key("ana@empresa.mx")


@pytest.mark.parametrize(
    ("account", "ip", "blocked"), [(4, 19, False), (5, 0, True), (0, 20, True)]
)
def test_throttling_limits(account: int, ip: int, blocked: bool) -> None:
    assert throttling.is_throttled(account_failures=account, ip_failures=ip) is blocked

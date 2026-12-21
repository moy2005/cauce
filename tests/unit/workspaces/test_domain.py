import re

import pytest

from cauce.workspaces.domain.secrets import looks_like_api_token, new_api_token, sha256
from cauce.workspaces.domain.workspaces import SLUG_MAX, base_slug, slug_with_suffix


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Operaciones Norte", "operaciones-norte"),
        ("Compañía Ñandú, S.A. de C.V.", "compania-nandu-s-a-de-c-v"),
        ("  --  ", "espacio"),
        ("日本語", "espacio"),
        ("a" * 90, "a" * SLUG_MAX),
    ],
)
def test_base_slug(name: str, slug: str) -> None:
    assert base_slug(name) == slug


def test_slug_with_suffix_fits_and_differs() -> None:
    slug = slug_with_suffix("x" * 90)
    assert len(slug) <= SLUG_MAX
    assert re.fullmatch(r"x+-[a-z0-9]{4}", slug)


def test_api_token_format() -> None:
    raw, prefix = new_api_token()
    assert raw.startswith(f"cau_{prefix}_")
    assert len(prefix) == 8
    assert looks_like_api_token(raw)
    assert len(sha256(raw)) == 64
    assert new_api_token()[0] != raw


@pytest.mark.parametrize("value", ["", "Bearer x", "cau_" + "x" * 200, "token"])
def test_rejects_values_that_are_not_tokens(value: str) -> None:
    assert not looks_like_api_token(value)

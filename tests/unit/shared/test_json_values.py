from cauce.shared.api import clean_json


def test_clean_json_keeps_what_postgres_can_store() -> None:
    dirty = {"a\x00": ["b\x00c", float("nan"), float("inf"), 1.5, True, None], "s": "\ud800x"}
    assert clean_json(dirty) == {"a": ["bc", None, None, 1.5, True, None], "s": "?x"}

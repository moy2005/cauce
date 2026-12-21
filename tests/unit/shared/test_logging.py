from cauce.shared.infrastructure.logging import HIDDEN, mask_sensitive


def test_hides_values_of_sensitive_keys() -> None:
    event = {"event": "x", "api_key": "abc", "webhook_secret": "s", "Authorization": "Bearer t"}
    masked = mask_sensitive(None, "info", event)
    assert masked["api_key"] == HIDDEN
    assert masked["webhook_secret"] == HIDDEN
    assert masked["Authorization"] == HIDDEN


def test_hides_emails_inside_text_and_nested_values() -> None:
    event = {"event": "x", "body": {"to": "ana@ejemplo.com", "token": "t"}, "tags": ["a@b.mx"]}
    masked = mask_sensitive(None, "info", event)
    assert masked["body"] == {"to": "[correo]", "token": HIDDEN}
    assert masked["tags"] == ["[correo]"]

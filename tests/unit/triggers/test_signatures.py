"""Firmas de webhooks y del buzón, sin base de datos."""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from cauce.triggers.application.webhooks import visible_headers
from cauce.triggers.domain import edge
from cauce.triggers.domain.signatures import (
    SignatureError,
    is_valid_secret,
    new_public_id,
    new_secret,
    sign_github,
    sign_standard,
    verify,
)

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
TS = int(NOW.timestamp())
BODY = b'{"total": 120}'
SECRET = new_secret()


def _standard(**changes: str) -> dict[str, str]:
    signature = sign_standard(SECRET, "msg_1", TS, BODY)
    return {
        "webhook-id": "msg_1",
        "webhook-timestamp": str(TS),
        "webhook-signature": signature,
    } | {name.replace("_", "-"): value for name, value in changes.items()}


def test_standard_webhooks_reference_vector() -> None:
    """Vector público de la especificación Standard Webhooks: somos compatibles con sus
    bibliotecas, no solo con nosotros mismos."""
    key = base64.b64encode(base64.b64decode("MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw")).decode()
    signature = sign_standard(
        "whsec_" + key, "msg_p5jXN8AQM9LWM0D4loKWxJek", 1614265330, b'{"test": 2432232314}'
    )
    assert signature == "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="


def test_accepts_a_good_signature_and_returns_the_signed_id() -> None:
    assert verify("standard", SECRET, _standard(), BODY, NOW) == "msg_1"
    good = _standard()["webhook-signature"]
    rotated = _standard(webhook_signature=f"v1,otra {good}")
    assert verify("standard", SECRET, rotated, BODY, NOW) == "msg_1"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        _standard(webhook_id="msg_2"),
        _standard(webhook_timestamp=str(TS + 1)),
        _standard(webhook_signature="v1,AAAA"),
        _standard(webhook_signature="ñ"),
        _standard(webhook_id="x" * 201),
        _standard(webhook_id="con\nsalto"),
        _standard(webhook_timestamp="٣"),
        _standard(webhook_timestamp="9" * 30),
        _standard(webhook_timestamp="-5"),
    ],
)
def test_rejects_altered_or_malformed_headers(headers: dict[str, str]) -> None:
    with pytest.raises(SignatureError):
        verify("standard", SECRET, headers, BODY, NOW)


def test_rejects_other_body_and_other_secret() -> None:
    with pytest.raises(SignatureError):
        verify("standard", SECRET, _standard(), BODY + b" ", NOW)
    with pytest.raises(SignatureError):
        verify("standard", new_secret(), _standard(), BODY, NOW)


@pytest.mark.parametrize(
    ("seconds", "ok"), [(300, True), (-300, True), (301, False), (-301, False)]
)
def test_signature_expires_after_five_minutes(seconds: int, ok: bool) -> None:
    received = NOW + timedelta(seconds=seconds)
    if ok:
        assert verify("standard", SECRET, _standard(), BODY, received) == "msg_1"
    else:
        with pytest.raises(SignatureError, match="venció"):
            verify("standard", SECRET, _standard(), BODY, received)


def test_github_mode_identifies_the_event_by_its_body() -> None:
    headers = {"x-hub-signature-256": sign_github("clave", BODY), "x-github-delivery": "1"}
    event_id = verify("github", "clave", headers, BODY, NOW)
    assert event_id == "sha256:" + hashlib.sha256(BODY).hexdigest()
    with pytest.raises(SignatureError):
        verify("github", "clave", headers, BODY + b" ", NOW)
    with pytest.raises(SignatureError, match="Falta"):
        verify("github", "clave", {}, BODY, NOW)


def test_new_secrets_are_valid_and_ids_are_random() -> None:
    assert is_valid_secret(SECRET)
    assert not is_valid_secret("whsec_corto")
    assert not is_valid_secret("otra")
    assert new_public_id() != new_public_id()


def test_credentials_and_transport_headers_never_reach_the_run() -> None:
    headers = {
        "content-type": "application/json",
        "authorization": "Bearer x",
        "cookie": "a=b",
        "webhook-signature": "v1,x",
        "cf-connecting-ip": "1.1.1.1",
        "x-forwarded-for": "1.1.1.1",
        "x-cauce-edge-signature": "x",
        "x-largo": "y" * 5000,
    }
    assert visible_headers(headers) == {"content-type": "application/json", "x-largo": "y" * 1000}


# Buzón

EDGE = "secreto-de-prueba-del-buzon-32-caracteres"


def test_edge_signature_covers_purpose_time_parts_and_body() -> None:
    good = edge.sign(EDGE, "deliver", TS, "hook", "1", body=b"{}")

    def check(purpose: str = "deliver", ts: str = str(TS), sig: str = good, **kw: object) -> bool:
        parts = kw.get("parts", ("hook", "1"))
        assert isinstance(parts, tuple)
        body = kw.get("body", b"{}")
        assert isinstance(body, bytes)
        return edge.is_authentic(EDGE, purpose, ts, sig, *parts, now=NOW, body=body)

    assert check()
    assert not check(purpose="wake")
    assert not check(ts=str(TS + 1))
    assert not check(ts="x")
    assert not check(sig="ñ")
    assert not check(parts=("otro", "1"))
    assert not check(body=b"[]")
    assert not edge.is_authentic(
        EDGE, "deliver", str(TS), good, "hook", "1", now=NOW + timedelta(seconds=301), body=b"{}"
    )


def test_without_a_configured_secret_nothing_is_authentic() -> None:
    signature = edge.sign("", "wake", TS)
    assert not edge.is_authentic("", "wake", str(TS), signature, now=NOW)


def test_snapshot_encoding() -> None:
    data = json.loads(edge.Snapshot(NOW, ("a",)).encode(NOW))
    assert data == {"at": NOW.timestamp(), "next_wake_at": TS, "hooks": ["a"]}
    assert json.loads(edge.Snapshot(None, ()).encode(NOW))["next_wake_at"] is None


def test_edge_signature_matches_the_worker() -> None:
    """El mismo vector está en edge/test/edge.test.ts: las dos partes firman igual."""
    signature = edge.sign("s" * 32, "deliver", 1_700_000_000, "hook", "5", body="ñ{}".encode())
    assert signature == "3f2a41e583ac0d1551f58119735b15c239d163156d9ca3d608b183fbba070511"

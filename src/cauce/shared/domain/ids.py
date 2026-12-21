"""Identificadores UUIDv7 (RFC 9562).

Ordenados por tiempo: se indexan mejor que UUIDv4 y no revelan cuántos registros hay,
a diferencia de un consecutivo. Python 3.13 aún no trae `uuid.uuid7`.
"""

import os
import time
import uuid

_TIMESTAMP_MASK = (1 << 48) - 1


def uuid7() -> uuid.UUID:
    milliseconds = time.time_ns() // 1_000_000
    value = (milliseconds & _TIMESTAMP_MASK) << 80 | int.from_bytes(os.urandom(10), "big")
    value = (value & ~(0xF << 76)) | (0x7 << 76)
    value = (value & ~(0x3 << 62)) | (0x2 << 62)
    return uuid.UUID(int=value)


def uuid7_timestamp_ms(value: uuid.UUID) -> int:
    return value.int >> 80

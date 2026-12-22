"""Límite de intentos fallidos.

Se cuenta por cuenta y por dirección IP dentro de una ventana. El bloqueo se aplica igual
a correos que no existen, para no revelar cuáles sí.
"""

from datetime import timedelta

WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_IP = 20
MAX_SECOND_FACTOR_FAILURES = 5
MAX_PASSWORD_CHECK_FAILURES = 5


def is_throttled(*, account_failures: int, ip_failures: int) -> bool:
    return account_failures >= MAX_FAILURES_PER_ACCOUNT or ip_failures >= MAX_FAILURES_PER_IP


# Altas de cuenta por dirección IP en una hora (frena la creación masiva de cuentas).
SIGNUP_WINDOW = timedelta(hours=1)
MAX_SIGNUPS_PER_IP = 5

# Correos que alguien puede provocar (recuperar la contraseña, verificar): protege el buzón de
# otras personas y la cuota diaria del servicio de correo.
MAIL_WINDOW = timedelta(hours=1)
MAX_MAILS_PER_ACCOUNT = 3
MAX_MAILS_PER_IP = 10

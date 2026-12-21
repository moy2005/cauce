"""Qué destinos de red se permiten (PLAN.md §8, SSRF).

Solo direcciones públicas: se rechazan privadas, loopback, link-local (`169.254.0.0/16`,
metadatos de la nube), CGNAT (`100.64.0.0/10`), multicast, reservadas y sus equivalentes en
IPv6, incluidas las IPv4 escondidas en IPv6 (`::ffff:127.0.0.1`, NAT64 `64:ff9b::/96`,
6to4 `2002::/16`). Si un nombre resuelve a varias IP y alguna es interna, se rechaza.
"""

import ipaddress
import socket
from collections.abc import Callable

from cauce.plugins.domain.contract import PermanentError, TransientError

type Address = ipaddress.IPv4Address | ipaddress.IPv6Address
type Resolver = Callable[[str, int], list[str]]

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_6TO4 = ipaddress.ip_network("2002::/16")


class BlockedDestinationError(PermanentError):
    code = "blocked_destination"


def _embedded(ip: Address) -> Address | None:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return ip.ipv4_mapped
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip in _6TO4:
            return ip.sixtofour
        if ip.teredo:
            return ip.teredo[1]
    return None


def is_public(address: str) -> bool:
    try:
        ip: Address = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    inner = _embedded(ip)
    if inner is not None and not is_public(str(inner)):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise TransientError(f"No se pudo resolver «{host}».", code="dns_error") from error
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _numeric(host: str) -> list[str]:
    """IPv4 escrita de formas raras (`127.1`, `0x7f000001`, `2130706433`): se normaliza aquí,
    igual en todos los sistemas, en lugar de depender de cómo las lea `getaddrinfo`."""
    try:
        return [str(ipaddress.ip_address(host.split("%", 1)[0]))]  # IPv4 o IPv6 literal
    except ValueError:
        pass
    if not host or not all(c in "0123456789abcdefxABCDEFX." for c in host):
        return []
    try:
        return [socket.inet_ntoa(socket.inet_aton(host))]
    except OSError:
        return []


def safe_address(host: str, port: int, resolver: Resolver) -> str:
    """La IP a la que hay que conectarse. Lanza si el destino es interno."""
    if not host:
        raise BlockedDestinationError("Falta el nombre del servidor.")
    host = host.strip("[]")
    addresses = _numeric(host) or resolver(host, port)
    if not addresses:
        raise TransientError(f"«{host}» no tiene direcciones.", code="dns_error")
    if not all(is_public(address) for address in addresses):
        raise BlockedDestinationError(
            f"«{host}» apunta a una dirección interna; por seguridad no se permite."
        )
    return addresses[0]

"""Código QR en SVG para configurar la app de autenticación, generado en el servidor."""

import segno


def qr_svg(data: str) -> str:
    """SVG del código QR, sin ancho ni alto fijos para que el CSS decida el tamaño."""
    svg: str = segno.make(data, error="m").svg_inline(
        scale=5, border=2, dark="#10223A", light="#FFFFFF", omitsize=True
    )
    return svg

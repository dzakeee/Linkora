"""QR code generation.

Codes are rendered on demand and streamed straight to the client - nothing is
written to disk, which matters on Render's ephemeral free-tier filesystem.
"""

from __future__ import annotations

import io

import qrcode
from qrcode.constants import ERROR_CORRECT_M


def qr_png_bytes(
    data: str,
    *,
    box_size: int = 10,
    border: int = 2,
    fill_color: str = "#0f172a",
    back_color: str = "#ffffff",
) -> bytes:
    """Return PNG bytes for a QR code that encodes ``data``.

    Error-correction level M tolerates ~15% damage, the right balance between
    resilience and dense output for short URLs.
    """
    qr = qrcode.QRCode(
        version=None,  # auto-size to the smallest fitting version
        error_correction=ERROR_CORRECT_M,
        box_size=max(3, min(int(box_size), 20)),
        border=max(0, min(int(border), 8)),
    )
    qr.add_data(data)
    qr.make(fit=True)

    image = qr.make_image(fill_color=fill_color, back_color=back_color).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def qr_svg_bytes(data: str, *, border: int = 2) -> bytes:
    """Return SVG markup for the same QR code (resolution independent)."""
    import qrcode.image.svg as svg

    qr = qrcode.QRCode(
        error_correction=ERROR_CORRECT_M,
        box_size=10,
        border=max(0, min(int(border), 8)),
        image_factory=svg.SvgPathImage,
    )
    qr.add_data(data)
    qr.make(fit=True)
    buffer = io.BytesIO()
    qr.make_image().save(buffer)
    return buffer.getvalue()

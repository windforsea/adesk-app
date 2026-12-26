from __future__ import annotations


def qr_image(text):
    try:
        import segno
    except ImportError:
        return None
    return segno.make(text, error="m").svg_data_uri(scale=4, border=4, dark="#000000", light="#ffffff")

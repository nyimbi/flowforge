"""OCR connector: extract text from an image for document workflow steps.

Heavy OCR libraries are lazy-imported. Hosts can inject an ``extractor``
callable (``bytes -> str``) to use their own OCR stack without adding a
runtime dependency to the connector package.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Callable

from .base import ConnectorBase, ConnectorResult, PayloadInput

_IMAGE_MAGICS = (
	b"\x89PNG\r\n\x1a\n",
	b"\xff\xd8\xff",
	b"GIF8",
	b"II*\x00",
	b"MM\x00*",
)


def _validate_image(image: bytes) -> bytes:
	if len(image) < 8 or not any(image.startswith(magic) for magic in _IMAGE_MAGICS):
		raise ValueError("image bytes too short or unknown format")
	return image


def _default_extractor(image: bytes) -> str:
    try:
        from PIL import Image  # type: ignore[import-not-found]
        import pytesseract  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on host extras
        raise RuntimeError(
            "OCR requires the optional Pillow and pytesseract packages, "
            "or an injected extractor callable"
        ) from exc
    from io import BytesIO

    return pytesseract.image_to_string(
        Image.open(BytesIO(_validate_image(image))), config="--psm 6",
    )


class OcrConnector(ConnectorBase):
    connector_id = "ocr"

    def __init__(self, extractor: Callable[[bytes], str] | None = None) -> None:
        self._extractor = extractor or _default_extractor

    async def execute(self, payload: PayloadInput) -> ConnectorResult:
        body = payload if isinstance(payload, dict) else payload.to_payload()
        try:
            if body.get("text") is not None:
                text = str(body["text"])
            else:
                text = self._extractor(self._image_bytes(body))
            return ConnectorResult(ok=True, data={"text": text, "characters": len(text)})
        except Exception as exc:
            return ConnectorResult(ok=False, error=str(exc))

    @staticmethod
    def _image_bytes(body: dict[str, Any]) -> bytes:
        if body.get("image_b64"):
            return base64.b64decode(str(body["image_b64"]), validate=True)
        if body.get("file_path"):
            return Path(str(body["file_path"])).read_bytes()
        raise ValueError("provide text, image_b64 or file_path")

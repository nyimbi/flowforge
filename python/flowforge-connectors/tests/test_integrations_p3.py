"""P3 connectors: OCR, marketplace catalog and scripted RPA."""

from __future__ import annotations

import asyncio
import pytest
import base64
import builtins
import sys
import types
from pathlib import Path

from flowforge_connectors import (
    BUILTIN_MANIFESTS,
    ConnectorRegistry,
    OcrConnector,
    RpaConnector,
)


class FakeDriver:
    def __init__(self, fail_on: str | None = None) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.fail_on = fail_on

    async def click(self, selector: str) -> None:
        if self.fail_on == "click":
            raise RuntimeError("click failed")
        self.calls.append(("click", selector))

    async def fill(self, selector: str, value: str) -> None:
        self.calls.append(("fill", selector, value))

    async def press(self, key: str) -> None:
        self.calls.append(("press", key))

    async def capture(self) -> bytes:
        self.calls.append(("capture",))
        return b"png"


def test_ocr_text_and_images(tmp_path: Path):
    connector = OcrConnector(extractor=lambda image: f"ocr:{len(image)}")
    assert asyncio.run(connector.execute({"text": "already text"})).data == {
        "text": "already text", "characters": 12,
    }
    encoded = base64.b64encode(b"12345").decode()
    assert asyncio.run(connector.execute({"image_b64": encoded})).data["text"] == "ocr:5"
    image = tmp_path / "scan.bin"
    image.write_bytes(b"1234567")
    assert asyncio.run(connector.execute({"file_path": str(image)})).data["text"] == "ocr:7"


def test_typed_payloads_are_accepted():
    from flowforge_connectors import PassthroughPayload

    typed = PassthroughPayload(body={"text": "typed"})
    assert asyncio.run(OcrConnector(extractor=lambda b: "").execute(typed)).data["text"] == "typed"
    rpa = RpaConnector(FakeDriver())
    script = PassthroughPayload(body={"steps": [{"action": "press", "key": "Tab"}]})
    assert asyncio.run(rpa.execute(script)).data["steps"] == ["press"]


def test_ocr_failures_and_default_extractor(monkeypatch):
    connector = OcrConnector(extractor=lambda image: "x")
    assert asyncio.run(connector.execute({})).ok is False
    assert asyncio.run(connector.execute({"image_b64": "!!!"})).ok is False
    assert connector.connector_id == "ocr"

    def blocked(name, *args, **kwargs):
        if name in {"PIL", "pytesseract"}:
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    real_import = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", blocked)
    missing = asyncio.run(OcrConnector().execute({"image_b64": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 8).decode()}))
    assert missing.ok is False and "optional" in missing.error

    monkeypatch.undo()
    fake_pil = types.ModuleType("PIL")
    fake_pil.Image = types.SimpleNamespace(open=lambda stream: stream)
    fake_tess = types.ModuleType("pytesseract")
    fake_tess.image_to_string = lambda image, config=None: "from image"
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "pytesseract", fake_tess)
    result = asyncio.run(OcrConnector().execute({"image_b64": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 8).decode()}))
    assert result.ok and result.data["text"] == "from image"


def test_rpa_script():
    driver = FakeDriver()
    connector = RpaConnector(driver)
    result = asyncio.run(connector.execute({"steps": [
        {"action": "click", "selector": "#start"},
        {"action": "fill", "selector": "#name", "value": "Ada"},
        {"action": "press", "key": "Enter"},
    ]}))
    assert result.ok and result.data["steps"] == ["click", "fill", "press"]
    assert driver.calls == [
        ("click", "#start"), ("fill", "#name", "Ada"), ("press", "Enter"),
    ]
    captured = asyncio.run(connector.execute({"steps": [{"action": "capture"}]}))
    assert captured.data["capture"] == b"png" and captured.data["steps"] == ["capture"]


def test_rpa_rejects_bad_scripts():
    connector = RpaConnector(FakeDriver())
    cases = [
        {"steps": "click"},
        {"steps": [{"selector": "#x"}]},
        {"steps": [{"action": "explode"}]},
        {"steps": [{"action": "click"}]},
        {"steps": [{"action": "fill", "selector": "#x"}]},
        {"steps": [{"action": "press"}]},
    ]
    for payload in cases:
        assert asyncio.run(connector.execute(payload)).ok is False
    failing = RpaConnector(FakeDriver(fail_on="click"))
    failed = asyncio.run(failing.execute({"steps": [{"action": "click", "selector": "#x"}]}))
    assert failed.error == "click failed"


def test_registry_catalog():
    registry = ConnectorRegistry()
    assert len(registry.list()) == len(BUILTIN_MANIFESTS)
    assert {m.id for m in registry.list(category="event_bus")} == {"kafka", "sqs"}
    assert {m.id for m in registry.find("trigger")} == {"kafka", "sqs"}
    ocr = registry.get("ocr").as_dict()
    assert ocr["id"] == "ocr" and ocr["capabilities"] == ["extract_text"]
    assert ocr["source"] == "builtin" and ocr["enabled_by_default"] is True
    assert registry.get("missing") is None
    assert registry.find("nothing") == []
    empty = ConnectorRegistry(manifests=())
    assert empty.list() == []


def test_ocr_default_validates_image_bytes(monkeypatch):
    from flowforge_connectors.ocr import _validate_image

    with pytest.raises(ValueError, match="too short or unknown"):
        _validate_image(b"tiny")
    with pytest.raises(ValueError, match="too short or unknown"):
        _validate_image(b"not-an-image-but-long-enough")
    for magic in (b"\x89PNG\r\n\x1a\n" + b"x" * 8, b"\xff\xd8\xff" + b"x" * 8,
                  b"GIF8" + b"x" * 8, b"II*\x00" + b"x" * 8, b"MM\x00*" + b"x" * 8):
        assert _validate_image(magic) is magic

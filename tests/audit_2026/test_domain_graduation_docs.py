"""U20: every domain package has a graduation decision document."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "research" / "domain-graduation"


def test_every_domain_has_a_graduation_decision() -> None:
    packages = [
        path.parent for path in (ROOT / "python").glob("flowforge-jtbd-*/pyproject.toml")
        if path.parent.name != "flowforge-jtbd-hub"
    ]
    assert len(packages) == 30
    for package in packages:
        domain = package.name.removeprefix("flowforge-jtbd-").removesuffix("-starter")
        doc = DOCS / f"{domain}.md"
        assert doc.is_file(), f"missing graduation decision for {domain}"
        text = doc.read_text(encoding="utf-8")
        assert "Status: `starter`" in text or "Status: `shipping`" in text

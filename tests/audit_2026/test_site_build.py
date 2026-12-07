"""Documentation site: curated pages, deterministic output, working links."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from build_site import build  # noqa: E402


def _registry() -> dict:
    return json.loads((ROOT / "scripts" / "site_pages.json").read_text(encoding="utf-8"))


def test_registry_publishes_only_product_docs():
    sources = [
        page["source"]
        for group in _registry()["groups"]
        for page in group["pages"]
    ]
    assert "site-src/index.md" in sources
    assert "docs/workflow-dsl-reference.md" in sources
    assert not any("plans/" in source for source in sources)
    assert not any("/audit" in source or "/research" in source for source in sources)


def test_build_creates_pages_and_assets(tmp_path: Path):
    written = build(out=tmp_path, base="/flowforge/")
    assert len(written) == 19
    assert (tmp_path / "index.html").exists()
    assert (tmp_path / "404.html").exists()
    assert (tmp_path / "robots.txt").read_text(encoding="utf-8").startswith("User-agent:")
    assert (tmp_path / "assets" / "style.css").exists()
    assert (tmp_path / "assets" / "site.js").exists()
    assert (tmp_path / "assets" / "screenshots" / "visual-editor.png").exists()
    gallery = (tmp_path / "screenshots" / "index.html").read_text(encoding="utf-8")
    assert 'src="/flowforge/assets/screenshots/jtbd-editor.png"' in gallery

    home = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Why this project exists" in home
    assert 'href="/flowforge/workflow-dsl/"' in home
    assert 'aria-current="page"' in home
    assert 'id="site-search-data"' in home
    assert 'href=""' not in home

    dsl = (tmp_path / "workflow-dsl" / "index.html").read_text(encoding="utf-8")
    assert "Workflow DSL reference" in dsl
    assert 'id="top-level"' in dsl
    assert '<table>' in dsl
    assert '"copy-button"' in (tmp_path / "assets" / "site.js").read_text(encoding="utf-8")


def test_links_to_unpublished_docs_point_at_source(tmp_path: Path):
    build(out=tmp_path, base="/flowforge/")
    quickstart = (tmp_path / "quickstart" / "index.html").read_text(encoding="utf-8")
    assert 'href="/flowforge/generation/"' in quickstart
    assert 'href="/flowforge/workflow-dsl/"' in quickstart


def test_base_path_is_configurable_and_build_is_deterministic(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    build(out=first, base="/")
    build(out=second, base="/")
    assert (first / "index.html").read_bytes() == (second / "index.html").read_bytes()

    root_home = (first / "index.html").read_text(encoding="utf-8")
    assert 'href="/assets/style.css"' in root_home
    assert 'href="/workflow-dsl/"' in root_home


def test_missing_source_fails_loudly(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        build(out=tmp_path, base="/flowforge/", root=tmp_path)

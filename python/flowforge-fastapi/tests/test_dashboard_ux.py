"""World-class dashboard UX: page shell, captions, labels and controls."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from flowforge_fastapi.dashboard import make_dashboard_router


def _factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'ux.db'}")
    import asyncio

    async def seed():
        async with engine.begin() as conn:
            await conn.execute(text(
                "CREATE TABLE IF NOT EXISTS workflow_instances (id TEXT PRIMARY KEY, tenant_id TEXT, "
                "def_key TEXT, state TEXT, terminal INTEGER, created_at TIMESTAMPTZ, "
                "updated_at TIMESTAMPTZ)"
            ))
            await conn.execute(text(
                "INSERT OR IGNORE INTO workflow_instances VALUES "
                "('i1','t1','claim','review',0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
            ))
    asyncio.run(seed())
    return async_sessionmaker(engine, expire_on_commit=False)


def _html(tmp_path, path):
    app = FastAPI()
    app.include_router(make_dashboard_router(_factory(tmp_path), allow_unscoped=True))
    return TestClient(app).get(path).text


def test_page_shell_is_accessible(tmp_path):
    html = _html(tmp_path, "/flowforge/dashboard/")
    assert 'class="skip-link"' in html
    assert 'href="#main"' in html
    assert 'id="main"' in html
    assert 'aria-label="Dashboard"' in html
    assert 'data-theme-toggle' in html


def test_list_pages_have_captions_scopes_and_controls(tmp_path):
    html = _html(tmp_path, "/flowforge/dashboard/instances")
    assert "<caption>Workflow instances</caption>" in html
    assert 'scope="col"' in html
    assert 'aria-sort="descending"' in html
    assert 'id="q"' in html and 'name="q"' in html
    assert 'id="sort"' in html
    assert 'aria-label="Pagination"' in html


def test_search_is_bound_and_filters_rows(tmp_path):
    html = _html(tmp_path, "/flowforge/dashboard/instances?q=missing")
    assert "No instances found" in html
    html = _html(tmp_path, "/flowforge/dashboard/instances?q=i1")
    assert "i1" in html


def test_invalid_sort_falls_back(tmp_path):
    html = _html(tmp_path, "/flowforge/dashboard/instances?sort=bogus:asc")
    assert "Workflow instances" in html
    assert 'aria-sort="ascending"' in html
    assert 'value="updated_at:asc" selected' in html
    assert "sort=updated_at%3Aasc" in html


def test_pagination_preserves_filters(tmp_path):
    html = _html(tmp_path, "/flowforge/dashboard/instances?q=claim&sort=id%3Aasc")
    assert "q=claim" in html
    assert "sort=id%3Aasc" in html

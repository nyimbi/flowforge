"""U09: built-in Playwright RPA driver."""

from __future__ import annotations

import asyncio

import pytest

from flowforge_connectors.rpa import RpaConnector
from flowforge_connectors.rpa_playwright import PlaywrightRpaDriver, RpaDriverError


class _Keyboard:
    def __init__(self, fail=False):
        self.fail = fail
        self.pressed = []

    async def press(self, key):
        if self.fail:
            raise RuntimeError("keyboard broken")
        self.pressed.append(key)


class _Page:
    def __init__(self, *, fail_click=False, fail_fill=False, fail_capture=False):
        self.fail_click = fail_click
        self.fail_fill = fail_fill
        self.fail_capture = fail_capture
        self.clicked = []
        self.filled = []
        self.keyboard = _Keyboard(fail=fail_click)
        self.fail_key = fail_click

    async def click(self, selector, *, timeout):
        if self.fail_click:
            raise RuntimeError("click broken")
        self.clicked.append((selector, timeout))

    async def fill(self, selector, value, *, timeout):
        if self.fail_fill:
            raise RuntimeError("fill broken")
        self.filled.append((selector, value, timeout))

    async def screenshot(self, *, full_page):
        if self.fail_capture:
            raise RuntimeError("capture broken")
        return b"\x89PNG\r\n\x1a\n"


class _Context:
    def __init__(self, page):
        self.page = page
        self.closed = False

    async def new_page(self):
        return self.page

    async def close(self):
        self.closed = True


class _Browser:
    def __init__(self, context):
        self.context = context
        self.closed = False

    async def new_context(self):
        return self.context

    async def close(self):
        self.closed = True


class _BrowserType:
    def __init__(self, browser):
        self.browser = browser
        self.chromium = self

    async def launch(self, *, headless):
        self.headless = headless
        return self.browser


class _Handle:
    def __init__(self, browser_type):
        self.browser_type = browser_type
        self.exited = False

    async def __aenter__(self):
        return self.browser_type

    async def __aexit__(self, *args):
        self.exited = True
        return None


class _PlaywrightModule:
    def __init__(self, page):
        self.browser = _Browser(_Context(page))
        self.browser_type = _BrowserType(self.browser)
        self.handle = _Handle(self.browser_type)

    def start(self):
        return lambda: self.handle


@pytest.mark.asyncio
async def test_driver_actions_and_connector():
    page = _Page()
    pw = _PlaywrightModule(page)
    driver = PlaywrightRpaDriver(playwright_module=pw)
    await driver.start()
    connector = RpaConnector(driver)
    result = await connector.execute({"steps": [
        {"action": "click", "selector": "#start"},
        {"action": "fill", "selector": "#name", "value": "Ada"},
        {"action": "press", "key": "Enter"},
        {"action": "capture"},
    ]})
    assert result.ok
    assert result.data["capture"] == b"\x89PNG\r\n\x1a\n"
    assert page.clicked == [("#start", 10_000)]
    assert page.filled == [("#name", "Ada", 10_000)]
    assert page.keyboard.pressed == ["Enter"]
    await driver.close()
    assert pw.browser.closed and pw.handle.exited


@pytest.mark.asyncio
async def test_driver_errors_and_idempotent_start():
    with pytest.raises(ValueError, match="unsupported browser"):
        PlaywrightRpaDriver(browser_name="ie")

    driver = PlaywrightRpaDriver(playwright_module=_PlaywrightModule(_Page()))
    for call in (
        lambda: driver.click("#x"),
        lambda: driver.fill("#x", "v"),
        lambda: driver.press("Enter"),
        driver.capture,
    ):
        with pytest.raises(RpaDriverError, match="not started"):
            await call()

    await driver.start()
    await driver.start()  # idempotent
    await driver.close()

    bad = PlaywrightRpaDriver(playwright_module=_PlaywrightModule(_Page(
        fail_click=True, fail_fill=True, fail_capture=True,
    )))
    await bad.start()
    with pytest.raises(RpaDriverError, match="click failed"):
        await bad.click("#x")
    with pytest.raises(RpaDriverError, match="fill failed"):
        await bad.fill("#x", "v")
    with pytest.raises(RpaDriverError, match="press failed"):
        await bad.press("Enter")
    with pytest.raises(RpaDriverError, match="capture failed"):
        await bad.capture()
    await bad.close()


@pytest.mark.asyncio
async def test_lazy_playwright_import_and_close_when_not_started(monkeypatch):
    import sys
    import types

    fake_module = types.ModuleType("playwright.async_api")
    fake_module.async_playwright = lambda: _PlaywrightModule(_Page())
    monkeypatch.setitem(sys.modules, "playwright.async_api", fake_module)
    driver = PlaywrightRpaDriver()
    await driver.start()
    await driver.close()
    await driver.close()  # all handles are None on the second call

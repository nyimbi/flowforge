"""Built-in browser driver for :class:`~flowforge_connectors.rpa.RpaConnector` (U09).

Playwright is imported lazily so the connector package works without the
optional `rpa` extra. Tests inject a small page factory.
"""

from __future__ import annotations

from typing import Any, Literal


class RpaDriverError(RuntimeError):
    """Raised when a browser action fails; the connector converts it to a result."""


class PlaywrightRpaDriver:
    """Drive a real browser through the four RPA actions."""

    def __init__(
        self,
        *,
        browser_name: Literal["chromium", "firefox", "webkit"] = "chromium",
        headless: bool = True,
        playwright_module: Any | None = None,
    ) -> None:
        if browser_name not in {"chromium", "firefox", "webkit"}:
            raise ValueError(f"unsupported browser: {browser_name}")
        self._browser_name = browser_name
        self._headless = headless
        self._pw: Any = playwright_module
        self._pw_handle: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None

    async def start(self) -> None:
        if self._page is not None:
            return
        if self._pw is None:
            try:
                from playwright.async_api import async_playwright  # type: ignore[import-not-found]
            except ImportError as exc:  # pragma: no cover - depends on extras
                raise RpaDriverError(
                    "RPA requires the optional playwright dependency"
                ) from exc
            self._pw = async_playwright()
        manager: Any = self._pw
        starter: Any = manager.start() if hasattr(manager, "start") else manager
        self._pw_handle = starter() if callable(starter) else starter
        browser_type: Any = await self._pw_handle.__aenter__()
        browser_launcher: Any = getattr(browser_type, self._browser_name)
        self._browser = await browser_launcher.launch(headless=self._headless)
        self._context = await self._browser.new_context()
        self._page = await self._context.new_page()

    def _require_page(self) -> Any:
        if self._page is None:
            raise RpaDriverError("driver not started")
        return self._page

    async def click(self, selector: str) -> None:
        try:
            await self._require_page().click(selector, timeout=10_000)
        except RpaDriverError:
            raise
        except Exception as exc:  # noqa: BLE001 - browser errors are opaque
            raise RpaDriverError(f"click failed for {selector!r}: {exc}") from exc

    async def fill(self, selector: str, value: str) -> None:
        try:
            await self._require_page().fill(selector, value, timeout=10_000)
        except RpaDriverError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RpaDriverError(f"fill failed for {selector!r}: {exc}") from exc

    async def press(self, key: str) -> None:
        try:
            await self._require_page().keyboard.press(key)
        except RpaDriverError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RpaDriverError(f"press failed for {key!r}: {exc}") from exc

    async def capture(self) -> bytes:
        try:
            return bytes(await self._require_page().screenshot(full_page=False))
        except RpaDriverError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RpaDriverError(f"capture failed: {exc}") from exc

    async def close(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        handle = getattr(self, "_pw_handle", None)
        if handle is not None:
            await handle.__aexit__(None, None, None)
            self._pw_handle = None
        self._page = None

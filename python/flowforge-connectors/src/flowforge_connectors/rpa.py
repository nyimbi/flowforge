"""RPA connector: replay a scripted sequence of UI actions (P3).

The desktop/browser driver is host-supplied behind a small protocol, so the
connector stays deterministic and testable. Every action is allow-listed;
an unknown action returns a failed :class:`ConnectorResult` instead of
dispatching arbitrary methods.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .base import ConnectorBase, ConnectorResult, PayloadInput


@runtime_checkable
class RpaDriver(Protocol):
    async def click(self, selector: str) -> None: ...

    async def fill(self, selector: str, value: str) -> None: ...

    async def press(self, key: str) -> None: ...

    async def capture(self) -> bytes: ...


class RpaConnector(ConnectorBase):
    connector_id = "rpa"

    def __init__(self, driver: RpaDriver) -> None:
        self._driver = driver

    async def execute(self, payload: PayloadInput) -> ConnectorResult:
        body = payload if isinstance(payload, dict) else payload.to_payload()
        steps: Any = body.get("steps", [])
        if not isinstance(steps, list):
            return ConnectorResult(ok=False, error="steps must be a list")
        performed: list[str] = []
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or "action" not in step:
                return ConnectorResult(ok=False, error=f"step {index} needs an action")
            action = step["action"]
            try:
                if action == "click":
                    await self._driver.click(str(step["selector"]))
                elif action == "fill":
                    await self._driver.fill(str(step["selector"]), str(step["value"]))
                elif action == "press":
                    await self._driver.press(str(step["key"]))
                elif action == "capture":
                    image = await self._driver.capture()
                    performed.append(action)
                    return ConnectorResult(ok=True, data={
                        "steps": performed, "capture": image,
                    })
                else:
                    return ConnectorResult(ok=False, error=f"unknown action: {action}")
            except KeyError as exc:
                return ConnectorResult(ok=False, error=f"step {index} missing {exc.args[0]}")
            except Exception as exc:
                return ConnectorResult(ok=False, error=str(exc))
            performed.append(str(action))
        return ConnectorResult(ok=True, data={"steps": performed})

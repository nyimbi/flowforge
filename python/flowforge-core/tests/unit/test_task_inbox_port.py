from __future__ import annotations

import typing

from flowforge.ports.task_inbox import TaskInboxPort, TaskInvalid


def test_port_is_protocol():
    assert isinstance(TaskInboxPort, type)
    # Protocol check via _is_protocol if available
    assert getattr(TaskInboxPort, "_is_protocol", False) is True


def test_errors_map():
    err = TaskInvalid(errors=[])
    assert err.errors == []

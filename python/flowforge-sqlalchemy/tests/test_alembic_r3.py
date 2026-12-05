from __future__ import annotations

import importlib.util
from pathlib import Path


def test_r3_module_loads():
    p = Path(__file__).resolve().parents[1] / "src" / "flowforge_sqlalchemy" / "alembic_bundle" / "versions" / "r3_scheduler_timers.py"
    spec = importlib.util.spec_from_file_location("r3", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "r3_scheduler_timers"
    assert mod.down_revision == "r2_workflow_tasks"
    assert callable(mod.upgrade)
    assert callable(mod.downgrade)

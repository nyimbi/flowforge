import os
from flowforge.engine.fork_config import forks_enabled, workflow_declares_fork

def test_fork_config(monkeypatch):
    monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED","0")
    assert forks_enabled() is False
    monkeypatch.setenv("FLOWFORGE_FORKS_ENABLED","1")
    assert forks_enabled() is True
    assert workflow_declares_fork({"engine_features":["parallel_fork"]}) is True
    assert workflow_declares_fork({}) is False

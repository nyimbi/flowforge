from flowforge_scheduler.sweeps import sweep_schedules, sweep_timers


def test_package_imports():
    assert callable(sweep_schedules)
    assert callable(sweep_timers)

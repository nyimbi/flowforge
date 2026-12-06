# Canary failure evidence

Recorded 2026-12-06T12:31:27.590465+00:00. Each check removes its guard and asserts the guarded result, so a non-zero exit proves the guard is load-bearing.

## resync duplicate filter

Exit code: `1`

```text
RUN  v4.1.12 /Users/nyimbiodero/src/pjs/flowforge/js/flowforge-ops-console

 ❯ __tests__/canary_resync.spec.ts (1 test | 1 failed) 4ms
     × would accept a replayed seq 4ms

 Test Files  1 failed (1)
      Tests  1 failed (1)
   Start at  15:31:26
   Duration  181ms (transform 23ms, setup 0ms, import 29ms, tests 4ms, environment 0ms)


⎯⎯⎯⎯⎯⎯⎯ Failed Tests 1 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  __tests__/canary_resync.spec.ts > canary: resync duplicate filter removed > would accept a replayed seq
AssertionError: expected [ 5, 5 ] to deeply equal [ 5 ]

- Expected
+ Received

  [
    5,
+   5,
  ]

 ❯ __tests__/canary_resync.spec.ts:14:25
     12|     client.ingest({ seq: 5, instance_id: "i1", state: "a" });
     13|     client.ingest({ seq: 5, instance_id: "i1", state: "b" });
     14|     expect(client.seqs).toEqual([5]);
       |                         ^
     15|   });
     16| });

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[1/1]⎯
```

## claim version guard

Exit code: `1`

```text
Traceback (most recent call last):
  File "/Users/nyimbiodero/src/pjs/flowforge/scripts/canaries/_claim_canary.py", line 39, in <module>
    asyncio.run(main())
    ~~~~~~~~~~~^^^^^^^^
  File "/Users/nyimbiodero/.local/share/uv/python/cpython-3.13.11-macos-aarch64-none/lib/python3.13/asyncio/runners.py", line 195, in run
    return runner.run(main)
           ~~~~~~~~~~^^^^^^
  File "/Users/nyimbiodero/.local/share/uv/python/cpython-3.13.11-macos-aarch64-none/lib/python3.13/asyncio/runners.py", line 118, in run
    return self._loop.run_until_complete(task)
           ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^
  File "/Users/nyimbiodero/.local/share/uv/python/cpython-3.13.11-macos-aarch64-none/lib/python3.13/asyncio/base_events.py", line 725, in run_until_complete
    return future.result()
           ~~~~~~~~~~~~~^^
  File "/Users/nyimbiodero/src/pjs/flowforge/scripts/canaries/_claim_canary.py", line 37, in main
    assert winners == 1, f"canary: without version guard {winners} stale claims succeeded"
           ^^^^^^^^^^^^
AssertionError: canary: without version guard 2 stale claims succeeded
```

## review_bad_type validator

Exit code: `1`

```text
Traceback (most recent call last):
  File "/Users/nyimbiodero/src/pjs/flowforge/scripts/canaries/_review_canary.py", line 4, in <module>
    AiCallSpec(prompt_template="x", inputs={}, output_schema=schema, review=True)
    ~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/Users/nyimbiodero/src/pjs/flowforge/.venv/lib/python3.13/site-packages/pydantic/main.py", line 263, in __init__
    validated_self = self.__pydantic_validator__.validate_python(data, self_instance=self)
pydantic_core._pydantic_core.ValidationError: 1 validation error for AiCallSpec
  Value error, review requires string, number, boolean, enum, or date fields [type=value_error, input_value={'prompt_template': 'x', ...ray'}}}, 'review': True}, input_type=dict]
    For further information visit https://errors.pydantic.dev/2.13/v/value_error
```

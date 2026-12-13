# Run report: run-live-e2e-01

- Status: `failed`
- Integration branch: `integration/run-live-e2e-01`
- Base commit: `93bc0a38edb07f0f94c0b7ee47b7e73ae1fff9f2`
- Integration head: `93bc0a38edb07f0f94c0b7ee47b7e73ae1fff9f2`
- Final gate: `omitted`
- Final gate reason: no spec merged; final E2E was not run

## Specs

| Spec | Status | Merge | Parked | Fixes |
|---|---|---|---|---|
| 001-range-summary | failed | - | spec/001-range-summary | 0/0 |

## Parked branches

- `spec/001-range-summary`

## Post-mortems

- .dag/runs/run-live-e2e-01/postmortems/001-range-summary.md

## Unresolved errors

- 001-range-summary: task planning failed: provider exited 1: Traceback (most recent call last):
  File "<frozen runpy>", line 198, in _run_module_as_main
  File "<frozen runpy>", line 88, in _run_code
  File "C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator\src\dag\providers\opencode.py", line 507, in <module>
    raise SystemExit(main())
                     ~~~~^^
  File "C:\Users\Fresc\Orchestrators\Spec to Build Orchestrator\src\dag\providers\opencode.py", line 502, in main
    print(json.dumps(payload, ensure_ascii=False))
    ~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Python314\Lib\encodings\cp1252.py", line 19, in encode
    return codecs.charmap_encode(input,self.errors,encoding_table)[0]
           ~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
UnicodeEncodeError: 'charmap' codec can't encode character '\u2192' in position 3648: character maps to <undefined>

## Artifacts

- Run directory: `.dag/runs/run-live-e2e-01`
- State: `.dag/runs/run-live-e2e-01/run-state.json`
- Journal: `.dag/runs/run-live-e2e-01/events.jsonl`
- Handoff: `.dag/runs/run-live-e2e-01/handoff.md`
- Logs: `.dag/runs/run-live-e2e-01/logs`

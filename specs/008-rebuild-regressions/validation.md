# v2.2 validation — 2026-12-13

## What changed
The [archived v2.1 diagram](architecture-v2.1.mmd) predates the [current v2.2 diagram](../../mermaid%20diagram.md.txt). The runner retains named failing Python tests across the reset boundary, supplies check history and planner limits, and runs exact matches for configured gate commands directly on verify nodes. Inline programs and custom verification keep their existing worker path. Both task reviewers remain enabled.

## Acceptance
- The saved 028 benchmark was replayed with scripted provider outputs. The same generated replacement tests passed on both implementations. The retained original identity assertion blocked the weights copy and left integration unchanged. The clean control passed the original assertion, 45 tests including reference tests, strict mypy and 3,604 independent assertions. No new live rebuild was purchased.
- Recovery fixtures covered reset and resume, missing evidence, a local failure rolled back before reset, unittest and pytest. Replay uses tracked files and the runner interpreter. Unrecognized output, custom test frameworks and tests without a resolvable source module remain outside automatic capture.
- The recorded two-spec commands ran against the saved implementations. All four verification checks passed with no coder dispatch. The two scripted build tasks still dispatched. Total recorded local check time for those four checks was 3.078 seconds. This is not an end-to-end speedup estimate.
- A combined DeepSeek Flash reviewer flagged both seeded issues as high severity. It also rejected the designated control with two medium concerns about persistence and full-suite coverage. The configured gate already runs the full suite. One session hit the idle timeout and was repeated. Three plans cannot establish equivalence, so production retains both reviewers.
- The post-mortem request included the three distinct assertion failures and reruns. The serialized constraints reach the next planner. This verifies context delivery only. No claim of eliminating model errors.

## Local checks
- Compileall, wheel build with uv, source-to-wheel comparison, Ruff and strict mypy on 54 files passed.
- The first offline run passed 184 cases. A missing schema entry and an empty test fixture failed. After correction, all 18 focused tests passed including both affected cases and the added pytest replay case. Reconciliation against pytest collection confirmed 187 distinct passing cases across runs. The separate opt-in live planning smoke test was excluded.
- Diagram source matched the embedded handoff and the pre-edit v2.1 source was preserved. Rendering was not tested.

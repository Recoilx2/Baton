# Pilot scenarios

A scenario is the owner's message to the orchestrator: one concrete request, written with the up-front answers and approvals it needs so the session never has to stop and ask. Save one as `scenarios/<name>.md`, then run `python3 tests/pilot/pilot.py run --repo <path to a Baton test repo> --scenario <scenarios/name.md> [--timeout 3h]` and read the `result.json` it writes under the repo's `.work/pilot/<timestamp>/`.

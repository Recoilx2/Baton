# Paid run

A paid run is any run where the product calls a paid API (for example
OpenRouter or DeepSeek). The harnesses' own model use doesn't count.

1. API keys not set up yet → `bt-wizard` walks the owner through it; keys go
   to the secret store or harness environment, never into the repo.
2. Stub mode is the default. A paid call needs the switch named in
   `project.json` (`paid_run_switch`); never set it without the owner's
   approval for that run.
3. Ask with the paid-run request in `templates/report.md`: what it runs, proof
   it's ready (stub runs passing), expected cost (computed from earlier run
   logs, or "unmeasured"), and what counts as success.
4. Paid runs never share a branch with code changes. They produce evidence
   only; any fix becomes a ticket.
5. Afterwards, report the actual cost and result, computed from the run's logs.

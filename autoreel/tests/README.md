# Cross-service tests

P1 keeps fast unit/contract/API tests next to their code (`shared/tests`,
`orchestrator/tests`). This folder is for the slower suites as the pipeline
comes online:

- **Integration** -- Gatherer -> Creator -> Tester -> Publisher handoffs with a
  real database.
- **End-to-end** -- full pipeline with mock providers (fake LLM/TTS/video) in
  minutes.
- **Tester accuracy** -- known good/bad sample videos.
- **Publisher** -- local mock Studio page, then dry-run on a real test account.
- **Chaos** -- kill a worker mid-job, expire a login, fail a provider; the system
  must recover without double-posting.

Run everything with `pytest` from the repository root.

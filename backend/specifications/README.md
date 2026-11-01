# Pending behavior specifications

These original test drafts are preserved for review. They are **not current passing
tests**, and are outside pytest's configured `tests` / `unit_tests` collection roots.
Moving them here does not implement or validate the proposed features.

- `test_query_fusion.py`: separate original/expanded searches and expansion gating.
  Current retrieval performs one search using expansion hints. The pure fusion helper
  has active unit tests; the multi-search pipeline is not enabled.
- `test_runtime_revision.py`: public execution accounting and verification-directed
  retrieval recovery. The current runtime has neither that response schema nor that
  recovery contract. Existing runtime/verification tests remain in `unit_tests`.
  The existing verification-toggle reservation defect has been fixed separately;
  its three executable regressions are in `unit_tests/test_runtime_reservations.py`.
- `test_sparse_postgres.py`: an alternative body-only sparse ranking strategy with
  identifier/phrase boosts. Current sparse search uses body, header and chunk summary;
  its database behavior is tested by the contextual index integration suite.

Before implementing any proposal, reconcile it with current behavior, move its cases
back to the executable suite and make them pass. Do not count these drafts as coverage.

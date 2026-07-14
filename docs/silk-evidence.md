# Section 1 Profiler Evidence

django-silk is installed and configured in `config/settings.py` (`silk` in `INSTALLED_APPS`, `silk.middleware.SilkyMiddleware` in `MIDDLEWARE`, and `/silk/` in `config/urls.py`). The reproducible regression test is `tests/test_order_summary.py`.

For six orders, each with two items, `CaptureQueriesContext` observes:

| Endpoint implementation | Query shape | Observed query count |
| --- | --- | --- |
| `broken_summary` | 1 base order query + 1 customer + 1 item count + 1 item fetch for each order | 19 |
| `summary` | 1 joined/aggregated order query + 1 prefetch query | 2 application queries (up to 4 including PostgreSQL session setup) |

The test asserts the broken endpoint performs at least 19 queries, the fixed endpoint at most 4 (to permit constant PostgreSQL session setup overhead), and the fixed count is lower. In a running Compose stack, authenticate a dashboard user, request the endpoint, then inspect the SQL list and request timeline in `/silk/`; the same repeated relation queries are visible for `summary/broken/` and absent from `summary/`.

The important result is the query-growth curve. The broken implementation grows by three queries for every extra order, whereas the optimized implementation remains bounded as order count increases.

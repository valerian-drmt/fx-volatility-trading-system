# Tests

**Up:** [the map](../README.md) · [contributing](README.md)

The layout and the rules are in [`tests/STRUCTURE.md`](../../tests/STRUCTURE.md).

| Kind | Needs | Run |
|---|---|---|
| Unit | nothing | `python -m pytest` |
| Database integration | a Postgres | `DB_RUN_INTEGRATION=1 python -m pytest -m db_integration` |
| Redis integration | a Redis | `REDIS_RUN_INTEGRATION=1 python -m pytest -m redis_integration` |
| Broker integration | an IB paper session | `IB_RUN_INTEGRATION=1 python -m pytest -m integration` |
| Frontend unit | Node | `cd frontend && npm test` |
| Frontend end to end | Node, a built bundle | `cd frontend && npm run test:e2e` |

Before a pull request: `python -m ruff check src tests`, the import
contracts (`lint-imports`), and for the desk `npm run lint && npm run typecheck`.
The same checks run in CI on every pull request.

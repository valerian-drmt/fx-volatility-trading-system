# postgres

**Up:** [the map](../README.md) · [components](README.md)

## What it does

Postgres holds what must not be lost: the orders, the fills, the positions,
the settings and their versions, and the history of prices, surfaces and
risk numbers. Redis holds the latest value of things; Postgres holds the record.

![Four writers put rows in Postgres; it is backed up to S3 and can be read through a read-only role](../diagrams/component-postgres.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [execution-engine](execution-engine.md) | writes | orders, fills, positions, the audit trail of order actions |
| [risk-engine](risk-engine.md) | writes | greeks on each open position, their history |
| [db-writer](db-writer.md) | writes | the history the vol and analytics engines stream |
| [api](api.md) | reads and writes | reads for the desk; settings and previews |
| S3 | a dump every night and before every deploy that migrates | [backup and restore](../../infrastructure/ec2/RESTORE.md) |

The tables, grouped by domain: [database reference](../reference/database.md).

## Settings

- The schema changes only through Alembic migrations, applied by the deploy.
- History tables are pruned to 90 days every night by the engine that writes
  them; the tables kept for ever are named in `src/persistence/retention.py`.
- A read-only role (`fxvol_reader`) exists for analysis:
  [read-only access](../operations/runbooks.md#5-read-only-analysis-access-to-the-prod-database).

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| Panels time out, the api is slow | a slow query holds connections | the api logs name the route |
| A deploy stops at the migration | the migration failed; the pre-deploy dump is the way back | [rollback](../operations/runbooks.md#2-rollback) |
| Data must be brought back | restore a dump | [restore](../operations/runbooks.md#3-restore-from-backup) |
| Alert `BackupStale` | no dump for more than 26 hours | [alerting](../operations/alerting.md) |

## Where the code is

`src/persistence/`: `models.py` (the tables), `migrations/versions/` (the
history of the schema), `db.py` (connections), `retention.py`.

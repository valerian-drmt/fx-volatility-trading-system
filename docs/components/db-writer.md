# db-writer

**Up:** [the map](../README.md) · [components](README.md)

## What it does

It listens to one Redis channel, `db_events`, and writes what arrives to
Postgres in batches. It lets the vol and analytics engines record their
history without holding a database connection or waiting for a write.

![The db-writer subscribes to db_events on Redis, writes batches to five history tables and parks a row that keeps failing](../diagrams/component-db-writer.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [redis](redis.md) | subscribes to `db_events` | the rows to write |
| [postgres](postgres.md) | batch `INSERT` into five tables | surface, features, regime, signals, PCA snapshots |

Only streamed history goes through it. Orders, fills, positions and risk
numbers are written directly by their engines, in a transaction.

## Settings

None that an operator changes. Batching and retries are in
`src/persistence/writer.py`.

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| Alert `DbWriterLag` | no cycle for 3 minutes: rows published meanwhile are lost (a channel has no backlog) | [Redis: what is lost and why that is acceptable](redis.md) |
| Alert `DbWriterDroppingFrames` | Postgres is slow, the queue is full | Postgres first |
| Alert `DbWriterDeadLetters` | a row kept failing and was parked in `db_writer_dead_letter` | read its `error`, fix the producer |

A duplicate is harmless: every table has a natural key and a repeated row is ignored.

## Where the code is

`src/engines/db_writer/service.py` (the subscribe loop) and
`src/persistence/writer.py` (queue, batches, retries, dead letter).

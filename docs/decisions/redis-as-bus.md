# Redis as the bus

**Up:** [the map](../README.md) · [decisions](README.md)

![Engines set keys and publish on channels in Redis; the api, the db-writer and the engines read and subscribe](../diagrams/component-redis.svg)

## The decision

Engines share two things through [redis](../components/redis.md): the
**latest value** of what they compute (a key with a lifetime) and
**messages** (a channel). Nothing else connects them: no engine calls another.

## Why

- An engine that restarts finds the current state in the keys, without
  asking anyone.
- A value that stops being refreshed expires by itself: a reader sees
  "missing", never a stale number that looks alive.
- One small dependency instead of a message broker to operate.

## What was rejected

A durable broker (Kafka and the like): replay and ordering guarantees the
system does not need, at the price of a second stateful service on one host.

## What it costs

A channel has no backlog: a message published while its reader is down is
lost. What that means for each kind of data, and why it is acceptable, is
written down: [Redis: what is lost, and when](../components/redis.md). What
must not be lost (orders, fills, positions) never depends on a channel; it is
written to Postgres directly, in a transaction.

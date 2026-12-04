# One host

**Up:** [the map](../README.md) · [decisions](README.md)

![A lost host is rebuilt from the setup script and the latest database dump; the gateway settings and the certificate are redone by hand](../diagrams/decision-host-loss.svg)

## The decision

Everything runs on one server, as containers started by one compose file.
There is no second server and no automatic failover.

## Why

One trader, one paper account, market data delayed by design: the cost of an
outage is an interruption, not a loss. One host keeps the bill small
([cost](../operations/cost.md)) and the operation simple: one place to look,
one deploy.

## What it costs

- A host loss is a rebuild from the setup script and the latest database
  dump: [restore](../operations/runbooks.md#3-restore-from-backup).
- Only Postgres is backed up. The broker gateway's settings and the
  certificate are recreated by hand.
- The memory caps of all containers add up to more than the server holds;
  the alert on memory is the guard.

## What would change it

Real money. The same day, the public reads must also be closed
([security](../operations/security.md)).

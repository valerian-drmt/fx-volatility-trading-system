# Postgres backup restore runbook

Backups: `/etc/cron.daily/fxvol-postgres-backup` (a wrapper installed by
`setup.sh` and re-installed by every deploy) runs
`infrastructure/ec2/postgres_backup.sh`, which uploads a nightly `pg_dump -Fc`
to `s3://fxvol-backups/postgres/` using the EC2 instance role — no static keys
anywhere. `remote-deploy.sh` runs the same script before every schema
migration, into `s3://fxvol-backups/postgres/pre-deploy/`. S3 lifecycle:
30 d → Glacier IR, 365 d expiry. Freshness: §5. The lifecycle rule filters
on the prefix `postgres/`: the pre-deploy dumps are covered only because
their path starts with it. A dump written elsewhere in the bucket would
never expire.

**An untested backup is not a backup.** Run §3 once after the first deploy and
record the date at the bottom of this file; re-run monthly.

## 1. List backups

```bash
aws s3 ls s3://fxvol-backups/postgres/ --region eu-west-1
aws s3 ls s3://fxvol-backups/postgres/pre-deploy/ --region eu-west-1
```

(Host shell via SSM, or any laptop session with the `fxvol-dev` profile.)

## 2. Integrity check (cheap, monthly)

```bash
aws s3 cp s3://fxvol-backups/postgres/fxvol-<ts>.dump /tmp/check.dump --region eu-west-1
pg_restore --list /tmp/check.dump | head    # TOC readable = dump not corrupt
rm /tmp/check.dump
```

## 3. Test restore into a scratch container (does not touch the live DB)

On the EC2 host:

```bash
aws s3 cp s3://fxvol-backups/postgres/fxvol-<ts>.dump /tmp/restore-test.dump --region eu-west-1
docker run --rm -d --name pg-restore-test -e POSTGRES_PASSWORD=scratch postgres:16-alpine
docker cp /tmp/restore-test.dump pg-restore-test:/tmp/x.dump
docker exec pg-restore-test sh -c \
  'until pg_isready -U postgres; do sleep 1; done;
   createdb -U postgres fxvol;
   pg_restore -U postgres -d fxvol --if-exists --clean /tmp/x.dump'
# Spot-check: tables present + one row count.
docker exec pg-restore-test psql -U postgres -d fxvol -c '\dt' | head
docker exec pg-restore-test psql -U postgres -d fxvol -c 'SELECT count(*) FROM vol_config;'
docker rm -f pg-restore-test
rm /tmp/restore-test.dump
```

## 4. Real restore (live incident)

1. Turn the IB watchdog off, then stop **every** writer, keep postgres up:
   ```bash
   cd /opt/fxvol
   sudo mv /etc/cron.d/fxvol-ib-watchdog /root/fxvol-ib-watchdog.off
   sudo docker compose stop api execution-engine db-writer market-data vol-engine risk-engine analytics-engine
   ```
   The watchdog runs every two minutes and, when an engine reads unhealthy,
   restarts the gateway and then `docker restart`s four engines, which
   **starts stopped containers**. An engine that comes back in the middle of
   `pg_restore --clean` writes into tables that are empty and have no
   constraints yet; the restore then fails to create those constraints
   (duplicate keys). A watchdog run already under way goes on for up to 75
   seconds after the file is moved: wait two minutes, then check that the
   seven services read `Exited` in `sudo docker compose ps -a` before going on.
2. Fetch the chosen dump (see §1) to `/tmp/restore.dump`.
3. Restore over the live database:
   ```bash
   docker compose exec -T postgres pg_restore -U fxvol -d fxvol --if-exists --clean < /tmp/restore.dump
   ```
   It must print no `error:` line. If it does, do **not** start the stack:
   find what wrote during the restore, stop it, and run the same command
   again (the restore is repeatable).
4. Verify the schema matches the running code:
   ```bash
   docker compose run --rm --no-deps api \
     python -m alembic -c src/persistence/alembic.ini current
   ```
   If the dump predates the current head, run `upgrade head`.
5. Put the watchdog back, start, and smoke:
   ```bash
   sudo mv /root/fxvol-ib-watchdog.off /etc/cron.d/fxvol-ib-watchdog
   sudo docker compose up -d --remove-orphans
   curl -s https://valeriandarmente.dev/fx-volatility-trading-system/api/v1/health/extended
   ```
6. `rm /tmp/restore.dump`.

## 5. Freshness signal

`infrastructure/ec2/postgres_backup.sh` (the script behind the nightly cron
**and** the pre-deploy dump) stamps `/opt/fxvol/state/postgres-backup.last`
after every successful upload: `ts=<epoch> size=<bytes> key=<s3 key>`. The api
reads it through `./state:/state:ro` and exposes it twice:

- `GET /api/v1/health/extended` → `components.backup`: `OK (3.2h)`,
  `STALE (31h)` after 26 h, `UNKNOWN (no backup stamp)` when the cron never
  succeeded on this host. STALE and UNKNOWN make the aggregate `DEGRADED`.
- `/metrics` → `fxvol_postgres_backup_age_seconds` (scraped by the `api` job
  in `obs/prometheus.yml`). The alert rule (age > 26 h) is part of the
  alerting ticket (#342).

Cron health on the host: `cat /opt/fxvol/state/postgres-backup.last`,
`tail /var/log/fxvol-postgres-backup.log`. The wrapper in
`/etc/cron.daily/fxvol-postgres-backup` is re-installed by every deploy.

## 6. Restore drill (automated §3)

```bash
sh /opt/fxvol/infrastructure/ec2/restore_drill.sh                 # the dump of the last successful backup (the stamp)
sh /opt/fxvol/infrastructure/ec2/restore_drill.sh postgres/pre-deploy/<name>.dump
```

Scratch `postgres:16-alpine` container, no network, 256 MB cap, removed on
exit. Prints table count, alembic head, a few row counts, and the log row to
paste below. Run it once after this lands, then monthly.

---

**Restore test log** (append the row `restore_drill.sh` prints):

| Date | Dump | Result |
|---|---|---|
| 2026-11-14 | fxvol-pre-sha-9e0e449f97ec5d339e12f139a3b259f5f0ca3f1a-20261114T143441Z.dump (56290650 bytes) | OK: 34 tables, alembic 071_order_state_one_writer, scratch container, host ip-172-31-45-105. 104 trades, 132 orders, 8 open positions, 239676 history rows. Duration not measured (the script did not time it yet). The dump was named by hand: listing the bucket is denied to the instance role. |
| 2026-12-04 | fxvol-pre-restore-20261204T082616Z.dump (57510021 bytes) | **Real restore over the live database (section 4).** First attempt failed: 61 s, five duplicate-key errors, five constraints or indexes not created; the stack was left stopped. Second attempt, IB watchdog off and the seven writers confirmed `Exited`: OK in 51 s, no error, 35 tables, alembic 078_drop_unread_settings, 35 primary keys, no invalid index, no unvalidated constraint, `/health/extended` OK with the six engines. |
| 2026-12-03 | fxvol-pre-sha-27e5911f28898146ddaf2d411584c9417992724b-20261203T162946Z.dump (57072120 bytes) | OK: 35 tables, alembic 075_trade_legs_apart, restored in 65s, scratch container, host ip-172-31-45-105. 131 trades, 178 orders, 218 fills, 18 open positions, 227588 history rows. The script named the dump itself, from the backup stamp. |
